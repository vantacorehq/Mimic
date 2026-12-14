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
        store.reserve_inventory({"KEYBOARD": 2, "MOUSE": 2})
    except ValueError as exc:
        assert "insufficient inventory" in str(exc)
    else:
        raise AssertionError("shortage must reject the entire reservation")

    assert store.inventory_snapshot() == {"KEYBOARD": 4, "MOUSE": 1}
    assert store.reserve_inventory({"KEYBOARD": 1, "MOUSE": 1}) == {
        "KEYBOARD": 3,
        "MOUSE": 0,
    }

    reopened = Store(path)
    assert reopened.inventory_snapshot() == {"KEYBOARD": 3, "MOUSE": 0}


def test_inventory_seed_does_not_overwrite_existing_balances(tmp_path):
    store = Store(str(tmp_path / "seed.sqlite3"))
    store.initialize_inventory({"MOUSE": 8})
    store.reserve_inventory({"MOUSE": 3})
    store.initialize_inventory({"MOUSE": 100, "KEYBOARD": 5})

    assert store.inventory_snapshot() == {"KEYBOARD": 5, "MOUSE": 5}

