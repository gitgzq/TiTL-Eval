"""Small, strict input contract. One review covers one role and one frozen setup."""

import json
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from skillevaluator.tier3.case_ids import validate_case_ids

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Score = Annotated[float, Field(ge=0, le=1)]
Cost = Annotated[float, Field(ge=0, le=1e10)]
Weight = Annotated[int, Field(ge=0, le=100)]


def read_json(path: Path) -> dict:
    def no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"重复的 JSON 键 {key!r}")
            obj[key] = value
        return obj

    def invalid(token):
        raise ValueError(f"无效数值 {token}")

    out = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=no_duplicates, parse_constant=invalid
    )
    if not isinstance(out, dict):
        raise ValueError("输入必须是 JSON 对象")
    return out


class Record(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class Profile(Record):
    label: Text
    weights: list[Weight] = Field(min_length=3, max_length=3)
    reason: Text

    @model_validator(mode="after")
    def check_total(self) -> Self:
        if sum(self.weights) != 100:
            raise ValueError("三项权重之和必须为 100")
        return self


def profiles(path: Path | None = None) -> dict[str, Profile]:
    table = read_json(path or Path(__file__).with_name("profiles.json"))
    if not table or any(not key.strip() for key in table):
        raise ValueError("需要至少一个命名业务")
    return {name: Profile.model_validate(row) for name, row in table.items()}


class Setup(Record):
    model: Text
    tools: Text
    budget: Text
    skills: Text
    acceptance: Text


class Outcome(Record):
    # setup identifies the full frozen manifest, including evaluator and available tools.
    setup: Text
    materials: Text
    evidence: Text
    quality: Score
    tokens: int | None = Field(default=None, ge=0)
    minutes: Cost | None = None
    usd: Cost | None = None


class Task(Record):
    id: Text
    group: Text
    ai: Outcome | None = None
    ai_kind: Literal["independent_final", "draft", "replay"] | None = None
    team: Outcome | None = None


class Observation(Record):
    id: Text
    stage: Literal["work", "exercise", "interview"]
    dimension: Literal["mindset", "strategy", "building", "accountability"]
    level: int = Field(ge=1, le=4)
    evidence: Text
    reviewer: Text


class Pair(Record):
    id: Text
    group: Text
    should_trigger: bool
    activated: bool | None
    with_skill: Score | None
    without_skill: Score | None
    evidence: Text


class Asset(Record):
    name: Text
    version: Text
    origin: Text
    owner: Text
    reviewed_by: Text
    dataset_id: Text
    dataset_version: Text
    agent: Text
    agent_version: Text
    run_id: Text
    created_at: Text
    # One single-attempt pair per independent case. Do not flatten candidate retries.
    cases: list[Pair] = Field(default_factory=list, max_length=500)


class Reuse(Record):
    eligible: int = Field(ge=0)
    used: int = Field(ge=0)
    paired: int = Field(ge=0)
    saved_minutes: float | None = None
    maintenance_minutes: Cost | None = None
    rework_minutes: Cost | None = None
    extra_usd: float | None = None

    @model_validator(mode="after")
    def counts(self) -> Self:
        if not self.paired <= self.used <= self.eligible:
            raise ValueError("复用记录须满足 paired ≤ used ≤ eligible")
        return self


class Review(Record):
    schema_version: Literal["1"]
    synthetic: bool
    profile: Text
    setup_id: Text
    setup: Setup
    tasks: list[Task] = Field(default_factory=list)
    fluency: list[Observation] = Field(default_factory=list)
    asset: Asset | None = None
    reuse: Reuse | None = None

    @model_validator(mode="after")
    def distinct_evidence(self) -> Self:
        validate_case_ids([t.id for t in self.tasks])
        validate_case_ids(sorted({x.id for x in self.fluency}))
        observations = {(x.id.casefold(), x.dimension) for x in self.fluency}
        if len(observations) != len(self.fluency):
            raise ValueError("同一任务、同一维度只能记录一次审核结果")
        if self.reuse and not self.asset:
            raise ValueError("复用数据必须绑定资产版本")
        if self.asset:
            if self.asset.origin not in {t.id for t in self.tasks}:
                raise ValueError("资产须关联来源任务，允许该任务缺失对照")
            self.check_holdout([p.id for p in self.asset.cases])
            groups = [p.group.casefold() for p in self.asset.cases]
            if len(set(groups)) != len(groups) or set(groups) & {
                t.group.casefold() for t in self.tasks
            }:
                raise ValueError("留出任务的组不能重复，也不能与来源批次同组")
        return self

    def check_holdout(self, ids: list[str]) -> None:
        validate_case_ids(ids)
        training = {t.id.casefold() for t in self.tasks} | {o.id.casefold() for o in self.fluency}
        if training.intersection(i.casefold() for i in ids):
            raise ValueError("留出任务与当次验收或素养练习重叠")
