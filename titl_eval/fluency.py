"""AI Fluency v2. One explicitly scoped person's history, in memory, no model calls."""

import hashlib
from collections import defaultdict
from pathlib import Path

from . import _fluency_v2 as af
from . import local
from .models import parse_json

ENGINE = "ai-fluency"
VERSION = af._V2_SCORING_VERSION
UPSTREAM = "Feloguarin/ai-fluency@f9cf06eb278db763fa4065bb38c661ba624c0674"
# Tool input fields used by the pinned Claude parser. Do not accept arbitrary metadata.
_INPUT = {"command", "file_path", "prompt", "content", "skill", "subagent_type"}
_EVENT = _INPUT | {"name", "after", "exit_code", "result"}


def unpack(raw):
    """Validate the normal gateway contract plus the optional offline event annotations."""
    if not isinstance(raw, dict):
        raise ValueError("Expected a session object")
    base = dict(raw)
    if "started_at" in base:
        stamp = base.pop("started_at")
        if not isinstance(stamp, str) or not af._parse_ts(stamp):
            raise ValueError("Invalid started_at")
    if "project_id" in base:
        project = base.pop("project_id")
        if not isinstance(project, str) or not project.strip() or len(project) > 256:
            raise ValueError("Invalid project_id")
    events = base.get("tool_events", [])
    if not isinstance(events, list) or len(events) > 10000:
        raise ValueError("Invalid tool events")
    size = 0
    plain = []
    for event in events:
        if not isinstance(event, dict) or event.keys() - _EVENT:
            raise ValueError("Malformed AI Fluency event")
        for key, value in event.items():
            if key == "exit_code":
                if type(value) is not int:
                    raise ValueError("Invalid exit code")
            elif not isinstance(value, str):
                raise ValueError("Invalid event field")
            else:
                size += len(value)
        if size > 200_000:
            raise ValueError("Too many event characters")
        plain.append({"name": event.get("name"), "command": event.get("command", "")})
    base["tool_events"] = plain
    session, tools, change = local.unpack(base)
    users = {m["id"]: i for i, m in enumerate(session["messages"]) if m["role"] == "user"}
    final_user = next(reversed(users))
    last = -1
    for event in events:
        pos = users.get(event.get("after", final_user), -1)
        if pos < 0 or pos < last:
            raise ValueError("Tool events must reference user messages in chronological order")
        last = pos
    return session, tools, change


def _gateway_events(session, raw):
    """Project only human messages, turn boundaries and explicit calls into upstream events."""
    if "started_at" in raw:
        yield {"role": "ts", "ts": raw["started_at"]}
    users = [m["id"] for m in session["messages"] if m["role"] == "user"]
    grouped = defaultdict(list)
    for i, event in enumerate(raw.get("tool_events", [])):
        grouped[event.get("after", users[-1])].append((str(i), event))
    for msg in session["messages"]:
        if msg["role"] == "assistant":
            yield {"role": "complete"}
        elif msg["role"] == "user":
            text = msg["content"].strip()
            if text:
                yield from af._claude_prompt_events(text)
            for call_id, event in grouped[msg["id"]]:
                yield af._claude_tool_event(
                    {
                        "id": call_id,
                        "name": event["name"],
                        "input": {k: v for k, v in event.items() if k in _INPUT},
                    }
                )
                if "result" in event or "exit_code" in event:
                    yield af._result_event(
                        call_id, event.get("result", ""), exit_code=event.get("exit_code")
                    )


def _episodes(events, sid, project, source, available):
    """The v2 portion of upstream parse(), with no path discovery or transcript archive."""
    state = {"clock": None, "calls": defaultdict(list), "processes": {}, "v2": []}
    timeline = state["v2"]
    try:
        for event in events:
            role = event["role"]
            if role == "ts":
                stamp = af._parse_ts(event["ts"])
                if stamp:
                    state["clock"] = stamp
            elif role == "user" and not af._CONTEXT_RESET_RE.match(event["text"]):
                timeline.append({"kind": "prompt", "ts": state["clock"], "text": event["text"]})
            elif role == "tool":
                step = {"name": event["name"].lower(), "file": event["file"], "cmd": event["cmd"]}
                af._record_v2_tool(state, event, step)
            elif role == "tool_result":
                af._record_v2_result(state, event)
            elif role in {"context_reset", "complete", "automation", "procedure", "interrupt"}:
                timeline.append({"kind": role, "ts": state["clock"], "name": event.get("name")})
        segments = af._segment_events_into_episodes(timeline, include_unattended=True)
        episodes = []
        for i, segment in enumerate(segments):
            ep = af._v2_episode(segment, sid, project, source, available)
            ep["opens"] = i == 0 or ep["fresh"]
            episodes.append(ep)
        return episodes
    finally:
        # The upstream parser memoizes command strings. Do not retain them between people.
        af._v2_shell.cache_clear()


def gateway_episodes(session, raw):
    tools = "tool_events" in raw
    caps = af._v2_available({"edits": tools, "verify": tools, "delegation": tools})
    if "started_at" not in raw or "project_id" not in raw:
        caps -= {"rules", "saved_steps"}
    if sum(m["role"] == "user" for m in session["messages"]) > 1 and any(
        "after" not in event for event in raw.get("tool_events", [])
    ):
        # A flat tool trace cannot establish whether planning preceded the first edit.
        caps.discard("plan_first")
    try:
        return _episodes(
            _gateway_events(session, raw),
            session["id"],
            raw.get("project_id", session["id"]),
            "gateway",
            caps,
        )
    except (ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError) as exc:
        raise ValueError("Invalid AI Fluency evidence") from exc


def summarize(episodes, *, incomplete=False):
    """Return only aggregate, fixed-vocabulary evidence. No quotes or setup suggestions."""
    habits, level = af.score(episodes)
    eligible = [key for key, habit in habits.items() if habit["enough"]]
    # A single brief must not be reported as an employee's level 1.
    if incomplete:
        status = "incomplete_batch"
    elif len(eligible) < 2:
        status = "insufficient_evidence"
    else:
        status = "lower_bound" if level["at_least"] else "measured"
    return {
        "upstream": UPSTREAM,
        "scoring_version": VERSION,
        "sessions_with_evidence": len({ep["sid"] for ep in episodes}),
        "episodes": len(episodes),
        "eligible_habits": eligible,
        "level_status": status,
        "level": level if status in ("measured", "lower_bound") else None,
        "habits": habits,
    }


def _records(path, identity, digest):
    """One Claude Code JSONL export per session. Treat damaged input as an error."""
    with path.open("rb") as stream:
        for line in stream:
            if not line.strip():
                continue
            digest.update(line)
            row = parse_json(line.decode("utf-8"))
            if "sessionId" in row:
                sid = row["sessionId"]
                if not isinstance(sid, str) or not sid.strip():
                    raise ValueError("Invalid session ID")
                identity.add(sid)
                if len(identity) > 1:
                    raise ValueError("Multiple sessions in one file")
            yield row


def claude_report(path: Path):
    """Read one file or the immediate *.jsonl files in a single project directory."""
    if path.is_symlink() or "subagents" in path.parts:
        raise ValueError("Choose an original, top-level Claude Code session or project")
    files = sorted(path.glob("*.jsonl")) if path.is_dir() else [path]
    seen = {}
    episodes = []
    duplicates = 0
    for file in files:
        if file.is_symlink() or not file.is_file():
            raise ValueError("Expected a regular Claude Code JSONL file")
        digest, identity = hashlib.sha256(), set()
        try:
            events = af.claude_events(_records(file, identity, digest))
            batch = _episodes(events, file.stem, "project", "claude-code", set(af._V2_HABITS))
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
            OverflowError,
            RecursionError,
        ) as exc:
            raise ValueError("Invalid Claude Code records") from exc
        sid = next(iter(identity), file.stem)
        if sid in seen:
            if digest.digest() != seen[sid]:
                raise ValueError("Conflicting Claude Code session IDs")
            duplicates += 1
            continue
        seen[sid] = digest.digest()
        for ep in batch:
            ep["sid"] = sid
        episodes.extend(batch)
    if not episodes:
        raise ValueError("No usable Claude Code sessions in the selected input")
    return {**summarize(episodes), "unique_files": len(seen), "duplicates": duplicates}
