from __future__ import annotations

from collections.abc import MutableMapping
from threading import RLock
from typing import Any

from mimic.models import WorkflowDefinition
from mimic.runtime import Runtime
from mimic.store import Store


class OrderIntakeAgent:
    """Validate an order payload and emit a normalized intake record."""

    def __call__(self, payload: dict[str, Any]) -> dict[str, Any]:
        order_id = payload.get("order_id")
        customer_id = payload.get("customer_id")
        items = payload.get("items")
        if not isinstance(order_id, str) or not order_id.strip():
            raise ValueError("order_id must be a non-empty string")
        if not isinstance(customer_id, str) or not customer_id.strip():
            raise ValueError("customer_id must be a non-empty string")
        if not isinstance(items, list) or not items:
            raise ValueError("items must be a non-empty list")

        normalized_items: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("each item must be an object")
            sku = item.get("sku")
            quantity = item.get("quantity")
            if not isinstance(sku, str) or not sku.strip():
                raise ValueError("item sku must be a non-empty string")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                raise ValueError("item quantity must be a positive integer")
            normalized_items.append({"sku": sku.strip(), "quantity": quantity})

        return {
            "order_id": order_id.strip(),
            "customer_id": customer_id.strip(),
            "items": normalized_items,
            "status": "validated",
            "item_count": sum(item["quantity"] for item in normalized_items),
        }


class InventoryAgent:
    """Reserve local inventory atomically after checking every requested SKU."""

    def __init__(self, inventory: MutableMapping[str, int] | Store) -> None:
        self.inventory = inventory
        self._lock = RLock()
        if not isinstance(inventory, Store):
            self._validate_inventory()

    def _validate_inventory(self) -> None:
        for sku, quantity in self.inventory.items():
            if not isinstance(sku, str) or not sku.strip():
                raise ValueError("inventory SKU keys must be non-empty strings")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
                raise ValueError(f"inventory quantity for {sku!r} must be a non-negative integer")

    def __call__(self, payload: dict[str, Any]) -> dict[str, Any]:
        order = payload.get("order")
        if not isinstance(order, dict) or not isinstance(order.get("items"), list):
            raise ValueError("inventory reservation requires a validated order result")
        requested: dict[str, int] = {}
        for item in order["items"]:
            sku = item["sku"]
            requested[sku] = requested.get(sku, 0) + item["quantity"]

        if isinstance(self.inventory, Store):
            remaining = self.inventory.reserve_inventory(requested, order["order_id"])
        else:
            with self._lock:
                self._validate_inventory()
                shortages = {
                    sku: {"requested": quantity, "available": self.inventory.get(sku, 0)}
                    for sku, quantity in requested.items()
                    if self.inventory.get(sku, 0) < quantity
                }
                if shortages:
                    raise ValueError(f"insufficient inventory: {shortages}")

                for sku, quantity in requested.items():
                    self.inventory[sku] -= quantity

                remaining = {sku: self.inventory[sku] for sku in sorted(requested)}

        return {
            "order_id": order["order_id"],
            "status": "reserved",
            "reservation": [
                {"sku": sku, "quantity": quantity} for sku, quantity in sorted(requested.items())
            ],
            "remaining_inventory": remaining,
        }


class FulfillmentAgent:
    """Create a deterministic local pick manifest; no carrier or external API is called."""

    def __call__(self, payload: dict[str, Any]) -> dict[str, Any]:
        order = payload.get("order")
        reservation = payload.get("reservation")
        if not isinstance(order, dict) or not isinstance(reservation, dict):
            raise ValueError("fulfillment requires order and reservation results")
        if reservation.get("status") != "reserved":
            raise ValueError("fulfillment requires a completed inventory reservation")
        return {
            "order_id": order["order_id"],
            "manifest_id": f"manifest-{order['order_id']}",
            "status": "ready_for_pick",
            "reservation_id": f"reservation-{order['order_id']}",
            "pick_list": reservation["reservation"],
        }


def order_workflow(order: dict[str, Any]) -> WorkflowDefinition:
    """Return the executable order-intake workflow used by the demo and tests."""
    return WorkflowDefinition(
        name="order-intake",
        version="1",
        steps=[
            {"id": "intake", "action": "order_intake", "input": order},
            {
                "id": "reserve",
                "action": "inventory_reservation",
                "depends_on": ["intake"],
                "requires_approval": True,
                "input": {"order": {"$ref": "intake"}},
            },
            {
                "id": "fulfillment",
                "action": "fulfillment_manifest",
                "depends_on": ["reserve"],
                "input": {
                    "order": {"$ref": "intake"},
                    "reservation": {"$ref": "reserve"},
                },
            },
        ],
    )


def register_order_agents(
    runtime: Runtime, inventory: MutableMapping[str, int] | Store
) -> None:
    """Register deterministic, local business agents on a runtime instance."""
    runtime.register_action("order_intake", OrderIntakeAgent())
    runtime.register_action("inventory_reservation", InventoryAgent(inventory))
    runtime.register_action("fulfillment_manifest", FulfillmentAgent())
