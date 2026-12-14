from fastapi.testclient import TestClient

from mimic import api
from mimic.runtime import Runtime
from mimic.store import Store


def test_health_endpoint():
    response = TestClient(api.app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_simulation_and_read_events(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "runtime", Runtime(Store(str(tmp_path / "api.sqlite3"))))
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
