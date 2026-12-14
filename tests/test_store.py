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
