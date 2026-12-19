from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from mimic.agents import register_order_agents
from mimic.graph import WorkflowError
from mimic.models import ApprovalRequest, RetryStepRequest, RunRequest, WorkflowDefinition
from mimic.runtime import Runtime
from mimic.store import Store

MAX_REQUEST_BODY_BYTES = 1024 * 1024


class APIKeyMiddleware:
    """Optional shared bearer-token gate for non-public HTTP routes."""

    PUBLIC_PATHS = {"/health", "/ready", "/", "/favicon.ico"}

    def __init__(self, application):
        self.application = application

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.application(scope, receive, send)
            return
        path = scope.get("path", "")
        if path in self.PUBLIC_PATHS or path.startswith("/web/"):
            await self.application(scope, receive, send)
            return
        expected = os.environ.get("MIMIC_API_KEY")
        if not expected:
            await self.application(scope, receive, send)
            return
        if len(expected.strip()) < 32:
            await self._reject(send, 503, "MIMIC_API_KEY must contain at least 32 characters")
            return
        headers = dict(scope.get("headers", []))
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, supplied = authorization.partition(" ")
        if (
            scheme.lower() != "bearer"
            or not supplied
            or not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))
        ):
            await self._reject(
                send,
                401,
                "valid bearer token required",
                [(b"www-authenticate", b"Bearer")],
            )
            return
        await self.application(scope, receive, send)

    async def _reject(self, send, status: int, detail: str, extra_headers=None):
        payload = json.dumps({"detail": detail}, separators=(",", ":")).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode("ascii")),
            *(extra_headers or []),
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": payload})


class RequestBodyLimitMiddleware:
    def __init__(self, application, max_bytes: int = MAX_REQUEST_BODY_BYTES):
        self.application = application
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.application(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                declared_length = 0
            if declared_length > self.max_bytes:
                await self._reject(send)
                return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.max_bytes:
                await self._reject(send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        delivered = False

        async def replay_body():
            nonlocal delivered
            if delivered:
                return {"type": "http.disconnect"}
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.application(scope, replay_body, send)

    async def _reject(self, send):
        payload = b'{"detail":"request body exceeds 1 MiB"}'
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(payload)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})


app = FastAPI(
    title="MIMIC",
    version="0.1.0",
    description="Controlled business workflow simulation and execution.",
)
app.add_middleware(RequestBodyLimitMiddleware)
app.add_middleware(APIKeyMiddleware)
store = Store(os.environ.get("MIMIC_DB", "mimic.db"))
store.initialize_inventory({"KEYBOARD": 100, "MOUSE": 250})
runtime = Runtime(store)
register_order_agents(runtime, store)
WEB_DIR = Path(__file__).resolve().parents[2] / "web"
if not WEB_DIR.is_dir():
    WEB_DIR = Path(__file__).resolve().parent / "web"
app.mount("/web", StaticFiles(directory=WEB_DIR), name="web")


@app.get("/", include_in_schema=False)
def workspace() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def readiness() -> dict[str, str]:
    result = runtime.store.health_check()
    if result["status"] != "ok":
        raise HTTPException(status_code=503, detail=result)
    return result


@app.get("/inventory")
def get_inventory() -> dict[str, dict[str, int]]:
    return {"items": runtime.store.inventory_snapshot()}


@app.post("/design/validate")
def validate_design(workflow: WorkflowDefinition) -> dict[str, Any]:
    try:
        return runtime.design(workflow)
    except WorkflowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/runs", status_code=201)
def create_run(
    request: RunRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=200),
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


@app.post("/runs/{run_id}/resume")
def resume(run_id: str) -> dict[str, Any]:
    try:
        return runtime.resume(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    except WorkflowError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/runs/{run_id}/steps/retry")
def retry_interrupted_step(run_id: str, request: RetryStepRequest) -> dict[str, Any]:
    try:
        return runtime.retry_interrupted_step(
            run_id,
            request.step_id,
            request.reason,
            request.confirmed_no_effect,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    except WorkflowError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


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


@app.get("/runs/{run_id}/events/page")
def get_events_page(
    run_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    after_sequence: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    if runtime.store.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return runtime.store.events_page(run_id, limit=limit, after_sequence=after_sequence)


@app.get("/runs/{run_id}/audit/verify")
def verify_audit(run_id: str) -> dict[str, Any]:
    if runtime.store.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return runtime.store.verify_audit_chain(run_id)


@app.get("/runs/{run_id}/audit/export")
def export_audit(run_id: str) -> PlainTextResponse:
    if runtime.store.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    verification, events = runtime.store.audit_export_snapshot(run_id)
    if not verification["valid"]:
        raise HTTPException(status_code=409, detail="audit chain verification failed")
    records = [
        {
            "format": "mimic-audit-v1",
            "run_id": run_id,
            "verification": verification,
        },
        *events,
    ]
    content = (
        "\n".join(
            json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            for record in records
        )
        + "\n"
    )
    return PlainTextResponse(
        content,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="mimic-audit-{run_id}.jsonl"'},
    )
