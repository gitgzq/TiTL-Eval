"""Local default, independent outcomes and privacy regression tests."""

import json
import os
from io import StringIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from titl_eval.gateway import analyze, process_lines
from titl_eval.models import Review, read_json

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def prompts(*strings):
    return {
        "id": "S1",
        "messages": [{"role": "user", "content": s, "id": f"u{i}"} for i, s in enumerate(strings)],
    }


class LocalTests(TestCase):
    def setUp(self):
        self.s = read_json(EXAMPLES / "local.json")

    def test_no_network_even_with_run_and_no_budget(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("socket.socket", side_effect=AssertionError),
            patch("titl_eval.gateway.settings", side_effect=AssertionError),
            patch("titl_eval.gateway.plan", side_effect=AssertionError),
            patch("titl_eval.gateway.request", side_effect=AssertionError),
        ):
            r = analyze(self.s, run=True, budget_tokens=0)
            self.assertEqual(r, analyze(self.s))
            self.assertEqual(r["status"], "ok")
            self.assertEqual(r["attempted_requests"], 0)
            self.assertIsNone(r["plan"]["original_tokens"])
            self.assertEqual(r["evaluation_usage"]["extra_tokens"], 0)
            self.assertEqual(r["evaluation_usage"]["overhead_pct"], 0.0)
            self.assertNotIn("商品", json.dumps(r, ensure_ascii=False))

    def test_two_observed_snapshots_are_not_a_control(self):
        r = analyze(self.s)
        self.assertIsNone(r["marginal"]["delta"])
        d = r["local"]["observed_change"]
        self.assertEqual((d["fixed"], d["regressed"], d["pass_rate_change_pp"]), (1, 0, 50.0))
        self.assertEqual(d["user_ids"], ["u2"])
        self.s["checks"][1]["passed"] = {"subtotal": False, "minimum": False}
        self.assertEqual(analyze(self.s)["local"]["observed_change"]["pass_rate_change_pp"], -50)

    def test_separate_independent_pair(self):
        review = Review.model_validate(read_json(EXAMPLES / "quote.json"))
        r = analyze(self.s, review=review)
        self.assertTrue(r["marginal"]["synthetic"])
        self.assertEqual(r["marginal"]["delta"], 1)
        self.assertEqual(r["local"]["observed_change"]["pass_rate_change_pp"], 50)
        review.tasks[0].ai.materials = "other"
        self.assertIsNone(analyze(self.s, review=review)["marginal"]["delta"])

    def test_unmatched_snapshots_rejected(self):
        for other in (
            {"suite": "changed"},
            {"passed": {"x": False}},
            {"message_id": "u2"},
            {"passed": {"minimum": 1, "subtotal": True}},
            {"message_id": "a1"},
        ):
            s = read_json(EXAMPLES / "local.json")
            s["checks"][1].update(other)
            with self.assertRaises(ValueError):
                analyze(s)
        self.s["messages"].pop(2)
        with self.assertRaises(ValueError):
            analyze(self.s)

    def test_chinese(self):
        r = analyze(self.s)["local"]
        self.assertEqual(r["behavior_message_ids"]["specifying_format"], ["u1"])
        self.assertEqual(r["behavior_message_ids"]["iteration_and_refinement"], ["u2"])
        self.assertEqual(r["assistant_acknowledgments"], [{"user": "u2", "assistant": "a2"}])
        self.assertIsNone(r["behavior_message_ids"]["providing_examples"])
        self.assertEqual(r["user_turns"], 2)

    def test_english_upstream(self):
        r = analyze(
            prompts(
                "Plan first. Implement the API without external dependencies. Tests must pass.",
                "That's wrong. Change the function in api.py instead.",
            )
        )["local"]
        self.assertTrue(r["briefs"][0]["goal"])
        self.assertTrue(r["briefs"][0]["acceptance"])
        self.assertTrue(r["briefs"][0]["context"])
        self.assertEqual(r["behavior_message_ids"]["setting_interaction_terms"], ["u0"])
        self.assertEqual(r["correction_candidates"], [{"id": "u1", "upstream_exact": True}])

    def test_paste_and_tail(self):
        r = analyze(prompts("Long article: " + "字" * 700 + "。 对不对"))["local"]
        self.assertEqual(r["behavior_message_ids"]["checking_facts"], ["u0"])
        self.assertIsNone(r["behavior_message_ids"]["providing_feedback"])
        self.assertEqual(r["shortened_ids"], ["u0"])
        r = analyze(prompts("> 请核实\n~~~python\n请核对\n解释\n~~~\n好"))["local"]
        self.assertEqual(r["observed_categories"], 0)

    def test_ignore_assistant_tools_system_and_other_agents(self):
        s = prompts("好", "<agent-message>请生成表格")
        for role in ("assistant", "system", "tool"):
            s["messages"].append({"role": role, "content": "请生成表格", "id": role})
        r = analyze(s)["local"]
        self.assertEqual(r["observed_categories"], 0)
        self.assertIsNone(r["observed_change"])
        self.assertIsNone(r["tool_verification"]["test_before_commit_rate"])

    def test_codefluent_tools_and_no_disclosure(self):
        self.s["tool_events"] = [
            {"name": "Edit"},
            {"name": "Write"},
            {"name": "Read"},
            {"name": "Bash", "command": "pytest private_case"},
            {"name": "Bash", "command": "git commit -m one"},
            {"name": "Bash", "command": "git commit -m two"},
        ]
        r = analyze(self.s)["local"]
        self.assertNotIn("private_case", str(r))
        self.assertEqual(r["tool_verification"]["review_before_accept_rate"], 1)
        self.assertEqual(r["tool_verification"]["test_before_commit_rate"], 0.5)
        with self.assertRaises(ValueError):
            analyze(self.s, engine="both")

    def test_invalid_metadata(self):
        for data in (
            {"tool_events": None},
            {"x": 1},
            {"tool_events": [{"name": "Bash", "command": 0}]},
            {"tool_events": [{"name": ""}]},
            {"checks": []},
        ):
            with self.assertRaises(ValueError):
                analyze({**self.s, **data})

    def test_short_cases_and_skips(self):
        log = StringIO()
        good = json.dumps(prompts("好的"))
        summary = process_lines([json.dumps(self.s), good, good, "{}"], log, run=True)
        self.assertEqual(summary["status_counts"], {"ok": 2, "duplicate": 1, "invalid_input": 1})
        self.assertEqual(summary["local_sessions_with_behavior_hits"], 1)
        self.assertEqual(summary["local_sessions_with_observed_change"], 1)
        self.assertEqual(summary["local_sessions_with_paired_outcomes"], 0)
        self.assertEqual(summary["measured_tokens"], 0)
        self.assertTrue(summary["needs_attention"])
        for batch in [[good], [], [""]]:
            summary = process_lines(batch, StringIO(), sample_pct=0)
            self.assertEqual(summary["local_sessions"], 0)
            self.assertIsNone(summary["measured_overhead_pct"])

    def test_large_task(self):
        s = prompts("a" * 199999)
        self.assertEqual(analyze(s)["status"], "ok")
        s["messages"][0]["content"] += "aa"
        with self.assertRaises(ValueError):
            analyze(s)

    def test_sparse_review_does_not_skip_other_sessions(self):
        review = Review.model_validate(read_json(EXAMPLES / "quote.json"))
        log = StringIO()
        summary = process_lines(
            [json.dumps(self.s), json.dumps(prompts("请给表格"))], log, review=review
        )
        results = list(map(json.loads, log.getvalue().splitlines()))
        self.assertEqual([r["marginal"]["delta"] for r in results], [1, None])
        self.assertEqual(summary["local_sessions_with_paired_outcomes"], 1)
        self.assertEqual(summary["local_sessions"], 2)
        self.assertIsNone(summary["imported_review_usage"])
