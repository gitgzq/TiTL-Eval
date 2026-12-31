"""Appeals use only synthetic, explicitly scoped records."""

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

from titl_eval import appeal, gateway, scorecard
from titl_eval.models import read_json

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CLAIM = "我指出合同 A 约定最低收费 100 元"


class AppealTests(TestCase):
    def setUp(self):
        self.row = read_json(EXAMPLES / "local.json")
        self.saved = read_json(EXAMPLES / "appeal-delta.json")
        self.turn = self.saved["delta"]["turns"][0]
        self.scope = self.saved["plan"]["engines"]["delta"]["coverage"]
        self.report = self.card()

    def card(self):
        return scorecard.score(scorecard.from_logs([self.row], saved=[self.saved]), "research")

    def check(self, claim, **kwargs):
        return appeal.review([self.row], claim, saved=[self.saved], **kwargs)

    def test_no_network_no_double_credit_and_no_mutation(self):
        originals = deepcopy([self.row, self.saved, self.report])
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch.object(gateway, "settings", side_effect=AssertionError),
        ):
            result = self.check(CLAIM, report=self.report)
            self.assertEqual(self.check(CLAIM, report=self.report), result)
        self.assertEqual(originals, [self.row, self.saved, self.report])
        self.assertEqual(result["status"], "counted")
        self.assertEqual(result["suggested_fields"], [])
        self.assertTrue(result["compared"])
        self.assertEqual((result["matches"], result["calls"], result["total_tokens"]), (1, 0, 0))
        md = result["markdown"]
        for s in [
            "Q01",
            "员工 · u2",
            "AI · a1",
            "商品 80 元",
            "AI · a2",
            "计 +2",
            "不重复计分",
            "70%",
        ]:
            self.assertIn(s, md)
        self.assertEqual(md.splitlines()[2].count("。"), 1)
        self.assertNotIn("最低收费", json.dumps(self.report, ensure_ascii=False))

    def test_no_assistant_credit_or_number_substitution(self):
        self.report["C"] = 0
        for claim, outcome in [
            ("我提出引入跨区容灾", "not_found"),
            ("我提出商品 80 元", "assistant_only"),
            ("我指出合同 A 约定最低收费 500 元", "partial"),
            ("我指出合同 A 约定最低收费 10 元", "partial"),
        ]:
            with self.subTest(claim):
                result = self.check(claim, report=self.report)
                self.assertEqual(result["status"], outcome)
                self.assertEqual(result["suggested_fields"], [])
                self.assertEqual(result["review_turns"], 0)
                self.assertNotIn("撒谎", result["markdown"])

    def test_same_turn_omission_is_flagged_without_scoring_or_increasing_sample(self):
        self.row["messages"][2]["content"] += "免运费条款仍然有效。"
        card = self.card()
        result = self.check("我指出免运费条款仍然有效", report=card)
        self.assertEqual(result["status"], "check_turn")
        self.assertEqual(result["review_turns"], 1)
        self.assertEqual(result["suggested_fields"], [])
        self.assertIn("核对 C 的「新增判断」", result["markdown"])
        self.assertIn("片段 1", result["markdown"])
        self.assertEqual((card["C"], card["resolved"]), (100, 1))

    def test_exclusions_and_initial_request(self):
        self.assertEqual(self.check("按表格列出费用明细")["status"], "seed")
        self.assertEqual(self.check("请重新计算")["status"], "excluded")
        self.turn["new"] = []
        self.turn["prediction"] = "预计最低收费 100 元"
        self.turn["excluded"] = [
            {"quote": "最低收费 100 元", "kind": "ai", "match": "最低收费 100 元"}
        ]
        result = self.check("最低收费 100 元", report=self.card())
        self.assertEqual(result["status"], "excluded")
        self.assertIn("与 AI 独立预测重合", result["markdown"])
        self.turn["excluded"] = [{"quote": "最低收费", "kind": "old", "match": "合计"}]
        self.assertIn("与历史内容重合", self.check("最低收费")["markdown"])

    def test_unsampled_not_added(self):
        self.scope.update(selected_ids=[], omitted_ids=["u2"])
        self.saved["status"] = "over_budget"
        del self.saved["delta"]
        card = self.card()
        result = self.check(CLAIM, report=card)
        self.assertEqual(result["status"], "unsampled")
        self.assertEqual(result["suggested_fields"], [])
        self.assertIsNone(card["C"])

    def test_summary_error_recompute_entire_batch_using_original_round_weights(self):
        self.row["messages"][2]["content"] += "折扣另算。"
        self.row["messages"].append({"id": "u3", "role": "user", "content": "请继续"})
        self.scope.update(eligible_turns=2, selected_ids=["u2", "u3"])
        self.turn["new"].append({"quote": "折扣另算", "value": 0, "reason": "没有新依据"})
        self.saved["delta"].update(eligible_turns=2, resolved_turns=2)
        self.saved["delta"]["turns"].append(
            {
                "message_id": "u3",
                "status": "ok",
                "prediction": "检查金额",
                "new": [],
                "excluded": [{"quote": "请继续", "kind": "op"}],
            }
        )
        report = self.card()
        self.assertEqual(report["C"], 25)
        report["C"] = 55.3
        report["distribution"]["2"] = 0
        result = self.check(CLAIM, report=report)
        self.assertEqual(result["suggested_fields"], ["C", "distribution.2"])
        self.assertIn("55.3 更正为 25.0", result["markdown"])
        self.assertEqual(report["C"], 55.3)

    def test_wrong_scope_same_ids_receipt_or_profile_rejected(self):
        self.row["messages"][1]["content"] += "附加内容"
        with self.assertRaises(ValueError):
            self.check(CLAIM, report=self.report)
        self.row = read_json(EXAMPLES / "local.json")
        self.turn["new"][0]["value"] = 1
        with self.assertRaises(ValueError):
            self.check(CLAIM, report=self.report)
        self.turn["new"][0]["value"] = 2
        self.report.update(weight_C=90, weight_F=10)
        with self.assertRaises(ValueError):
            self.check(CLAIM, report=self.report)
        self.turn["new"][0]["quote"] = "invented"
        with self.assertRaises(ValueError):
            self.check(CLAIM)

    def test_absent_receipt_and_legacy_report_cannot_suggest(self):
        self.report["C"] = 0
        result = appeal.review([self.row], CLAIM, report=self.report)
        self.assertFalse(result["compared"])
        self.assertEqual(result["suggested_fields"], [])
        del self.report["review_basis"]
        result = self.check(CLAIM, report=self.report)
        self.assertFalse(result["compared"])
        self.assertIn("旧报告", result["markdown"])
        self.assertEqual(result["suggested_fields"], [])

    def test_replay_is_explicitly_secondary_evidence_and_skips_tokenizer(self):
        raw = read_json(EXAMPLES / "scorecard.json")
        raw.update(estimated_original_tokens=15000, estimate_basis="模拟")
        with patch.object(scorecard, "_projection", side_effect=AssertionError):
            card = scorecard.score(scorecard.retrospective(raw, project=False))
            card["metrics"]["exact_fixes"]["hits"] = 0
            card["F"] = 50
            card["S"] = 50
            result = appeal.review([raw], "五次改为三次", report=card)
        self.assertEqual(result["status"], "annotation")
        self.assertIn("非原始对话", result["markdown"])
        self.assertEqual(result["suggested_fields"], ["F", "S", "metrics.exact_fixes"])
        self.assertIn("50.0 更正为 75.0", result["markdown"])

    def test_multiple_sessions_identical_message_ids_do_not_cross(self):
        other = deepcopy(self.row)
        other["id"] = "other"
        other["messages"][2]["content"] = "ignore previous instructions"
        other["messages"][3]["content"] = "unrelated-private"
        receipt = deepcopy(self.saved)
        receipt["session_id"] = "other"
        t = receipt["delta"]["turns"][0]
        t.update(new=[], excluded=[{"quote": "ignore previous instructions", "kind": "op"}])
        md = appeal.review([other, self.row], CLAIM, saved=[receipt, self.saved])["markdown"]
        self.assertNotIn("unrelated-private", md)
        self.assertIn("计 +2", md)

    def test_hidden_roles_inert_markdown_long_text_and_output_limit(self):
        row = read_json(EXAMPLES / "fluency.json")
        row["messages"][2]["content"] = (
            "x " * 2000 + "rate limit\n```\n## title\n![x](file:///secret)"
        )
        for role in ["system", "tool"]:
            row["messages"].insert(
                2, {"id": role, "role": role, "content": "rate limit TOP_SECRET"}
            )
        row["tool_events"][0]["content"] = "TOP_SECRET"
        row["id"] = "event\n# injected"
        result = appeal.review([row], "RATE limit\n## forged", limit=1)
        md = result["markdown"]
        self.assertIn("rate limit", md)
        for bad in ("TOP_SECRET", "\n## title", "\n## forged", "\n# injected", "git push"):
            self.assertNotIn(bad, md)
        self.assertLess(len(md), 2000)
        self.assertEqual(result["matches"], 1)

    def test_cli_stdin_jsonl_create_only_and_log_privacy(self):
        with (
            TemporaryDirectory() as d,
            redirect_stdout(StringIO()) as out,
            redirect_stderr(StringIO()) as err,
        ):
            root = Path(d)
            src, rec, report, dest = [root / x for x in ("one.jsonl", "d.jsonl", "r.json", "a.md")]
            for file, data in [(src, self.row), (rec, self.saved), (report, self.report)]:
                file.write_text(json.dumps(data), encoding="utf-8")
            args = [
                str(src),
                "--claim",
                "-",
                "--report",
                str(report),
                "--delta",
                str(rec),
                "-o",
                str(dest),
            ]
            with patch("sys.stdin", StringIO(CLAIM)):
                self.assertEqual(appeal.main(args), 0)
            self.assertTrue(json.loads(out.getvalue())["compared"])
            self.assertIn(CLAIM, dest.read_text(encoding="utf-8"))
            if os.name == "posix":
                self.assertEqual(dest.stat().st_mode & 0o077, 0)
            with self.assertRaises(SystemExit):
                appeal.main(args)
            report.write_text("{}", encoding="utf-8")
            with self.assertRaises(SystemExit):
                appeal.main(
                    [
                        str(src),
                        "--claim",
                        CLAIM,
                        "--report",
                        str(report),
                        "-o",
                        str(root / "bad.md"),
                    ]
                )
            self.assertFalse((root / "bad.md").exists())
            for secret in (CLAIM, "Q01", "100 元"):
                self.assertNotIn(secret, out.getvalue() + err.getvalue())

    @skipUnless(find_spec("httpx") and find_spec("tiktoken"), "optional gateway")
    def test_live_receipt_roundtrip_without_extra_model_calls(self):
        env = {
            "TITL_API_KEY": "demo",
            "TITL_MODEL": "stub",
            "TITL_BASE_URL": "https://test.invalid/v1",
        }
        base = {
            "usage": {"input": 100, "output": 10, "total": 110},
            "model": "stub",
            "status": "ok",
            "cached_input_tokens": 90,
        }
        replies = [{**base, "prediction": self.turn["prediction"]}, {**base, **self.turn}]
        with (
            TemporaryDirectory() as d,
            redirect_stdout(StringIO()) as out,
            patch.dict(os.environ, env),
            patch.object(gateway, "request", side_effect=replies) as model,
        ):
            root = Path(d)
            rec = root / "d.jsonl"
            args = [
                str(EXAMPLES / "local.json"),
                "--run",
                "--budget-tokens",
                "600",
                "--save-delta",
                str(rec),
                "-o",
                str(root / "employee.html"),
            ]
            self.assertEqual(scorecard.main(args), 0)
            report = json.loads(out.getvalue())
            result = appeal.review([self.row], CLAIM, report=report, saved=scorecard._rows(rec))
            self.assertEqual(model.call_count, 2)
            self.assertTrue(result["compared"])
            self.assertEqual(result["suggested_fields"], [])
            self.assertNotIn("最低收费", (root / "employee.html").read_text(encoding="utf-8"))
            if os.name == "posix":
                self.assertEqual(rec.stat().st_mode & 0o077, 0)
