from mimic.agents import order_workflow, register_order_agents
from mimic.runtime import Runtime
from mimic.store import Store


def sample_order():
    return {
        "order_id": "VC-2048",
        "customer_id": "customer-17",
        "items": [
            {"sku": "KEYBOARD", "quantity": 1},
            {"sku": "MOUSE", "quantity": 2},
        ],
    }


def test_order_agents_run_from_intake_through_approval_to_audit(tmp_path):
    inventory = {"KEYBOARD": 4, "MOUSE": 7}
    runtime = Runtime(Store(str(tmp_path / "agents.sqlite3")))
    register_order_agents(runtime, inventory)

    paused = runtime.create_run(order_workflow(sample_order()), "execute")
    assert paused["status"] == "awaiting_approval"
    assert [step["status"] for step in paused["steps"]] == [
        "completed",
        "awaiting_approval",
        "pending",
    ]
    assert inventory == {"KEYBOARD": 4, "MOUSE": 7}

    completed = runtime.approve(paused["id"], "reserve", "warehouse-operator")
    assert completed["status"] == "completed"
    assert [step["status"] for step in completed["steps"]] == [
        "completed",
        "completed",
        "completed",
    ]
    assert inventory == {"KEYBOARD": 3, "MOUSE": 5}
    assert completed["steps"][1]["result"]["status"] == "reserved"
    assert completed["steps"][2]["result"]["manifest_id"] == "manifest-VC-2048"
    assert completed["steps"][2]["result"]["pick_list"] == [
        {"sku": "KEYBOARD", "quantity": 1},
        {"sku": "MOUSE", "quantity": 2},
    ]

    events = runtime.store.events(paused["id"])
    event_types = [event["type"] for event in events]
    assert event_types == [
        "run.created",
        "step.started",
        "step.completed",
        "step.awaiting_approval",
        "run.awaiting_approval",
        "step.approved",
        "step.started",
        "step.completed",
        "step.started",
        "step.completed",
        "run.completed",
    ]
    assert [event["sequence"] for event in events] == list(range(1, 12))


def test_order_simulation_does_not_call_agents_or_reserve_inventory(tmp_path):
    inventory = {"KEYBOARD": 4, "MOUSE": 7}
    runtime = Runtime(Store(str(tmp_path / "simulation.sqlite3")))
    register_order_agents(runtime, inventory)

    result = runtime.create_run(order_workflow(sample_order()), "simulate")

    assert result["status"] == "simulated"
    assert all(step["status"] == "simulated" for step in result["steps"])
    assert inventory == {"KEYBOARD": 4, "MOUSE": 7}
    assert [event["type"] for event in runtime.store.events(result["id"])] == [
        "run.created",
        "step.simulated",
        "step.simulated",
        "step.simulated",
        "run.simulated",
    ]


def test_inventory_agent_rejects_shortage_without_partial_reservation(tmp_path):
    inventory = {"KEYBOARD": 4, "MOUSE": 1}
    runtime = Runtime(Store(str(tmp_path / "shortage.sqlite3")))
    register_order_agents(runtime, inventory)

    paused = runtime.create_run(order_workflow(sample_order()), "execute")
    failed = runtime.approve(paused["id"], "reserve", "warehouse-operator")

    assert failed["status"] == "failed"
    assert failed["steps"][1]["status"] == "failed"
    assert inventory == {"KEYBOARD": 4, "MOUSE": 1}
    assert [event["type"] for event in runtime.store.events(paused["id"])][-2:] == [
        "step.failed",
        "run.failed",
    ]


def test_inventory_agent_aggregates_duplicate_sku_lines(tmp_path):
    inventory = {"MOUSE": 5}
    runtime = Runtime(Store(str(tmp_path / "duplicate-sku.sqlite3")))
    register_order_agents(runtime, inventory)
    order = {
        "order_id": "VC-2049",
        "customer_id": "customer-18",
        "items": [
            {"sku": "MOUSE", "quantity": 1},
            {"sku": "MOUSE", "quantity": 2},
        ],
    }

    paused = runtime.create_run(order_workflow(order), "execute")
    completed = runtime.approve(paused["id"], "reserve", "warehouse-operator")

    assert completed["status"] == "completed"
    reservation = completed["steps"][1]["result"]["reservation"]
    assert reservation == [{"sku": "MOUSE", "quantity": 3}]
    assert inventory == {"MOUSE": 2}


def test_order_agents_use_persistent_inventory_ledger(tmp_path):
    path = str(tmp_path / "persistent-agents.sqlite3")
    store = Store(path)
    store.initialize_inventory({"KEYBOARD": 4, "MOUSE": 7})
    runtime = Runtime(store)
    register_order_agents(runtime, store)

    paused = runtime.create_run(order_workflow(sample_order()), "execute")
    completed = runtime.approve(paused["id"], "reserve", "warehouse-operator")

    assert completed["status"] == "completed"
    assert Store(path).inventory_snapshot() == {"KEYBOARD": 3, "MOUSE": 5}
    assert completed["steps"][2]["result"]["pick_list"] == [
        {"sku": "KEYBOARD", "quantity": 1},
        {"sku": "MOUSE", "quantity": 2},
    ]
