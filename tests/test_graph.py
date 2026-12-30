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


def test_result_reference_must_target_a_transitive_dependency():
    from mimic.graph import validate_result_references

    workflow = make_workflow(
        [
            {"id": "source", "action": "echo"},
            {"id": "consumer", "action": "echo", "input": {"value": {"$ref": "source"}}},
        ]
    )
    with pytest.raises(WorkflowError, match="without depending"):
        validate_result_references(workflow)


def test_result_reference_accepts_transitive_dependency():
    from mimic.graph import validate_result_references

    workflow = make_workflow(
        [
            {"id": "source", "action": "echo"},
            {"id": "middle", "action": "echo", "depends_on": ["source"]},
            {
                "id": "consumer",
                "action": "echo",
                "depends_on": ["middle"],
                "input": {"value": {"$ref": "source.echo"}},
            },
        ]
    )
    validate_result_references(workflow)


def test_malformed_result_reference_is_rejected():
    from mimic.graph import validate_result_references

    workflow = make_workflow(
        [
            {"id": "source", "action": "echo"},
            {
                "id": "consumer",
                "action": "echo",
                "depends_on": ["source"],
                "input": {"value": {"$ref": "source..value"}},
            },
        ]
    )
    with pytest.raises(WorkflowError, match="invalid result reference"):
        validate_result_references(workflow)


def test_step_input_rejects_non_finite_numbers():
    with pytest.raises(ValueError, match="finite"):
        make_workflow([{"id": "step", "action": "echo", "input": {"value": float("nan")}}])


def test_step_input_rejects_excessive_nesting():
    value = "leaf"
    for _ in range(14):
        value = {"nested": value}
    with pytest.raises(ValueError, match="nesting depth"):
        make_workflow([{"id": "step", "action": "echo", "input": value}])


def test_step_input_rejects_oversized_payload():
    with pytest.raises(ValueError, match="32 KiB"):
        make_workflow([{"id": "step", "action": "echo", "input": {"data": "x" * 33000}}])


def test_workflow_rejects_oversized_aggregate_inputs():
    steps = [
        {"id": f"step-{index}", "action": "echo", "input": {"data": "x" * 30000}}
        for index in range(5)
    ]
    with pytest.raises(ValueError, match="128 KiB"):
        make_workflow(steps)


def test_step_input_accepts_normal_json_payloads():
    workflow = make_workflow(
        [
            {
                "id": "step",
                "action": "echo",
                "input": {
                    "customer": {"id": "C-104", "active": True},
                    "items": [1, 2, 3],
                },
            }
        ]
    )
    assert workflow.steps[0].input["customer"]["id"] == "C-104"


def test_step_input_rejects_excessive_value_count():
    with pytest.raises(ValueError, match="maximum number of values"):
        make_workflow(
            [
                {
                    "id": "step",
                    "action": "echo",
                    "input": {"values": list(range(5001))},
                }
            ]
        )


def test_step_input_size_limit_counts_utf8_bytes():
    with pytest.raises(ValueError, match="32 KiB"):
        make_workflow([{"id": "step", "action": "echo", "input": {"text": "é" * 17000}}])


def test_result_reference_supports_step_ids_containing_dots():
    from mimic.graph import validate_result_references
    from mimic.runtime import Runtime
    from mimic.store import Store

    received = []
    runtime = Runtime(Store(":memory:"))
    runtime.register_action("echo", lambda payload: {"value": payload})
    runtime.register_action("consume", lambda payload: received.append(payload) or {"ok": True})
    workflow = make_workflow(
        [
            {"id": "source.v1", "action": "echo", "input": {"answer": 42}},
            {
                "id": "consumer",
                "action": "consume",
                "depends_on": ["source.v1"],
                "input": {"answer": {"$ref": "source.v1.value.answer"}},
            },
        ]
    )

    assert validate_result_references(workflow) is None
    result = runtime.create_run(workflow, "execute")
    assert result["status"] == "completed"
    assert received == [{"answer": 42}]
