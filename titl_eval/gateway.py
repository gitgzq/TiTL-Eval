"""A post-session worker for company gateways. No inference without explicit opt-in."""

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlsplit

from . import compact, delta, fluency, local
from .evaluate import marginal
from .hva_core import validate_dialogue
from .models import EvaluationUsage, Review, parse_json, read_json
from .signals import CF, HVA, jobs, provenance, summarize_hva, validate


def plan(session, work):
    import tiktoken

    codec = tiktoken.get_encoding("o200k_base")

    def size(messages):
        return sum(len(codec.encode_ordinary(m["content"])) for m in messages)

    original = size(session["messages"])
    breakdown = {}
    for job in work:
        info = breakdown.setdefault(
            job.engine,
            {
                **provenance(job.engine),
                "requests": 0,
                "input_text_tokens": 0,
                "output_allowance": 0,
            },
        )
        info["requests"] += 1
        info["input_text_tokens"] += size(job.messages)
        info["output_allowance"] += job.max_tokens
        if job.engine == CF:
            info["coverage"] = job.context
    inputs = sum(b["input_text_tokens"] for b in breakdown.values())
    outputs = sum(b["output_allowance"] for b in breakdown.values())
    return {
        "tokenizer": "o200k_base",
        "original_tokens": original,
        "engines": breakdown,
        "input_text_tokens": inputs,
        "input_pct": round(100 * inputs / original, 3),
        "estimated_reservation": inputs + outputs,
    }


def settings():
    base = os.environ.get("TITL_BASE_URL", "").rstrip("/")
    key = os.environ.get("TITL_API_KEY", "")
    model = os.environ.get("TITL_MODEL", "")
    url = urlsplit(base)
    local = url.hostname in {"127.0.0.1", "::1", "localhost"}
    if (
        not model.strip()
        or not key.strip()
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or "\\" in base
        or not (url.scheme == "https" or (local and url.scheme == "http"))
    ):
        raise ValueError("Set TITL_BASE_URL (HTTPS or loopback), TITL_API_KEY and TITL_MODEL")
    return base + "/chat/completions", key, model


def usage_of(body):
    u = body.get("usage")
    if not isinstance(u, dict):
        return None
    a, b = u.get("prompt_tokens"), u.get("completion_tokens")
    if any(type(x) is not int or x < 0 for x in (a, b)) or a == 0:
        return None
    total = u.get("total_tokens", a + b)
    if type(total) is not int or total < a + b:
        return None
    return {"input": a, "output": b, "total": total}


def request(client, cfg, job):
    import httpx

    url, key, model = cfg
    row = {"engine": job.engine, "status": "request_failed", "usage": None}
    if job.engine == HVA:
        row["message_id"] = job.context["target_message_id"]
    payload = {
        "model": model,
        "messages": job.messages,
        "temperature": 0,
        "max_tokens": job.max_tokens,
    }
    if job.engine != delta.ENGINE or job.context.get("judge"):
        payload["response_format"] = {"type": "json_object"}
    try:
        response = client.post(
            url,
            headers={"Authorization": "Bearer " + key},
            json=payload,
        )
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict):
            return row
        row["usage"] = usage_of(body)
        if job.engine == delta.ENGINE:
            row["cached_input_tokens"] = delta.cache_hit(body, row["usage"])
        row["model"] = body.get("model", model)
        row["status"] = "invalid_result"
        choice = body["choices"][0]
        if choice.get("finish_reason") not in (None, "stop"):
            return row
        content = choice["message"]["content"]
        if job.engine == delta.ENGINE:
            row.update(delta.decode(job, content))
        else:
            check = compact.validate if job.engine == compact.ENGINE else validate
            row.update(check(job, parse_json(content)))
        row["status"] = "ok"
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        RecursionError,
    ):
        # Never copy a provider body, gateway URL, key or stack trace into the report.
        pass
    return row


def with_outcome(sid, review):
    if review is None:
        return {"id": sid, "delta": None, "exclusion": "未提供独立验收记录"}
    cases = marginal(review)["cases"]
    case = next((x for x in cases if x["id"] == sid), None)
    if case is None:
        raise ValueError("Session ID missing from the review")
    return {**case, "synthetic": review.synthetic, "setup_id": review.setup_id}


def _offline_usage():
    return {
        "source": "local_no_inference",
        "scope": "this_worker_only",
        "original_tokens": None,
        "baseline_tokens": 0,
        "extraction_tokens": 0,
        "review_tokens": 0,
        "other_tokens": 0,
        "extra_tokens": 0,
        "overhead_pct": 0.0,
    }


def analyze(
    session,
    *,
    engine=local.ENGINE,
    run=False,
    budget_tokens=None,
    sample_pct=100,
    review: Review | None = None,
    _fluency_batch=None,
):
    """Call once for a completed, deduplicated, de-identified session. Returns JSON data."""
    if not 0 <= sample_pct <= 100 or (
        budget_tokens is not None and (type(budget_tokens) is not int or budget_tokens < 0)
    ):
        raise ValueError("Invalid sample rate or budget")
    if engine not in (local.ENGINE, fluency.ENGINE, "both", HVA, CF, compact.ENGINE, delta.ENGINE):
        raise ValueError("Unknown evaluator")
    offline = engine in (local.ENGINE, fluency.ENGINE)
    if offline:
        raw = session
        adapter = fluency if engine == fluency.ENGINE else local
        session, tools, change = adapter.unpack(raw)
    else:
        session = validate_dialogue(session)
    if not any(m["role"] == "user" and m["content"].strip() for m in session["messages"]):
        raise ValueError("The session has no user text")
    sid = session["id"]
    report = {
        "schema_version": "titl/signals/v1",
        "session_id": sid,
        "engine": engine,
        "review_required": True,
        "marginal": with_outcome(sid, review),
        "plan": None,
        "sample_pct": sample_pct,
        "status": "preview",
        "attempted_requests": 0,
        "evaluation_usage": None,
    }
    # Stable at task level across workers. IDs must be assigned upstream, not by the judge.
    bucket = int.from_bytes(hashlib.sha256(sid.encode()).digest()[:8], "big")
    if bucket >= (2**64) * sample_pct / 100:
        report["status"] = "not_sampled"
        return report
    if offline:
        # Do not even initialize a tokenizer: its vocabulary could require a download.
        report["plan"] = {
            "tokenizer": None,
            "original_tokens": None,
            "estimated_reservation": 0,
            "input_text_tokens": 0,
            "input_pct": 0.0,
            "engines": {engine: {"requests": 0, "version": adapter.VERSION}},
        }
        report[local.ENGINE] = local.scan(session, tools, change)
        if engine == fluency.ENGINE:
            episodes = fluency.gateway_episodes(session, raw)
            report["ai_fluency"] = fluency.summarize(episodes)
            if _fluency_batch is not None:
                _fluency_batch.extend(episodes)
        report["status"] = "ok"
        report["evaluation_usage"] = _offline_usage()
        return report
    if engine == delta.ENGINE:
        selected, report["plan"] = delta.prepare(session, budget_tokens)
        coverage = report["plan"]["engines"][engine]["coverage"]
        if not selected:
            report["status"] = "over_budget" if coverage["eligible_turns"] else "no_intervention"
        elif run:
            import httpx

            cfg = settings()
            report["requested_model"] = cfg[2]
            with httpx.Client(timeout=120, trust_env=False, follow_redirects=False) as client:
                return delta.evaluate(
                    report, session, selected, lambda job: request(client, cfg, job)
                )
        return report
    if engine == compact.ENGINE:
        job, estimate = compact.prepare(session, budget_tokens)
        report["plan"] = estimate
        report["overrun"] = None
        if job is None:
            report["status"] = "over_budget"
            return report
        work = [job]
    else:
        work = list(jobs(session, engine))
        estimate = report["plan"] = plan(session, work)
    if budget_tokens is not None and estimate["estimated_reservation"] > budget_tokens:
        report["status"] = "over_budget"
        return report
    if not run:
        return report

    import httpx

    cfg = settings()
    report["requested_model"] = cfg[2]
    rows = []
    with httpx.Client(timeout=120, trust_env=False, follow_redirects=False) as client:
        for job in work:
            row = request(client, cfg, job)
            rows.append(row)
            if job.engine in (CF, compact.ENGINE):
                report[job.engine] = row
            # Stop after transport/API failure; the next prefix may be even larger.
            if row["status"] == "request_failed":
                break
    report["attempted_requests"] = len(rows)
    attempts = list(rows)
    for job in work[len(rows) :]:
        rows.append(
            {
                "engine": job.engine,
                "message_id": job.context["target_message_id"],
                "status": "not_attempted",
                "usage": None,
            }
        )
    if engine in ("both", HVA):
        report[HVA] = summarize_hva([r for r in rows if r["engine"] == HVA])
    report["status"] = "ok" if all(r["status"] == "ok" for r in rows) else "incomplete"
    if all(r["usage"] is not None for r in attempts):
        total = sum(r["usage"]["total"] for r in attempts)
        if engine == compact.ENGINE:
            report["overrun"] = total > estimate["budget_tokens"]
        report["evaluation_usage"] = EvaluationUsage(
            source="measured",
            original_tokens=estimate["original_tokens"],
            baseline_tokens=0,
            extraction_tokens=total,
            review_tokens=0,
            other_tokens=0,
        ).summary()
    return report


def process_lines(lines, output, **options):
    """One output per nonempty input line. Deduplicate within this invocation only."""
    is_fluency = options.get("engine") == fluency.ENGINE
    offline = options.get("engine", local.ENGINE) == local.ENGINE or is_fluency
    if is_fluency:
        # Recompute one person's habits over unique, sampled tasks, never average levels.
        options["_fluency_batch"] = []
    is_delta = options.get("engine") == delta.ENGINE
    if options.get("run") and not offline:
        settings()
    counts = Counter()
    seen = {}
    attempted = original = measured = missing = overruns = reserved = planned = 0
    warm = fresh = unknown_cache = eligible = selected = resolved = 0
    suspended = False
    # A sparse independent sample must not drop other sessions. Index it only once.
    review = options.get("review")
    indexed = {t.id: t for t in review.tasks} if offline and review is not None else {}
    local_done = paired = observed = with_hits = 0
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            data = parse_json(line)
            sid = data["id"]
            if not isinstance(sid, str):
                raise ValueError("Invalid ID")
            digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()
            if sid in seen:
                status = "duplicate" if digest == seen[sid] else "id_conflict"
                row = {"session_id": sid, "status": status}
            elif suspended:
                row = {"session_id": sid, "status": "suspended"}
            else:
                if offline and review is not None:
                    single = (
                        review.model_copy(update={"tasks": [indexed[sid]]})
                        if sid in indexed
                        else None
                    )
                    row = analyze(data, **{**options, "review": single})
                else:
                    row = analyze(data, **options)
                seen[sid] = digest
        except (ValueError, KeyError, TypeError, RecursionError):
            # Invalid records can contain raw prompts or malformed identifiers.
            row = {"status": "invalid_input"}
        counts[row["status"]] += 1
        if is_delta and row.get("plan"):
            coverage = row["plan"]["engines"][delta.ENGINE]["coverage"]
            eligible += coverage["eligible_turns"]
            selected += len(coverage["selected_ids"])
            warm += row["plan"]["estimated_warm_tokens"]
            result = row.get(delta.ENGINE, {})
            resolved += result.get("resolved_turns", 0)
            # Do not pay for one cold prefix per session when the gateway lacks caching.
            suspended = result.get("stop_reason") in {
                "cache_miss",
                "cache_usage_unknown",
                "request_failed",
                "model_changed",
            } or bool(row.get("overrun"))
        if offline and row["status"] == "ok":
            local_done += 1
            with_hits += row[local.ENGINE]["observed_categories"] > 0
            paired += row["marginal"]["delta"] is not None
            observed += row[local.ENGINE]["observed_change"] is not None
        elif row["status"] in ("preview", "ok", "incomplete"):
            reserved += row["plan"]["estimated_reservation"]
            planned += row["plan"]["original_tokens"]
        if row.get("attempted_requests"):
            attempted += row["attempted_requests"]
            original += row["plan"]["original_tokens"]
            if row["evaluation_usage"] is None:
                missing += 1
            else:
                measured += row["evaluation_usage"]["extra_tokens"]
            overruns += row.get("overrun") is True
            if is_delta:
                amount = (row["evaluation_usage"] or {}).get("fresh_tokens")
                if amount is None:
                    unknown_cache += 1
                else:
                    fresh += amount
        print(
            json.dumps({"line": number, **row}, allow_nan=False, ensure_ascii=False),
            file=output,
            flush=True,
        )
    return {
        "status_counts": dict(counts),
        **(
            {
                "ai_fluency": fluency.summarize(
                    options["_fluency_batch"],
                    incomplete=bool(counts["invalid_input"] or counts["id_conflict"]),
                )
            }
            if is_fluency
            else {}
        ),
        "local_sessions": local_done,
        "imported_review_usage": review.evaluation_usage.summary()
        if review is not None and review.evaluation_usage is not None
        else None,
        "local_sessions_with_behavior_hits": with_hits,
        "local_sessions_with_paired_outcomes": paired,
        "local_sessions_with_observed_change": observed,
        "estimated_reservation": reserved,
        "original_tokens_planned": None if local_done else planned,
        "estimated_reservation_pct": round(100 * reserved / planned, 4) if planned else None,
        "attempted_requests": attempted,
        "original_tokens_attempted": original,
        "missing_usage_sessions": missing,
        "compact_overruns": 0 if is_delta else overruns,
        **(
            {
                "delta": {
                    "eligible_turns": eligible,
                    "selected_turns": selected,
                    "resolved_turns": resolved,
                    "estimated_warm_tokens": warm,
                    "missing_cache_sessions": unknown_cache,
                    "overruns": overruns,
                    "fresh_tokens": fresh if attempted and not unknown_cache else None,
                    "fresh_pct": round(100 * fresh / original, 4)
                    if original and not unknown_cache
                    else None,
                }
            }
            if is_delta
            else {}
        ),
        "measured_tokens": measured if (attempted or local_done) and not missing else None,
        "measured_overhead_pct": 0.0
        if local_done
        else (round(100 * measured / original, 4) if original and not missing else None),
        "needs_attention": bool(
            missing
            or overruns
            or counts["incomplete"]
            or counts["id_conflict"]
            or counts["invalid_input"]
        ),
    }


def delta_main():
    return main(default_engine=delta.ENGINE)


def fluency_main():
    return main(default_engine=fluency.ENGINE)


def main(default_engine=local.ENGINE):
    parser = argparse.ArgumentParser(description="TiTL Eval · 默认本地运行，模型评价需显式选择")
    parser.add_argument("session", type=Path, help="去标识会话 JSON，批量模式可用 - 读标准输入")
    parser.add_argument("--jsonl", action="store_true", help="每行一份会话，汇总输出至 stderr")
    parser.add_argument("--review", type=Path, help="可选的既有独立验收 JSON，按任务 ID 匹配")
    if default_engine == delta.ENGINE:
        parser.description = "TiTL Delta · 逐轮比较人的新增判断，默认只预检"
        parser.set_defaults(engine=default_engine)
    elif default_engine == fluency.ENGINE:
        parser.description = "TiTL AI Fluency · 每批仅含一人的记录，离线统计八项协作习惯"
        parser.add_argument(
            "--claude-code", action="store_true", help="读取一个原始 JSONL 文件或一个项目目录"
        )
        parser.set_defaults(engine=default_engine)
    else:
        parser.add_argument(
            "--engine",
            choices=[local.ENGINE, fluency.ENGINE, "both", HVA, CF, compact.ENGINE, delta.ENGINE],
            default=default_engine,
        )
    parser.add_argument(
        "--sample-pct", type=float, default=100, help="按任务 ID 稳定抽样，0 到 100"
    )
    parser.add_argument(
        "--budget-tokens",
        type=int,
        help="单任务额度，compact 与 delta 默认正文 5%%。delta 按总量减缓存命中核算",
    )
    parser.add_argument(
        "--run", action="store_true", help="仅对模型引擎发请求，local 和 ai-fluency 始终离线"
    )
    args = parser.parse_args()
    try:
        if getattr(args, "claude_code", False):
            if (
                args.jsonl
                or args.review
                or args.sample_pct != 100
                or (args.budget_tokens is not None and args.budget_tokens < 0)
            ):
                parser.error("--claude-code 只接受一份完整的本地记录或项目目录")
            native = {
                "schema_version": "titl/fluency/v1",
                "engine": fluency.ENGINE,
                "review_required": True,
                "attempted_requests": 0,
                "evaluation_usage": _offline_usage(),
                "ai_fluency": fluency.claude_report(args.session),
            }
            print(json.dumps(native, ensure_ascii=False, indent=2, allow_nan=False))
            return 0
        options = dict(
            engine=args.engine,
            run=args.run,
            budget_tokens=args.budget_tokens,
            sample_pct=args.sample_pct,
            review=Review.model_validate(read_json(args.review)) if args.review else None,
        )
        if args.jsonl:
            source = (
                nullcontext(sys.stdin)
                if str(args.session) == "-"
                else args.session.open(encoding="utf-8")
            )
            with source as lines:
                summary = process_lines(lines, sys.stdout, **options)
            print(json.dumps(summary, ensure_ascii=False), file=sys.stderr)
            return 2 if summary["needs_attention"] else 0
        result = analyze(read_json(args.session), **options)
    except ImportError:
        parser.error("请安装可选依赖 pip install '.[gateway]'")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 2 if result["status"] == "incomplete" or result.get("overrun") else 0


if __name__ == "__main__":
    raise SystemExit(main())
