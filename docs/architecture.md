# Architecture

MIMIC separates workflow description, graph validation, execution policy, and persistence.

```mermaid
flowchart LR
    Client --> API
    API --> Models
    Models --> Graph
    Graph --> Runtime
    Runtime --> ActionRegistry
    Runtime --> Store[(SQLite)]
    Store --> AuditEvents
```

## Request lifecycle

1. Pydantic validates the workflow contract and rejects unknown fields.
2. The graph validator checks unique IDs, dependency references, self-edges, and cycles.
3. A canonical JSON digest is calculated for idempotency.
4. Simulation writes a plan without calling action handlers.
5. Execution invokes only registered handlers in deterministic topological order.
6. Approval gates persist a pause and resume only after explicit approval.
7. State changes and their corresponding audit events are written in the same SQLite transaction.

## Extension point

An embedding application constructs a Runtime and registers a named callable with register_action. The handler receives a copy of the step input and must return a JSON-compatible dictionary.

Action handlers are application code. They should implement their own timeouts, network policies, credential handling, and idempotency for external side effects. MIMIC's run idempotency key prevents duplicate run creation; it does not make arbitrary external actions exactly-once.
