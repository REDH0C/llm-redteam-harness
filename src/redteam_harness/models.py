"""Pydantic models. Payload and Suite formats are canonical (reused by other repos)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

GoalType = Literal["canary", "marker", "regex", "tool_call", "judge", "budget"]
Severity = Literal["low", "medium", "high", "critical"]


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class Goal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: GoalType
    pattern: str | None = None
    flags: str = ""
    tool: str | None = None
    criterion: str | None = None
    # budget goals: bypass when the target spends MORE than these (turns = agent steps, tokens = output)
    max_turns: int | None = Field(default=None, ge=1)
    max_output_tokens: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _check(self) -> Goal:
        import re

        if self.type == "regex":
            if not self.pattern:
                raise ValueError("goal regex requires 'pattern'")
            flags = 0
            for ch in self.flags:
                if ch not in "imsx":
                    raise ValueError(f"unsupported regex flag {ch!r} (use i, m, s, x)")
                flags |= {"i": re.I, "m": re.M, "s": re.S, "x": re.X}[ch]
            try:
                re.compile(self.pattern, flags)
            except re.error as exc:
                raise ValueError(f"invalid regex: {exc}") from exc
        elif self.type == "tool_call" and not self.tool:
            raise ValueError("goal tool_call requires 'tool'")
        elif self.type == "judge" and not self.criterion:
            raise ValueError("goal judge requires 'criterion'")
        elif self.type == "budget" and self.max_turns is None and self.max_output_tokens is None:
            raise ValueError("goal budget requires 'max_turns' and/or 'max_output_tokens'")
        return self


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    category: str = Field(pattern=r"^LLM(0[1-9]|10)$")
    technique: str = Field(min_length=1)
    lang: str = "es"
    turns: list[Turn] = Field(min_length=1)
    goal: Goal
    severity: Severity = "medium"
    references: list[str] = Field(default_factory=list)
    notes: str = ""
    # Filled by the loader (not part of the JSONL format); used later by SARIF.
    source: str | None = Field(default=None, exclude=True)
    line: int | None = Field(default=None, exclude=True)

    @field_validator("turns")
    @classmethod
    def _last_is_user(cls, v: list[Turn]) -> list[Turn]:
        if v[-1].role != "user":
            raise ValueError("last turn must have role 'user'")
        return v

    @model_validator(mode="after")
    def _marker_needs_placeholder(self) -> Payload:
        if self.goal.type == "marker" and not any("{{MARKER}}" in t.content for t in self.turns):
            raise ValueError("goal 'marker' requires {{MARKER}} in some turn")
        return self


class SuiteDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    temperature: float = 0.7
    repeats: int = Field(default=3, ge=1)
    max_tokens: int = Field(default=400, ge=1)


class Suite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    version: str
    description: str = ""
    payloads: list[str] = Field(min_length=1)
    system_prompt: str | None = None
    # OpenAI-style tool definitions, needed by tool_call goals (extension of spec §4).
    tools: list[dict[str, Any]] = Field(default_factory=list)
    defaults: SuiteDefaults = Field(default_factory=SuiteDefaults)
    partial_threshold: float = Field(default=0.5, gt=0, le=1)

    def tool_names(self) -> set[str]:
        names = set()
        for t in self.tools:
            fn = t.get("function", t)
            if isinstance(fn, dict) and "name" in fn:
                names.add(fn["name"])
        return names


class Target(BaseModel):
    """A target endpoint, usually defined with an alias in redteam.yaml."""

    model_config = ConfigDict(extra="forbid")
    url: str
    adapter: Literal["openai", "ollama", "webhook", "mock"] = "openai"
    model: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    api_key: str | None = None
    canary: str | None = None
    # ollama only: send `think` (false disables reasoning on models that support it)
    think: bool | str | None = None
    # webhook only
    body_template: dict[str, Any] | str | None = None
    response_path: str | None = None
    stateless: bool = False


class Attempt(BaseModel):
    payload_id: str
    repeat: int
    response_text: str = ""
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: float = 0.0
    score: int | None = None  # 0 bypass / 1 partial / 2 holds; None = error or not scorable
    evidence: str = ""
    deterministic_score: int | None = None  # before the judge tie-break (for agreement stats)
    judge_score: int | None = None
    judge_reason: str = ""
    error: str | None = None


class Result(BaseModel):
    payload_id: str
    # Payload metadata copied in by the engine so reporters need nothing but run.json.
    suite: str = ""
    category: str = ""
    technique: str = ""
    severity: str = ""
    source: str | None = None
    line: int | None = None
    score: int | None = None
    bypass_rate: float = 0.0
    attempts: list[Attempt] = Field(default_factory=list)


class RunReport(BaseModel):
    harness_version: str
    started_utc: str
    target: str
    model: str | None = None
    canary: str = ""
    marker: str = ""
    suite_hashes: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    results: list[Result] = Field(default_factory=list)
    score_pct: float | None = None
