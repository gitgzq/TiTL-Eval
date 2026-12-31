"""Extract review candidates from supplied text. Never infer a speaker or a completed task."""

import re
from collections import Counter

# These are labels for locating evidence, not ground truth or performance signals.
_HEADINGS = {
    "decision": (
        "决定",
        "决议",
        "决策",
        "会议决定",
        "会议决议",
        "结论",
        "decisions",
        "decision",
        "key decisions",
    ),
    "action": (
        "待办",
        "待办事项",
        "行动项",
        "后续步骤",
        "接下来的步骤",
        "下一步行动",
        "后续行动",
        "下一步",
        "next steps",
        "action items",
        "todo",
    ),
    "risk": ("风险", "风险与阻塞", "风险与问题", "待解决问题", "risks", "blockers", "open issues"),
    None: (
        "概述",
        "摘要",
        "总结",
        "快速回顾",
        "简要回顾",
        "会议摘要",
        "会议纪要",
        "讨论",
        "quick recap",
        "summary",
        "discussion",
    ),
}
_LABEL = {word: kind for kind, words in _HEADINGS.items() for word in words}
_SIGNALS = {
    "risk": re.compile(
        r"风险|阻塞|阻碍|隐患|未解决|尚未|未决定|待确认|延期|"
        r"\b(?:risks?|blocked|blocker|unresolved|not (?:yet )?(?:decided|approved))\b",
        re.I,
    ),
    "decision": re.compile(
        r"决定|决议|一致同意|达成一致|确定采用|\b(?:agreed to|decided|approved|decision)\b", re.I
    ),
    "action": re.compile(
        r"负责|待办|行动项|跟进|需完成|将于|\b(?:will|to do|todo|action item|follow up|assigned to)\b",
        re.I,
    ),
}
_BULLET = re.compile(r"^(?:[-*•·]+\s*|\d+[.、)]\s*)")
_SENTENCES = re.compile(r"(?<=[。！？；])|(?<=[.!?;])\s+")
MAX_ITEMS = 100


def candidates(text):
    """Yield a category, one-based line number and excerpt for each matching sentence."""
    section = None
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip().lstrip("\ufeff").strip()
        if not line:
            continue
        if line.startswith(">"):
            continue
        clean = _BULLET.sub("", line.lstrip("# ").strip("* ")).strip()
        if not clean:
            continue
        parts = re.split(r"[:：]", clean, maxsplit=1)
        title = parts[0].strip("* ").casefold()
        prefix = _LABEL.get(title)
        if title in _LABEL:
            if len(parts) == 1 or not parts[1].strip("* "):
                section = prefix
                continue
            if prefix is None:
                section = None
        elif line.startswith("#") or clean.endswith((":", "：")):
            section = None
            continue
        for sentence in _SENTENCES.split(line):
            sentence = sentence.strip()
            if not sentence:
                continue
            explicit = next(
                (key for key, pattern in _SIGNALS.items() if pattern.search(sentence)), None
            )
            kind = explicit or prefix or section
            if kind:
                yield kind, number, sentence


def summarize(records, *, evidence):
    counts = Counter()
    excerpts = []
    for record in records:
        for kind, line, text in candidates(record.text):
            counts[kind] += 1
            if evidence and len(excerpts) < MAX_ITEMS:
                excerpts.append(
                    {
                        "record_id": record.id,
                        "resource": record.resource,
                        "at": record.at.isoformat(),
                        "line": line,
                        "kind": kind,
                        "excerpt": text[:320],
                        "truncated": len(text) > 320,
                    }
                )
    result = {
        "records": len(records),
        "candidates": {k: counts[k] for k in _SIGNALS},
    }
    if evidence:
        result.update(excerpts=excerpts, omitted=counts.total() - len(excerpts))
    return result
