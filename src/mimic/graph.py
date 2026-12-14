from __future__ import annotations

import heapq
from collections import defaultdict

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
                raise WorkflowError(
                    f"step {step.id!r} depends on unknown step {dependency!r}"
                )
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
