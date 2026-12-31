"""One person, one period. Combine AI Fluency evidence and turn-level Delta judgments."""

import argparse
import hashlib
import json
import os
import shutil
from collections import Counter
from datetime import UTC, datetime
from io import BytesIO, StringIO
from pathlib import Path
from statistics import fmean
from typing import Annotated, Literal

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import Field, StringConstraints

from . import _fluency_v2 as af
from . import delta, fluency, gateway
from .models import CaseID, Record, Text, parse_json, profiles, read_json

HABITS = {
    "say_what_you_need": "说清需求",
    "exact_fixes": "精确纠错",
    "plan_first": "大改前规划",
    "check_last_change": "修改后核验",
    "rules": "把反复纠错写成规则",
    "saved_steps": "复用已有步骤",
    "check_handoffs": "核验委派结果",
    "check_before_sharing": "发布前检查",
}
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=25)]


class Point(Record):
    label: Short
    value: int = Field(ge=-1, le=2)
    highlight: bool = False


class Observation(Record):
    id: CaseID
    note: Text
    f: dict[str, bool | None] = Field(default_factory=dict)
    c: list[Point] | None = None


class Replay(Record):
    kind: Literal["retrospective"]
    profile: CaseID = "general"
    label: str = Field(default="", max_length=22)
    period: str = Field(default="", max_length=23)
    observations: list[Observation] = Field(min_length=1)
    # Explicitly selected, de-identified text for the report, never pulled from transcripts.
    example_f: Short | None = None
    prediction: Short | None = None
    comparison: str | None = Field(default=None, min_length=1, max_length=44)
    estimated_original_tokens: int | None = Field(default=None, gt=0)
    estimate_basis: str | None = Field(default=None, min_length=1, max_length=50)


def _projection(replay, rounds):
    original = replay.estimated_original_tokens
    if not original or not rounds:
        return None
    if not replay.estimate_basis:
        raise ValueError("An original-token estimate needs a stated basis")
    per_round = sum(delta.pair_reservation())
    reserved = rounds * per_round
    return {
        "basis": replay.estimate_basis,
        "estimated_original_tokens": original,
        "per_round": per_round,
        "reserved_fresh_tokens": reserved,
        "reserved_fresh_pct": 100 * reserved / original,
        "minimum_original_at_5pct": 20 * reserved,
    }


def _usage(rows):
    """Measure across attempted tasks, even for an imported run. Never average percentages."""
    blank = dict(
        original_tokens=None,
        extra_tokens=None,
        cached_input_tokens=None,
        fresh_tokens=None,
        overhead_pct=None,
        fresh_pct=None,
    )
    billed = [r for r in rows if r.get("attempted_requests") or r.get("delta", {}).get("turns")]
    if not billed:
        return blank
    original = total = cached = 0
    for row in billed:
        usage = row.get("evaluation_usage") or {}
        size = usage.get("original_tokens")
        extra = usage.get("extra_tokens")
        hit = usage.get("cached_input_tokens")
        if (
            usage.get("source") != "measured"
            or type(size) is not int
            or size <= 0
            or size != row["plan"]["original_tokens"]
            or type(extra) is not int
            or extra <= 0
        ):
            return blank
        if hit is not None and (type(hit) is not int or not 0 <= hit <= extra):
            raise ValueError("Invalid cache receipt")
        original += size
        total += extra
        cached = cached + hit if cached is not None and hit is not None else None
    fresh = total - cached if cached is not None else None
    return dict(
        original_tokens=original,
        extra_tokens=total,
        cached_input_tokens=cached,
        fresh_tokens=fresh,
        overhead_pct=100 * total / original,
        fresh_pct=100 * fresh / original if fresh is not None else None,
    )


def _review_basis(records, saved=None):
    """Bind the JSON report to ordered inputs without embedding IDs or transcripts."""

    def digest(rows):
        h = hashlib.sha256()
        for row in rows:
            h.update(json.dumps(row, sort_keys=True, allow_nan=False).encode("ascii"))
            h.update(b"\n")
        return h.hexdigest()

    return {
        "rules": f"scorecard/1+fluency/{fluency.VERSION}+{delta.VERSION}",
        "source_sha256": digest(records),
        "delta_sha256": digest(saved) if saved is not None else None,
    }


def write_private(path, text):
    """Create, never replace, an evidence file. Honor more restrictive process settings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def retrospective(raw, *, project=True):
    replay = Replay.model_validate(raw)
    if replay.profile not in profiles():
        raise ValueError("Unknown department")
    items = replay.observations
    if len({item.id for item in items}) != len(items) or any(
        item.f.keys() - HABITS.keys() for item in items
    ):
        raise ValueError("Invalid retrospective observations")
    habits = {
        key: af._v2_habit_stats(Counter(item.f[key] for item in items if key in item.f))
        for key in HABITS
    }
    turns = [[p.value for p in item.c] for item in items if item.c is not None]
    points = [p for item in items for p in item.c or []]
    selected = [p for p in points if p.highlight] or points
    return dict(
        mode="retrospective",
        review_basis=_review_basis([raw]),
        calls=0,
        fresh_tokens=0,
        total_tokens=0,
        profile=replay.profile,
        label=replay.label,
        period=replay.period,
        count=len(items),
        habits=habits,
        turns=turns,
        eligible=None,
        example_f=replay.example_f,
        prediction=replay.prediction,
        comparison=replay.comparison,
        examples=[p.model_dump(exclude={"highlight"}) for p in selected[:3]],
        evaluation_usage=_usage([]),
        projection=_projection(replay, len(turns)) if project else None,
    )


def _rows(path):
    if path.suffix.lower() != ".jsonl":
        return [read_json(path)]
    with path.open(encoding="utf-8") as stream:
        return [parse_json(line) for line in stream if line.strip()]


def _users(session):
    return [
        i for i, m in enumerate(session["messages"]) if m["role"] == "user" and m["content"].strip()
    ]


def _verified_turns(session, result):
    """Check cached turn IDs and replay the existing quote/overlap validation without inference."""
    messages = session["messages"]
    seed, *targets = _users(session)
    indices = {messages[i]["id"]: i for i in targets}
    plan = result["plan"]["engines"][delta.ENGINE]
    scope = plan["coverage"]
    selected = scope["selected_ids"]
    expected = selected + scope["omitted_ids"]
    if (
        plan["version"] != delta.VERSION
        or scope["seed_id"] != messages[seed]["id"]
        or scope["eligible_turns"] != len(targets)
        or len(expected) != len(indices)
        or set(expected) != indices.keys()
    ):
        raise ValueError("Delta scope mismatch")
    if not selected:
        if result["status"] != ("over_budget" if targets else "no_intervention"):
            raise ValueError("Unexpected empty result")
        return []
    data = result["delta"]
    if (
        result["status"] != "ok"
        or result.get("overrun")
        or data["stop_reason"] is not None
        or data["eligible_turns"] != len(targets)
        or data["resolved_turns"] != len(selected)
        or [t["message_id"] for t in data["turns"]] != selected
    ):
        raise ValueError("Incomplete Delta receipt")
    turns = []
    for t in data["turns"]:
        if (
            t["status"] != "ok"
            or not isinstance(t["prediction"], str)
            or not t["prediction"].strip()
        ):
            raise ValueError("Incomplete turn")
        i = indices[t["message_id"]]
        decisions = [[p["quote"], "new", p["value"], p["reason"]] for p in t["new"]]
        for p in t["excluded"]:
            decisions.append([p["quote"], p["kind"]] + ([p["match"]] if "match" in p else []))
        job = delta.judgment(messages[:i], messages[i], t["prediction"])
        checked = delta.decode(job, json.dumps({"d": decisions}))
        if checked["new"] != t["new"] or checked["excluded"] != t["excluded"]:
            raise ValueError("Delta evidence differs from transcript")
        turns.append([p["value"] for p in checked["new"]])
    return turns


def from_logs(records, *, saved=None, run=False, budget_tokens=None, save_delta=None):
    if save_delta is not None and not run:
        raise ValueError("Only live runs can archive new receipts")
    records = list(records)
    saved = list(saved) if saved is not None else None
    if not records or (run and saved is not None):
        raise ValueError("Expected one nonempty input batch and one evaluation mode")
    episodes, sessions = [], {}
    for row in records:
        session, _, _ = fluency.unpack(row)
        if session["id"] in sessions or not _users(session):
            raise ValueError("Duplicate session or empty input")
        sessions[session["id"]] = session
        episodes.extend(fluency.gateway_episodes(session, row))
    habits = fluency.summarize(episodes)["habits"]
    eligible = sum(len(_users(s)) - 1 for s in sessions.values())
    batch = dict(
        mode="local",
        count=len(sessions),
        habits=habits,
        eligible=eligible,
        turns=[],
        calls=0,
        fresh_tokens=0,
        total_tokens=0,
        evaluation_usage=_usage([]),
        projection=None,
    )
    if run:
        # Send only the dialogue. Keep the gateway's existing budget, caching and stop rules.
        sink = StringIO()
        stats = gateway.process_lines(
            (json.dumps(s) for s in sessions.values()),
            sink,
            engine=delta.ENGINE,
            run=True,
            budget_tokens=budget_tokens,
        )
        batch.update(
            mode="gateway",
            calls=stats["attempted_requests"],
            fresh_tokens=stats["delta"]["fresh_tokens"],
            total_tokens=stats["measured_tokens"],
        )
        saved = [parse_json(line) for line in sink.getvalue().splitlines()]
        if stats["needs_attention"] or stats["status_counts"].get("suspended"):
            return {**batch, "mode": "incomplete", "evaluation_usage": _usage(saved)}
    elif saved is not None:
        batch["mode"] = "reuse"
    if saved is not None:
        seen = set()
        for result in saved:
            sid = result["session_id"]
            if sid in seen or sid not in sessions or result["engine"] != delta.ENGINE:
                raise ValueError("Unmatched Delta session")
            seen.add(sid)
            batch["turns"].extend(_verified_turns(sessions[sid], result))
        if seen != sessions.keys():
            raise ValueError("Missing Delta session")
        batch["evaluation_usage"] = _usage(saved)
        if save_delta is not None:
            write_private(save_delta, sink.getvalue())
    batch["review_basis"] = _review_basis(records, saved)
    return batch


def score(batch, profile=None):
    profile = profile or batch.get("profile", "general")
    role = profiles()[profile]
    wc, wf = role.weights
    replay = batch["mode"] == "retrospective"
    habits = batch["habits"]
    metrics = {}
    for key, label in HABITS.items():
        h = habits[key]
        metrics[key] = dict(
            label=label,
            hits=h["x"],
            n=h["n"],
            unknown=h["u"],
            score=100 * h["rate"] if h["n"] else None,
            coverage=h["coverage"],
            enough=h["enough"],
            included=h["enough"] or (replay and h["n"] > 0),
        )
    rates = [m["score"] for m in metrics.values() if m["included"]]
    f = fmean(rates) if len(rates) >= 2 else None
    turns = batch["turns"]
    counts = Counter(v for turn in turns for v in turn)
    # A completed all-excluded turn is zero. A missing turn never enters this list.
    values = [fmean(turn) if turn else 0 for turn in turns]
    mean = fmean(values) if values else None
    c = max(0, min(100, 50 * mean)) if mean is not None else None
    fp = f * wf / 100 if f is not None else None
    cp = c * wc / 100 if c is not None else None
    total = fp + cp if fp is not None and cp is not None else None
    # Largest one-step downgrade of one positive point, holding everything else fixed.
    smallest = min((len(t) for t in turns if any(v > 0 for v in t)), default=None)
    impact = min(cp, wc / (2 * len(turns) * smallest)) if smallest and total is not None else None
    return {
        "schema": "titl/scorecard/v1",
        **{k: v for k, v in batch.items() if k not in {"habits", "turns"}},
        "review_required": True,
        "calibrated": False,
        "profile": profile,
        "department": role.label,
        "weight_F": wf,
        "weight_C": wc,
        "F": f,
        "C": c,
        "weighted_F": fp,
        "weighted_C": cp,
        "S": total,
        "one_step_drop": impact,
        "metrics": metrics,
        "included_habits": len(rates),
        "qualified_habits": sum(h["enough"] for h in metrics.values()),
        "resolved": len(turns),
        "points": sum(counts.values()),
        "turn_mean": mean,
        "distribution": {str(i): counts[i] for i in range(-1, 3)},
        "empty_turns": sum(not t for t in turns),
    }


# These descriptions explain observed behaviors without exposing the underlying logs.
BEHAVIORS = {
    "say_what_you_need": "说明目标、限制和验收条件",
    "exact_fixes": "指出具体问题和修改方向",
    "plan_first": "大幅修改前先明确步骤",
    "check_last_change": "最后一次修改后检查结果",
    "rules": "将重复要求写成可复用的规则",
    "saved_steps": "重复任务沿用已保存的流程",
    "check_handoffs": "核查委派任务的交付结果",
    "check_before_sharing": "对外发布前检查当前版本",
}
SUGGESTIONS = {
    "say_what_you_need": "交代任务时写清目标和限制，再补一句如何验收结果。",
    "exact_fixes": "纠错时指出具体位置，并给出期望的结果。",
    "plan_first": "较大改动开始前，先与 AI 确认步骤和验收方式。",
    "check_last_change": "最后一次修改完成后，再检查一次交付结果。",
    "rules": "把反复纠正的问题写成规则，供后续任务复用。",
    "saved_steps": "保存已经验证的步骤，遇到相同任务时直接复用。",
    "check_handoffs": "收到委派结果后，逐项核对最初的要求。",
    "check_before_sharing": "发布前检查最终版本，确认最近的修改也已验证。",
}


def render(card):
    """Render the employee brief. Keep diagnostics and cost projections in the JSON only."""
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["num"] = lambda x: f"{x:.1f}"
    env.filters["pct"] = lambda x: "<0.01%" if 0 < x < 0.005 else f"{x:.2f}%"
    metrics = card["metrics"]
    rows = [
        {**m, "key": key, "description": BEHAVIORS[key]}
        for key, m in metrics.items()
        if m["included"] and m["n"]
    ]
    focus = min(rows, key=lambda row: row["score"], default=None)
    tip = None
    if card["F"] is not None and focus and focus["hits"] < focus["n"]:
        tip = SUGGESTIONS[focus["key"]]

    levels = [(2, "具体且有依据"), (1, "有启发"), (0, "无实质增量"), (-1, "有误导性")]
    groups = [
        (value, title, card["distribution"][str(value)])
        for value, title in levels
        if card["distribution"][str(value)]
    ]
    # Only the retrospective format has intentionally supplied, displayable examples.
    examples = []
    if card["mode"] == "retrospective":
        selected = sorted(card["examples"], key=lambda item: item["value"], reverse=True)
        examples = [item["label"] for item in selected if item["value"] > 0][:2]

    return env.get_template("scorecard.html").render(
        label=card.get("label", ""),
        period=card.get("period", ""),
        department=card["department"],
        mode=card["mode"],
        count=card["count"],
        S=card["S"],
        F=card["F"],
        C=card["C"],
        weight_F=card["weight_F"],
        weight_C=card["weight_C"],
        weighted_F=card["weighted_F"],
        weighted_C=card["weighted_C"],
        rows=rows,
        habit_count=len(metrics),
        tip=tip,
        groups=groups,
        points=card["points"],
        resolved=card["resolved"],
        eligible=card["eligible"],
        empty_turns=card["empty_turns"],
        examples=examples,
        fresh_pct=card["evaluation_usage"]["fresh_pct"],
    )


def pdf_bytes(html):
    from playwright.sync_api import Error, sync_playwright
    from pypdf import PdfReader

    try:
        with sync_playwright() as p:
            executable = None
            if not Path(p.chromium.executable_path).is_file():
                executable = shutil.which("chromium") or shutil.which("google-chrome")
            browser = p.chromium.launch(executable_path=executable)
            page = browser.new_page(java_script_enabled=False)
            page.route("**/*", lambda route: route.abort())
            page.emulate_media(media="print")
            page.set_content(html)
            page.evaluate("document.fonts.ready")
            # Allow for CJK font fallback. At 96 dpi A4 is 1122.5 CSS px high.
            height = page.locator("main").evaluate("el => el.scrollHeight")
            data = page.pdf(
                format="A4",
                print_background=True,
                prefer_css_page_size=True,
                scale=min(1, 1119 / height),
            )
            browser.close()
    except Error as e:
        raise RuntimeError("请检查 Chromium，或执行 playwright install chromium") from e
    if len(PdfReader(BytesIO(data)).pages) != 1:
        raise RuntimeError("版面超出一页，请检查字体或缩短报告标签")
    return data


def main(argv=None):
    p = argparse.ArgumentParser(description="按职能合成 F、C，自动生成一页协作评估")
    p.add_argument("input", type=Path, help="同一人的网关 JSON 或 JSONL")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--delta", type=Path, help="复用同批 titl-delta JSON 或 JSONL")
    mode.add_argument("--run", action="store_true", help="向已配置的模型网关发送对话计算 C")
    mode.add_argument("--retrospective", action="store_true", help="只读取回顾标注，明确标示非盲测")
    p.add_argument("--save-delta", type=Path, help="仅 --run 可用，另存含引文的复核回执 .jsonl")
    p.add_argument(
        "--profile", choices=profiles().keys(), help="默认通用，回顾模式优先读取标注文件"
    )
    p.add_argument("--label", default="", help="可公开的样本别名，最多 22 字")
    p.add_argument("--period", default="", help="报告周期，最多 23 字")
    p.add_argument("--budget-tokens", type=int, help="单任务 Delta 预算，仅用于 --run")
    p.add_argument("-o", "--output", type=Path, help="新建 .html 或 .pdf，默认写入 reports/")
    args = p.parse_args(argv)
    out = args.output or Path("reports") / datetime.now(UTC).strftime("TiTL-%Y%m%d-%H%M%S-%f.html")
    if args.budget_tokens is not None and (not args.run or args.budget_tokens < 0):
        p.error("--budget-tokens 仅配合 --run 使用，且须非负")
    if args.save_delta is not None and (
        not args.run or args.save_delta.suffix.lower() != ".jsonl" or args.save_delta.exists()
    ):
        p.error("--save-delta 仅配合 --run 使用，请指定新 .jsonl 文件")
    if out.suffix.lower() not in {".pdf", ".html"} or out.exists():
        p.error("请指定尚不存在的 .html 或 .pdf 路径")
    try:
        raw = read_json(args.input) if args.retrospective else {}
        label = args.label or raw.get("label", "")
        period = args.period or raw.get("period", "")
        if len(label) > 22 or len(period) > 23 or not (label + period).isprintable():
            p.error("请缩短标签与周期，并去掉控制字符")
        if args.retrospective:
            batch = retrospective(raw)
        else:
            batch = from_logs(
                _rows(args.input),
                saved=_rows(args.delta) if args.delta else None,
                run=args.run,
                budget_tokens=args.budget_tokens,
                save_delta=args.save_delta,
            )
        card = {**score(batch, args.profile), "label": label, "period": period}
        html = render(card)
        data = pdf_bytes(html) if out.suffix.lower() == ".pdf" else html.encode("utf-8")
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("xb") as stream:
            stream.write(data)
    except ImportError:
        p.error("缺少可选依赖，请安装 '.[gateway,pdf]'")
    except RuntimeError as error:
        p.error(str(error))
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        p.error("输入或对照结果不完整，请检查唯一 ID、判据和网关配置")
    except OSError:
        p.error("请检查文件路径和读写权限")
    print(json.dumps({"output": str(out), **card}, ensure_ascii=False, allow_nan=False))
    return 2 if card["mode"] == "incomplete" else 0


if __name__ == "__main__":
    raise SystemExit(main())
