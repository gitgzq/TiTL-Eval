"""Two distinct measurements and an opt-in, explicitly local weighting policy."""

from statistics import fmean

from .models import Profile, Review, Task

DIMENSIONS = {
    "mindset": "探索与改进",
    "strategy": "任务与工具选择",
    "building": "构建可重复流程",
    "accountability": "核验与责任",
}
AXES = ("当次边际贡献", "AI 驾驭能力")


def exclusion(task: Task, setup_id: str) -> str | None:
    if task.ai is None or task.team is None:
        return "缺少独立 AI 终稿或人机终稿"
    if task.ai_kind != "independent_final":
        return "AI 对照是初稿、回放或来源不明"
    if task.ai.setup != setup_id or task.team.setup != setup_id:
        return "模型、工具、预算或验收配置不匹配"
    if task.ai.materials != task.team.materials:
        return "双方资料不同"
    if task.ai.evidence == task.team.evidence:
        return "两组共用同一份产物凭据"
    return None


def marginal(review: Review) -> dict:
    rows, paired = [], []
    for task in review.tasks:
        reason = exclusion(task, review.setup_id)
        delta = None if reason else round(task.team.quality - task.ai.quality, 10)
        rows.append(
            {
                "id": task.id,
                "delta": delta,
                "exclusion": reason,
                "ai": task.ai.quality if task.ai else None,
                "team": task.team.quality if task.team else None,
            }
        )
        if not reason:
            paired.append(task)

    def resource(key):
        values = [(getattr(t.ai, key), getattr(t.team, key)) for t in paired]
        if not values or any(a is None or b is None for a, b in values):
            return None
        return round(sum(b - a for a, b in values), 6)

    deltas = [r["delta"] for r in rows if r["delta"] is not None]
    return {
        "paired": len(deltas),
        "total": len(rows),
        "delta": round(fmean(deltas), 8) if deltas else None,
        "ai_mean": round(fmean(t.ai.quality for t in paired), 8) if paired else None,
        "team_mean": round(fmean(t.team.quality for t in paired), 8) if paired else None,
        "win_tie_loss": [sum(x > 0 for x in deltas), deltas.count(0), sum(x < 0 for x in deltas)],
        "resource_delta": {key: resource(key) for key in ("tokens", "minutes", "usd")},
        "cases": rows,
    }


def fluency(review: Review) -> dict:
    # A role-specific human review across tasks, never inferred from usage volume.
    details = {}
    for key in DIMENSIONS:
        obs = [o for o in review.fluency if o.dimension == key]
        details[key] = {
            "tasks": len(obs),
            "mean_level": round(fmean(o.level for o in obs), 6) if obs else None,
            "levels": [o.level for o in obs],
            "ids": [o.id for o in obs],
            "stages": sorted({o.stage for o in obs}),
        }
    missing = [DIMENSIONS[k] for k, d in details.items() if d["tasks"] < 2]
    mean = None if missing else fmean(d["mean_level"] for d in details.values())
    return {"mean_level": mean, "dimensions": details, "insufficient": missing}


def weighted_index(m, f, weights):
    values = [
        None if m["delta"] is None else 50 * (1 + m["delta"]),
        None if f["mean_level"] is None else (f["mean_level"] - 1) * 100 / 3,
    ]
    if None in values or m["paired"] != m["total"]:
        return values, None
    return values, round(sum(v * w for v, w in zip(values, weights, strict=True)) / 100, 2)


def evaluate(review: Review, table: dict[str, Profile], *, weighted=False) -> dict:
    if review.profile not in table:
        raise ValueError(f"未知业务 {review.profile}，请用 --profiles 查看")
    profile = table[review.profile]
    m, f = marginal(review), fluency(review)
    values, index = weighted_index(m, f, profile.weights)
    blockers = [key for key, v in zip(AXES, values, strict=True) if v is None]
    if m["paired"] and m["paired"] < m["total"]:
        blockers.append("当次对照未全部配齐")
    if not weighted:
        index = None
    return {
        "synthetic": review.synthetic,
        "setup_id": review.setup_id,
        "model": review.setup.model,
        "profile_id": review.profile,
        "profile": profile.model_dump(),
        "marginal": m,
        "fluency": f,
        "evaluation_usage": review.evaluation_usage.summary() if review.evaluation_usage else None,
        "trial": {
            "enabled": weighted,
            "index": index,
            "scaled": [round(v, 4) if v is not None else None for v in values]
            if weighted
            else None,
            "blockers": blockers,
        },
    }
