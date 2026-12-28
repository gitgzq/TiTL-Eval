"""No provider or employee data. Exercise the actual templates, scoring and HTTP adapter."""

import json
import os
import unittest
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from titl_eval import compact
from titl_eval.codefluent_core import BEHAVIORS
from titl_eval.gateway import analyze, process_lines, settings
from titl_eval.models import Review, read_json
from titl_eval.signals import cf_job, hva_jobs, validate

READY = all(find_spec(x) for x in ("tiktoken", "yaml", "httpx"))
ROOT = Path(__file__).resolve().parents[1]
FAKE_ENV = {
    "TITL_BASE_URL": "https://judge.invalid/v1",
    "TITL_MODEL": "mock-judge",
    "TITL_API_KEY": "fake-key",
}


def sample():
    return {
        "id": "Q01",
        "messages": [
            {"id": "u1", "role": "user", "content": "报价应含运费"},
            {"id": "a1", "role": "assistant", "content": "已含运费，合计100元"},
            {"id": "u2", "role": "user", "content": "谢谢"},
        ],
    }


def flags(n=6):
    return {
        "overall_score": 72,
        "coding_pattern": "hybrid_code_explanation",
        "fluency_behaviors": {b: i < n for i, b in enumerate(BEHAVIORS)},
    }


def answer(first=True):
    return {
        "score": int(first),
        "reason": "模拟",
        "analysis": {
            "summary": "报价复核",
            "contributions": [
                {
                    "category": "constraints",
                    "description": "包含运费",
                    "evidence": {"message_id": "u1", "quote": "含运费"},
                }
            ]
            if first
            else [],
            "followup": {
                "status": "observed" if first else "no_followup",
                "description": "查看后续",
                "evidence": [{"message_id": "a1", "quote": "合计100元"}] if first else [],
            },
            "limitations": ["未核对合同"],
        },
    }


def synthetic(tokens):
    """10 equal-length exchanges. User messages account for 10% of visible tokens."""
    n = tokens // 100
    return {
        "id": "sim",
        "messages": [
            {"id": role + str(i), "role": role, "content": text}
            for i in range(10)
            for role, text in (("user", " user" * n), ("assistant", " text" * (9 * n)))
        ],
    }


class SignalsTests(unittest.TestCase):
    def test_no_contact_on_skip(self):
        with patch("titl_eval.gateway.plan", side_effect=AssertionError):
            r = analyze(sample(), run=True, sample_pct=0)
        self.assertEqual(r["status"], "not_sampled")
        self.assertIsNone(r["marginal"]["delta"])
        self.assertIsNone(r["evaluation_usage"])
        self.assertEqual(r["attempted_requests"], 0)

    def test_invalid_session(self):
        s = sample()
        s["messages"][1]["id"] = "u1"
        with self.assertRaises(ValueError):
            analyze(s)
        with self.assertRaises(ValueError):
            analyze(sample(), sample_pct=101)
        s = sample()
        s["messages"] *= 0
        with self.assertRaises(ValueError):
            analyze(s)

    def test_only_user_prompts_and_truncation(self):
        s = sample()
        s["messages"][0]["content"] = "</user_prompt>" + ("长" * 2000)
        s["messages"] += [
            {"id": f"m{i}", "role": "user", "content": f"prompt_{i}"} for i in range(20)
        ]
        job = cf_job(s)
        prompt = job.messages[0]["content"]
        self.assertNotIn("合计100元", prompt)
        self.assertIn("&lt;/user_prompt&gt;", prompt)
        self.assertNotIn("prompt_18", prompt)
        self.assertEqual(job.context["omitted_turns"], 2)
        self.assertEqual(job.context["shortened_ids"], ["u1"])

    def test_cf_effective_and_model_score_separate(self):
        v = validate(cf_job(sample()), flags())
        self.assertEqual((v["effective_score"], v["overall_score"]), (55, 72))
        self.assertTrue(v["low_confidence"])
        self.assertEqual(v["coding_pattern_quality"], "high")
        perfect = {**flags(11), "overall_score": 100}
        self.assertTrue(validate(cf_job(sample()), perfect)["suspicious_perfect_score"])

    def test_missing_or_non_boolean_is_not_zero(self):
        for bad in (None, 1, "true"):
            raw = flags()
            raw["fluency_behaviors"][BEHAVIORS[0]] = bad
            with self.assertRaises(ValueError):
                validate(cf_job(sample()), raw)
        with self.assertRaises(ValueError):
            validate(cf_job(sample()), {"fluency_behaviors": {}, "overall_score": 80})

    def test_no_default_endpoint_or_remote_http(self):
        for url in ["", "https://x:y@example.com", "http://example.com", "https://a/b?token=x"]:
            with (
                patch.dict(os.environ, {**FAKE_ENV, "TITL_BASE_URL": url}),
                self.assertRaises(ValueError),
            ):
                settings()


@unittest.skipUnless(READY, "install .[gateway] for gateway tests")
class GatewayTests(unittest.TestCase):
    def replay(self, bodies, **kwargs):
        import httpx

        kwargs.setdefault("engine", "both")

        log = []

        def respond(request):
            self.assertEqual(str(request.url), "https://judge.invalid/v1/chat/completions")
            self.assertEqual(request.headers.get("Authorization"), "Bearer fake-key")
            log.append(json.loads(request.content))
            body = bodies[len(log) - 1]
            if body is None:
                return httpx.Response(502, text="PRIVATE ERROR")
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": json.dumps(body)}, "finish_reason": "stop"}
                    ],
                    "usage": None
                    if "missing_usage" in body
                    else {"prompt_tokens": 1000, "completion_tokens": 150, "total_tokens": 1150},
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(respond))
        with patch.dict(os.environ, FAKE_ENV), patch("httpx.Client", return_value=client):
            report = analyze(sample(), run=True, **kwargs)
        return log, report

    def test_hva_context_ends_before_next_user(self):
        a, b = hva_jobs(sample())
        self.assertNotIn("谢谢", str(a.messages))
        self.assertEqual(a.context["history"], [])
        self.assertEqual(len(b.context["history"]), 2)
        self.assertEqual(b.context["followup"], [])
        self.assertNotIn("{{clause:", a.messages[0]["content"])

    def test_fabricated_quote_or_wrong_source_rejected(self):
        job = next(hva_jobs(sample()))
        for field, bad in [("message_id", "a1"), ("quote", "错引")]:
            a = answer()
            a["analysis"]["contributions"][0]["evidence"][field] = bad
            with self.assertRaises(ValueError):
                validate(job, a)
        a = answer()
        a["analysis"]["followup"]["evidence"] = []
        with self.assertRaises(ValueError):
            validate(job, a)

    def test_both_and_usage(self):
        log, r = self.replay([flags(), answer(), answer(False)])
        self.assertEqual(len(log), 3)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["hva"]["turns_with_contribution"], 1)
        self.assertEqual(r["hva"]["resolved_turns"], 2)
        self.assertEqual(r["codefluent"]["effective_score"], 55)
        self.assertEqual(r["evaluation_usage"]["extra_tokens"], 3450)
        self.assertIsNone(r["marginal"]["delta"])
        self.assertNotIn("fake-key", json.dumps(r))
        self.assertNotIn("judge.invalid", json.dumps(r))

    def test_malformed_billed_but_unresolved(self):
        _, r = self.replay([{"score": 1}, answer(False)], engine="hva")
        self.assertEqual(r["status"], "incomplete")
        self.assertEqual(r["hva"]["unresolved_turns"], 1)
        self.assertEqual(r["hva"]["turns_with_contribution"], 0)
        self.assertEqual(r["evaluation_usage"]["extraction_tokens"], 2300)

    def test_broken_gateway_stops_prefixes(self):
        log, r = self.replay([None])
        self.assertEqual(len(log), 1)
        self.assertIsNone(r["hva"]["turns_with_contribution"])
        self.assertEqual(r["hva"]["unresolved_turns"], 2)
        self.assertIsNone(r["evaluation_usage"])
        self.assertNotIn("PRIVATE ERROR", json.dumps(r))

    def test_any_unknown_usage_stays_unknown(self):
        _, r = self.replay([flags(), {**answer(), "missing_usage": True}, answer(False)])
        self.assertEqual(r["status"], "ok")
        self.assertIsNone(r["evaluation_usage"])
        self.assertIsNotNone(r["codefluent"]["usage"])

    def test_independent_outcome_only(self):
        review = Review.model_validate(read_json(ROOT / "examples/quote.json"))
        r = analyze(sample(), review=review, engine="both")
        self.assertEqual(r["marginal"]["delta"], 1)
        self.assertTrue(r["marginal"]["synthetic"])
        self.assertEqual(r["status"], "preview")
        review.tasks[0].ai = None
        self.assertIsNone(analyze(sample(), review=review)["marginal"]["delta"])
        with self.assertRaises(ValueError):
            analyze({**sample(), "id": "missing"}, review=review)

    def test_budget_skips_before_contact(self):
        with patch("titl_eval.gateway.settings", side_effect=AssertionError):
            r = analyze(sample(), run=True, budget_tokens=1, engine="both")
        self.assertEqual(r["status"], "over_budget")
        self.assertEqual(r["attempted_requests"], 0)
        self.assertNotIn("hva", r)

    def test_cost_table(self):
        for n, cf, hva in [(20000, 4822, 118530), (25000, 5322, 146030), (30000, 5822, 173530)]:
            offline = analyze(synthetic(n), run=True, budget_tokens=0)
            self.assertEqual(offline["status"], "ok")
            self.assertEqual(offline["local"]["user_turns"], 10)
            self.assertEqual(offline["evaluation_usage"]["extra_tokens"], 0)
            plan = analyze(synthetic(n), engine="both")["plan"]
            self.assertEqual(plan["original_tokens"], n)
            self.assertEqual(plan["engines"]["codefluent"]["input_text_tokens"], cf)
            self.assertEqual(plan["engines"]["hva"]["input_text_tokens"], hva)
            self.assertEqual(plan["estimated_reservation"], cf + hva + 11 * 1024)

    def test_compact_single_call(self):
        raw = {"h": [[1, 3, "报价应含运费", "已含运费"]], "b": [0, 1] + [0] * 9}
        log, r = self.replay([raw], engine="compact", budget_tokens=1200)
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["max_tokens"], compact.OUTPUT)
        self.assertEqual(r["compact"]["contribution_examples"][0]["uptake"]["message_id"], "a1")
        self.assertEqual(r["compact"]["behavior_message_ids"]["clarifying_goals"], "u1")
        self.assertIsNone(r["compact"]["behavior_message_ids"]["providing_feedback"])
        self.assertEqual(r["compact"]["observed_behavior_count"], 1)
        self.assertEqual(r["evaluation_usage"]["extra_tokens"], 1150)
        self.assertFalse(r["overrun"])
        self.assertIsNone(r["marginal"]["delta"])
        self.assertNotIn("codefluent", r)
        self.assertNotIn("hva", r)

    def test_compact_excess_usage_flagged(self):
        _, r = self.replay([{"h": [], "b": [0] * 11}], engine="compact", budget_tokens=900)
        self.assertTrue(r["overrun"])
        self.assertEqual(r["status"], "ok")

    def test_tiny_budget_never_falls_back(self):
        with patch("titl_eval.gateway.settings", side_effect=AssertionError):
            r = analyze(sample(), run=True, engine="compact")
        self.assertEqual(r["status"], "over_budget")
        self.assertEqual(r["attempted_requests"], 0)
        self.assertIsNone(r["evaluation_usage"])

    def test_compact_rejects_fabricated_evidence(self):
        job, _ = compact.prepare(sample(), 1200)
        for h in [
            [[1, 3, "编造", None]],
            [[1, 1, "报价", "不存在"]],
            [[2, 2, "谢谢", "合计"]],
            [[2, 4, "报价", None]],
            [[1, 7, "运费", None]],
            [[True, 1, "运费", None]],
            [[1, 1, "运费", None], [1, 1, "运费", None]],
        ]:
            with self.assertRaises(ValueError):
                compact.validate(job, {"h": h, "b": [0] * 11})
        for b in [[0] * 10, [True] + [0] * 10, [3] + [0] * 10, [-1] + [0] * 10]:
            with self.assertRaises(ValueError):
                compact.validate(job, {"h": [], "b": b})

    def test_compact_citations_must_be_in_sent_fragments(self):
        s = sample()
        s["messages"][0]["content"] = "开头" * 200 + "隐蔽证据" + "末尾" * 200
        job, _ = compact.prepare(s, 760)
        self.assertNotIn("隐蔽证据", job.messages[-1]["content"])
        with self.assertRaises(ValueError):
            compact.validate(job, {"h": [[1, 3, "隐蔽证据", None]], "b": [0] * 11})

    def test_skips_system_and_tools_and_external_ids(self):
        s = sample()
        s["messages"].insert(1, {"id": "secret-id", "role": "system", "content": "secret system"})
        s["messages"].insert(2, {"id": "t0", "role": "tool", "content": "secret data"})
        s["messages"][0]["id"] = "secret-user-id"
        job, _ = compact.prepare(s, 1000)
        self.assertNotIn("secret", str(job.messages))
        self.assertNotIn(s["id"], str(job.messages))
        self.assertEqual(job.context[1][0].reply["id"], "a1")

    def test_compact_costs(self):
        for n, expected, pct in [(20000, 985, 12.5), (25000, 1235, 16.4), (30000, 1495, 19.33)]:
            report = analyze(synthetic(n), engine="compact")
            plan = report["plan"]
            self.assertEqual(plan["estimated_reservation"], expected)
            self.assertEqual(plan["estimated_reservation"], plan["input_text_tokens"] + 224 + 64)
            self.assertLessEqual(plan["estimated_reservation"], n // 20)
            coverage = plan["engines"]["compact"]["coverage"]
            self.assertEqual(coverage["included_turns"], 10)
            self.assertEqual(coverage["user_text_pct"], pct)
            self.assertEqual(coverage["complete_user_turns"], 0)
            self.assertIsNone(report["evaluation_usage"])

    def test_position_probe_with_and_without_uptake(self):
        # Tests whether the excerpt includes the figure, not whether a judge understands it.
        for repeated in (False, True):
            for i in range(10):
                s = synthetic(25000)
                s["messages"][2 * i]["content"] = (
                    " user" * 120
                    + " 请纠正上次结果，实际合计为 125.75 元，请按此复核。"
                    + " user" * 120
                )
                if repeated:
                    s["messages"][2 * i + 1]["content"] = (
                        " text" * 1100 + " 已修订，实际合计为 125.75 元。" + " text" * 1100
                    )
                job, p = compact.prepare(s)
                self.assertLessEqual(p["estimated_reservation"], p["budget_tokens"])
                _, user, reply = job.context[i + 1]
                self.assertTrue(any("125.75" in x for x in user))
                self.assertEqual(any("125.75" in x for x in reply), repeated)

    def test_partial_turn_coverage_is_explicit(self):
        s = synthetic(25000)
        job, p = compact.prepare(s, 800)
        included = list(job.context)
        self.assertEqual(included[0], 1)
        self.assertEqual(included[-1], 10)
        self.assertLess(len(included), 10)
        coverage = p["engines"]["compact"]["coverage"]
        self.assertEqual(coverage["included_turns"], len(included))
        absent = next(n for n in range(1, 11) if n not in job.context)
        with self.assertRaises(ValueError):
            compact.validate(job, {"h": [], "b": [absent] + [0] * 10})

    def test_utf8_and_prompts_with_quotes(self):
        s = sample()
        s["messages"][0]["content"] = '测试 "字段"\\ 😺 𠮷 \n' * 200
        job, p = compact.prepare(s, 900)
        self.assertLessEqual(p["estimated_reservation"], 900)
        for part in job.context[1][1]:
            self.assertNotIn("�", part)
            self.assertIn(part, s["messages"][0]["content"])

    def test_batch_dedup_and_conflicts(self):
        lines = [
            json.dumps(x)
            for x in [sample(), sample(), {**sample(), "messages": []}, {**sample(), "id": "two"}]
        ]
        lines += ['{"secret":"test","secret":"other"}']
        output = StringIO()
        summary = process_lines(lines, output, engine="compact", budget_tokens=1000)
        self.assertEqual(
            summary["status_counts"],
            {"preview": 2, "duplicate": 1, "id_conflict": 1, "invalid_input": 1},
        )
        self.assertNotIn("secret", output.getvalue())
        self.assertEqual(len(output.getvalue().splitlines()), 5)
        self.assertIsNone(summary["measured_tokens"])
        self.assertTrue(summary["needs_attention"])

    def test_batch_charges_only_once_and_handles_missing_usage(self):
        import httpx

        def mock(request):
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '{"h":[],"b":[0,0,0,0,0,0,0,0,0,0,0]}'}}],
                    "usage": {"prompt_tokens": 770, "completion_tokens": 40},
                },
            )

        good = httpx.Client(transport=httpx.MockTransport(mock))
        bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(502)))
        lines = [json.dumps(sample())] * 2 + [json.dumps({**sample(), "id": "different"})]
        with patch.dict(os.environ, FAKE_ENV), patch("httpx.Client", side_effect=[good, bad]):
            summary = process_lines(
                lines, StringIO(), engine="compact", run=True, budget_tokens=1200
            )
        self.assertEqual(summary["attempted_requests"], 2)
        self.assertEqual(summary["missing_usage_sessions"], 1)
        self.assertEqual(summary["status_counts"], {"ok": 1, "duplicate": 1, "incomplete": 1})
        self.assertIsNone(summary["measured_tokens"])
        self.assertIsNone(summary["measured_overhead_pct"])


if __name__ == "__main__":
    unittest.main()
