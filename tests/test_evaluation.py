import tempfile
import unittest
from pathlib import Path

from examples.verify_quote import validate
from titl_eval.__main__ import render
from titl_eval.evaluate import evaluate, fluency, marginal
from titl_eval.models import Profile, Review, profiles, read_json
from titl_eval.scorecard import retrospective, score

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
        validate(self.data)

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
        for name in ("fluency", "tasks"):
            self.data.pop(name)
        result = evaluate(self.review(), self.table, weighted=True)
        self.assertIsNone(result["marginal"]["delta"])
        self.assertIsNone(result["fluency"]["mean_level"])
        self.assertNotIn("knowledge", result)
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

    def test_weights_are_opt_in_and_role_specific(self):
        default = evaluate(self.review(), self.table)
        self.assertIsNone(default["trial"]["index"])
        sales = evaluate(self.review(), self.table, weighted=True)
        self.assertEqual(sales["trial"]["index"], 61.04)
        self.data["profile"] = "automation"
        automation = evaluate(self.review(), self.table, weighted=True)
        self.assertEqual(automation["trial"]["index"], 60.67)
        for key in ("marginal", "fluency"):
            self.assertEqual(automation[key], sales[key])

    def test_profiles_and_readme_match(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        table = text.split("## 职能权重", 1)[1].split("## ", 1)[0]
        self.assertLess(table.index("AI 使用能力 $F$"), table.index("边际认知贡献 $C$"))
        expected = []
        for key in ("research", "engineering", "admin", "product", "delivery"):
            profile = self.table[key]
            wc, wf = profile.weights
            expected.append(f"| {profile.label} | `{key}` | {wf}% | {wc}% |")
        rows = [line for line in table.splitlines() if line.startswith("| ")][2:]
        self.assertEqual(rows, expected)

    def test_scorecard_weights_for_all_profiles(self):
        self.assertEqual(len(self.table), 12)
        batch = retrospective(read_json(ROOT / "examples/scorecard.json"))
        for key, p in self.table.items():
            wc, wf = p.weights
            card = score(batch, key)
            self.assertEqual((card["weight_F"], card["weight_C"]), (wf, wc))
            self.assertAlmostEqual(card["S"], wf + wc / 2)

    def test_invalid_weights(self):
        for bad in [[0, 0], [50], [50, 50, 0], [-1, 101], [True, 99]]:
            with self.assertRaises(ValueError):
                Profile.model_validate({"label": "x", "weights": bad, "reason": "y"})

    def test_json_duplicate_keys(self):
        self.path.write_text('{"case":1,"case":2}')
        with self.assertRaises(ValueError):
            read_json(self.path)

    def test_html_no_executable_input(self):
        self.data["setup"]["model"] = "</p><script>bad()</script>"
        html = render(evaluate(self.review(), self.table), self.table)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>bad", html)
        self.assertNotIn("author-A", html)
        self.assertNotIn('id="score"', html)

    def test_two_axes_html_and_weights(self):
        for profile in self.table.values():
            self.assertEqual(len(profile.weights), 2)
            self.assertEqual(sum(profile.weights), 100)
        r = evaluate(self.review(), self.table, weighted=True)
        self.assertEqual(len(r["trial"]["scaled"]), 2)
        html = render(r, self.table)
        self.assertEqual(html.count('<div class="metric">'), 2)
        self.assertNotIn("知识资产", html)
        self.assertIn("61.04", html)
        self.assertIn("未登记评价用量", html)
        self.assertIsNone(r["evaluation_usage"])

    def test_id_collisions_and_format(self):
        for invalid in ["Q02", "q02", "/xyz", "foo.", "bad:name", "f" * 129]:
            self.data["tasks"][0]["id"] = invalid
            with self.assertRaises(ValueError):
                self.review()

    def test_v1_two_axis_and_unconverted_fields(self):
        self.data["schema_version"] = "1"
        self.assertEqual(fluency(self.review())["mean_level"], 2.75)
        for old in ["asset", "reuse"]:
            self.data[old] = {}
            with self.assertRaises(ValueError):
                self.review()
            del self.data[old]
