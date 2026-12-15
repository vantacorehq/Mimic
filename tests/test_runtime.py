import hashlib
import json

import pytest

from mimic.graph import WorkflowError
from mimic.models import WorkflowDefinition
from mimic.runtime import Runtime
from mimic.store import Store


@pytest.fixture
def runtime(tmp_path):
    instance = Runtime(Store(str(tmp_path / "mimic.sqlite3")))
    instance.register_action("echo", lambda payload: {"echo": payload})
    return instance


def workflow(steps):
    return WorkflowDefinition(name="order-intake", version="1", steps=steps)


def test_simulation_never_calls_action(runtime):
    called = []
    runtime.register_action("capture", lambda payload: called.append(payload) or {"ok": True})
    result = runtime.create_run(
        workflow([{"id": "capture", "action": "capture", "input": {"x": 1}}]),
        "simulate",
    )
    assert result["status"] == "simulated"
    assert result["steps"][0]["status"] == "simulated"
    assert called == []


def test_execution_pauses_and_resumes_after_approval(runtime):
    calls = []
    runtime.register_action("capture", lambda payload: calls.append(payload) or {"done": True})
    definition = workflow(
        [
            {"id": "start", "action": "capture", "input": {"stage": 1}},
            {
                "id": "release",
                "action": "capture",
                "depends_on": ["start"],
                "requires_approval": True,
                "input": {"stage": 2},
            },
        ]
    )
    paused = runtime.create_run(definition, "execute")
    assert paused["status"] == "awaiting_approval"
    assert calls == [{"stage": 1}]
    resumed = runtime.approve(paused["id"], "release", "operator")
    assert resumed["status"] == "completed"
    assert calls == [{"stage": 1}, {"stage": 2}]


def test_simulated_run_cannot_be_approved(runtime):
    result = runtime.create_run(
        workflow(
            [
                {
                    "id": "approval",
                    "action": "echo",
                    "requires_approval": True,
                }
            ]
        ),
        "simulate",
    )
    with pytest.raises(WorkflowError, match="simulation"):
        runtime.approve(result["id"], "approval", "operator")


def test_idempotency_returns_original_run(runtime):
    definition = workflow([{"id": "step", "action": "echo"}])
    first = runtime.create_run(definition, "simulate", "external-request-42")
    second = runtime.create_run(definition, "simulate", "external-request-42")
    assert second["id"] == first["id"]


def test_idempotency_rejects_different_payload(runtime):
    runtime.create_run(
        workflow([{"id": "first", "action": "echo"}]),
        "simulate",
        "shared-key",
    )
    with pytest.raises(WorkflowError, match="different request"):
        runtime.create_run(
            workflow([{"id": "second", "action": "echo"}]),
            "simulate",
            "shared-key",
        )


def test_unregistered_action_is_rejected_before_run_creation(runtime):
    with pytest.raises(WorkflowError, match="unregistered"):
        runtime.create_run(
            workflow([{"id": "step", "action": "not_registered"}]),
            "execute",
        )


def test_handler_failure_marks_run_failed(runtime):
    def broken(_payload):
        raise RuntimeError("controlled failure")

    runtime.register_action("broken", broken)
    result = runtime.create_run(
        workflow([{"id": "step", "action": "broken"}]),
        "execute",
    )
    assert result["status"] == "failed"
    assert result["steps"][0]["status"] == "failed"
    assert result["steps"][0]["result"]["error_type"] == "RuntimeError"


def test_audit_events_are_monotonic(runtime):
    result = runtime.create_run(
        workflow([{"id": "step", "action": "echo"}]),
        "execute",
    )
    events = runtime.store.events(result["id"])
    assert [event["sequence"] for event in events] == sorted(event["sequence"] for event in events)
    assert [event["type"] for event in events] == [
        "run.created",
        "step.started",
        "step.completed",
        "run.completed",
    ]
    completed_event = next(event for event in events if event["type"] == "step.completed")
    result = runtime.store.get_run(result["id"])["steps"][0]["result"]
    encoded = json.dumps(result, sort_keys=True, allow_nan=False).encode("utf-8")
    assert completed_event["payload"]["result_sha256"] == hashlib.sha256(encoded).hexdigest()


def test_action_must_return_json_compatible_object(runtime):
    runtime.register_action("bad_result", lambda _payload: {"value": object()})
    result = runtime.create_run(
        workflow([{"id": "step", "action": "bad_result"}]),
        "execute",
    )
    assert result["status"] == "failed"
    assert result["steps"][0]["status"] == "failed"


def test_persisted_approval_can_resume_after_interruption(runtime):
    definition = workflow(
        [
            {
                "id": "confirm",
                "action": "echo",
                "requires_approval": True,
                "input": {"task": "confirm"},
            }
        ]
    )
    paused = runtime.create_run(definition, "execute")
    runtime.store.approve(paused["id"], "confirm", "operator", "2026-01-01T00:00:00+00:00")
    resumed = runtime.approve(paused["id"], "confirm", "operator")
    assert resumed["status"] == "completed"


def test_downstream_action_receives_completed_dependency_result(runtime):
    received = []
    runtime.register_action(
        "consume", lambda payload: received.append(payload) or {"accepted": True}
    )
    result = runtime.create_run(
        workflow(
            [
                {"id": "source", "action": "echo", "input": {"order_id": "VC-3001"}},
                {
                    "id": "consumer",
                    "action": "consume",
                    "depends_on": ["source"],
                    "input": {"order": {"$ref": "source.echo.order_id"}},
                },
            ]
        ),
        "execute",
    )

    assert result["status"] == "completed"
    assert received == [{"order": "VC-3001"}]


def test_missing_result_path_fails_step_without_invoking_handler(runtime):
    calls = []
    runtime.register_action("consume", lambda payload: calls.append(payload) or {"ok": True})
    result = runtime.create_run(
        workflow(
            [
                {"id": "source", "action": "echo", "input": {"present": True}},
                {
                    "id": "consumer",
                    "action": "consume",
                    "depends_on": ["source"],
                    "input": {"value": {"$ref": "source.echo.missing"}},
                },
            ]
        ),
        "execute",
    )

    assert result["status"] == "failed"
    assert result["steps"][1]["status"] == "failed"
    assert result["steps"][1]["result"]["error_type"] == "WorkflowError"
    assert calls == []


def test_runtime_requires_explicit_action_registration():
    instance = Runtime(Store(":memory:"))
    assert instance.actions == {}


def test_invalid_execution_mode_is_rejected_before_persistence(runtime):
    with pytest.raises(WorkflowError, match="mode"):
        runtime.create_run(workflow([{"id": "step", "action": "echo"}]), "launch")
    assert runtime.store.events("missing-run") == []


def test_blank_idempotency_key_is_rejected(runtime):
    with pytest.raises(WorkflowError, match="idempotency key"):
        runtime.create_run(workflow([{"id": "step", "action": "echo"}]), "simulate", "   ")


def test_interrupted_execution_can_be_resumed_without_replaying_completed_steps(runtime):
    calls = []
    runtime.register_action("first", lambda payload: calls.append("first") or {"ok": True})
    runtime.register_action("second", lambda payload: calls.append("second") or {"ok": True})
    definition = workflow(
        [
            {"id": "first-step", "action": "first"},
            {"id": "second-step", "action": "second", "depends_on": ["first-step"]},
        ]
    )
    continue_execution = runtime._continue

    def interrupt_after_first(run_id):
        calls.append("first")
        runtime.store.set_step_status(
            run_id,
            "first-step",
            "completed",
            {"ok": True},
            "step.completed",
            "2026-12-15T00:00:00+00:00",
        )

    runtime._continue = interrupt_after_first
    interrupted = runtime.create_run(definition, "execute")
    runtime._continue = continue_execution

    resumed = runtime.resume(interrupted["id"])

    assert resumed["status"] == "completed"
    assert calls == ["first", "second"]


def test_resume_rejects_approval_waiting_and_completed_runs(runtime):
    waiting = runtime.create_run(
        workflow(
            [
                {
                    "id": "approval",
                    "action": "echo",
                    "requires_approval": True,
                }
            ]
        ),
        "execute",
    )
    with pytest.raises(WorkflowError, match="interrupted running"):
        runtime.resume(waiting["id"])

    completed = runtime.create_run(workflow([{"id": "done", "action": "echo"}]), "execute")
    with pytest.raises(WorkflowError, match="interrupted running"):
        runtime.resume(completed["id"])


def test_step_claim_is_atomic_across_runtime_instances(tmp_path):
    path = str(tmp_path / "shared-workers.sqlite3")
    first_store = Store(path)
    first = Runtime(first_store)
    second = Runtime(Store(path))
    first.register_action("echo", lambda payload: {"ok": True})
    definition = workflow([{"id": "step", "action": "echo"}])
    first._continue = lambda _run_id: None
    created = first.create_run(definition, "execute")

    assert first_store.claim_step(created["id"], "step", "2026-12-15T00:00:00+00:00") is True
    assert second.store.claim_step(created["id"], "step", "2026-12-15T00:00:01+00:00") is False
    state = second.store.get_run(created["id"])["steps"][0]
    assert state["status"] == "running"


def test_interrupted_step_requires_explicit_reconciliation_before_retry(runtime):
    calls = []
    runtime.register_action("external", lambda payload: calls.append(payload) or {"done": True})
    definition = workflow([{"id": "external-step", "action": "external", "input": {"id": 7}}])
    original_continue = runtime._continue

    def simulate_process_crash(run_id):
        assert runtime.store.claim_step(run_id, "external-step", "2026-12-15T00:00:00+00:00")

    runtime._continue = simulate_process_crash
    interrupted = runtime.create_run(definition, "execute")
    runtime._continue = original_continue

    assert interrupted["steps"][0]["status"] == "running"
    with pytest.raises(WorkflowError, match="unresolved execution attempt"):
        runtime.resume(interrupted["id"])
    with pytest.raises(WorkflowError, match="explicit confirmation"):
        runtime.retry_interrupted_step(
            interrupted["id"], "external-step", "Retry after checking", False
        )
    assert calls == []

    recovered = runtime.retry_interrupted_step(
        interrupted["id"],
        "external-step",
        "Checked provider state; no external effect was applied",
        True,
    )
    assert recovered["status"] == "completed"
    assert calls == [{"id": 7}]
    events = runtime.store.events(interrupted["id"])
    assert "step.retry_authorized" in [event["type"] for event in events]
