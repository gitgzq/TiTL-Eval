import json
import subprocess
import sys
import unittest
from pathlib import Path

from titl_eval.__main__ import render
from titl_eval.budget import scenario
from titl_eval.evaluate import evaluate
from titl_eval.models import EvaluationUsage, Review, profiles, read_json

ROOT = Path(__file__).resolve().parents[1]
PARTS = {"rubric": 158, "outcomes": 34, "notes": 119, "response": 137}


class BudgetTests(unittest.TestCase):
    def test_compact(self):
        small = scenario(PARTS, 20000)
        self.assertEqual(small["extra_tokens"], 448)
        self.assertEqual(small["overhead_pct"], 2.24)
        self.assertEqual(scenario(PARTS, 30000)["extra_tokens"], 448)

    def test_full_replaces_notes(self):
        full = scenario(PARTS, 20000, full=True)
        self.assertEqual(full["extra_tokens"], 20329)
        self.assertEqual(full["overhead_pct"], 101.645)

    def test_extra_baseline_and_other_stages(self):
        r = scenario(PARTS, 30000, baseline=30000, extraction=89, other=11)
        self.assertEqual(r["extra_tokens"], 30548)
        self.assertEqual(scenario(PARTS, 30000, full=True, baseline=30000)["extra_tokens"], 60329)

    def test_incomplete_cost_is_not_treated_as_free(self):
        for key, bad in [
            ("original_tokens", 0),
            ("extraction_tokens", None),
            ("other_tokens", -1),
            ("review_tokens", True),
            ("baseline_tokens", 0.7),
            ("source", "unknown"),
        ]:
            data = dict(
                original_tokens=20000,
                source="measured",
                baseline_tokens=0,
                extraction_tokens=0,
                review_tokens=0,
                other_tokens=0,
            )
            self.assertEqual(EvaluationUsage.model_validate(data).summary()["extra_tokens"], 0)
            data[key] = bad
            with self.assertRaises(ValueError):
                EvaluationUsage.model_validate(data)
            del data[key]
            with self.assertRaises(ValueError):
                EvaluationUsage.model_validate(data)

    def test_eval_cost_separate_from_task_delta(self):
        source = read_json(ROOT / "examples/quote.json")
        table = profiles()
        without = evaluate(Review.model_validate(source), table, weighted=True)
        source["evaluation_usage"] = dict(
            source="estimate",
            original_tokens=20000,
            baseline_tokens=0,
            extraction_tokens=0,
            review_tokens=448,
            other_tokens=0,
        )
        r = evaluate(Review.model_validate(source), table, weighted=True)
        self.assertEqual(r["trial"], without["trial"])
        self.assertEqual(r["marginal"]["resource_delta"]["tokens"], 900)
        self.assertEqual(r["evaluation_usage"]["extra_tokens"], 448)
        self.assertIn("2.24%", render(r, table))

    def test_cli_json(self):
        proc = subprocess.run(
            [sys.executable, "-m", "titl_eval", "examples/quote.json", "--json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(proc.stdout)["marginal"]["paired"], 4)
