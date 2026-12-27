"""No provider or employee data. Exercise the actual templates, scoring and HTTP adapter."""

import json
import os
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from titl_eval.codefluent_core import BEHAVIORS
from titl_eval.gateway import analyze, settings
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
        r = analyze(sample(), review=review)
        self.assertEqual(r["marginal"]["delta"], 1)
        self.assertTrue(r["marginal"]["synthetic"])
        self.assertEqual(r["status"], "preview")
        review.tasks[0].ai = None
        self.assertIsNone(analyze(sample(), review=review)["marginal"]["delta"])
        with self.assertRaises(ValueError):
            analyze({**sample(), "id": "missing"}, review=review)

    def test_budget_skips_before_contact(self):
        with patch("titl_eval.gateway.settings", side_effect=AssertionError):
            r = analyze(sample(), run=True, budget_tokens=1)
        self.assertEqual(r["status"], "over_budget")
        self.assertEqual(r["attempted_requests"], 0)
        self.assertNotIn("hva", r)

    def test_cost_table(self):
        for n, cf, hva in [(20000, 4822, 118530), (25000, 5322, 146030), (30000, 5822, 173530)]:
            plan = analyze(synthetic(n))["plan"]
            self.assertEqual(plan["original_tokens"], n)
            self.assertEqual(plan["engines"]["codefluent"]["input_text_tokens"], cf)
            self.assertEqual(plan["engines"]["hva"]["input_text_tokens"], hva)
            self.assertEqual(plan["estimated_reservation"], cf + hva + 11 * 1024)


if __name__ == "__main__":
    unittest.main()
