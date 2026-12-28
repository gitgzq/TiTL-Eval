"""Selected definitions from https://github.com/frederick-douglas-pearce/codefluent/blob/3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67/webapp/verification_behaviors.py

Extracted verbatim before formatting. Only the Python standard library is needed.

MIT License

Copyright (c) 2026 Fred Pearce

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

import re

WINDOW = 10

EDIT_TOOLS = {"Edit", "Write", "NotebookEdit"}

REVIEW_TOOLS = {"Read", "Grep"}

TEST_PATTERN = re.compile(
    r"\b(npm (run )?test|pytest|jest|cargo test|go test|rspec|mocha|vitest|bun test|tox)\b",
    re.IGNORECASE,
)

COMMIT_PATTERN = re.compile(r"\bgit commit\b")


def _round_rate(x: float) -> float:
    return round(x * 10000) / 10000


def _flatten_tools(messages: list[dict]) -> tuple[list[str], list[str]]:
    tools: list[str] = []
    commands: list[str] = []
    for msg in messages:
        names = msg.get("tool_names") or []
        cmds = msg.get("bash_commands") or []
        for i, name in enumerate(names):
            tools.append(name)
            commands.append(cmds[i] if i < len(cmds) else "")
    return tools, commands


def compute_conversation_verification(messages: list[dict]) -> dict:
    """Compute per-conversation review-after-edit and test-before-commit rates."""
    tools, commands = _flatten_tools(messages)

    edit_clusters = 0
    reviewed_clusters = 0
    i = 0
    while i < len(tools):
        if tools[i] not in EDIT_TOOLS:
            i += 1
            continue
        end = i
        while end + 1 < len(tools) and tools[end + 1] in EDIT_TOOLS:
            end += 1
        edit_clusters += 1
        limit = min(end + 1 + WINDOW, len(tools))
        for j in range(end + 1, limit):
            if tools[j] in REVIEW_TOOLS:
                reviewed_clusters += 1
                break
        i = end + 1

    commits = 0
    tested_commits = 0
    for k in range(len(tools)):
        if tools[k] != "Bash" or not COMMIT_PATTERN.search(commands[k]):
            continue
        commits += 1
        lo = max(0, k - WINDOW)
        for m in range(k - 1, lo - 1, -1):
            if tools[m] != "Bash":
                continue
            if COMMIT_PATTERN.search(commands[m]):
                break
            if TEST_PATTERN.search(commands[m]):
                tested_commits += 1
                break

    return {
        "edits_count": edit_clusters,
        "reviewed_edits": reviewed_clusters,
        "commits_count": commits,
        "tested_commits": tested_commits,
        "review_before_accept_rate": _round_rate(reviewed_clusters / edit_clusters)
        if edit_clusters > 0
        else 0,
        "test_before_commit_rate": _round_rate(tested_commits / commits) if commits > 0 else 0,
    }
