"""Two distinct paths: NVIDIA aggregation of existing checks or native Tier 3 output."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field

from .models import Record, Review, Score, Text, read_json

METRIC = "business_acceptance"


def contract(review: Review) -> dict:
    """NVIDIA external-metrics v1. No transcripts, people, prompts or documents exported."""
    asset = review.asset
    if not asset or not asset.cases:
        raise ValueError("没有可导出的留出对照")
    return {
        "schema_version": "1",
        "evaluation": {
            "dataset_id": asset.dataset_id,
            "dataset_version": asset.dataset_version,
            "skill_id": asset.name,
            "skill_version": asset.version,
            "agent": asset.agent,
            "agent_version": asset.agent_version,
            "model": review.setup.model,
            "environment": review.setup_id,
        },
        "provenance": {
            "producer": "titl-eval-synthetic" if review.synthetic else "titl-eval",
            "run_id": asset.run_id,
            "created_at": asset.created_at,
        },
        "metric_definitions": {
            METRIC: {
                "version": review.setup.acceptance,
                "unit": "fraction",
                "direction": "higher_is_better",
                "aggregation": "mean",
            }
        },
        "observations": [
            {
                "case_id": case.id,
                "attempt": 1,
                "arm": arm,
                "custom_metrics": {METRIC: getattr(case, arm)},
            }
            for case in asset.cases
            for arm in ("with_skill", "without_skill")
        ],
    }


def external(review: Review) -> dict:
    """Use the same loader and summarizer as NVIDIA's tier3 import-metrics."""
    import json

    from skillevaluator.tier3.external_metrics import (
        load_external_metrics,
        summarize_external_metrics,
    )
    from skillevaluator.tier3.harbor.stats import paired_case_bootstrap

    with TemporaryDirectory() as tmp:
        payload = Path(tmp) / "checks.json"
        payload.write_text(
            json.dumps(contract(review), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        parsed, digest = load_external_metrics(payload)
        summary = summarize_external_metrics(parsed, digest)
    measured = summary["custom_lift"][METRIC]
    cases = review.asset.cases
    positive = [p for p in cases if p.should_trigger]
    complete = [p for p in cases if p.with_skill is not None and p.without_skill is not None]
    triggered = [p for p in positive if p.activated is True]
    declines = [p.id for p in complete if p.with_skill < p.without_skill]
    missed = [p.id for p in positive if p.activated is False]
    false_positives = [p.id for p in cases if not p.should_trigger and p.activated is True]
    reasons = []
    if not positive:
        reasons.append("没有应触发的案例")
    elif not triggered:
        reasons.append(
            "触发证据不足" if any(p.activated is None for p in positive) else "正例均未触发"
        )
    if measured["paired_cases"] != len(cases):
        reasons.append("配对验收不完整")
    ci = paired_case_bootstrap(
        {p.id: p.with_skill for p in complete}, {p.id: p.without_skill for p in complete}
    )
    return {
        "mode": "external_custom_metrics",
        "executed_by_skillevaluator": summary["executed_by_skillevaluator"],
        "source_sha256": digest,
        "run_id": review.asset.run_id,
        "metric": METRIC,
        "delta": None if reasons else measured["delta"],
        "reasons": reasons,
        "diagnostic": measured,
        "paired_cases": measured["paired_cases"],
        "planned_cases": len(cases),
        "activated": len(triggered),
        "positives": len(positive),
        "unknown_activation": sum(p.activated is None for p in cases),
        "negative_controls": len(cases) - len(positive),
        "missed": missed,
        "unexpected_activation": false_positives,
        "regressions": declines,
        "uncertainty": ci if not reasons else None,
    }


# A scoped projection of SkillEvaluator 1.5.0's run-level result.json. Never deserialize
# supplied paths, execute commands from the file, or estimate absent lift from arm scores.
class Native(Record):
    model_config = {**Record.model_config, "extra": "ignore"}


class Arm(Native):
    execution_status: Text
    expected_cases: int = Field(ge=0)
    scored_cases: int = Field(ge=0)


class Lift(Native):
    with_skill: Score
    without_skill: Score
    delta: float = Field(ge=-1, le=1)


class Activation(Native):
    status: Text
    positive_trials: int = Field(ge=0)
    activated_trials: int = Field(ge=0)


class Agent(Native):
    model: Text
    execution_status: Text
    conditions: dict[str, Arm]
    skill_activation: Activation
    lift: dict
    score_policy_with_skill: Text | None = None
    score_policy_without_skill: Text | None = None


class Result(Native):
    run_id: Text
    evaluator_version: Text
    execution_status: Text
    expected_case_ids: list[Text] = Field(min_length=1)
    skill_name: Text
    dataset_digest: Text
    baseline: dict
    agents: dict[str, dict]
    partial: bool


def native(review: Review, path: Path) -> dict:
    if not review.asset:
        raise ValueError("导入 Tier 3 需要资产身份信息")
    if review.asset.cases:
        raise ValueError("单批次只可选一种资产证据，导入 Tier 3 时请移除 asset.cases")
    info = Result.model_validate(read_json(path))
    asset = review.asset
    agent = asset.agent
    if info.evaluator_version != "1.5.0":
        raise ValueError("当前只核对过 SkillEvaluator 1.5.0 的运行级 result.json")
    if asset.name != info.skill_name or asset.run_id != info.run_id or agent not in info.agents:
        raise ValueError("Tier 3 的技能、运行或代理与声明不符")
    if info.dataset_digest != asset.dataset_version:
        raise ValueError("请将 dataset_version 固定为该次评测的 dataset_digest")
    review.check_holdout(info.expected_case_ids)
    row = Agent.model_validate(info.agents[agent])
    if row.model != review.setup.model:
        raise ValueError("Tier 3 模型与验收配置不符")
    n = len(info.expected_case_ids)
    reasons = []
    if info.partial or info.execution_status != "succeeded" or row.execution_status != "succeeded":
        reasons.append("原生评测未完成")
    baseline = info.baseline.get("mode")
    if baseline not in ("fresh", "reused"):
        reasons.append("缺少有效的无技能对照")
    for name in ("with_skill", "without_skill"):
        arm = row.conditions.get(name)
        if (
            not arm
            or arm.execution_status != "succeeded"
            or arm.expected_cases != n
            or arm.scored_cases != n
        ):
            reasons.append(f"{name} 未完整评分")
    if (
        not row.score_policy_with_skill
        or row.score_policy_with_skill != row.score_policy_without_skill
    ):
        reasons.append("两组评分策略缺失或不同")
    activation = row.skill_activation
    if (
        activation.status != "activated"
        or not 0 < activation.activated_trials <= activation.positive_trials
    ):
        reasons.append("没有确认的正例触发")
    overall = row.lift.get("overall")
    delta = None
    if overall is None:
        reasons.append("报告没有提供可用的整体 Skill Lift")
    else:
        observed = Lift.model_validate(overall)
        if abs(observed.with_skill - observed.without_skill - observed.delta) > 0.00021:
            raise ValueError("原生配对分值与 delta 不一致")
        delta = observed.delta
    return {
        "mode": "native_tier3",
        "metric": "overall",
        "source_sha256": sha256(path.read_bytes()).hexdigest(),
        "run_id": info.run_id,
        "baseline": baseline,
        "evaluator_version": info.evaluator_version,
        "delta": None if reasons else delta,
        "reasons": reasons,
        "planned_cases": n,
        "activated": activation.activated_trials,
        "positives": activation.positive_trials,
        "judge_exclusions": bool(row.lift.get("judge_mixed_cases")),
    }
