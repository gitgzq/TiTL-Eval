"""Contract tests using a synthetic projection, never represented as an agent run."""

import json
import tempfile
import unittest
from pathlib import Path

from titl_eval.evaluate import evaluate
from titl_eval.models import Review, profiles, read_json
from titl_eval.nvidia import native

ROOT = Path(__file__).resolve().parents[1]


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "result.json"
        data = read_json(ROOT / "examples/quote.json")
        data["asset"].pop("cases")
        self.review = Review.model_validate(data)
        self.row = {
            "model": "simulated-agent-v1",
            "execution_status": "succeeded",
            "skill_activation": {
                "status": "activated",
                "positive_trials": 2,
                "activated_trials": 1,
            },
            "conditions": {
                name: {"execution_status": "succeeded", "scored_cases": 2, "expected_cases": 2}
                for name in ["with_skill", "without_skill"]
            },
            "score_policy_with_skill": "standard",
            "score_policy_without_skill": "standard",
            "overall_with_skill": 0.5,
            "overall_without_skill": 0.4,
            "lift": {"overall": {"with_skill": 0.6, "without_skill": 0.4, "delta": 0.2}},
        }
        self.result = {
            "evaluator_version": "1.5.0",
            "execution_status": "succeeded",
            "skill_name": "quote-review",
            "run_id": "quote-001",
            "dataset_digest": "fixture-1",
            "expected_case_ids": ["H01", "H02"],
            "baseline": {"mode": "fresh"},
            "agents": {"offline-demo": self.row},
            "partial": False,
        }

    def write(self):
        self.path.write_text(json.dumps(self.result), encoding="utf-8")

    def test_official_paired_lift_not_difference_of_arm_means(self):
        self.write()
        k = evaluate(self.review, profiles(), live_result=self.path)["knowledge"]
        self.assertEqual(k["delta"], 0.2)
        self.assertEqual(k["mode"], "native_tier3")

    def test_missing_lift(self):
        self.row["lift"] = {}
        self.write()
        self.assertIsNone(native(self.review, self.path)["delta"])

    def test_never_activated(self):
        self.row["skill_activation"].update(status="never_activated", activated_trials=0)
        self.write()
        self.assertIsNone(native(self.review, self.path)["delta"])

    def test_skipped_baseline(self):
        self.result["baseline"]["mode"] = "skipped"
        self.write()
        self.assertIsNone(native(self.review, self.path)["delta"])

    def test_incomplete_coverage(self):
        self.row["conditions"]["without_skill"]["scored_cases"] = 1
        self.write()
        self.assertIsNone(native(self.review, self.path)["delta"])

    def test_unmatched_policy(self):
        self.row["score_policy_with_skill"] = "custom"
        self.write()
        self.assertIsNone(native(self.review, self.path)["delta"])

    def test_unmatched_identity(self):
        for key, value in [
            ("run_id", "run-other"),
            ("dataset_digest", "other"),
            ("skill_name", "not-the-skill"),
            ("expected_case_ids", ["Q01", "Q02"]),
            ("evaluator_version", "0.1"),
        ]:
            with self.subTest(key=key):
                old = self.result[key]
                self.result[key] = value
                self.write()
                with self.assertRaises(ValueError):
                    native(self.review, self.path)
                self.result[key] = old

    def test_corrupt_lift(self):
        self.row["lift"]["overall"]["delta"] = -0.3
        self.write()
        with self.assertRaises(ValueError):
            native(self.review, self.path)

    def test_mixed_sources(self):
        review = Review.model_validate(read_json(ROOT / "examples/quote.json"))
        self.write()
        with self.assertRaises(ValueError):
            native(review, self.path)
