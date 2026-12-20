from __future__ import annotations

import heapq
from collections import defaultdict
from typing import Any

from mimic.models import WorkflowDefinition


class WorkflowError(ValueError):
    """Raised when a workflow graph is invalid."""


def execution_order(workflow: WorkflowDefinition) -> list[str]:
    steps = {step.id: step for step in workflow.steps}
    if len(steps) != len(workflow.steps):
        raise WorkflowError("step IDs must be unique")

    indegree = {step_id: 0 for step_id in steps}
    outgoing: dict[str, list[str]] = defaultdict(list)

    for step in workflow.steps:
        for dependency in step.depends_on:
            if dependency not in steps:
                raise WorkflowError(f"step {step.id!r} depends on unknown step {dependency!r}")
            if dependency == step.id:
                raise WorkflowError(f"step {step.id!r} cannot depend on itself")
            indegree[step.id] += 1
            outgoing[dependency].append(step.id)

    ready = [step.id for step in workflow.steps if indegree[step.id] == 0]
    heapq.heapify(ready)
    ordered: list[str] = []

    while ready:
        current = heapq.heappop(ready)
        ordered.append(current)
        for child in sorted(outgoing[current]):
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, child)

    if len(ordered) != len(steps):
        raise WorkflowError("workflow contains a dependency cycle")
    return ordered


def _references(value: Any, step_ids: set[str]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(value, dict):
        if "$ref" in value:
            if len(value) != 1 or not isinstance(value["$ref"], str):
                raise WorkflowError(
                    "a result reference must be an object containing only a string $ref"
                )
            reference = value["$ref"]
            matches = [
                step_id
                for step_id in step_ids
                if reference == step_id or reference.startswith(step_id + ".")
            ]
            if not matches:
                raise WorkflowError(f"invalid result reference: {reference!r}")
            source = max(matches, key=len)
            path = reference[len(source) + 1 :] if reference != source else ""
            if path and any(not part for part in path.split(".")):
                raise WorkflowError(f"invalid result reference: {reference!r}")
            found.append((source, path))
        else:
            for item in value.values():
                found.extend(_references(item, step_ids))
    elif isinstance(value, list):
        for item in value:
            found.extend(_references(item, step_ids))
    return found


def validate_result_references(workflow: WorkflowDefinition) -> None:
    """Require every $ref to target a transitive dependency of the consuming step."""
    steps = {step.id: step for step in workflow.steps}
    order = execution_order(workflow)
    ancestors: dict[str, set[str]] = {}

    for step_id in order:
        step = steps[step_id]
        allowed = set(step.depends_on)
        for dependency in step.depends_on:
            allowed.update(ancestors[dependency])
        ancestors[step_id] = allowed

        for source, _path in _references(step.input, set(steps)):
            if source not in allowed:
                raise WorkflowError(
                    f"step {step_id!r} references {source!r} without depending on it"
                )
