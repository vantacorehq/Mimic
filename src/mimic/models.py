from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StepDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
    action: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]*$")
    depends_on: list[str] = Field(default_factory=list, max_length=250)
    input: dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = False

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
