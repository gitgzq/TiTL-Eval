"""Small, strict input contract. One review covers one role and one frozen setup."""

import json
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
CaseID = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9_-])?$"
    ),
]
Score = Annotated[float, Field(ge=0, le=1)]
Cost = Annotated[float, Field(ge=0, le=1e10)]
Weight = Annotated[int, Field(ge=0, le=100)]


def read_json(path: Path) -> dict:
    return parse_json(path.read_text(encoding="utf-8"))


def parse_json(text: str) -> dict:
    def no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"重复的 JSON 键 {key!r}")
            obj[key] = value
        return obj

    def invalid(token):
        raise ValueError(f"无效数值 {token}")

    out = json.loads(text, object_pairs_hook=no_duplicates, parse_constant=invalid)
    if not isinstance(out, dict):
        raise ValueError("输入必须是 JSON 对象")
    return out


class Record(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class Profile(Record):
    label: Text
    weights: list[Weight] = Field(min_length=2, max_length=2)
    reason: Text

    @model_validator(mode="after")
    def check_total(self) -> Self:
        if sum(self.weights) != 100:
            raise ValueError("两项权重之和必须为 100")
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
    id: CaseID
    group: Text
    ai: Outcome | None = None
    ai_kind: Literal["independent_final", "draft", "replay"] | None = None
    team: Outcome | None = None


class Observation(Record):
    id: CaseID
    stage: Literal["work", "exercise", "interview"]
    dimension: Literal["mindset", "strategy", "building", "accountability"]
    level: int = Field(ge=1, le=4)
    evidence: Text
    reviewer: Text


# Each field is required when metering is enabled. Unknown usage is not zero.
Tokens = Annotated[int, Field(ge=0)]


class EvaluationUsage(Record):
    source: Literal["measured", "estimate"]
    original_tokens: int = Field(gt=0)
    baseline_tokens: Tokens
    extraction_tokens: Tokens
    review_tokens: Tokens
    other_tokens: Tokens

    def summary(self) -> dict:
        extra = (
            self.baseline_tokens + self.extraction_tokens + self.review_tokens + self.other_tokens
        )
        return {
            **self.model_dump(),
            "extra_tokens": extra,
            "overhead_pct": round(100 * extra / self.original_tokens, 6),
        }


class Review(Record):
    schema_version: Literal["1", "2"]
    synthetic: bool
    profile: Text
    setup_id: Text
    setup: Setup
    tasks: list[Task] = Field(default_factory=list)
    fluency: list[Observation] = Field(default_factory=list)
    evaluation_usage: EvaluationUsage | None = None

    @model_validator(mode="after")
    def distinct_evidence(self) -> Self:
        ids = [t.id.casefold() for t in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("任务 ID 不可重复或仅有大小写差异")
        spelling = {t.id.casefold(): t.id for t in self.tasks}
        for item in self.fluency:
            if spelling.setdefault(item.id.casefold(), item.id) != item.id:
                raise ValueError("观察 ID 大小写不一致")
        if len({(o.id, o.dimension) for o in self.fluency}) != len(self.fluency):
            raise ValueError("同一任务、同一维度只能记录一次审核结果")
        return self
