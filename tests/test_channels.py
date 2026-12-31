"""Only synthetic data, including all requests to the simulated company IT API."""

import json
import os
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from titl_eval import channel_text, channels, scorecard
from titl_eval.models import read_json

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
DEMO = EXAMPLES / "channels-demo.json"


class ChannelTests(TestCase):
    def setUp(self):
        self.request = read_json(EXAMPLES / "zoom-request.json")
        self.policy = read_json(EXAMPLES / "channels-policy.json")
        self.all = read_json(EXAMPLES / "channels-summary.json")
        self.identity, self.source = channels._demo(DEMO, "reviewer")
        self.events = []
        self.fetch = Mock(side_effect=self.source)

    def run_query(self, request=None, *, reader="reviewer", fetch=None):
        return channels.analyze(
            request if request is not None else self.request,
            identity={**self.identity, "reader": reader},
            policy=self.policy,
            fetch=fetch if fetch is not None else self.fetch,
            audit=self.events.append,
        )

    def test_zoom_original_lines_zero_model_calls(self):
        with patch("socket.socket", side_effect=AssertionError):
            result = self.run_query()
        self.assertIsNone(result["ai_scorecard"])
        self.assertFalse(result["context_affects_scores"])
        self.assertEqual((result["calls"], result["total_tokens"]), (0, 0))
        zoom = result["context"]["zoom"]
        self.assertEqual(zoom["candidates"], {"decision": 1, "action": 2, "risk": 1})
        self.assertEqual([p["line"] for p in zoom["excerpts"]], [3, 6, 7, 10])
        self.assertIn("成员甲", channels.markdown(result))
        self.assertEqual(self.events[0]["status"], "ok")
        self.assertNotIn("成员甲", json.dumps(self.events, ensure_ascii=False))

    def test_summary_never_repeats_content_and_scores_only_original_ai(self):
        with patch("socket.socket", side_effect=AssertionError):
            result = self.run_query(self.all, reader="lead")
        self.assertEqual(self.fetch.call_count, 4)
        self.assertEqual(result["records"], 4)
        self.assertEqual(result["context"]["email"]["candidates"]["decision"], 1)
        self.assertEqual(result["context"]["slack"]["candidates"]["action"], 1)
        expected = scorecard.score(
            scorecard.from_logs(
                [read_json(EXAMPLES / "local.json")],
                saved=[read_json(EXAMPLES / "appeal-delta.json")],
            ),
            "research",
        )
        self.assertEqual(result["ai_scorecard"], expected)
        self.assertIsNone(result["ai_review"])
        out = channels.markdown(result) + json.dumps([result, self.events], ensure_ascii=False)
        for token in [
            "成员甲",
            "100 元",
            "The team",
            "回归结果",
            "minimum",
            "excerpts",
            "minutes-42",
        ]:
            self.assertNotIn(token, out)

    def test_disabled_by_default_even_with_a_grant(self):
        del self.policy["enabled"]
        with self.assertRaises(PermissionError):
            self.run_query()
        self.fetch.assert_not_called()
        req = {**self.all, "sources": self.all["sources"][:1]}
        result = self.run_query(req, reader="lead")
        self.assertEqual(result["context"], {})
        self.assertIsNotNone(result["ai_scorecard"])
        self.policy["grants"] = []
        with self.assertRaises(PermissionError):
            self.run_query(req, reader="lead")

    def test_preflight_deny_entire_request_before_any_read(self):
        for update in [
            {"subject": "someone-else"},
            {
                "sources": [
                    *self.request["sources"],
                    {"channel": "slack", "resource": "billing-project"},
                ]
            },
            {"sources": [{"channel": "email", "resource": "meeting-42"}]},
            {"sources": [{"channel": "zoom", "resource": "meeting-43"}]},
            {"start": "2026-12-14T15:59:59Z"},
            {"end": "2026-12-15T16:00:01Z"},
        ]:
            with self.subTest(update), self.assertRaises(PermissionError):
                self.run_query({**self.request, **update})
        for wrong in ["stranger", "lead", "worker-17"]:
            with self.assertRaises(PermissionError):
                self.run_query(reader=wrong)
        self.identity["tenant"] = "different"
        with self.assertRaises(PermissionError):
            self.run_query()
        self.assertTrue(all(e["status"] == "denied" for e in self.events))
        self.fetch.assert_not_called()

    def test_no_cross_grant_privilege_union(self):
        # One grant has the resource, another has detail. Neither has both.
        self.policy["grants"][0]["reader"] = "reviewer"
        with self.assertRaises(PermissionError):
            self.run_query({**self.request, "sources": self.all["sources"][-1:]})
        self.fetch.assert_not_called()

    def test_no_self_asserted_identity_scope_or_freeform_query(self):
        for update in [
            {"reader": "lead"},
            {"tenant": "demo"},
            {"view": "raw"},
            {"profile": "admin"},
            {"sources": [{"channel": "zoom", "resource": "*"}]},
            {"sources": []},
            {"sources": self.request["sources"] * 2},
            {"end": self.request["start"]},
            {"start": "2026-12-15T12:00:00"},
            {"end": "2026-12-15T12:00:00+08:75"},
            {"source_url": "https://denied.invalid"},
            {"claim": "private"},
        ]:
            with self.subTest(update), self.assertRaises(ValueError):
                self.run_query({**self.request, **update})
        self.fetch.assert_not_called()
        self.assertNotIn("private", json.dumps(self.events))

    def test_utc_scope_and_explicit_lower_view(self):
        req = {**self.request, "view": "summary", "start": "2026-12-14T16:00:00Z"}
        del req["view"]
        result = self.run_query(req)
        self.assertNotIn("excerpts", result["context"]["zoom"])
        self.assertEqual(
            self.fetch.call_args.args[0],
            {
                "reader": "reviewer",
                "tenant": "demo",
                "view": "summary",
                "subject": "worker-17",
                "resource": "meeting-42",
                "channel": "zoom",
                "start": "2026-12-14T16:00:00Z",
                "end": "2026-12-15T16:00:00Z",
            },
        )

    def test_check_every_provider_row_including_end_boundary(self):
        row = self.row()
        for update in [
            {"subject": "worker-18"},
            {"tenant": "other"},
            {"channel": "email"},
            {"resource": "meeting-43"},
            {"at": "2026-12-15T16:00:00Z"},
            {"at": "2026-12-14T15:59:59.999Z"},
        ]:
            with self.subTest(update), self.assertRaises(PermissionError):
                self.run_query(
                    fetch=lambda _, u=update: {"complete": True, "records": [row, {**row, **u}]}
                )
        self.assertNotIn("private", json.dumps(self.events))

    def row(self):
        return {
            "tenant": "demo",
            "subject": "worker-17",
            "resource": "meeting-42",
            "at": self.request["start"],
            "channel": "zoom",
            "id": "m1",
            "text": "Decision: private",
        }

    def test_fail_closed_for_conflicts_missing_or_invalid_page(self):
        row = self.row()
        for page in [
            {"records": [row]},
            {"complete": False, "records": [row]},
            {"complete": 1, "records": [row]},
            {"complete": True, "records": [row, {**row, "text": "other"}]},
            {"complete": True, "records": [{**row, "session": {"id": "m1"}}]},
            {"complete": True, "records": [{**row, "text": "   "}]},
            {"complete": True, "records": [{**row, "text": "x" * 200001}]},
        ]:
            with self.subTest(list(page)), self.assertRaises(ValueError):
                self.run_query(fetch=lambda _, p=page: p)
        result = self.run_query(fetch=lambda _: {"complete": True, "records": [row, deepcopy(row)]})
        self.assertEqual(result["records"], 1)

    def test_empty_source_and_failed_audit(self):
        result = self.run_query(fetch=lambda _: {"complete": True, "records": []})
        self.assertEqual(result["records"], 0)
        self.assertIsNone(result["ai_scorecard"])
        self.assertIn("没有记录", channels.markdown(result))
        with self.assertRaises(OSError):
            channels.analyze(
                self.request,
                identity=self.identity,
                policy=self.policy,
                fetch=self.fetch,
                audit=Mock(side_effect=OSError),
            )

    def test_claim_is_local_and_requires_ai_evidence_permission(self):
        req = {
            **self.all,
            "sources": self.all["sources"][:1],
            "claim": "合同 A 约定最低收费 100 元",
        }
        with self.assertRaises(ValueError):
            self.run_query(req, reader="lead")
        req["view"] = "evidence"
        with self.assertRaises(PermissionError):
            self.run_query(req, reader="lead")
        self.fetch.assert_not_called()
        self.policy["grants"][0]["view"] = "evidence"
        result = self.run_query(req, reader="lead")
        self.assertEqual(result["ai_review"]["status"], "counted")
        self.assertNotIn("claim", self.fetch.call_args.args[0])
        self.assertNotIn("claim", json.dumps(self.events))
        self.assertIn("最低收费", channels.markdown(result))

    def test_ai_session_metadata_is_checked_and_never_synthesized(self):
        req = {**self.all, "sources": self.all["sources"][:1]}

        def fetch(scope):
            payload = self.source(scope)
            payload["records"][0]["session"]["started_at"] = "2025-12-24T00:00:00Z"
            return payload

        with self.assertRaises(ValueError):
            self.run_query(req, reader="lead", fetch=fetch)

    def test_bilingual_plain_text_headings_sections_and_line_mapping(self):
        text = (
            "# Quick recap\r\nTeam met.\n**Next steps:**\n- Sam: run a benchmark.\n"
            "## Summary\nNo items.\n> Decision: do not count quotations\n"
            "The team agreed to ship. Risk: delay.\n决议：本周试用。成员甲负责验收。\n尚未决定日期。"
        )
        items = list(channel_text.candidates(text))
        self.assertEqual(
            [(k, n) for k, n, _ in items],
            [
                ("action", 4),
                ("decision", 8),
                ("risk", 8),
                ("decision", 9),
                ("action", 9),
                ("risk", 10),
            ],
        )

    def test_excerpt_limits_and_inert_markdown(self):
        row = {
            **self.row(),
            "text": "Risks\n"
            + "![x](https://example.invalid)"
            + "x" * 500
            + "\n"
            + ("blocked\n" * 102),
        }
        record = channels.Item.model_validate(row)
        details = channel_text.summarize([record], evidence=True)
        self.assertEqual((len(details["excerpts"]), details["omitted"]), (100, 3))
        self.assertTrue(details["excerpts"][0]["truncated"])
        self.assertEqual(len(details["excerpts"][0]["excerpt"]), 320)
        result = self.run_query(fetch=lambda _: {"complete": True, "records": [row]})
        self.assertNotIn("\n![", channels.markdown(result))

    def test_cli_creates_private_files_never_logs_content_or_overwrites(self):
        with (
            TemporaryDirectory() as d,
            redirect_stderr(StringIO()) as err,
            redirect_stdout(StringIO()) as out,
        ):
            dest = Path(d) / "new" / "review.md"
            cmd = [
                str(EXAMPLES / "zoom-request.json"),
                "--policy",
                str(EXAMPLES / "channels-policy.json"),
                "--demo",
                str(DEMO),
                "--demo-reader",
            ]
            with self.assertRaises(SystemExit):
                channels.main(cmd + ["lead", "-o", str(dest)])
            self.assertFalse(dest.exists())
            with self.assertRaises(SystemExit):
                channels.main(cmd + ["reviewer"])
            self.assertEqual(channels.main(cmd + ["reviewer", "-o", str(dest)]), 0)
            self.assertIn("成员甲", dest.read_text(encoding="utf-8"))
            self.assertNotIn("成员甲", err.getvalue() + out.getvalue())
            if os.name == "posix":
                self.assertEqual(dest.stat().st_mode & 0o077, 0)
            with self.assertRaises(SystemExit):
                channels.main(cmd + ["reviewer", "-o", str(dest)])
            with self.assertRaises(SystemExit):
                channels.main(
                    cmd[:3] + ["--demo-reader", "reviewer", "-o", str(dest.with_suffix(".json"))]
                )
            self.assertEqual(json.loads(out.getvalue())["records"], 1)


@skipUnless(find_spec("httpx"), "optional HTTP adapter")
class HTTPTests(TestCase):
    def simulate(self, handler):
        import httpx

        env = {"TITL_CHANNELS_URL": "https://it.invalid/v1", "TITL_CHANNELS_TOKEN": "fixture-token"}
        client = httpx.Client

        def build(**kwargs):
            self.assertFalse(kwargs["follow_redirects"])
            self.assertFalse(kwargs["trust_env"])
            return client(transport=httpx.MockTransport(handler), **kwargs)

        with patch.dict(os.environ, env), patch.object(httpx, "Client", side_effect=build):
            return channels._http(
                read_json(EXAMPLES / "zoom-request.json"),
                read_json(EXAMPLES / "channels-policy.json"),
                lambda _: None,
            )

    def test_real_http_client_with_simulated_identity_and_scoped_source(self):
        import httpx

        identity, fetch = channels._demo(DEMO, "reviewer")
        paths = []

        def handler(req):
            paths.append((req.method, req.url.path))
            self.assertEqual(req.headers["Authorization"], "Bearer fixture-token")
            if req.method == "GET":
                return httpx.Response(200, json=identity)
            scope = json.loads(req.content)
            self.assertEqual(scope["resource"], "meeting-42")
            self.assertEqual(scope["reader"], "reviewer")
            return httpx.Response(200, json=fetch(scope))

        result = self.simulate(handler)
        self.assertEqual(paths, [("GET", "/v1/me"), ("POST", "/v1/records")])
        self.assertEqual(result["context"]["zoom"]["candidates"]["action"], 2)
        self.assertNotIn("fixture-token", json.dumps(result))

    def test_denied_before_read_no_redirects_and_no_provider_errors(self):
        import httpx

        def denied(req):
            self.assertEqual(req.method, "GET")
            return httpx.Response(200, json={"tenant": "demo", "reader": "lead"})

        with self.assertRaises(PermissionError):
            self.simulate(denied)
        for status in [302, 403, 500]:
            with self.subTest(status), self.assertRaises((ValueError, PermissionError)) as exc:
                self.simulate(
                    lambda req, n=status: httpx.Response(
                        n, text="private", headers={"Location": "https://other.invalid"}
                    )
                )
            self.assertNotIn("private", str(exc.exception))

    def test_no_credentials_or_insecure_server(self):
        for url in ["http://it.invalid", "https://user@it.invalid", "https://it.invalid?v=1"]:
            with (
                patch.dict(os.environ, {"TITL_CHANNELS_URL": url, "TITL_CHANNELS_TOKEN": "demo"}),
                self.assertRaises(ValueError),
            ):
                channels._http({}, {}, lambda _: None)
