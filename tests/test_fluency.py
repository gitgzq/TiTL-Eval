"""Synthetic histories only. Exercise the real v2 rules and TiTL's evidence guards."""

import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from titl_eval import fluency
from titl_eval.gateway import analyze, fluency_main, process_lines
from titl_eval.models import read_json

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
ENGINE = "ai-fluency"


def task(i=1):
    return {**read_json(EXAMPLES / "fluency.json"), "id": f"t{i}"}


def batch(tasks, **kwargs):
    return process_lines(map(json.dumps, tasks), StringIO(), engine=ENGINE, **kwargs)


def checked(t):
    return analyze(t, engine=ENGINE)["ai_fluency"]["habits"]["check_last_change"]


class GatewayFluency(TestCase):
    @skipUnless(find_spec("tiktoken"), "optional token counter for synthetic fixture only")
    def test_long_offline_tasks(self):
        import tiktoken

        codec = tiktoken.get_encoding("o200k_base")
        data = task()
        messages = data["messages"]
        prefix = sum(len(codec.encode_ordinary(m["content"])) for m in messages[:-1])
        for tokens in (20_000, 25_000, 30_000):
            messages[-1]["content"] = " text" * (tokens - prefix)
            self.assertEqual(
                sum(len(codec.encode_ordinary(m["content"])) for m in messages), tokens
            )
            with (
                patch("tiktoken.get_encoding", side_effect=AssertionError),
                patch("socket.socket", side_effect=AssertionError),
                patch("subprocess.Popen", side_effect=AssertionError),
            ):
                result = analyze(data, engine=ENGINE, run=True, budget_tokens=0)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["attempted_requests"], 0)
            self.assertEqual(result["evaluation_usage"]["extra_tokens"], 0)

    def test_zero_cost_no_network_no_raw_text(self):
        data = task()
        data["tool_events"][2]["command"] = "pytest -q private-test"
        data["tool_events"][2]["result"] = "private-result"
        with (
            patch("socket.socket", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("titl_eval.gateway.settings", side_effect=AssertionError),
            patch("titl_eval.gateway.plan", side_effect=AssertionError),
        ):
            r = analyze(data, engine=ENGINE, run=True, budget_tokens=0)
            summary = batch([data], run=True, budget_tokens=0)
        self.assertEqual(r["attempted_requests"], 0)
        self.assertEqual(r["evaluation_usage"]["extra_tokens"], 0)
        self.assertEqual(summary["measured_tokens"], 0)
        self.assertEqual(summary["measured_overhead_pct"], 0)
        self.assertIsNone(r["marginal"]["delta"])
        for value in ("private-test", "private-result", "client.py", "retry limit", "git push"):
            self.assertNotIn(value, json.dumps([r, summary]))
        af = r["ai_fluency"]
        self.assertEqual(af["scoring_version"], "2.1.0")
        self.assertEqual(len(af["habits"]), 8)
        self.assertIsNone(af["level"])
        self.assertEqual(af["level_status"], "insufficient_evidence")
        for key in (
            "say_what_you_need",
            "exact_fixes",
            "check_last_change",
            "check_before_sharing",
        ):
            self.assertEqual(af["habits"][key]["x"], 1)
        self.assertEqual(fluency.af._v2_shell.cache_info().currsize, 0)

    def test_missing_failed_stale_and_absent(self):
        data = task()
        data["tool_events"][2]["exit_code"] = 1
        h = checked(data)
        self.assertEqual((h["x"], h["n"], h["detail"]["failed"]), (1, 1, 1))
        del data["tool_events"][2]["exit_code"]
        h = checked(data)
        self.assertEqual((h["n"], h["u"], h["rate"]), (0, 1, None))
        data["tool_events"][2]["exit_code"] = 0
        data["tool_events"].append({"name": "Edit", "file_path": "client.py"})
        h = checked(data)
        self.assertEqual((h["x"], h["n"], h["rate"]), (0, 1, 0.0))
        del data["tool_events"]
        h = checked(data)
        self.assertEqual((h["x"], h["n"], h["rate"]), (0, 0, None))

    def test_plan_needs_order(self):
        data = task()
        data["tool_events"][:0] = [
            {"name": "TodoWrite", "after": "u1"},
            {"name": "Edit", "file_path": "a.py", "after": "u1"},
            {"name": "Edit", "file_path": "b.py", "after": "u1"},
        ]

        def plan():
            return analyze(data, engine=ENGINE)["ai_fluency"]["habits"]["plan_first"]

        self.assertEqual(plan()["x"], 1)
        data["tool_events"].append({"name": "Edit"})
        self.assertIsNone(plan()["rate"])

    def test_evidence_floor_and_coverage(self):
        tasks = [task(i) for i in range(20)]
        self.assertIsNone(batch(tasks[:19])["ai_fluency"]["level"])
        for i in range(20, 26):
            t = task(i)
            del t["tool_events"][2]["exit_code"]
            tasks.append(t)
        report = batch(tasks[:25])["ai_fluency"]
        self.assertEqual(report["habits"]["check_last_change"]["coverage"], 0.8)
        self.assertEqual(report["level"]["value"], 3)
        self.assertTrue(report["level"]["at_least"])
        low = batch(tasks)["ai_fluency"]
        self.assertFalse(low["habits"]["check_last_change"]["enough"])
        self.assertEqual(low["level"]["value"], 2)

    def test_dedup_conflict_corruption_and_sample(self):
        tasks = [task(i) for i in range(20)]
        summary = batch(tasks + [task(1)])
        self.assertEqual(summary["status_counts"], {"ok": 20, "duplicate": 1})
        self.assertEqual(summary["ai_fluency"]["episodes"], 20)
        for extra in ({**task(1), "tool_events": []}, {"id": "bad"}):
            summary = batch(tasks + [extra])
            self.assertTrue(summary["needs_attention"])
            self.assertEqual(summary["ai_fluency"]["level_status"], "incomplete_batch")
            self.assertIsNone(summary["ai_fluency"]["level"])
        skipped = batch([task(1)], sample_pct=0)
        self.assertEqual(skipped["ai_fluency"]["episodes"], 0)
        self.assertIsNone(skipped["measured_tokens"])

    def test_strict_fields_and_engine_isolation(self):
        for event in ({"exit_code": True}, {"after": "a2"}, {"command": []}, {"foo": 1}):
            data = task()
            data["tool_events"][2].update(event)
            with self.assertRaises(ValueError):
                analyze(data, engine=ENGINE)
        for engine in ("local", "delta", "both"):
            with self.assertRaises(ValueError):
                analyze(task(), engine=engine)
        sample = read_json(EXAMPLES / "local.json")
        self.assertEqual(analyze(sample, engine=ENGINE)["local"], analyze(sample)["local"])

    def test_gateway_reuse_is_scoped_by_project_and_date(self):
        tasks = []
        for day in range(1, 22):
            row = task(day)
            row.update(project_id="app", started_at=f"2026-10-{day:02d}T10:00:00Z")
            row["messages"] = [row["messages"][0], row["messages"][-1]]
            row["messages"][0]["content"] = "/handoff"
            row["tool_events"] = [{"name": "Skill", "skill": "handoff"}]
            tasks.append(row)

        def saved():
            return batch(tasks)["ai_fluency"]["habits"]["saved_steps"]

        self.assertEqual(saved()["x"], 20)
        for i, t in enumerate(tasks):
            t["project_id"] = str(i)
        self.assertIsNone(saved()["rate"])


class NativeFluency(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "one.jsonl"
        self.rows = [
            {
                "type": "user",
                "sessionId": "opaque",
                "message": {
                    "content": "Fix private.py. Only change this file. Done when the tests pass."
                },
            },
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "e",
                            "name": "Edit",
                            "input": {"file_path": "private.py"},
                        },
                        {
                            "type": "tool_use",
                            "id": "c",
                            "name": "Bash",
                            "input": {"command": "pytest -q"},
                        },
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [{"type": "tool_result", "tool_use_id": "c", "content": "1 passed"}]
                },
                "toolUseResult": {"exitCode": 0},
            },
            {"type": "user", "isSidechain": True, "message": {"content": "No, change private.py."}},
            {
                "type": "assistant",
                "message": {"content": "private answer", "stop_reason": "end_turn"},
            },
        ]
        self.write(self.path)

    def write(self, path):
        path.write_text("\n".join(map(json.dumps, self.rows)) + "\n", encoding="utf-8")

    def test_native_cli_and_duplicates(self):
        self.write(self.folder / "copy.jsonl")
        nested = self.folder / "subagents"
        nested.mkdir()
        (nested / "bad.jsonl").write_text("not a session", encoding="utf-8")
        out = StringIO()
        with (
            patch.object(sys, "argv", ["titl-fluency", "--claude-code", str(self.folder)]),
            patch("socket.socket", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
            redirect_stdout(out),
        ):
            self.assertEqual(fluency_main(), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["evaluation_usage"]["extra_tokens"], 0)
        report = result["ai_fluency"]
        self.assertEqual((report["duplicates"], report["episodes"]), (1, 1))
        self.assertIsNone(report["level"])
        self.assertIsNone(report["habits"]["exact_fixes"]["rate"])
        self.assertEqual(report["habits"]["check_last_change"]["detail"]["passed"], 1)
        for value in ("opaque", "private", "pytest", str(self.folder)):
            self.assertNotIn(value, out.getvalue())

    def test_corrupt_and_conflicting_records(self):
        self.rows.pop()
        self.write(self.folder / "fork.jsonl")
        with self.assertRaises(ValueError):
            fluency.claude_report(self.folder)
        self.path.write_text('{"secret":', encoding="utf-8")
        err = StringIO()
        with (
            patch.object(sys, "argv", ["titl-fluency", "--claude-code", str(self.path)]),
            redirect_stderr(err),
            self.assertRaises(SystemExit) as result,
        ):
            fluency_main()
        self.assertEqual(result.exception.code, 2)
        self.assertNotIn("secret", err.getvalue())
