import pytest

from mimic.models import WorkflowDefinition
from mimic.runtime import Runtime
from mimic.store import Store


def test_in_memory_store_keeps_schema_across_connections():
    store = Store(":memory:")
    store.create_run(
        {
            "id": "run-1",
            "workflow_name": "memory-test",
            "mode": "simulate",
            "status": "running",
            "workflow": {"name": "memory-test", "version": "1", "steps": []},
            "idempotency_key": None,
            "workflow_digest": "digest",
            "created_at": "2026-01-01T00:00:00+00:00",
            "step_ids": [],
        }
    )
    assert store.get_run("run-1")["status"] == "running"


def test_inventory_reservation_is_atomic_and_persistent(tmp_path):
    path = str(tmp_path / "inventory.sqlite3")
    store = Store(path)
    store.initialize_inventory({"KEYBOARD": 4, "MOUSE": 1})

    try:
        store.reserve_inventory({"KEYBOARD": 2, "MOUSE": 2}, "order-1")
    except ValueError as exc:
        assert "insufficient inventory" in str(exc)
    else:
        raise AssertionError("shortage must reject the entire reservation")

    assert store.inventory_snapshot() == {"KEYBOARD": 4, "MOUSE": 1}
    assert store.reserve_inventory({"KEYBOARD": 1, "MOUSE": 1}, "order-2") == {
        "KEYBOARD": 3,
        "MOUSE": 0,
    }

    reopened = Store(path)
    assert reopened.inventory_snapshot() == {"KEYBOARD": 3, "MOUSE": 0}


def test_inventory_seed_does_not_overwrite_existing_balances(tmp_path):
    store = Store(str(tmp_path / "seed.sqlite3"))
    store.initialize_inventory({"MOUSE": 8})
    store.reserve_inventory({"MOUSE": 3}, "order-3")
    store.initialize_inventory({"MOUSE": 100, "KEYBOARD": 5})

    assert store.inventory_snapshot() == {"KEYBOARD": 5, "MOUSE": 5}


def test_inventory_reservation_is_idempotent_by_order_key(tmp_path):
    store = Store(str(tmp_path / "idempotent-inventory.sqlite3"))
    store.initialize_inventory({"MOUSE": 10})

    first = store.reserve_inventory({"MOUSE": 3}, "order-VC-1")
    retry = store.reserve_inventory({"MOUSE": 3}, "order-VC-1")

    assert first == retry == {"MOUSE": 7}
    assert store.inventory_snapshot() == {"MOUSE": 7}


def test_inventory_reservation_key_rejects_changed_request(tmp_path):
    store = Store(str(tmp_path / "reservation-conflict.sqlite3"))
    store.initialize_inventory({"MOUSE": 10})
    store.reserve_inventory({"MOUSE": 3}, "order-VC-2")

    try:
        store.reserve_inventory({"MOUSE": 4}, "order-VC-2")
    except ValueError as exc:
        assert "different request" in str(exc)
    else:
        raise AssertionError("reusing a reservation key with a changed request must fail")

    assert store.inventory_snapshot() == {"MOUSE": 7}


def test_audit_chain_verifies_and_links_every_event(tmp_path):
    store = Store(str(tmp_path / "audit-chain.sqlite3"))
    runtime = Runtime(store)
    runtime.register_action("echo", lambda payload: {"echo": payload})
    run = runtime.create_run(
        WorkflowDefinition(
            name="audit-chain",
            version="1",
            steps=[{"id": "step", "action": "echo", "input": {"value": 7}}],
        ),
        "execute",
    )

    events = store.events(run["id"])
    assert len(events) == 4
    assert events[0]["previous_hash"] == ""
    assert events[1]["previous_hash"] == events[0]["event_hash"]
    assert events[2]["previous_hash"] == events[1]["event_hash"]
    assert all(len(event["event_hash"]) == 64 for event in events)
    assert store.verify_audit_chain(run["id"]) == {
        "valid": True,
        "event_count": 4,
        "head_hash": events[-1]["event_hash"],
        "error": None,
    }


def test_audit_events_reject_updates_and_deletes(tmp_path):
    import sqlite3

    path = str(tmp_path / "immutable-audit.sqlite3")
    store = Store(path)
    runtime = Runtime(store)
    runtime.register_action("echo", lambda payload: {"ok": True})
    run = runtime.create_run(
        WorkflowDefinition(
            name="immutable",
            version="1",
            steps=[{"id": "step", "action": "echo"}],
        ),
        "execute",
    )

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE events SET event_type = 'rewritten' WHERE run_id = ?", (run["id"],))
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("DELETE FROM events WHERE run_id = ?", (run["id"],))


def test_audit_verifier_detects_payload_tampering(tmp_path):
    import sqlite3

    path = str(tmp_path / "tampered-audit.sqlite3")
    store = Store(path)
    runtime = Runtime(store)
    runtime.register_action("echo", lambda payload: {"ok": True})
    run = runtime.create_run(
        WorkflowDefinition(
            name="tamper-check",
            version="1",
            steps=[{"id": "step", "action": "echo"}],
        ),
        "execute",
    )

    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER events_no_update")
        db.execute(
            "UPDATE events SET payload_json = ? WHERE run_id = ? AND event_type = 'run.created'",
            ('{"mode":"execute","tampered":true}', run["id"]),
        )

    verification = store.verify_audit_chain(run["id"])
    assert verification["valid"] is False
    assert "hash does not match" in verification["error"]
    reopened = Store(path)
    assert reopened.verify_audit_chain(run["id"])["valid"] is False


def test_existing_event_schema_is_migrated_and_backfilled(tmp_path):
    import sqlite3

    path = str(tmp_path / "legacy-audit.sqlite3")
    with sqlite3.connect(path) as db:
        db.executescript(
            """
            CREATE TABLE runs (
                id TEXT PRIMARY KEY, workflow_name TEXT NOT NULL,
                mode TEXT NOT NULL, status TEXT NOT NULL, workflow_json TEXT NOT NULL,
                idempotency_key TEXT UNIQUE, workflow_digest TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL, event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL, created_at TEXT NOT NULL
            );
            INSERT INTO runs VALUES (
                'legacy-run', 'legacy', 'simulate', 'simulated', '{}',
                NULL, 'digest', '2026-01-01T00:00:00+00:00'
            );
            INSERT INTO events(run_id,event_type,payload_json,created_at)
            VALUES ('legacy-run','run.created','{"mode":"simulate"}','2026-01-01T00:00:00+00:00');
            """
        )

    migrated = Store(path)
    result = migrated.verify_audit_chain("legacy-run")
    assert result["valid"] is True
    assert result["event_count"] == 1
    assert result["head_hash"]


def test_step_claim_writes_running_state_and_audit_event_atomically(tmp_path):
    store = Store(str(tmp_path / "claim-step.sqlite3"))
    store.create_run(
        {
            "id": "claim-run",
            "workflow_name": "claim",
            "mode": "execute",
            "status": "running",
            "workflow": {"name": "claim", "version": "1", "steps": []},
            "idempotency_key": None,
            "workflow_digest": "digest",
            "created_at": "2026-01-01T00:00:00+00:00",
            "step_ids": ["step"],
        }
    )

    assert store.claim_step("claim-run", "step", "2026-01-01T00:00:01+00:00")
    assert not store.claim_step("claim-run", "step", "2026-01-01T00:00:02+00:00")
    events = store.events("claim-run")
    assert [event["type"] for event in events] == ["run.created", "step.started"]
    assert store.get_run("claim-run")["steps"][0]["status"] == "running"
    assert store.verify_audit_chain("claim-run")["valid"] is True


def test_audit_export_snapshot_verifies_and_returns_same_snapshot(tmp_path):
    store = Store(str(tmp_path / "audit-snapshot.sqlite3"))
    run_id = "snapshot-run"
    store.create_run(
        {
            "id": run_id,
            "workflow_name": "snapshot",
            "mode": "simulate",
            "status": "simulated",
            "workflow": {"name": "snapshot", "version": "1", "steps": []},
            "idempotency_key": None,
            "workflow_digest": "digest",
            "created_at": "2026-12-15T00:00:00+00:00",
            "step_ids": [],
        }
    )
    verification, events = store.audit_export_snapshot(run_id)
    assert verification["valid"] is True
    assert verification["event_count"] == len(events)
    assert verification["head_hash"] == events[-1]["event_hash"]
    assert events == store.events(run_id)


def test_audit_export_snapshot_returns_no_events_for_invalid_chain(tmp_path):
    import sqlite3

    path = str(tmp_path / "invalid-audit-snapshot.sqlite3")
    store = Store(path)
    run_id = "invalid-snapshot-run"
    store.create_run(
        {
            "id": run_id,
            "workflow_name": "snapshot",
            "mode": "simulate",
            "status": "simulated",
            "workflow": {"name": "snapshot", "version": "1", "steps": []},
            "idempotency_key": None,
            "workflow_digest": "digest",
            "created_at": "2026-12-15T00:00:00+00:00",
            "step_ids": [],
        }
    )
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER events_no_update")
        db.execute(
            "UPDATE events SET payload_json = ? WHERE run_id = ?",
            ('{"changed":true}', run_id),
        )
    verification, events = store.audit_export_snapshot(run_id)
    assert verification["valid"] is False
    assert events == []



def test_health_check_reports_healthy_database(tmp_path):
    store = Store(str(tmp_path / "health.sqlite3"))
    assert store.health_check() == {
        "status": "ok",
        "database": "ok",
        "integrity": "ok",
    }


def test_health_check_reports_missing_schema_as_degraded(tmp_path):
    import sqlite3

    path = str(tmp_path / "missing-schema.sqlite3")
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE unrelated (value TEXT)")
    store = Store.__new__(Store)
    store.path = path
    store._memory = False
    store._database = path
    store._keeper = None
    assert store.health_check() == {
        "status": "degraded",
        "database": "error",
        "integrity": "ok",
    }



def test_concurrent_inventory_reservations_cannot_oversell(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = str(tmp_path / "concurrent-inventory.sqlite3")
    Store(path).initialize_inventory({"MOUSE": 10})

    def reserve(key: str) -> str:
        store = Store(path)
        try:
            store.reserve_inventory({"MOUSE": 7}, key)
            return "reserved"
        except ValueError as exc:
            assert "insufficient inventory" in str(exc)
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(reserve, ["order-A", "order-B"]))

    assert sorted(outcomes) == ["rejected", "reserved"]
    assert Store(path).inventory_snapshot() == {"MOUSE": 3}
