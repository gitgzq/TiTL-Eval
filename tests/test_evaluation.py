import json
import tempfile
import unittest
from pathlib import Path

from examples.verify_quote import validate
from titl_eval.__main__ import render
from titl_eval.evaluate import evaluate, fluency, marginal
from titl_eval.models import Profile, Review, profiles, read_json
from titl_eval.nvidia import contract, external

ROOT = Path(__file__).resolve().parents[1]


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(ROOT / "examples/quote.json")
        self.table = profiles()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "result.json"

    def review(self):
        return Review.model_validate(self.data)

    def test_billing_checks(self):
        validate(self.data, read_json(ROOT / "skills/quote-review/evals/evals.json"))

    def test_task_outcomes(self):
        m = marginal(self.review())
        self.assertEqual((m["ai_mean"], m["team_mean"], m["delta"]), (0.5, 0.75, 0.25))
        self.assertEqual(m["win_tie_loss"], [2, 1, 1])
        self.assertEqual(m["resource_delta"], {"tokens": 900, "minutes": 12, "usd": 0.011})

    def test_not_a_counterfactual(self):
        for kind in ["draft", "replay", None]:
            with self.subTest(kind=kind):
                self.data["tasks"][0]["ai_kind"] = kind
                self.assertEqual(marginal(self.review())["paired"], 3)

    def test_setup_or_materials_mismatch(self):
        for item, value in [("setup", "v2"), ("materials", "unpublished"), ("evidence", "A-ai-80")]:
            with self.subTest(item=item):
                record = self.review()
                setattr(record.tasks[0].team, item, value)
                self.assertEqual(marginal(record)["paired"], 3)

    def test_partial_sample_reports_coverage_but_no_total(self):
        self.data["tasks"][0]["ai"] = None
        r = evaluate(self.review(), self.table, weighted=True)
        self.assertEqual(r["marginal"]["delta"], 0)
        self.assertIsNone(r["trial"]["index"])

    def test_no_evidence_does_not_mean_zero(self):
        for name in ("fluency", "tasks", "asset", "reuse"):
            self.data.pop(name)
        result = evaluate(self.review(), self.table, weighted=True)
        self.assertIsNone(result["marginal"]["delta"])
        self.assertIsNone(result["fluency"]["mean_level"])
        self.assertIsNone(result["knowledge"]["delta"])
        self.assertIsNone(result["trial"]["index"])
        self.assertIn("未测", render(result, self.table))

    def test_unknown_spending(self):
        self.data["tasks"][1]["team"].pop("usd")
        self.assertIsNone(marginal(self.review())["resource_delta"]["usd"])

    def test_human_rubric_is_not_inferred(self):
        self.assertEqual(fluency(self.review())["mean_level"], 2.75)
        self.data["fluency"].pop()
        result = fluency(self.review())
        self.assertIsNone(result["mean_level"])
        self.assertEqual(result["insufficient"], ["核验与责任"])

    def test_duplicate_observations(self):
        self.data["fluency"].append(self.data["fluency"][0])
        with self.assertRaises(ValueError):
            self.review()

    def test_case_variants_cannot_inflate_fluency(self):
        self.data["fluency"][1]["id"] = "f01"
        with self.assertRaises(ValueError):
            self.review()

    def test_invalid_level_or_empty_receipt(self):
        for key, value in [("level", 5), ("evidence", "  "), ("level", True)]:
            with self.subTest(key=key):
                item = self.data["fluency"][0]
                old = item[key]
                item[key] = value
                with self.assertRaises(ValueError):
                    self.review()
                item[key] = old

    def test_invalid_scores(self):
        for v in (-0.1, 1.1, True, "0.2", float("nan")):
            self.data["tasks"][0]["team"]["quality"] = v
            with self.assertRaises(ValueError):
                self.review()

    def test_distinct_holdout(self):
        for key, value in [
            ("id", "q01"),
            ("group", "A"),
            ("group", "F"),
            ("id", "H02"),
            ("id", "F01"),
        ]:
            with self.subTest(field=key, value=value):
                case = self.data["asset"]["cases"][0]
                old = case[key]
                case[key] = value
                with self.assertRaises(ValueError):
                    self.review()
                case[key] = old

    def test_asset_origin_is_required(self):
        self.data["asset"]["origin"] = "not-found"
        with self.assertRaises(ValueError):
            self.review()

    def test_external_uses_official_paired_results(self):
        result = external(self.review())
        self.assertEqual(result["delta"], 0.2)
        self.assertEqual(result["uncertainty"]["estimate"], 0.2)
        self.assertTrue(result["uncertainty"]["ci_includes_zero"])
        self.assertEqual(result["paired_cases"], 10)
        self.assertFalse(result["executed_by_skillevaluator"])
        self.assertEqual(result["missed"], ["H05"])
        self.assertEqual(result["regressions"], ["H04"])

    def test_exports_only_required_data(self):
        doc = contract(self.review())
        self.assertEqual(len(doc["observations"]), 20)
        self.assertNotIn("owner", json.dumps(doc))
        self.assertNotIn("author-A", json.dumps(doc))
        self.assertNotIn("fluency", json.dumps(doc))

    def test_inactive_or_unknown_positives(self):
        for state in [False, None]:
            for pair in self.data["asset"]["cases"]:
                pair["activated"] = state if pair["should_trigger"] else True
            result = external(self.review())
            self.assertIsNone(result["delta"])
            self.assertEqual(result["unexpected_activation"], ["H06", "H10"])
            self.assertTrue(result["reasons"])

    def test_missing_pair_is_not_a_zero(self):
        self.data["asset"]["cases"][0]["with_skill"] = None
        k = external(self.review())
        self.assertIsNone(k["delta"])
        self.assertEqual(k["paired_cases"], 9)

    def test_reuse_fully_costed(self):
        self.assertEqual(
            evaluate(self.review(), self.table)["knowledge"]["reuse"]["net_minutes"], 24
        )
        for field, value in [("paired", 11), ("maintenance_minutes", None)]:
            r = self.review()
            setattr(r.reuse, field, value)
            self.assertIsNone(evaluate(r, self.table)["knowledge"]["reuse"]["net_minutes"])
        self.data["reuse"]["used"] = 16
        with self.assertRaises(ValueError):
            self.review()

    def test_weights_are_opt_in_and_role_specific(self):
        default = evaluate(self.review(), self.table)
        self.assertIsNone(default["trial"]["index"])
        sales = evaluate(self.review(), self.table, weighted=True)
        self.assertEqual(sales["trial"]["index"], 60.88)
        self.data["profile"] = "automation"
        automation = evaluate(self.review(), self.table, weighted=True)
        self.assertEqual(automation["trial"]["index"], 60.29)
        for key in ("marginal", "fluency", "knowledge"):
            self.assertEqual(automation[key], sales[key])

    def test_profiles_and_readme_match(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(len(self.table), 12)
        for key, p in self.table.items():
            row = (
                "| "
                + p.label
                + " | "
                + chr(96)
                + key
                + chr(96)
                + " | "
                + " | ".join(f"{x}%" for x in p.weights)
                + " |"
            )
            self.assertIn(row, text)

    def test_invalid_weights(self):
        for bad in [[0, 0, 0], [50, 50], [50, 50, 1], [-1, 51, 50], [True, 50, 49]]:
            with self.assertRaises(ValueError):
                Profile.model_validate({"label": "x", "weights": bad, "reason": "y"})

    def test_json_duplicate_keys(self):
        self.path.write_text('{"case":1,"case":2}')
        with self.assertRaises(ValueError):
            read_json(self.path)

    def test_html_no_executable_input(self):
        self.data["setup"]["model"] = "</p><script>bad()</script>"
        self.data.pop("asset")
        self.data.pop("reuse")
        html = render(evaluate(self.review(), self.table), self.table)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>bad", html)
        self.assertNotIn("author-A", html)
        self.assertNotIn('id="score"', html)
