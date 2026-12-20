from fastapi.testclient import TestClient

from mimic import api
from mimic.models import WorkflowDefinition
from mimic.runtime import Runtime
from mimic.store import Store


def test_health_endpoint():
    response = TestClient(api.app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_endpoint_reports_database_health():
    response = TestClient(api.app).get("/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": "ok",
        "integrity": "ok",
    }


def test_readiness_endpoint_returns_503_when_database_is_degraded(monkeypatch):
    monkeypatch.setattr(
        api.runtime.store,
        "health_check",
        lambda: {"status": "degraded", "database": "error", "integrity": "unknown"},
    )
    response = TestClient(api.app).get("/ready")
    assert response.status_code == 503
    assert response.json()["detail"]["status"] == "degraded"


def test_create_simulation_and_read_events(tmp_path, monkeypatch):
    runtime = Runtime(Store(str(tmp_path / "api.sqlite3")))
    runtime.register_action("echo", lambda payload: {"echo": payload})
    monkeypatch.setattr(api, "runtime", runtime)
    client = TestClient(api.app)
    response = client.post(
        "/runs",
        json={
            "mode": "simulate",
            "workflow": {
                "name": "api-check",
                "version": "1",
                "steps": [{"id": "hello", "action": "echo", "input": {"message": "hi"}}],
            },
        },
    )
    assert response.status_code == 201
    run_id = response.json()["id"]
    assert client.get(f"/runs/{run_id}").json()["status"] == "simulated"
    events = client.get(f"/runs/{run_id}/events").json()
    assert [event["type"] for event in events][-1] == "run.simulated"


def test_unknown_action_returns_validation_error(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "runtime", Runtime(Store(str(tmp_path / "invalid.sqlite3"))))
    response = TestClient(api.app).post(
        "/runs",
        json={
            "mode": "execute",
            "workflow": {
                "name": "invalid",
                "version": "1",
                "steps": [{"id": "step", "action": "missing"}],
            },
        },
    )
    assert response.status_code == 422


def test_workspace_and_static_assets_are_served():
    client = TestClient(api.app)
    page = client.get("/")
    assert page.status_code == 200
    assert "MIMIC" in page.text
    asset = client.get("/web/media/mimic-mark.svg")
    assert asset.status_code == 200
    assert "<svg" in asset.text


def test_design_validation_returns_plan_without_creating_run(tmp_path, monkeypatch):
    runtime = Runtime(Store(str(tmp_path / "design.sqlite3")))
    calls = []
    runtime.register_action("inspect", lambda payload: calls.append(payload) or {"ok": True})
    monkeypatch.setattr(api, "runtime", runtime)
    client = TestClient(api.app)
    response = client.post(
        "/design/validate",
        json={
            "name": "design-check",
            "version": "1",
            "steps": [
                {"id": "release", "action": "inspect", "depends_on": ["prepare"]},
                {"id": "prepare", "action": "inspect"},
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["execution_order"] == ["prepare", "release"]
    assert response.json()["dependency_edges"] == [{"from": "prepare", "to": "release"}]
    assert response.json()["step_count"] == 2
    assert calls == []
    assert runtime.store.events("missing-run") == []


def test_design_validation_rejects_unknown_actions(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "runtime", Runtime(Store(str(tmp_path / "design-invalid.sqlite3"))))
    response = TestClient(api.app).post(
        "/design/validate",
        json={
            "name": "invalid-design",
            "version": "1",
            "steps": [{"id": "step", "action": "not-registered"}],
        },
    )

    assert response.status_code == 422


def test_inventory_endpoint_returns_persisted_stock():
    response = TestClient(api.app).get("/inventory")
    assert response.status_code == 200
    assert response.json()["items"]["KEYBOARD"] >= 0
    assert response.json()["items"]["MOUSE"] >= 0


def test_audit_verification_endpoint_returns_chain_status(tmp_path, monkeypatch):
    runtime = Runtime(Store(str(tmp_path / "audit-api.sqlite3")))
    runtime.register_action("echo", lambda payload: {"ok": True})
    monkeypatch.setattr(api, "runtime", runtime)
    client = TestClient(api.app)
    created = client.post(
        "/runs",
        json={
            "mode": "execute",
            "workflow": {
                "name": "audit-api",
                "version": "1",
                "steps": [{"id": "step", "action": "echo"}],
            },
        },
    )
    run_id = created.json()["id"]

    response = client.get(f"/runs/{run_id}/audit/verify")
    assert response.status_code == 200
    assert response.json()["valid"] is True
    assert response.json()["event_count"] == 4


def test_audit_verification_endpoint_returns_404_for_unknown_run():
    response = TestClient(api.app).get("/runs/not-a-run/audit/verify")
    assert response.status_code == 404


def test_retry_endpoint_requires_reconciliation_confirmation(tmp_path, monkeypatch):
    runtime = Runtime(Store(str(tmp_path / "retry-api.sqlite3")))
    runtime.register_action("echo", lambda payload: {"ok": True})
    monkeypatch.setattr(api, "runtime", runtime)
    original_continue = runtime._continue

    def interrupt(run_id):
        runtime.store.claim_step(run_id, "step", "2026-12-15T00:00:00+00:00")

    runtime._continue = interrupt
    created = runtime.create_run(
        WorkflowDefinition(
            name="retry-api",
            version="1",
            steps=[{"id": "step", "action": "echo"}],
        ),
        "execute",
    )
    runtime._continue = original_continue
    client = TestClient(api.app)

    rejected = client.post(
        f"/runs/{created['id']}/steps/retry",
        json={
            "step_id": "step",
            "reason": "Operator has not reconciled the previous attempt",
            "confirmed_no_effect": False,
        },
    )
    assert rejected.status_code == 409

    accepted = client.post(
        f"/runs/{created['id']}/steps/retry",
        json={
            "step_id": "step",
            "reason": "Provider checked; previous attempt had no effect",
            "confirmed_no_effect": True,
        },
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "completed"


def test_audit_event_pages_are_bounded_and_cursor_ordered(tmp_path, monkeypatch):
    runtime = Runtime(Store(str(tmp_path / "event-pages.sqlite3")))
    runtime.register_action("echo", lambda payload: {"ok": True})
    monkeypatch.setattr(api, "runtime", runtime)
    client = TestClient(api.app)
    created = client.post(
        "/runs",
        json={
            "mode": "execute",
            "workflow": {
                "name": "event-pagination",
                "version": "1",
                "steps": [
                    {"id": "first", "action": "echo"},
                    {"id": "second", "action": "echo"},
                ],
            },
        },
    )
    assert created.status_code == 201
    run_id = created.json()["id"]

    first = client.get(f"/runs/{run_id}/events/page", params={"limit": 3})
    assert first.status_code == 200
    first_page = first.json()
    assert len(first_page["events"]) == 3
    assert first_page["has_more"] is True
    assert first_page["next_cursor"] == first_page["events"][-1]["sequence"]

    second = client.get(
        f"/runs/{run_id}/events/page",
        params={"limit": 3, "after_sequence": first_page["next_cursor"]},
    )
    assert second.status_code == 200
    second_page = second.json()
    assert second_page["has_more"] is False
    assert second_page["next_cursor"] is None

    combined = first_page["events"] + second_page["events"]
    assert [event["sequence"] for event in combined] == sorted(
        event["sequence"] for event in combined
    )
    assert len(combined) == len(runtime.store.events(run_id))


def test_audit_event_page_rejects_invalid_bounds_and_unknown_run():
    client = TestClient(api.app)
    invalid_limit = client.get("/runs/missing/events/page", params={"limit": 501})
    assert invalid_limit.status_code == 422
    invalid_cursor = client.get("/runs/missing/events/page", params={"after_sequence": -1})
    assert invalid_cursor.status_code == 422
    missing = client.get("/runs/missing/events/page")
    assert missing.status_code == 404


def test_audit_export_is_verified_and_jsonl_parseable(tmp_path, monkeypatch):
    import json

    runtime = Runtime(Store(str(tmp_path / "audit-export.sqlite3")))
    runtime.register_action("echo", lambda payload: {"ok": True})
    monkeypatch.setattr(api, "runtime", runtime)
    client = TestClient(api.app)
    created = client.post(
        "/runs",
        json={
            "mode": "execute",
            "workflow": {
                "name": "audit-export",
                "version": "1",
                "steps": [{"id": "step", "action": "echo"}],
            },
        },
    )
    run_id = created.json()["id"]

    response = client.get(f"/runs/{run_id}/audit/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert "attachment;" in response.headers["content-disposition"]
    records = [json.loads(line) for line in response.text.splitlines()]
    assert records[0]["format"] == "mimic-audit-v1"
    assert records[0]["run_id"] == run_id
    assert records[0]["verification"]["valid"] is True
    assert [record["type"] for record in records[1:]] == [
        event["type"] for event in runtime.store.events(run_id)
    ]


def test_audit_export_refuses_tampered_chain(tmp_path, monkeypatch):
    import sqlite3

    path = str(tmp_path / "tampered-export.sqlite3")
    runtime = Runtime(Store(path))
    runtime.register_action("echo", lambda payload: {"ok": True})
    monkeypatch.setattr(api, "runtime", runtime)
    client = TestClient(api.app)
    created = client.post(
        "/runs",
        json={
            "mode": "execute",
            "workflow": {
                "name": "tampered-export",
                "version": "1",
                "steps": [{"id": "step", "action": "echo"}],
            },
        },
    )
    run_id = created.json()["id"]

    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER events_no_update")
        db.execute(
            "UPDATE events SET payload_json = ? WHERE run_id = ? AND event_type = 'run.created'",
            ('{"mode":"execute","tampered":true}', run_id),
        )

    response = client.get(f"/runs/{run_id}/audit/export")
    assert response.status_code == 409
    assert response.json()["detail"] == "audit chain verification failed"


def test_audit_export_returns_404_for_unknown_run():
    response = TestClient(api.app).get("/runs/not-a-run/audit/export")
    assert response.status_code == 404


def test_api_rejects_oversized_step_input_before_creating_run():
    response = TestClient(api.app).post(
        "/runs",
        json={
            "mode": "simulate",
            "workflow": {
                "name": "oversized-input",
                "version": "1",
                "steps": [{"id": "step", "action": "echo", "input": {"payload": "x" * 33000}}],
            },
        },
    )
    assert response.status_code == 422


def test_request_body_limit_returns_413_for_declared_oversized_body():
    response = TestClient(api.app).post(
        "/runs",
        content=b"x" * (1024 * 1024 + 1),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "request body exceeds 1 MiB"


def test_request_body_limit_counts_streamed_chunks_without_content_length():
    import asyncio

    middleware = api.RequestBodyLimitMiddleware(lambda *args: None, max_bytes=3)
    messages = iter(
        [
            {"type": "http.request", "body": b"ab", "more_body": True},
            {"type": "http.request", "body": b"cd", "more_body": False},
        ]
    )
    responses = []

    async def receive():
        return next(messages)

    async def send(message):
        responses.append(message)

    asyncio.run(
        middleware(
            {"type": "http", "method": "POST", "headers": []},
            receive,
            send,
        )
    )
    assert responses[0]["status"] == 413
    assert b"".join(message.get("body", b"") for message in responses[1:]) == (
        b'{"detail":"request body exceeds 1 MiB"}'
    )


def test_api_key_middleware_protects_api_routes_but_keeps_health_public(monkeypatch):
    monkeypatch.setenv("MIMIC_API_KEY", "k" * 40)
    client = TestClient(api.app)
    assert client.get("/health").status_code == 200
    assert client.get("/inventory").status_code == 401
    assert client.get("/inventory", headers={"Authorization": "Bearer wrong"}).status_code == 401
    accepted = client.get("/inventory", headers={"Authorization": "Bearer " + "k" * 40})
    assert accepted.status_code == 200


def test_api_key_middleware_fails_closed_for_weak_configured_key(monkeypatch):
    monkeypatch.setenv("MIMIC_API_KEY", "too-short")
    response = TestClient(api.app).get("/inventory")
    assert response.status_code == 503
    assert "at least 32 characters" in response.json()["detail"]


def test_api_key_middleware_allows_workspace_assets(monkeypatch):
    monkeypatch.setenv("MIMIC_API_KEY", "k" * 40)
    client = TestClient(api.app)
    assert client.get("/").status_code == 200
    assert client.get("/web/media/mimic-mark.svg").status_code == 200


def test_api_key_middleware_rejects_whitespace_padded_short_key(monkeypatch):
    monkeypatch.setenv("MIMIC_API_KEY", " " * 20 + "x" * 12)
    response = TestClient(api.app).get("/inventory")
    assert response.status_code == 503


def test_api_key_middleware_rejects_non_ascii_credentials_without_server_error(monkeypatch):
    monkeypatch.setenv("MIMIC_API_KEY", "a" * 32)
    response = TestClient(api.app).get(
        "/inventory",
        headers=[(b"authorization", b"Bearer " + ("é" * 32).encode("latin-1"))],
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "valid bearer token required"}
