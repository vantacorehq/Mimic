from __future__ import annotations

import json
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


MAX_STEP_INPUT_BYTES = 32 * 1024
MAX_WORKFLOW_INPUT_BYTES = 128 * 1024
MAX_INPUT_DEPTH = 12
MAX_INPUT_NODES = 5000


def _validate_json_value(value: Any) -> None:
    stack = [(value, 0)]
    visited = 0
    while stack:
        current, depth = stack.pop()
        visited += 1
        if visited > MAX_INPUT_NODES:
            raise ValueError("step input exceeds the maximum number of values")
        if depth > MAX_INPUT_DEPTH:
            raise ValueError("step input exceeds the maximum nesting depth")
        if current is None or isinstance(current, (str, bool, int)):
            continue
        if isinstance(current, float):
            if not math.isfinite(current):
                raise ValueError("step input numbers must be finite")
            continue
        if isinstance(current, list):
            if visited + len(current) > MAX_INPUT_NODES:
                raise ValueError("step input exceeds the maximum number of values")
            stack.extend((item, depth + 1) for item in current)
            continue
        if isinstance(current, dict):
            if visited + len(current) > MAX_INPUT_NODES:
                raise ValueError("step input exceeds the maximum number of values")
            for key, item in current.items():
                if not isinstance(key, str) or len(key) > 128:
                    raise ValueError("step input object keys must be strings up to 128 characters")
                stack.append((item, depth + 1))
            continue
        raise ValueError("step input must contain only JSON values")


class StepDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    action: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]*$")
    depends_on: list[str] = Field(default_factory=list, max_length=250)
    input: dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = False

    @field_validator("input")
    @classmethod
    def bounded_json_input(cls, value: dict[str, Any]) -> dict[str, Any]:
        _validate_json_value(value)
        try:
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("step input must be valid JSON") from exc
        if len(encoded) > MAX_STEP_INPUT_BYTES:
            raise ValueError("step input exceeds 32 KiB")
        return value

    @field_validator("depends_on")
    @classmethod
    def unique_dependencies(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("dependency list contains duplicates")
        return value


class WorkflowDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=40)
    steps: list[StepDefinition] = Field(min_length=1, max_length=250)

    @field_validator("steps")
    @classmethod
    def bounded_total_input(cls, value: list[StepDefinition]) -> list[StepDefinition]:
        total = sum(
            len(json.dumps(step.input, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            for step in value
        )
        if total > MAX_WORKFLOW_INPUT_BYTES:
            raise ValueError("workflow inputs exceed 128 KiB in total")
        return value


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow: WorkflowDefinition
    mode: Literal["simulate", "execute"] = "simulate"


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=80)
    approved_by: str = Field(min_length=1, max_length=120)


class RetryStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=8, max_length=1000)
    confirmed_no_effect: bool
