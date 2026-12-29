"""All observations, logs and model receipts in this file are synthetic."""

import json
import os
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from titl_eval import gateway
from titl_eval.models import read_json
from titl_eval.scorecard import _usage, from_logs, main, render, retrospective, score

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
READY = find_spec("httpx") and find_spec("tiktoken")
ENV = {"TITL_BASE_URL": "https://test.invalid/v1", "TITL_API_KEY": "private", "TITL_MODEL": "stub"}


def session(i=1):
    return {**read_json(EXAMPLES / "fluency.json"), "id": f"secret-session-{i}"}


def point(value):
    return {"label": "example", "value": value}


def replay():
    return read_json(EXAMPLES / "scorecard.json")


def fake_response(client, cfg, job):
    assert all(set(m) == {"role", "content"} for m in job.messages)
    result = {
        "status": "ok",
        "model": "stub",
        "usage": {"input": 256, "output": 8, "total": 264},
        "cached_input_tokens": 250,
    }
    if job.context.get("judge"):
        return {
            **result,
            "new": [{"quote": "limit of 3 retries", "value": 1, "reason": "new limit"}],
            "excluded": [],
        }
    assert all("3 retries" not in m["content"] for m in job.messages)
    return {**result, "prediction": "Check the timeout"}


class ScorecardTests(TestCase):
    def test_usage_sums_token_counts_instead_of_averaging_percentages(self):
        def receipt(size, total, hit):
            return {
                "attempted_requests": 2,
                "plan": {"original_tokens": size},
                "evaluation_usage": {
                    "source": "measured",
                    "original_tokens": size,
                    "extra_tokens": total,
                    "cached_input_tokens": hit,
                },
            }

        first = receipt(1000, 900, 850)
        second = receipt(9000, 2100, 1950)
        skipped = {"attempted_requests": 0, "plan": {"original_tokens": 1000000}}
        usage = _usage([first, second, skipped])
        self.assertEqual(usage["original_tokens"], 10000)
        self.assertEqual((usage["overhead_pct"], usage["fresh_pct"]), (30, 2))
        self.assertEqual(usage["fresh_tokens"], 200)
        self.assertIsNone(_usage([skipped])["fresh_pct"])
        partial = _usage([first, receipt(9000, 2100, None)])
        self.assertEqual(partial["overhead_pct"], 30)
        self.assertIsNone(partial["fresh_pct"])
        self.assertIsNone(_usage([first, {"attempted_requests": 1}])["overhead_pct"])
        with self.assertRaises(ValueError):
            _usage([receipt(1000, 30, 31)])

    @skipUnless(find_spec("tiktoken"), "optional tokenizer for projecting a replay")
    def test_projection_separate_from_receipts(self):
        data = replay()
        data["estimated_original_tokens"] = 10000
        with self.assertRaises(ValueError):
            retrospective(data)
        data["estimate_basis"] = "内部测算假设"
        card = score(retrospective(data))
        self.assertEqual(card["projection"]["per_round"], 301)
        self.assertEqual(card["projection"]["minimum_original_at_5pct"], 6020)
        self.assertIsNone(card["evaluation_usage"]["fresh_pct"])
        self.assertAlmostEqual(card["projection"]["reserved_fresh_pct"], 3.01)
        page = render(card).split("<body>", 1)[1]
        for text in ("3.01%", "5%", "6,020", "内部测算假设", "预算", "缓存", "评价新增"):
            self.assertNotIn(text, page)

    def test_no_receipts_do_not_become_zero_cost(self):
        for batch in (retrospective(replay()), from_logs([session()])):
            card = score(batch)
            self.assertEqual(card["calls"], 0)
            self.assertIsNone(card["evaluation_usage"]["fresh_pct"])
            self.assertNotIn("评价新增", render(card))
            self.assertIsNone(card["projection"])

    def test_annotated_trial_requires_explicit_input_and_uses_default_profile(self):
        card = score(retrospective(replay()))
        self.assertEqual((card["F"], card["C"], card["S"]), (100, 50, 75))
        self.assertEqual((card["weight_F"], card["weight_C"]), (50, 50))
        self.assertEqual((card["qualified_habits"], card["included_habits"]), (0, 2))
        self.assertIsNone(card["metrics"]["rules"]["score"])
        self.assertIn("回顾试算", render(card))
        self.assertNotIn("明确指出应将五次", render(card))
        self.assertFalse(card["calibrated"])
        with self.assertRaises(ValueError):
            from_logs([replay()])

    def test_employee_view_omits_missing_rows_but_preserves_real_zero(self):
        data = replay()
        data["observations"][0]["f"] = {"say_what_you_need": False, "plan_first": None}
        card = score(retrospective(data))
        page = render(card)
        self.assertIn("可评 2 / 8 项", page)
        self.assertIn("说清需求", page)
        self.assertIn("0 / 1", page)
        self.assertIn("<td>0.0</td>", page)
        self.assertIn("精确纠错", page)
        self.assertIn("改进建议", page)
        self.assertNotIn("—", page)
        self.assertEqual(len(card["metrics"]), 8)
        self.assertEqual(card["metrics"]["plan_first"]["unknown"], 1)
        for item in card["metrics"].values():
            if not item["included"]:
                self.assertNotIn(item["label"], page)

    def test_limited_sample_and_zero_increment_have_distinct_messages(self):
        data = replay()
        data["observations"][0]["f"] = {}
        data["observations"][1]["c"] = []
        card = score(retrospective(data))
        self.assertEqual((card["F"], card["C"], card["S"]), (None, 0, None))
        page = render(card)
        self.assertIn("仅一项行为可评", page)
        self.assertIn("未发现新增判断", page)
        self.assertIn("暂未评分", page)
        self.assertNotIn("改进建议", page)
        self.assertNotIn("计入", page)
        self.assertNotIn("—", page)
        data["observations"][1].pop("f")
        data["observations"][1].pop("c")
        page = render(score(retrospective(data)))
        self.assertNotIn("<table", page)
        self.assertIn("没有可用的 AI 对照结果", page)
        self.assertNotIn("—", page)

    def test_employee_view_keeps_review_details_in_json(self):
        data = replay()
        data.update(example_f="private F", prediction="private forecast", comparison="private review")
        data["observations"][1]["c"] = [
            {"label": "neutral", "value": 0},
            {"label": "idea", "value": 1},
            {"label": "<proof>", "value": 2},
        ]
        card = score(retrospective(data))
        page = render(card)
        self.assertEqual(card["comparison"], "private review")
        self.assertIsNotNone(card["one_step_drop"])
        self.assertIn("无实质增量", page)
        self.assertLess(page.index("&lt;proof&gt;"), page.index("idea"))
        for text in ("private", "neutral", "敏感性", "下调", "盲评", "试点", "门槛", "假设"):
            self.assertNotIn(text, page)

    def test_only_measured_increment_appears_even_if_zero(self):
        card = score(retrospective(replay()))
        card["evaluation_usage"].update(overhead_pct=72.5, fresh_pct=None)
        self.assertNotIn("评价新增", render(card))
        card["evaluation_usage"]["fresh_pct"] = 0
        self.assertIn("0.00%", render(card))
        self.assertNotIn("72.50%", render(card))
        card["evaluation_usage"]["fresh_pct"] = 0.001
        self.assertIn("&lt;0.01%", render(card))

    def test_no_unqualified_habits_or_model_advice_on_small_log(self):
        card = score(from_logs([session()]))
        self.assertEqual(card["metrics"]["exact_fixes"]["score"], 100)
        page = render(card)
        self.assertNotIn("精确纠错", page)
        self.assertNotIn("改进建议", page)
        self.assertIn("样本不足", page)
        self.assertNotIn("—", page)

    def test_department_weights_in_f_c_order(self):
        batch = retrospective(replay())  # F = 100, C = 50
        for key, wf, wc, total in [
            ("research", 30, 70, 65),
            ("engineering", 50, 50, 75),
            ("admin", 70, 30, 85),
            ("product", 40, 60, 70),
            ("delivery", 60, 40, 80),
        ]:
            with self.subTest(profile=key):
                card = score(batch, key)
                self.assertEqual((card["weight_F"], card["weight_C"], card["S"]), (wf, wc, total))

    def test_turn_means_not_point_means_and_missing_not_zero(self):
        data = replay()
        data["observations"][0]["c"] = [point(2), point(2), point(-1)]
        data["observations"][1]["c"] = []
        data["observations"].append({"id": "unknown", "note": "no judgment", "f": {"rules": None}})
        card = score(retrospective(data), "research")
        self.assertEqual((card["weight_F"], card["weight_C"]), (30, 70))
        self.assertEqual((card["resolved"], card["empty_turns"], card["points"]), (2, 1, 3))
        self.assertEqual((card["C"], card["S"]), (25, 47.5))
        self.assertAlmostEqual(card["one_step_drop"], 70 / 12)
        self.assertEqual(card["metrics"]["rules"]["unknown"], 1)
        self.assertEqual(card["distribution"], {"-1": 1, "0": 0, "1": 0, "2": 2})

    def test_floor_and_missing(self):
        data = replay()
        del data["observations"][1]["c"]
        self.assertIsNone(score(retrospective(data))["S"])
        data["observations"][1]["c"] = [point(-1)]
        card = score(retrospective(data))
        self.assertEqual((card["C"], card["S"]), (0, 50))
        data["observations"][0]["f"] = {}
        self.assertIsNone(score(retrospective(data))["S"])

    def test_invalid_annotations(self):
        data = replay()
        for bad in [True, -2, 3, None, "1"]:
            data["observations"][1]["c"] = [point(bad)]
            with self.assertRaises(ValueError):
                retrospective(data)
        for bad in [{"id": "brief"}, {"f": {"misspelled": True}}, {"f": {"rules": 1}}]:
            data = replay()
            data["observations"][1].update(bad)
            with self.assertRaises(ValueError):
                retrospective(data)

    def test_default_no_network_no_raw_prompt_and_underpowered(self):
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch.object(gateway, "settings", side_effect=AssertionError),
        ):
            small = score(from_logs([session()]))
            page = render(small)
        self.assertEqual(small["metrics"]["exact_fixes"]["score"], 100)
        self.assertIsNone(small["F"])
        self.assertIsNone(small["S"])
        self.assertEqual(small["calls"], 0)
        for marker in ("secret-session-", "client.py", "3 retries", "git push"):
            self.assertNotIn(marker, page + json.dumps(small))
        with self.assertRaises(ValueError):
            from_logs([session(), session()])

    def test_only_qualified_habits(self):
        batch = from_logs([session(i) for i in range(20)])
        self.assertEqual(score(batch)["F"], 100)
        batch["habits"]["say_what_you_need"].update(enough=False, rate=0)
        self.assertEqual(score(batch)["F"], 100)
        self.assertIsNone(score(batch)["S"])
        self.assertIsNone(score(from_logs([session(i) for i in range(19)]))["F"])

    def test_cli_writes_without_overwriting_and_escapes_metadata(self):
        with (
            TemporaryDirectory() as d,
            redirect_stdout(StringIO()) as stream,
            redirect_stderr(StringIO()),
        ):
            out = Path(d) / "one.html"
            args = [
                str(EXAMPLES / "scorecard.json"),
                "--retrospective",
                "--label",
                "<script>",
                "-o",
                str(out),
            ]
            self.assertEqual(main(args), 0)
            self.assertEqual(json.loads(stream.getvalue())["S"], 75)
            self.assertIn("&lt;script&gt;", out.read_text(encoding="utf-8"))
            with self.assertRaises(SystemExit):
                main(args)
            with self.assertRaises(SystemExit):
                main([*args, "--run"])

    def test_default_output(self):
        here = Path.cwd()
        with TemporaryDirectory() as d, redirect_stdout(StringIO()) as stream:
            try:
                os.chdir(d)
                main([str(EXAMPLES / "fluency.json")])
                path = Path(json.loads(stream.getvalue())["output"])
                self.assertTrue(path.is_file())
                self.assertEqual(path.parent, Path("reports"))
            finally:
                os.chdir(here)

    @skipUnless(READY, "optional gateway dependencies")
    @patch.dict(os.environ, ENV)
    @patch.object(gateway, "request", fake_response)
    def test_gateway_and_reused_receipts_match(self):
        raw = session()
        clean = {key: raw[key] for key in ("id", "messages")}
        saved = gateway.analyze(clean, engine="delta", run=True, budget_tokens=500)
        live = score(from_logs([raw], run=True, budget_tokens=500))
        self.assertEqual((live["calls"], live["fresh_tokens"], live["total_tokens"]), (2, 28, 528))
        self.assertEqual(live["C"], 50)
        self.assertIsNone(live["S"])
        sessions = [session(i) for i in range(20)]
        receipts = [{**saved, "session_id": s["id"]} for s in sessions]
        with patch.object(gateway, "settings", side_effect=AssertionError):
            reused = score(from_logs(sessions, saved=receipts), "research")
        self.assertEqual((reused["F"], reused["C"], reused["S"]), (100, 50, 65))
        self.assertEqual((reused["calls"], reused["resolved"]), (0, 20))
        self.assertEqual(reused["evaluation_usage"]["extra_tokens"], 20 * 528)
        self.assertEqual(
            live["evaluation_usage"]["fresh_pct"], reused["evaluation_usage"]["fresh_pct"]
        )
        self.assertNotIn("回执", render(reused))
        self.assertIn("58.33%", render(reused))
        self.assertIn("58.33%", render(live))
        self.assertNotIn("1100.00%", render(live))
        self.assertAlmostEqual(live["evaluation_usage"]["overhead_pct"], 1100)
        self.assertNotIn("Check the timeout", render(reused))
        for invalid in [
            [],
            [saved, saved],
            [{**saved, "session_id": "elsewhere"}],
            [{**saved, "status": "incomplete"}],
        ]:
            with self.assertRaises(ValueError):
                from_logs([raw], saved=invalid)
        for change in [dict(message_id="u1"), dict(new=[]), dict(status="cache_miss")]:
            invalid = deepcopy(saved)
            invalid["delta"]["turns"][0].update(change)
            with self.assertRaises(ValueError):
                from_logs([raw], saved=[invalid])
        raw["messages"][2]["content"] = "Unrelated"
        with self.assertRaises(ValueError):
            from_logs([raw], saved=[saved])

    @skipUnless(READY, "optional gateway dependencies")
    @patch.dict(os.environ, ENV)
    @patch.object(gateway, "request", side_effect=AssertionError)
    def test_no_budget(self, _request):
        card = score(from_logs([session()], run=True, budget_tokens=0))
        self.assertEqual((card["calls"], card["eligible"], card["resolved"]), (0, 1, 0))
        self.assertIsNone(card["C"])

    @skipUnless(READY, "optional gateway dependencies")
    @patch.dict(os.environ, ENV)
    def test_cold_cache_stops_batch(self):
        def cold(*args):
            return {**fake_response(*args), "cached_input_tokens": 0}

        with patch.object(gateway, "request", side_effect=cold) as send:
            card = score(from_logs([session(1), session(2)], run=True, budget_tokens=500))
        self.assertEqual(send.call_count, 1)
        self.assertEqual(card["mode"], "incomplete")
        self.assertEqual(card["evaluation_usage"]["fresh_tokens"], 264)
        self.assertIsNone(card["C"])
        self.assertIn("评估未完成", render(card))
