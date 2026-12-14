import pytest

from mimic.graph import WorkflowError, execution_order
from mimic.models import WorkflowDefinition


def make_workflow(steps):
    return WorkflowDefinition(name="graph-test", version="1", steps=steps)


def test_order_is_deterministic_and_respects_dependencies():
    workflow = make_workflow(
        [
            {"id": "z-last", "action": "echo", "depends_on": ["a-first"]},
            {"id": "b-independent", "action": "echo"},
            {"id": "a-first", "action": "echo"},
        ]
    )
    assert execution_order(workflow) == ["a-first", "b-independent", "z-last"]


def test_duplicate_step_ids_are_rejected():
    workflow = make_workflow(
        [
            {"id": "same", "action": "echo"},
            {"id": "same", "action": "echo"},
        ]
    )
    with pytest.raises(WorkflowError, match="unique"):
        execution_order(workflow)


def test_unknown_dependency_is_rejected():
    workflow = make_workflow(
        [
            {"id": "step", "action": "echo", "depends_on": ["missing"]},
        ]
    )
    with pytest.raises(WorkflowError, match="unknown step"):
        execution_order(workflow)


def test_self_dependency_is_rejected():
    workflow = make_workflow(
        [
            {"id": "step", "action": "echo", "depends_on": ["step"]},
        ]
    )
    with pytest.raises(WorkflowError, match="itself"):
        execution_order(workflow)


def test_dependency_cycle_is_rejected():
    workflow = make_workflow(
        [
            {"id": "alpha", "action": "echo", "depends_on": ["beta"]},
            {"id": "beta", "action": "echo", "depends_on": ["alpha"]},
        ]
    )
    with pytest.raises(WorkflowError, match="cycle"):
        execution_order(workflow)
