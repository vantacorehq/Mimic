from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from mimic.graph import WorkflowError, execution_order
from mimic.models import WorkflowDefinition
from mimic.store import Store

Action = Callable[[dict[str, Any]], dict[str, Any]]


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


def canonical_digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


class Runtime:
    """Controlled workflow runner. Actions are opt-in and approvals are persisted."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self._lock = threading.RLock()
        self.actions: dict[str, Action] = {
            "echo": lambda payload: {"echo": payload},
            "manual_task": lambda payload: {"accepted": True, "task": payload},
        }

    def register_action(self, name: str, handler: Action) -> None:
        if not name or not callable(handler):
            raise ValueError("action name and callable handler are required")
        with self._lock:
            if name in self.actions:
                raise ValueError(f"action is already registered: {name}")
            self.actions[name] = handler

    def design(self, workflow: WorkflowDefinition) -> dict[str, Any]:
        """Validate a workflow and return its deterministic plan without creating a run."""
        with self._lock:
            order = execution_order(workflow)
            unknown = sorted({step.action for step in workflow.steps} - self.actions.keys())
            if unknown:
                raise WorkflowError(f"unregistered action(s): {', '.join(unknown)}")
            return {
                "workflow_name": workflow.name,
                "version": workflow.version,
                "step_count": len(workflow.steps),
                "execution_order": order,
                "dependency_edges": [
                    {"from": dependency, "to": step.id}
                    for step in workflow.steps
                    for dependency in step.depends_on
                ],
                "actions": sorted({step.action for step in workflow.steps}),
            }

    def create_run(
        self,
        workflow: WorkflowDefinition,
        mode: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            order = execution_order(workflow)
            workflow_data = workflow.model_dump(mode="json")
            try:
                json.dumps(workflow_data, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise WorkflowError("workflow contains non-JSON or non-finite values") from exc
            fingerprint = canonical_digest({"workflow": workflow_data, "mode": mode})

            if idempotency_key:
                existing = self.store.find_idempotent(idempotency_key)
                if existing:
                    if existing["workflow_digest"] != fingerprint:
                        raise WorkflowError(
                            "idempotency key was already used for a different request"
                        )
                    result = self.store.get_run(existing["id"])
                    if result is None:
                        raise RuntimeError("idempotency record points to a missing run")
                    return result

            for step in workflow.steps:
                if step.action not in self.actions:
                    raise WorkflowError(f"unregistered action: {step.action}")

            run_id = str(uuid.uuid4())
            created_at = timestamp()
            try:
                self.store.create_run(
                    {
                        "id": run_id,
                        "workflow_name": workflow.name,
                        "mode": mode,
                        "status": "running",
                        "workflow": workflow_data,
                        "idempotency_key": idempotency_key,
                        "workflow_digest": fingerprint,
                        "created_at": created_at,
                        "step_ids": order,
                    }
                )
            except sqlite3.IntegrityError as exc:
                if idempotency_key is None:
                    raise
                existing = self.store.find_idempotent(idempotency_key)
                if existing is None:
                    raise
                if existing["workflow_digest"] != fingerprint:
                    raise WorkflowError(
                        "idempotency key was already used for a different request"
                    ) from exc
                result = self.store.get_run(existing["id"])
                if result is None:
                    raise RuntimeError("idempotency record points to a missing run") from exc
                return result

            if mode == "simulate":
                step_map = {step.id: step for step in workflow.steps}
                for step_id in order:
                    step = step_map[step_id]
                    self.store.set_step_status(
                        run_id,
                        step_id,
                        "simulated",
                        {"would_invoke": step.action, "input": step.input},
                        "step.simulated",
                        timestamp(),
                    )
                self.store.set_run_status(run_id, "simulated", "run.simulated", {}, timestamp())
            else:
                self._continue(run_id)

            result = self.store.get_run(run_id)
            if result is None:
                raise RuntimeError("created run could not be read")
            return result

    def _continue(self, run_id: str) -> None:
        run = self.store.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        workflow = WorkflowDefinition.model_validate(run["workflow"])
        order = execution_order(workflow)
        step_map = {step.id: step for step in workflow.steps}

        for step_id in order:
            current = self.store.get_run(run_id)
            if current is None:
                raise KeyError(run_id)
            step_state = next(step for step in current["steps"] if step["step_id"] == step_id)
            if step_state["status"] == "completed":
                continue
            if step_state["status"] not in {"pending", "awaiting_approval"}:
                raise RuntimeError(
                    f"unexpected step state {step_state['status']!r} for {step_id!r}"
                )

            step = step_map[step_id]
            if step.requires_approval and not self.store.is_approved(run_id, step_id):
                if step_state["status"] != "awaiting_approval":
                    self.store.set_step_status(
                        run_id,
                        step_id,
                        "awaiting_approval",
                        None,
                        "step.awaiting_approval",
                        timestamp(),
                    )
                self.store.set_run_status(
                    run_id,
                    "awaiting_approval",
                    "run.awaiting_approval",
                    {"step_id": step_id},
                    timestamp(),
                )
                return

            try:
                output = self.actions[step.action](dict(step.input))
                if not isinstance(output, dict):
                    raise TypeError("action handlers must return a dictionary")
                json.dumps(output, allow_nan=False)
            except Exception as exc:
                self.store.set_step_status(
                    run_id,
                    step_id,
                    "failed",
                    {"error_type": type(exc).__name__, "message": str(exc)},
                    "step.failed",
                    timestamp(),
                )
                self.store.set_run_status(
                    run_id, "failed", "run.failed", {"step_id": step_id}, timestamp()
                )
                return

            self.store.set_step_status(
                run_id, step_id, "completed", output, "step.completed", timestamp()
            )

        self.store.set_run_status(run_id, "completed", "run.completed", {}, timestamp())

    def approve(self, run_id: str, step_id: str, approved_by: str) -> dict[str, Any]:
        with self._lock:
            run = self.store.get_run(run_id)
            if run is None:
                raise KeyError(run_id)
            workflow = WorkflowDefinition.model_validate(run["workflow"])
            step = next((item for item in workflow.steps if item.id == step_id), None)
            if step is None or not step.requires_approval:
                raise WorkflowError("step does not exist or is not approval-gated")
            if run["mode"] != "execute":
                raise WorkflowError("simulation runs cannot be approved")
            state = next(item for item in run["steps"] if item["step_id"] == step_id)
            if state["status"] != "awaiting_approval":
                raise WorkflowError("step is not awaiting approval")
            if not self.store.is_approved(run_id, step_id):
                self.store.approve(run_id, step_id, approved_by, timestamp())
            self._continue(run_id)
            result = self.store.get_run(run_id)
            if result is None:
                raise RuntimeError("approved run could not be read")
            return result
