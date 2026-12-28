"""Blind-prefix and budget invariants. Fixed responses test plumbing, not human merit."""

import json
import os
import unittest
from importlib.util import find_spec
from io import StringIO
from unittest.mock import patch

from titl_eval import delta
from titl_eval.gateway import analyze, process_lines

READY = all(find_spec(x) for x in ("tiktoken", "httpx"))
ENV = {
    "TITL_BASE_URL": "https://example.invalid/v1",
    "TITL_API_KEY": "secret-key",
    "TITL_MODEL": "test",
}
PREDICTION = "复用前缀缓存"
VERDICT = {
    "d": [
        ["继续", "op"],
        ["新增开销限5%", "old", "预算5%"],
        ["使用KV缓存", "ai", "复用前缀缓存"],
        ["命中也有读取费用", "new", 1, "补充成本项"],
    ]
}


def example():
    return {
        "id": "s1",
        "messages": [
            {"id": "s", "role": "system", "content": "复核方案"},
            {"id": "u1", "role": "user", "content": "预算5%"},
            {"id": "a1", "role": "assistant", "content": "正在计算"},
            {
                "id": "u2",
                "role": "user",
                "content": "继续。新增开销限5%，使用KV缓存。命中也有读取费用。",
            },
            {"id": "a2", "role": "assistant", "content": "后续仍然只建议缓存"},
        ],
    }


def body(content=PREDICTION, *, hit=990, model="test", finish="stop"):
    return {
        "model": model,
        "choices": [
            {
                "message": {
                    "content": content
                    if isinstance(content, str)
                    else json.dumps(content, ensure_ascii=False)
                },
                "finish_reason": finish,
            }
        ],
        "usage": {
            "prompt_tokens": 1000,
            "completion_tokens": 24,
            "prompt_tokens_details": {"cached_tokens": hit},
            "total_tokens": 1024,
        },
    }


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        rows = example()["messages"]
        self.job = delta.judgment(rows[:3], rows[3], PREDICTION)

    def test_semantic_difference_and_ignored_idea(self):
        parsed = delta.decode(self.job, json.dumps(VERDICT))
        self.assertEqual([x["quote"] for x in parsed["new"]], ["命中也有读取费用"])
        self.assertEqual([x["kind"] for x in parsed["excluded"]], ["op", "old", "ai"])

    def test_fail_closed_on_fabrication_and_duplicate(self):
        for bad in [
            [],
            [["不存在", "new", 1, "说明"]],
            [["继续", "ai", "预算5%"]],
            [["继续", "old", "后续仍然只建议缓存"]],
            [["继续", "op"], ["继续", "op"]],
            [["继续", "new", True, "理由"]],
            [["继续", "new", 3, "理由"]],
            [["继续", "new", 1, ""]],
            [["继续", "old", ""]],
            [["继续", "op", 1]],
            [["继续", "other"]],
            [None],
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                delta.decode(self.job, json.dumps({"d": bad}))
        with self.assertRaises(ValueError):
            delta.decode(self.job, '{"d":[],"d":[["继续","op"]]}')

    def test_value_not_assumed_positive(self):
        for value in (-1, 0, 1, 2):
            parsed = delta.decode(
                self.job, json.dumps({"d": [["命中也有读取费用", "new", value, "说明"]]})
            )
            self.assertEqual(parsed["new"][0]["value"], value)

    def test_verbatim_repeats_and_simple_commands_cannot_gain_credit(self):
        user = {"role": "user", "content": "继续。预算5%。复用前缀缓存。不同意复用前缀缓存。"}
        job = delta.judgment(self.job.messages[:-3], user, PREDICTION)
        points = [[x, "new", 2, "声称新增"] for x in user["content"].split("。") if x]
        parsed = delta.decode(job, json.dumps({"d": points}))
        self.assertEqual([x["quote"] for x in parsed["new"]], ["不同意复用前缀缓存"])
        self.assertEqual([x["kind"] for x in parsed["excluded"]], ["op", "old", "ai"])

    def test_cache_contract(self):
        usage = {"input": 1000}
        for val in [None, True, -1, 1.5, 1001, "982"]:
            self.assertIsNone(delta.cache_hit(body(hit=val), usage))
        reply = body()
        reply["usage"]["prompt_cache_hit_tokens"] = 500
        self.assertIsNone(delta.cache_hit(reply, usage))
        del reply["usage"]["prompt_tokens_details"]
        self.assertEqual(delta.cache_hit(reply, usage), 500)


@unittest.skipUnless(READY, "install .[gateway] for delta tests")
class PipelineTests(unittest.TestCase):
    def replay(self, bodies, *, session=None, batch=False, budget=1000):
        import httpx

        log = []

        def respond(request):
            self.assertEqual(request.headers["Authorization"], "Bearer secret-key")
            log.append(json.loads(request.content))
            item = bodies[len(log) - 1]
            if item is None:
                return httpx.Response(500, text="secret body")
            return httpx.Response(200, json=item)

        session = session or example()
        clients = [
            httpx.Client(transport=httpx.MockTransport(respond)) for _ in range(2 if batch else 1)
        ]
        opts = dict(engine="delta", run=True, budget_tokens=budget)
        with patch.dict(os.environ, ENV), patch("httpx.Client", side_effect=clients):
            if batch:
                lines = [json.dumps(s) for s in (session, session, {**session, "id": "s2"})]
                result = process_lines(lines, StringIO(), **opts)
            else:
                result = analyze(session, **opts)
        return log, result

    def test_blind_then_judge_only_ever_see_native_prefix(self):
        log, r = self.replay([body(), body(VERDICT)])
        self.assertEqual(r["status"], "ok")
        self.assertEqual(len(log), 2)
        wire = [{"role": m["role"], "content": m["content"]} for m in example()["messages"]]
        self.assertEqual(log[0]["messages"][:-1], wire[:3])
        self.assertNotIn("读取费用", str(log[0]))
        self.assertNotIn("后续", str(log))
        self.assertEqual(log[1]["messages"][:-2], wire[:4])
        self.assertEqual(log[1]["messages"][-2], {"role": "assistant", "content": PREDICTION})
        self.assertNotIn("response_format", log[0])
        self.assertEqual(log[1]["response_format"]["type"], "json_object")
        self.assertEqual([p["max_tokens"] for p in log], [32, 96])
        self.assertIsNone(r["marginal"]["delta"])
        self.assertEqual(r["delta"]["mean_new_value"], 1)
        self.assertEqual(r["delta"]["useful_points"], 1)
        u = r["evaluation_usage"]
        self.assertEqual((u["baseline_tokens"], u["review_tokens"]), (1024, 1024))
        self.assertEqual(
            (u["extra_tokens"], u["cached_input_tokens"], u["fresh_tokens"]), (2048, 1980, 68)
        )
        self.assertEqual((u["uncached_input_tokens"], u["completion_tokens"]), (20, 48))
        self.assertFalse(r["overrun"])

    def test_target_and_future_changes_cannot_change_prediction(self):
        a, _ = self.replay([body(), body(VERDICT)])
        s = example()
        s["messages"][3]["content"] = "换个报价"
        s["messages"][4]["content"] = "不同后续"
        b, _ = self.replay([body(), body({"d": [["换个报价", "op"]]})], session=s)
        self.assertEqual(a[0], b[0])
        self.assertNotEqual(a[1], b[1])

    def test_no_novelty_is_distinct_from_an_incomplete_turn(self):
        s = example()
        s["messages"][3]["content"] = "继续"
        _, r = self.replay([body(), body({"d": [["继续", "op"]]})], session=s)
        self.assertEqual(r["delta"]["new_points"], 0)
        self.assertIsNone(r["delta"]["mean_new_value"])
        _, r = self.replay([body(), body({"d": []})])
        self.assertIsNone(r["delta"]["new_points"])
        self.assertEqual(r["evaluation_usage"]["extra_tokens"], 2048)

    def test_no_contact_when_no_eligible_turn_or_budget(self):
        with patch("titl_eval.gateway.settings", side_effect=AssertionError):
            for cap in (None, 0, 1):
                r = analyze(example(), engine="delta", run=True, budget_tokens=cap)
                self.assertEqual((r["status"], r["attempted_requests"]), ("over_budget", 0))
            s = example()
            s["messages"] = s["messages"][:3]
            r = analyze(s, engine="delta", run=True, budget_tokens=1000)
            self.assertEqual(r["status"], "no_intervention")
            self.assertIsNone(r["evaluation_usage"])

    def test_invalid_prefix_cannot_silently_change_context(self):
        s = example()
        s["messages"][2]["role"] = "tool"
        with self.assertRaises(ValueError):
            analyze(s, engine="delta")

    def test_ten_turn_plans_use_whole_pairs_and_show_all_omissions(self):
        for total, n in [(20000, 3), (25000, 4), (30000, 4)]:
            data = {
                "id": "sim",
                "messages": [
                    {"id": f"{role}{i}", "role": role, "content": text * (total // 100 * ratio)}
                    for i in range(10)
                    for role, text, ratio in [("user", " user", 1), ("assistant", " text", 9)]
                ],
            }
            r = analyze(data, engine="delta")
            p = r["plan"]
            self.assertEqual((r["status"], r["attempted_requests"]), ("preview", 0))
            self.assertEqual(p["original_tokens"], total)
            self.assertEqual(p["full_coverage_warm_tokens"], 301 * 9)
            self.assertLessEqual(p["estimated_warm_tokens"], total // 20)
            self.assertEqual(
                p["estimated_warm_tokens"] + p["prefix_text_tokens"], p["estimated_reservation"]
            )
            coverage = p["engines"]["delta"]["coverage"]
            self.assertEqual(len(coverage["selected_ids"]), n)
            self.assertEqual(len(coverage["omitted_ids"]), 9 - n)
            self.assertNotIn("user0", coverage["selected_ids"])
            self.assertEqual(p["engines"]["delta"]["requests"], 2 * n)
            self.assertIsNone(r["evaluation_usage"])

    def test_cache_miss_or_missing_breaks_the_chain(self):
        for hit, reason in [
            (0, "cache_miss"),
            (None, "cache_usage_unknown"),
            (1001, "cache_usage_unknown"),
        ]:
            log, r = self.replay([body(hit=hit)])
            self.assertEqual((len(log), r["status"]), (1, "incomplete"))
            self.assertEqual(r["delta"]["stop_reason"], reason)
            self.assertEqual(r["evaluation_usage"]["extra_tokens"], 1024)
            self.assertEqual(r["evaluation_usage"]["fresh_tokens"], 1024 if hit == 0 else None)
            self.assertIsNone(r["delta"]["new_points"])
        _, r = self.replay([body(), body(VERDICT, hit=0)])
        self.assertEqual(r["delta"]["resolved_turns"], 0)
        self.assertTrue(r["overrun"])

    def test_unknown_usage_and_transport_privacy(self):
        missing = body(VERDICT)
        del missing["usage"]
        for response in [None, missing]:
            log, r = self.replay([body(), response])
            self.assertEqual(len(log), 2)
            self.assertIsNone(r["evaluation_usage"])
            self.assertIsNone(r["overrun"])
            self.assertEqual(r["delta"]["calls"][0]["usage"]["total"], 1024)
            self.assertNotIn("secret", str(r))

    def test_costs_survive_model_switch_or_truncation(self):
        for response in [body(VERDICT, model="other"), body(VERDICT, finish="length"), body("bad")]:
            _, r = self.replay([body(), response])
            self.assertEqual(r["status"], "incomplete")
            self.assertEqual(r["delta"]["resolved_turns"], 0)
            self.assertEqual(r["evaluation_usage"]["fresh_tokens"], 68)

    def test_partial_hit_can_block_judge(self):
        log, r = self.replay([body(hit=750)], budget=400)
        self.assertEqual(len(log), 1)
        self.assertEqual(r["delta"]["stop_reason"], "budget_exhausted")
        self.assertEqual(r["evaluation_usage"]["fresh_tokens"], 274)
        self.assertFalse(r["overrun"])

    def test_budget_overrun_is_reported(self):
        log, r = self.replay([body(hit=50)], budget=400)
        self.assertEqual(len(log), 1)
        self.assertTrue(r["overrun"])
        self.assertEqual(r["delta"]["stop_reason"], "over_budget")

    def test_jsonl_dedup_and_circuit_breaker(self):
        log, r = self.replay([body(hit=0)], batch=True)
        self.assertEqual(len(log), 1)
        self.assertEqual(r["status_counts"], {"incomplete": 1, "duplicate": 1, "suspended": 1})
        self.assertTrue(r["needs_attention"])
        self.assertEqual(r["delta"]["overruns"], 1)
        log, r = self.replay([body(), body(VERDICT)] * 2, batch=True)
        self.assertEqual(len(log), 4)
        self.assertEqual(r["delta"]["resolved_turns"], 2)
        self.assertEqual(r["delta"]["fresh_tokens"], 136)
        self.assertEqual(r["measured_tokens"], 4096)
        self.assertFalse(r["needs_attention"])
