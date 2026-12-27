"""Selected scoring logic from https://github.com/kling01/human-value-allocation/tree/c377c2b05b5443bfa6a1f302c2c0085951906e62

src/human_value/{adapter,analysis}.py and hva-evaluator.yaml (evaluator.yaml).
Local changes: extracted validation routines and formatting only.

MIT License

Copyright (c) 2026 kling01

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

from copy import deepcopy

ROLES = {"user": "human", "assistant": "ai", "system": "system", "tool": "tool"}


def validate_dialogue(data: dict) -> dict:
    if not isinstance(data, dict) or set(data) - {"id", "messages"}:
        raise ValueError("Input must be an object containing only id and messages.")
    if not isinstance(data.get("id"), str) or not data["id"].strip():
        raise ValueError("A nonempty, full session id is required.")
    messages = data.get("messages")
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a nonempty list.")
    seen = set()
    for m in messages:
        if not isinstance(m, dict) or set(m) != {"id", "role", "content"}:
            raise ValueError("Each message must contain exactly id, role and content.")
        if not isinstance(m["id"], str) or not m["id"].strip() or m["id"] in seen:
            raise ValueError("Message ids must be nonempty, unique strings.")
        seen.add(m["id"])
        if (
            not isinstance(m["role"], str)
            or m["role"] not in ROLES
            or not isinstance(m["content"], str)
        ):
            raise ValueError(
                "Supported roles: user, assistant, system, tool; content must be text."
            )
    human_count = sum(m["role"] == "user" for m in messages)
    if not human_count:
        raise ValueError("No human messages to analyze.")
    if human_count > 50 or sum(len(m["content"]) for m in messages) > 200_000:
        raise ValueError(
            "Preview limit: 50 human turns and 200,000 characters; split explicitly. Nothing was truncated."
        )
    return deepcopy(data)


CATEGORIES = {
    "goal_framing": "Goal framing · 目标定义",
    "information": "Information · 信息补充",
    "constraints": "Constraints · 约束设定",
    "correction": "Correction · 纠错",
    "decision": "Decision · 决策取舍",
    "verification": "Verification · 检验与验收",
}


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be nonempty text.")
    return value


def _evidence(value, messages):
    if not isinstance(value, dict) or set(value) != {"message_id", "quote"}:
        raise ValueError("Evidence requires exactly message_id and quote.")
    quote = _text(value["quote"], "quote")
    if value["message_id"] not in messages or quote not in messages[value["message_id"]]["content"]:
        raise ValueError("Evidence quote does not occur verbatim in the allowed source message.")


def validate_analysis(value: dict, context: dict, score: int) -> dict:
    if not isinstance(value, dict) or set(value) != {
        "summary",
        "contributions",
        "followup",
        "limitations",
    }:
        raise ValueError("Analysis has an invalid shape.")
    _text(value["summary"], "summary")
    contributions = value["contributions"]
    if not isinstance(contributions, list) or len(contributions) > 6:
        raise ValueError("contributions must be a list of at most six category observations.")
    if type(score) is not int or score not in (0, 1) or bool(score) != bool(contributions):
        raise ValueError("Presence flag and contribution list disagree.")
    human = context["human_message"]
    seen = set()
    for c in contributions:
        if not isinstance(c, dict) or set(c) != {"category", "description", "evidence"}:
            raise ValueError("Invalid contribution shape.")
        if c["category"] not in CATEGORIES or c["category"] in seen:
            raise ValueError("Contribution category is unknown or duplicated.")
        seen.add(c["category"])
        _text(c["description"], "description")
        _evidence(c["evidence"], {human["id"]: human})
    followup = value["followup"]
    if not isinstance(followup, dict) or set(followup) != {"status", "description", "evidence"}:
        raise ValueError("Invalid followup shape.")
    if followup["status"] not in {"observed", "not_observed", "unclear", "no_followup"}:
        raise ValueError("Invalid followup status.")
    _text(followup["description"], "followup description")
    available = {m["id"]: m for m in context["followup"] if m["role"] in {"assistant", "tool"}}
    if (not available) != (followup["status"] == "no_followup"):
        raise ValueError("Followup status disagrees with the supplied conversation.")
    if not isinstance(followup["evidence"], list):
        raise ValueError("Followup evidence must be a list.")
    if followup["status"] == "observed" and not followup["evidence"]:
        raise ValueError("Observed uptake requires a visible followup quote.")
    for ev in followup["evidence"]:
        _evidence(ev, available)
    if not isinstance(value["limitations"], list) or not value["limitations"]:
        raise ValueError("At least one limitation must be stated.")
    for limitation in value["limitations"]:
        _text(limitation, "limitation")
    return value
