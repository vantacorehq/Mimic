from __future__ import annotations

import json

from mimic.agents import order_workflow, register_order_agents
from mimic.runtime import Runtime
from mimic.store import Store


def main() -> None:
    inventory = {"KEYBOARD": 4, "MOUSE": 7}
    runtime = Runtime(Store(":memory:"))
    register_order_agents(runtime, inventory)
    order = {
        "order_id": "VC-2048",
        "customer_id": "customer-17",
        "items": [
            {"sku": "KEYBOARD", "quantity": 1},
            {"sku": "MOUSE", "quantity": 2},
        ],
    }

    paused = runtime.create_run(order_workflow(order), "execute")
    print("APPROVAL REQUIRED")
    print(json.dumps(paused, indent=2, sort_keys=True))

    completed = runtime.approve(paused["id"], "reserve", "warehouse-operator")
    print("\nCOMPLETED RUN")
    print(json.dumps(completed, indent=2, sort_keys=True))

    print("\nAUDIT TRAIL")
    print(json.dumps(runtime.store.events(paused["id"]), indent=2, sort_keys=True))
    print("\nREMAINING INVENTORY")
    print(json.dumps(inventory, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
