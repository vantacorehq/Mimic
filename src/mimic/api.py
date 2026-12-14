from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException

from mimic.graph import WorkflowError
from mimic.models import ApprovalRequest, RunRequest
from mimic.runtime import Runtime
from mimic.store import Store

app = FastAPI(
    title="MIMIC",
    version="0.1.0",
    description="Controlled business workflow simulation and execution.",
)
runtime = Runtime(Store(os.environ.get("MIMIC_DB", "mimic.db")))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/runs", status_code=201)
def create_run(
    request: RunRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    try:
        return runtime.create_run(request.workflow, request.mode, idempotency_key)
    except WorkflowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    result = runtime.store.get_run(run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="run not found")
    return result


@app.post("/runs/{run_id}/approve")
def approve(run_id: str, request: ApprovalRequest) -> dict[str, Any]:
    try:
        return runtime.approve(run_id, request.step_id, request.approved_by)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    except WorkflowError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/runs/{run_id}/events")
def get_events(run_id: str) -> list[dict[str, Any]]:
    if runtime.store.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return runtime.store.events(run_id)
