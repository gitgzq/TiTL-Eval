"""Bind HVA and CodeFluent to a single task trace, independent of the HTTP transport."""

import hashlib
import json
from dataclasses import dataclass, field
from functools import cache
from html import escape
from importlib.resources import files

from . import codefluent_core as cf
from . import hva_core as hva

HVA = "hva"
CF = "codefluent"
SOURCES = {
    HVA: ("c377c2b05b5443bfa6a1f302c2c0085951906e62", "hva-evaluator.yaml"),
    CF: ("3bf1bba6ceb730361d0c0dd1bbdf454edfeaba67", "codefluent-v2.1.md"),
}


@dataclass(repr=False)
class Job:
    engine: str
    messages: list[dict]
    max_tokens: int
    context: dict = field(default_factory=dict)


@cache
def template(engine):
    return files("titl_eval").joinpath(SOURCES[engine][1]).read_text(encoding="utf-8")


def provenance(engine):
    return {
        "commit": SOURCES[engine][0],
        "template_sha256": hashlib.sha256(template(engine).encode()).hexdigest(),
    }


@cache
def hva_template():
    import yaml

    ev = yaml.safe_load(template(HVA))["evaluators"][0]
    system = ev["system_template"]
    for clause in ev["clauses"]:
        system = system.replace("{{clause:" + clause["id"] + "}}", clause["text"])
    label = ev["inputs"][0]["label"]
    return system, "【待评材料】\n\n【" + label + " / Metadata】\n"


def hva_jobs(data):
    # This is the metadata consumed by the HVA evaluator. Do not include future interventions.
    system, prefix = hva_template()
    messages = data["messages"]
    positions = [i for i, m in enumerate(messages) if m["role"] == "user"]
    for pos, end in zip(positions, [*positions[1:], len(messages)], strict=True):
        ctx = {
            "session_id": data["id"],
            "target_message_id": messages[pos]["id"],
            "history": messages[:pos],
            "human_message": messages[pos],
            "followup": messages[pos + 1 : end],
        }
        yield Job(
            HVA,
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prefix + json.dumps(ctx, ensure_ascii=False)},
            ],
            1024,
            ctx,
        )


def cf_job(data):
    prompts = [m for m in data["messages"] if m["role"] == "user"]
    selected = prompts[:20]
    tagged = "\n\n".join(
        f'<user_prompt index="{i}">{escape(m["content"][:2000], quote=False)}</user_prompt>'
        for i, m in enumerate(selected, 1)
    )
    # A generic gateway has no Claude Code workspace settings or reliable IDE telemetry.
    prompt = template(CF)
    for key in ("USED_PLAN_MODE", "THINKING_COUNT", "TOOLS_USED", "COMMANDS_USED"):
        prompt = prompt.replace("{{" + key + "}}", "unknown")
    prompt = prompt.replace("{{PROMPTS}}", tagged)
    coverage = {
        "session_id": data["id"],
        "user_turns": len(prompts),
        "included_ids": [m["id"] for m in selected],
        "omitted_turns": len(prompts) - len(selected),
        "shortened_ids": [m["id"] for m in selected if len(m["content"]) > 2000],
    }
    return Job(CF, [{"role": "user", "content": prompt}], 1024, coverage)


def jobs(data, engine):
    """Build requests only for validated, sampled sessions."""
    if engine in ("both", CF):
        yield cf_job(data)
    if engine in ("both", HVA):
        yield from hva_jobs(data)


def validate(job, raw):
    if not isinstance(raw, dict):
        raise ValueError("Expected an object")
    ctx = job.context
    if job.engine == HVA:
        analysis = hva.validate_analysis(raw["analysis"], ctx, raw["score"])
        return {"present": bool(raw["score"]), "analysis": analysis}
    flags = raw["fluency_behaviors"]
    # Never let the upstream defaults turn a missing behavior or score into zero.
    if (
        not isinstance(flags, dict)
        or set(flags) != set(cf.BEHAVIORS)
        or any(type(value) is not bool for value in flags.values())
        or type(raw["overall_score"]) not in (int, float)
        or not 0 <= raw["overall_score"] <= 100
    ):
        raise ValueError("Invalid behavioral assessment")
    result = cf.validate_score_result(raw, ctx["session_id"], len(ctx["included_ids"]))
    cf.compute_aggregate([result])  # Adds effective_score. No workspace credits.
    result["behaviors_observed"] = sum(flags.values())
    return result


def summarize_hva(rows):
    valid = [r for r in rows if r["status"] == "ok"]
    return {
        "requested_turns": len(rows),
        "resolved_turns": len(valid),
        "unresolved_turns": len(rows) - len(valid),
        "turns_with_contribution": sum(r["present"] for r in valid) if valid else None,
        "category_occurrences": {
            k: sum(c["category"] == k for r in valid for c in r["analysis"]["contributions"])
            for k in hva.CATEGORIES
        }
        if valid
        else None,
        "turns": rows,
    }
