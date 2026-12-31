"""Read only explicitly authorized sources through a trusted IT adapter."""

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BeforeValidator, Field, model_validator

from . import appeal, channel_text, scorecard
from .models import CaseID, Record, parse_json, profiles, read_json

Channel = Literal["ai", "zoom", "slack", "email"]
View = Literal["summary", "evidence"]


def _instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:[0-5]\d)", value
    ):
        raise ValueError("Expected a timestamp with a timezone")
    return datetime.fromisoformat(value).astimezone(UTC)


Instant = Annotated[datetime, BeforeValidator(_instant)]


class Principal(Record):
    tenant: CaseID
    reader: CaseID


class Source(Record):
    channel: Channel
    resource: CaseID


class Scope(Record):
    subject: CaseID
    start: Instant
    end: Instant
    view: View = "summary"
    sources: list[Source] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        keys = {(s.channel, s.resource) for s in self.sources}
        if self.start >= self.end or len(keys) != len(self.sources):
            raise ValueError("Empty interval or duplicated source")
        return self


class Grant(Scope):
    reader: CaseID

    def covers(self, reader, request, source):
        return (
            self.reader == reader
            and self.subject == request.subject
            and self.start <= request.start < request.end <= self.end
            and source in self.sources
            and (self.view == "evidence" or request.view == "summary")
        )


class Request(Scope):
    # Optional local AI evidence lookup. Never include a claim in a grant, audit or HTTP query.
    claim: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def check_claim(self) -> Self:
        if self.claim is not None:
            if self.view != "evidence" or not any(s.channel == "ai" for s in self.sources):
                raise ValueError("AI excerpts require an AI evidence request")
            appeal.Query(self.claim)
        return self


class Policy(Record):
    tenant: CaseID
    enabled: list[Channel] = Field(default_factory=lambda: ["ai"])
    grants: list[Grant] = Field(default_factory=list)
    profiles: dict[CaseID, CaseID] = Field(default_factory=dict)


class Item(Source):
    tenant: CaseID
    subject: CaseID
    at: Instant
    id: CaseID
    text: str | None = Field(default=None, min_length=1, max_length=200_000)
    session: dict | None = None
    delta: dict | None = None

    @model_validator(mode="after")
    def validate_payload(self) -> Self:
        if self.channel == "ai":
            if self.text is not None or not self.session or self.session.get("id") != self.id:
                raise ValueError("AI requires a matching session")
            if "started_at" in self.session and _instant(self.session["started_at"]) != self.at:
                raise ValueError("Mismatched AI session time")
            if self.delta is not None and self.delta.get("session_id") != self.id:
                raise ValueError("Mismatched Delta receipt")
        elif (
            not self.text
            or not self.text.strip()
            or self.session is not None
            or self.delta is not None
        ):
            raise ValueError("External sources accept plain text only")
        return self


class Batch(Record):
    complete: bool
    records: list[Item] = Field(max_length=2000)


def _load(policy, actor, scope, fetch):
    # Authorize every source before issuing even the first request. Never combine
    # a resource from one grant with a reader, time window or view from another.
    if actor.tenant != policy.tenant or not all(
        src.channel in policy.enabled
        and any(grant.covers(actor.reader, scope, src) for grant in policy.grants)
        for src in scope.sources
    ):
        raise PermissionError("Denied")
    if policy.profiles.get(scope.subject, "general") not in profiles():
        raise ValueError("Unknown profile")

    seen = {}
    for src in scope.sources:
        params = {
            **actor.model_dump(),
            **scope.model_dump(mode="json", include={"subject", "start", "end", "view"}),
            **src.model_dump(),
        }
        page = Batch.model_validate(fetch(params))
        if not page.complete:
            raise ValueError("Incomplete source")
        for item in page.records:
            if not (
                item.tenant == actor.tenant
                and item.subject == scope.subject
                and item.channel == src.channel
                and item.resource == src.resource
                and scope.start <= item.at < scope.end
            ):
                raise PermissionError("Source returned data outside the grant")
            key = (item.channel, item.resource, item.id)
            if seen.setdefault(key, item) != item:
                raise ValueError("Conflicting source records")
    return sorted(seen.values(), key=lambda item: item.at)


def _analyze(records, scope, profile):
    groups = defaultdict(list)
    for item in records:
        groups[item.channel].append(item)
    ai = groups.pop("ai", [])
    card = review = None
    if ai:
        receipts = [item.delta for item in ai if item.delta is not None]
        # No external text, fabricated user turn or online evaluation enters this path.
        sessions = [item.session for item in ai]
        batch = scorecard.from_logs(sessions, saved=receipts or None)
        card = scorecard.score(batch, profile)
        if scope.claim is not None:
            review = appeal.review(sessions, scope.claim, saved=receipts or None)
    context = {
        channel: channel_text.summarize(groups[channel], evidence=scope.view == "evidence")
        for channel in sorted({s.channel for s in scope.sources} - {"ai"})
    }
    return {
        "schema": "titl/channels/v1",
        "view": scope.view,
        "records": len(records),
        "ai_scorecard": card,
        "ai_review": review,
        "context": context,
        "context_affects_scores": False,
        "calls": 0,
        "total_tokens": 0,
    }


def analyze(request, *, identity, policy, fetch, audit):
    """IT supplies authenticated identity, trusted policy, scoped reader and audit sink.

    Only 'request' comes from the caller. Do not return an analysis if audit fails.
    """
    actor = Principal.model_validate(identity)
    event = {"time": datetime.now(UTC).isoformat(), **actor.model_dump(), "status": "error"}
    try:
        scope = Request.model_validate(request)
        event.update(scope.model_dump(mode="json", exclude={"claim"}))
        rules = Policy.model_validate(policy)
        rows = _load(rules, actor, scope, fetch)
        result = _analyze(rows, scope, rules.profiles.get(scope.subject))
        event.update(status="ok", records=len(rows))
        return result
    except PermissionError:
        event["status"] = "denied"
        raise
    finally:
        audit(event)


def _demo(path, reader):
    """Local test adapter. Only a trusted fixture manifest may specify filenames."""
    manifest = read_json(path)
    root = path.parent.resolve()

    def file(name):
        candidate = (root / name).resolve()
        if candidate.parent != root or not candidate.is_file():
            raise ValueError("Expected a fixture next to its manifest")
        return candidate

    def fetch(params):
        rows = []
        for entry in manifest["records"]:
            if not all(entry[k] == params[k] for k in ("subject", "channel", "resource")):
                continue
            if not _instant(params["start"]) <= _instant(entry["at"]) < _instant(params["end"]):
                continue
            item = {"tenant": manifest["tenant"], **entry}
            source = file(item.pop("file"))
            if item["channel"] == "ai":
                item["session"] = read_json(source)
                if "delta_file" in item:
                    item["delta"] = read_json(file(item.pop("delta_file")))
            else:
                item["text"] = source.read_text(encoding="utf-8-sig")
            rows.append(item)
        return {"complete": True, "records": rows}

    return {"tenant": manifest["tenant"], "reader": reader}, fetch


def _http(request, policy, audit):
    """Proposed company API, never a direct connection to Zoom, Slack or a mailbox."""
    import httpx

    base = os.environ.get("TITL_CHANNELS_URL", "").rstrip("/")
    token = os.environ.get("TITL_CHANNELS_TOKEN", "")
    url = urlsplit(base)
    if (
        not token.strip()
        or not url.hostname
        or url.username is not None
        or url.scheme != "https"
        or url.query
        or url.fragment
        or "\\" in base
    ):
        raise ValueError("Missing trusted IT service or credentials")
    with httpx.Client(
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
        follow_redirects=False,
        trust_env=False,
    ) as client:

        def call(method, route, **kwargs):
            try:
                with client.stream(method, base + route, **kwargs) as response:
                    if response.status_code in (401, 403):
                        raise PermissionError("Denied by IT service")
                    response.raise_for_status()
                    payload = bytearray()
                    for part in response.iter_bytes(65536):
                        if len(payload) + len(part) > 16_000_000:
                            raise ValueError("Response exceeds the batch limit")
                        payload.extend(part)
                return parse_json(payload.decode("utf-8"))
            except httpx.HTTPError:
                raise ValueError("IT request failed") from None

        return analyze(
            request,
            identity=call("GET", "/me"),
            policy=policy,
            fetch=lambda scope: call("POST", "/records", json=scope),
            audit=audit,
        )


def markdown(result):
    lines = ["# TiTL Eval · 渠道复核", ""]
    if card := result["ai_scorecard"]:
        values = [
            key + " " + ("未评分" if card[key] is None else f"{card[key]:.1f}")
            for key in ("F", "C", "S")
        ]
        lines.extend(["## 人机协作", "", "　".join(values), ""])
    if result["context"]:
        lines.extend(
            [
                "会议、邮件和聊天内容只供核对。以下条目按文本规则提取，不能证明个人归属或执行结果，也不计入 F、C、S。",
                "",
            ]
        )
    labels = {"decision": "决策", "action": "待办", "risk": "风险"}
    names = {"zoom": "Zoom 会议纪要", "slack": "Slack 消息", "email": "邮件"}
    for channel, data in result["context"].items():
        counts = "　".join(f"{label} {data['candidates'][key]}" for key, label in labels.items())
        lines.extend([f"## {names[channel]}", "", f"{data['records']} 条记录　{counts}", ""])
        for item in data.get("excerpts", []):
            anchor = f"{item['resource']} / {item['record_id']} · 第 {item['line']} 行"
            lines.extend(
                [
                    f"**{labels[item['kind']]}**　{appeal._inline(anchor)}",
                    "",
                    appeal._block(item["excerpt"] + ("…" if item["truncated"] else "")),
                    "",
                ]
            )
        if data.get("omitted"):
            lines.extend([f"另有 {data['omitted']} 条候选未展示。", ""])
    if result["ai_review"]:
        lines.extend(["---", "", result["ai_review"]["markdown"]])
    if not result["records"]:
        lines.append("授权范围内没有记录。")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="按授权读取人机对话、Zoom 文本纪要、Slack 和邮件")
    parser.add_argument("request", type=Path, help="一位员工的读取范围 JSON")
    parser.add_argument("--policy", required=True, type=Path, help="由公司后台控制的授权配置")
    parser.add_argument("--demo", type=Path, help="本地模拟清单，禁用 HTTP")
    parser.add_argument("--demo-reader", help="仅用于离线模拟")
    parser.add_argument("-o", "--output", type=Path, help="新建 .json 或 .md，查看摘录时必填")
    args = parser.parse_args(argv)
    if (args.demo is None) != (args.demo_reader is None):
        parser.error("--demo 和 --demo-reader 必须一起使用")
    out = args.output
    if out and (out.suffix.lower() not in {".json", ".md"} or out.exists()):
        parser.error("请指定不存在的 .json 或 .md 文件")

    def audit(event):
        print(json.dumps(event, allow_nan=False), file=sys.stderr, flush=True)

    try:
        request, policy = read_json(args.request), read_json(args.policy)
        if request.get("view") == "evidence" and not out:
            parser.error("请用 -o 指定受控的摘录文件")
        if args.demo:
            identity, fetch = _demo(args.demo, args.demo_reader)
            result = analyze(request, identity=identity, policy=policy, fetch=fetch, audit=audit)
        else:
            result = _http(request, policy, audit)
        payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
        if out:
            body = markdown(result) if out.suffix.lower() == ".md" else payload + "\n"
            scorecard.write_private(out, body)
            print(
                json.dumps(
                    {"output": str(out), "records": result["records"], "view": result["view"]}
                )
            )
        else:
            print(payload)
    except ImportError:
        parser.error("连接 IT 服务请安装 '.[channels]'")
    except PermissionError:
        parser.error("读取被拒绝，请核对授权范围")
    except (
        OSError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        parser.error("无法完成分析，请检查 IT 服务、配置、输入批次与输出路径")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
