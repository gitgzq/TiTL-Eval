"""Read-only review of one person's frozen scorecard. No network or model calls."""

import argparse
import html
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import delta, fluency, scorecard
from .models import read_json

# Word overlap locates passages. It never decides truth, authorship or credit.
_WORDS = re.compile(r"[\u3400-\u9fff]+|\d+(?:\.\d+)?|[^\W\d_]+")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_INTRO = re.compile(
    r"^(?:我(?:当时|曾经|曾)?(?:提出|指出|提醒|补充|建议|发现|要求)了?|"
    r"i (?:proposed|suggested|pointed out|noticed|recommended)\b)[, :]*"
)
_STOP = set("a an the i we my our this it was is to of in on for and that with from at".split())
_STOP.update("提出 指出 建议 要求 说明 应该 这个 改为 改成 认为 可以 我们 之前 当时 进行".split())
_ROLES = {"user": "员工", "assistant": "AI", "note": "回顾标注"}
_EXCLUSIONS = {"ai": "与 AI 独立预测重合", "old": "与历史内容重合", "op": "纯操作指令"}
_LABELS = {
    "F": "AI 使用能力 F",
    "C": "边际认知贡献 C",
    "S": "综合得分 S",
    "weighted_F": "F 加权贡献",
    "weighted_C": "C 加权贡献",
}
_GRADES = {"-1": "有误导性", "0": "无实质增量", "1": "有启发", "2": "具体且有依据"}


def _normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _terms(text):
    terms = set()
    for word in _WORDS.findall(text):
        if "\u3400" <= word[0] <= "\u9fff":
            terms.update(word[i : i + 2] for i in range(len(word) - 1))
        else:
            terms.add(word)
    return terms - _STOP


class Query:
    def __init__(self, claim):
        if not claim.strip() or len(claim) > 500:
            raise ValueError("Invalid claim length")
        text = _INTRO.sub("", _normalize(claim))
        self.terms = _terms(text)
        self.numbers = set(_NUMBER.findall(text))
        if not self.terms - self.numbers:
            raise ValueError("Please include a search term")

    def overlap(self, text):
        normalized = _normalize(text)
        shared = self.terms & _terms(normalized)
        ratio = len(shared) / len(self.terms)
        # Still show similar text with conflicting amounts, but never trace it as a match.
        if not self.numbers.issubset(_NUMBER.findall(normalized)):
            ratio = min(ratio, 0.24)
        return ratio, shared


@dataclass
class Hit:
    row: dict
    messages: list
    index: int
    ratio: float
    matched: set

    @property
    def message(self):
        return self.messages[self.index]

    @property
    def strong(self):
        return self.ratio >= 0.55 and (len(self.matched) >= 2 or self.ratio == 1)


def _find(rows, query, retro):
    hits = []
    for row in rows:
        if retro:
            # An observation is a selected annotation, never a reconstructed user message.
            messages = [
                {"id": item["id"], "role": "note", "content": item["note"]}
                for item in row["observations"]
            ]
        else:
            messages = [m for m in row["messages"] if m["role"] in ("user", "assistant")]
        for i, msg in enumerate(messages):
            ratio, shared = query.overlap(msg["content"])
            if ratio >= 0.2 and shared - query.numbers:
                hits.append(Hit(row, messages, i, ratio, shared))
    # Prefer employee messages. Adjacent assistant replies are already included as context.
    people = [h for h in hits if h.message["role"] != "assistant"]
    if any(h.strong for h in people):
        hits = [h for h in people if h.strong]
    elif not any(h.strong for h in hits) and people:
        hits = people
    return sorted(hits, key=lambda h: h.ratio, reverse=True)


def _line(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _inline(text):
    # IDs and quotes are untrusted. Prevent Markdown links, raw HTML and layout changes.
    return re.sub(r"([\\`*_{}\[\]()!|~$])", r"\\\1", html.escape(_line(text), quote=False))


def _snippet(text, terms=(), limit=320):
    if len(text) <= limit:
        return text
    # Prefer a dense cluster of matching terms to the start of a long message.
    windows = range(0, len(text), limit // 2)
    start = max(windows, key=lambda i: len(set(terms) & _terms(_normalize(text[i : i + limit]))))
    return (
        ("…" if start else "")
        + text[start : start + limit]
        + ("…" if start + limit < len(text) else "")
    )


def _abstract(hit):
    # Quote a single sentence from the best source, never the allegation itself.
    text = _snippet(_line(hit.message["content"]), hit.matched)
    parts = re.split(r"[。！？!?；;，]+|\.\s+", text)
    part = max(parts, key=lambda s: len(hit.matched & _terms(_normalize(s))))
    return _inline(_snippet(part.strip(), hit.matched, 60)).rstrip(".")


def _block(text):
    # Indented literal blocks keep text such as fenced code and image URLs inert.
    return "\n".join(
        "    " + "".join(c if c.isprintable() else " " for c in line) for line in text.splitlines()
    )


def _context(hit):
    msg = hit.message
    if msg["role"] == "note":
        return [f"标注 {_inline(msg['id'])}（非原始对话）", "", _block(msg["content"]), ""]
    lines = [f"会话 {_inline(hit.row['id'])}", ""]
    for i in range(max(0, hit.index - 1), min(len(hit.messages), hit.index + 2)):
        item = hit.messages[i]
        title = f"{_ROLES[item['role']]} · {_inline(item['id'])}"
        lines.extend(
            [
                f"**{title}**" if i == hit.index else title,
                "",
                _block(_snippet(item["content"], hit.matched)),
                "",
            ]
        )
    return lines


def _fluency_notes(hit):
    """Session totals, not message labels. Cross-session habits require the whole batch."""
    if hit.message["role"] == "note":
        flags = hit.row["observations"][hit.index].get("f", {})
        names = {True: "命中", False: "未命中", None: "未知"}
        return "、".join(f"{scorecard.HABITS[k]} {names[v]}" for k, v in flags.items())
    session, _, _ = fluency.unpack(hit.row)
    stats = fluency.summarize(fluency.gateway_episodes(session, hit.row))["habits"]
    return "、".join(
        f"{label} {stats[k]['x']}/{stats[k]['n']}"
        for k, label in scorecard.HABITS.items()
        if k not in {"rules", "saved_steps"} and stats[k]["n"]
    )


def _trace(hit, query, receipts):
    """Trace the matched passage, not just some other decision in the same turn."""
    msg = hit.message
    if msg["role"] == "assistant":
        return "assistant_only", "AI 的表述不能证明员工提出了这项判断", []
    if not hit.strong:
        return "partial", "只有部分措辞相符，无法确认主张", []
    if msg["role"] == "note":
        points = hit.row["observations"][hit.index].get("c")
        details = [
            f"标注的判断为「{_inline(p['label'])}」（{p['value']:+d}）" for p in points or []
        ]
        return "annotation", "回顾标注只能帮助定位，仍需核对原始对话", details
    if not receipts:
        return "context", "没有逐轮对照回执，无法核实该处的 C 判定", []
    result = receipts[hit.row["id"]]
    scope = result["plan"]["engines"][delta.ENGINE]["coverage"]
    if msg["id"] == scope["seed_id"]:
        return "seed", "首轮用于定义任务，按规则不计入 C", []
    if msg["id"] in scope["omitted_ids"]:
        return "unsampled", "该轮未被抽中，保留原样本，不追加计分", []
    turn = next(t for t in result["delta"]["turns"] if t["message_id"] == msg["id"])
    decisions = turn["new"] + turn["excluded"]
    details = []
    covered = set()
    kinds = set()
    for p in decisions:
        _, shared = query.overlap(p["quote"])
        if not shared - query.numbers:
            continue
        covered.update(shared)
        kind = p.get("kind", "new")
        kinds.add(kind)
        quote = _inline(_snippet(p["quote"], shared, 100))
        if kind == "new":
            details.append(f"原判「{quote}」计 {p['value']:+d}，理由为{_inline(p['reason'][:100])}")
        else:
            details.append(f"原判将「{quote}」排除，原因为{_EXCLUSIONS[kind]}")
            if kind == "ai":
                details.append(f"独立预测中的对应原话为「{_inline(p['match'][:100])}」")
            elif kind == "old" and any(
                p["match"] in prior["content"] for prior in hit.messages[: hit.index]
            ):
                details.append(f"此前对话中的对应原话为「{_inline(p['match'][:100])}」")
    if covered != hit.matched:
        return "check_turn", "原判引文未覆盖全部匹配内容，可核对 C 的「新增判断」", details
    if kinds == {"new"}:
        return "counted", "相应引文已计入 C，不重复计分", details
    if "new" in kinds:
        return "mixed", "本轮有计入和排除的引文，需分别核对", details
    return "excluded", "原判已排除相应引文，可核对排除理由", details


def _num(value):
    return "未评分" if value is None else f"{value:.1f}"


def _differences(card, replay):
    """Compare only employee-facing fields, at the report's display precision."""

    def compare(key, name, old, new):
        if old != new:
            changes[key] = f"{name}由 {old} 更正为 {new}"

    def cell(row):
        if not row["included"]:
            return "未纳入"
        return f"{row['hits']}/{row['n']}（{_num(row['score'])} 分）"

    changes = {}
    for key, label in _LABELS.items():
        compare(key, label, _num(card[key]), _num(replay[key]))
    for key, label in scorecard.HABITS.items():
        compare(
            f"metrics.{key}",
            f"F · {label}",
            cell(card["metrics"][key]),
            cell(replay["metrics"][key]),
        )
    for key, title in (
        ("resolved", "已评轮数"),
        ("points", "判断条数"),
        ("empty_turns", "无新增轮数"),
    ):
        compare(key, "C · " + title, card[key], replay[key])
    for key, label in _GRADES.items():
        compare(
            f"distribution.{key}",
            f"C · {label}条数",
            card["distribution"][key],
            replay["distribution"][key],
        )
    return changes


def _compare(report, batch):
    if report is None:
        return "未提供原报告，仅定位证据", None
    if report["schema"] != "titl/scorecard/v1" or report["mode"] == "incomplete":
        raise ValueError("Invalid report")
    if not report.get("review_basis"):
        return "旧报告缺少批次指纹，仅定位证据", None
    basis = report["review_basis"]
    current = batch["review_basis"]
    if basis["source_sha256"] != current["source_sha256"]:
        raise ValueError("Wrong source")
    if basis["delta_sha256"] and not current["delta_sha256"]:
        return "缺少原评分回执，仅定位证据", None
    if basis != current:
        raise ValueError("Wrong scoring basis")
    replay = scorecard.score(batch, report["profile"])
    if any(report[k] != replay[k] for k in ("weight_F", "weight_C", "count")):
        raise ValueError("Profile weights or report scope changed")
    if report["mode"] != replay["mode"] and (report["mode"], replay["mode"]) != (
        "gateway",
        "reuse",
    ):
        raise ValueError("Mismatched report mode")
    description = f"按原样本复算，F 权重 {replay['weight_F']}%，C 权重 {replay['weight_C']}%"
    if replay["resolved"]:
        description += f"。C 按原有 {replay['resolved']} 轮等权计算"
    else:
        description += "。本期没有已评的 C 轮次"
    return description, replay


def review(records, claim, *, report=None, saved=None, limit=3):
    """Produce a private Markdown brief and a metadata-only receipt for the caller."""
    if not 1 <= limit <= 5:
        raise ValueError("Invalid match limit")
    records = list(records)
    saved = list(saved) if saved is not None else None
    query = Query(claim)
    retro = len(records) == 1 and records[0].get("kind") == "retrospective"
    if retro and saved is not None:
        raise ValueError("A retrospective does not use Delta receipts")
    batch = (
        scorecard.retrospective(records[0], project=False)
        if retro
        else scorecard.from_logs(records, saved=saved)
    )
    basis, replay = _compare(report, batch)
    receipts = {item["session_id"]: item for item in saved or []}
    hits = _find(records, query, retro)[:limit]
    sections = []
    flagged = []
    status, summary = "not_found", "未找到可核对的相关记录，证据不足，保留原报告"
    for n, hit in enumerate(hits, 1):
        outcome, conclusion, details = _trace(hit, query, receipts)
        msg = hit.message
        if n == 1:
            status = outcome
            summary = f"{_ROLES[msg['role']]}在 {_inline(msg['id'])} 中写道「{_abstract(hit)}」，{conclusion}"
        if outcome == "check_turn":
            flagged.append(f"片段 {n}")
        sections.extend([f"### 片段 {n}", "", *_context(hit), conclusion + "。", ""])
        if hit.strong and msg["role"] != "assistant":
            if habits := _fluency_notes(hit):
                source = "回顾标注" if retro else "本会话行为命中次数 / 可判定次数"
                details.append(f"F · {source}为{habits}")
        if details:
            sections.extend(f"- {item}" for item in details)
            sections.append("")

    # A claim never enters the original scoring functions or changes the sample.
    compared = (
        replay is not None
        and bool(hits)
        and hits[0].strong
        and hits[0].message["role"] != "assistant"
    )
    changes = _differences(report, replay) if compared else {}
    if changes:
        summary = f"原报告有 {len(changes)} 处与原始评分记录复算结果不符，建议复核后更正"
        action = [
            "以下差异来自整批复算，未给申诉内容另行加分。",
            "",
            *(f"- {_inline(change)}" for change in changes.values()),
        ]
    else:
        action = ["不建议改分。申诉内容只用于检索，不增加样本或改变权重。"]
    if flagged:
        action.extend(
            [
                "",
                f"请核对{'、'.join(flagged)}的原判是否漏掉独立判断。若确认漏判，"
                "只复核原轮次的判断和均值，再按原权重复算 C 与 S。",
            ]
        )
    body = [
        "# TiTL Eval · 评价复核",
        "",
        f"**摘要**　{summary}。",
        "",
        "## 员工陈述",
        "",
        _block(claim),
        "",
        "## 一页报告复核",
        "",
        basis + "。",
        "",
        *action,
        "",
        "## 相关记录",
        "",
        *(sections or ["本批记录中未找到匹配片段。", ""]),
        "仅供授权复核。措辞相近不代表事实成立，未命中也不能证明陈述不实。",
        "",
    ]
    return {
        "schema": "titl/appeal/v1",
        "status": status,
        "matches": len(hits),
        "compared": compared,
        "suggested_fields": list(changes),
        "review_turns": len(flagged),
        "calls": 0,
        "total_tokens": 0,
        "markdown": "\n".join(body),
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="只读复核员工主张，导出相关对话和报告差异")
    p.add_argument("input", type=Path, help="一人的原网关 JSON/JSONL 或回顾标注 JSON")
    p.add_argument("--claim", required=True, help="员工陈述或原话片段，用 - 从标准输入读取")
    p.add_argument("--report", type=Path, help="原 titl-report 标准输出 JSON")
    p.add_argument("--delta", type=Path, help="与原报告相同的逐轮回执 JSON/JSONL")
    p.add_argument("--limit", type=int, choices=range(1, 6), default=3, help="最多展示的片段数")
    p.add_argument("-o", "--output", type=Path, help="新建 .md，默认写到 reports/")
    args = p.parse_args(argv)
    out = args.output or Path("reports") / datetime.now(UTC).strftime("appeal-%Y%m%d-%H%M%S-%f.md")
    if out.suffix.lower() != ".md" or out.exists():
        p.error("请指定尚不存在的 .md 文件")
    try:
        claim = sys.stdin.read(503).rstrip("\r\n") if args.claim == "-" else args.claim
        result = review(
            scorecard._rows(args.input),
            claim,
            report=read_json(args.report) if args.report else None,
            saved=scorecard._rows(args.delta) if args.delta else None,
            limit=args.limit,
        )
        scorecard.write_private(out, result.pop("markdown"))
    except (
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
    ):
        p.error("请检查陈述、原报告 JSON、同批记录和回执，确保评分规则及岗位权重未变化")
    except OSError:
        p.error("请检查文件路径、权限及输出文件是否已存在")
    print(json.dumps({"output": str(out), **result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
