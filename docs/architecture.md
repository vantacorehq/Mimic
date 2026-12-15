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
5. Execution invokes only registered handlers in deterministic topological order. Downstream inputs can use `{"$ref":"step_id.path.to.value"}` to consume a completed dependency's JSON result.
6. DESIGN rejects references to unknown steps or steps outside the consumer's transitive dependency set; EXECUTE rejects missing result paths before invoking the consuming handler.
7. Approval gates persist a pause and resume only after explicit approval.
8. Interrupted runs can be resumed from persisted state; completed steps are skipped.
9. State changes and their corresponding audit events are written in the same SQLite transaction.
9. Inventory reservations use a separate SQLite write transaction that checks every requested SKU before decrementing any balance; stock persists across service restarts.
10. Step audit events include a SHA-256 digest of the serialized result.
11. Every run's audit events form a SHA-256 hash chain. Each event includes the previous hash, and the verifier recomputes every link from the stored canonical event data.
12. SQLite triggers reject direct event updates and deletes; startup migrates legacy event tables and backfills their hashes.

## Extension point

An embedding application constructs a Runtime and registers a named callable with register_action. The handler receives the resolved step input (including any declared dependency result references) and must return a JSON-compatible dictionary.

Action handlers are application code. They should implement their own timeouts, network policies, credential handling, and idempotency for external side effects. MIMIC's run idempotency key prevents duplicate run creation; it does not make arbitrary external actions exactly-once.
