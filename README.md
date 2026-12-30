<p align="center">
  <img src="docs/media/mimic-mark.png" width="88" alt="MIMIC mark">
</p>

<h1 align="center">MIMIC</h1>
<p align="center"><strong>Make work move. Keep every action accountable.</strong></p>
<p align="center">
  <a href="https://github.com/vantacorehq/Mimic/actions/workflows/ci.yml"><img src="https://github.com/vantacorehq/Mimic/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/Storage-SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/License-MIT-8A7BDA" alt="MIT license">
</p>

<p align="center">
  <img src="docs/architecture.svg" alt="MIMIC orchestration architecture" width="100%">
</p>

<p align="center">
  <img src="docs/media/workflow-loop.png" width="100%" alt="MIMIC workflow lifecycle">
</p>

MIMIC turns repeatable business procedures into controlled, observable workflows. Define the process, validate its dependency graph, simulate it without side effects, then execute registered specialist agents behind explicit approval gates. Every state transition is stored with its audit event.

<p align="center">
  <img src="docs/media/console-preview.gif" width="49%" alt="MIMIC workflow execution animation">
  <img src="docs/media/audit-trace.gif" width="49%" alt="MIMIC audit event timeline animation">
</p>

<p align="center">
  <a href="docs/media/mimic-walkthrough.mp4">Watch the product walkthrough</a>
  &nbsp;·&nbsp;
  <a href="docs/architecture.md">Architecture</a>
  &nbsp;·&nbsp;
  <a href="docs/security.md">Security model</a>
  &nbsp;·&nbsp;
  <a href="docs/operations.md">Operations runbook</a>
</p>

## Architecture at a glance

```mermaid
flowchart TB
    UI["Operations workspace"] --> API["FastAPI"]
    API --> CONTRACT["Workflow contract · Pydantic"]
    CONTRACT --> GRAPH["Dependency graph validator"]
    GRAPH --> MODE{"Execution mode"}
    MODE -->|"DESIGN · validate"| PLAN["Deterministic execution plan"]
    MODE -->|"SIMULATE · dry run"| SIM["Persist simulated steps"]
    MODE -->|"EXECUTE · controlled"| GATE["Approval gate"]
    GATE --> AGENTS["Registered specialist agents"]
    AGENTS --> STORE[("SQLite state store")]
    PLAN --> STORE
    SIM --> STORE
    STORE --> AUDIT["Ordered audit event stream"]
    AUDIT --> API
```

The runtime is intentionally small: a typed workflow contract, deterministic topological ordering, dependency-scoped result references, an explicit action registry, persisted approvals, a durable SQLite inventory ledger, and transactional state/audit writes. The workspace seeds its sample SKUs only when they do not already exist, so reservations survive service restarts. A step can consume an earlier result with an exact `{"$ref":"step_id.path.to.value"}` expression. DESIGN rejects references to unknown steps and steps outside the dependency chain; EXECUTE resolves the value from the persisted result of the completed dependency.

## Order workflow graph

```mermaid
flowchart LR
    ORDER["Order payload"] --> INTAKE["Order Intake Agent"]
    INTAKE -->|"validated order · $ref intake"| GATE{"Human approval"}
    GATE -->|"approved"| STOCK["Inventory Agent"]
    STOCK -->|"reservation · $ref reserve"| FULFILL["Fulfillment Agent"]
    FULFILL --> MANIFEST["Pick manifest"]
    INTAKE -.-> AUDIT[("SQLite run + audit log")]
    STOCK -.-> AUDIT
    FULFILL -.-> AUDIT
```

The arrows between agents carry persisted JSON results. The inventory step cannot execute until its approval gate is satisfied; fulfillment consumes the actual reservation result rather than reconstructing quantities from the original request.

## Three operating modes

| Mode | What happens | Side effects |
|---|---|---|
| **DESIGN** | Validate the workflow contract, dependencies, registered action names, and deterministic execution order through `POST /design/validate`. The workspace exposes this as **Validate design**. | None |
| **SIMULATE** | Record the ordered plan and each step as simulated. Action handlers are never called. | None |
| **EXECUTE** | Run registered agents in dependency order; pause at approval gates; resume after approval. | Only the explicitly registered local handlers |

## A real order run

The repository includes a runnable order-intake scenario with three deterministic specialist agents. They are real Python handlers, not generated output or mocked service responses.

| Agent | Responsibility | Verified behavior |
|---|---|---|
| **Order intake** | Validate customer, order ID, SKUs, and positive quantities. | Rejects malformed orders. |
| **Inventory** | Check all requested stock before changing inventory. | Reserves stock only after approval; no partial reservation on shortage. |
| **Fulfillment** | Consume the validated order and the actual inventory reservation output. | Builds its pick list from the reserved quantities; does not call a carrier. |

The sample order `VC-2048` contains one keyboard and two mice. The executable integration test verifies this complete lifecycle:

```text
run.created
step.started            intake
step.completed          intake
step.awaiting_approval  reserve
run.awaiting_approval
step.approved           warehouse-operator
step.started            reserve
step.completed          reserve
step.started            fulfillment
step.completed          fulfillment
run.completed
```

After approval, the test verifies the actual inventory mutation:

```json
{
  "remaining_inventory": {
    "KEYBOARD": 3,
    "MOUSE": 5
  },
  "manifest_id": "manifest-VC-2048",
  "status": "ready_for_pick"
}
```

It also verifies that simulation leaves inventory unchanged, duplicate SKU lines are aggregated, and an inventory shortage fails without a partial reservation.

Run the same scenario locally:

```bash
python -m pip install -e ".[dev]"
python examples/order_intake.py
```

The script prints the approval pause, resumed run, complete audit trail, and remaining inventory.

## Run the workspace

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
# Windows: .venv\Scripts\activate

python -m pip install -e ".[dev]"
pytest
python bench_mimic.py
mimic serve
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) for the operations workspace or [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) for the interactive API.

## API surface

| Endpoint | Purpose |
|---|---|
| `GET /health` | Service health. |
| `GET /ready` | Database connectivity, required schema, and SQLite quick integrity check; returns HTTP 503 when storage is degraded. |
| `GET /inventory` | Read current persistent SKU balances. |
| `POST /design/validate` | Validate a workflow and return its execution plan without creating a run or invoking handlers. |
| `POST /runs` | Create a simulation or execution run. Supports `Idempotency-Key`. |
| `GET /runs/{run_id}` | Read workflow and step state. |
| `POST /runs/{run_id}/approve` | Record an approval and resume an approval-gated execution. |
| `POST /runs/{run_id}/resume` | Resume an interrupted execution while skipping completed steps and refusing unresolved in-flight actions. |
| `POST /runs/{run_id}/steps/retry` | Explicitly authorize retry of an interrupted step after external effects have been reconciled. |
| `GET /runs/{run_id}/events` | Read the complete ordered audit trail, including predecessor and event hashes. |
| `GET /runs/{run_id}/events/page` | Read up to 500 audit events with an `after_sequence` cursor for bounded pagination. |
| `GET /runs/{run_id}/audit/verify` | Verify the per-run audit hash chain and return its head hash. |
| `GET /runs/{run_id}/audit/export` | Export a versioned JSONL archive only after the complete hash chain verifies. |

## Performance evidence

`bench_mimic.py` executes a deterministic 250-step dependency chain in SQLite memory over 51 rounds and reports workflow throughput, p50/p99 end-to-end run latency, and p50/p99 audit-chain verification latency. CI archives the Python 3.12 output. This measures the local workflow engine and SQLite path, not external integrations or network side effects.

## Engineering guarantees

- Workflow models reject undeclared fields and malformed step identifiers.
- Workflow inputs are bounded to 32 KiB per step and 128 KiB per workflow, with maximum nesting depth and value-count limits; non-finite numbers and non-JSON values are rejected before persistence.
- The ASGI request boundary rejects POST/PUT/PATCH bodies larger than 1 MiB, including streamed bodies without a declared content length.
- Dependency validation rejects unknown references, self-edges, duplicate IDs, and cycles.
- Execution order is deterministic.
- Result references can only read completed transitive dependencies; missing paths fail the consuming step before its handler runs.
- Downstream agents receive the actual JSON result of upstream agents, not a copy of the original workflow input.
- Simulation never invokes registered handlers.
- Execution invokes only explicitly registered action names.
- Approval records survive process restarts and are included in the audit trail.
- Run creation supports idempotency keys and rejects key reuse with a different workflow.
- Inventory reservations run in a SQLite `BEGIN IMMEDIATE` transaction, reject shortages before changing any SKU, persist across process restarts, and are idempotent by order ID.
- Each action step is atomically claimed in SQLite and audited as `step.started` before its handler is invoked. Competing Runtime instances cannot both claim the same pending step.
- A process crash after a claim leaves the step in `running`; normal resume fails closed instead of blindly replaying a potentially completed external side effect.
- Operators can authorize a retry through `POST /runs/{run_id}/steps/retry` only with a reason and explicit confirmation that the previous external attempt has been reconciled. The authorization itself is audited.
- Completed steps are never replayed during resume. External handlers should still use provider-side idempotency keys where available; local claims cannot provide exactly-once guarantees for arbitrary remote side effects.
- Audit history supports bounded cursor pagination; each page preserves global event sequence order and returns a continuation cursor only when more events remain.
- Audit exports use versioned JSONL and are rejected if the complete hash chain fails verification. Verification and event retrieval share one SQLite read snapshot, so the archive metadata and exported records cannot describe different points in time.
- Every run has a per-run SHA-256 hash chain: each event commits to its canonical payload, timestamp, sequence, and predecessor hash. `GET /runs/{run_id}/audit/verify` verifies the complete chain and returns its head hash.
- SQLite rejects direct updates and deletes of audit events. Existing databases are migrated and their historical events are backfilled into a verifiable chain.
- State changes and their corresponding audit events are committed in the same SQLite transaction.
- Handler failures are recorded as failed steps and failed runs.
- `/health` reports process liveness; `/ready` checks SQLite connectivity, required tables, and `PRAGMA quick_check(1)` before reporting readiness.
- The CI matrix runs Ruff, pytest, and wheel-content checks on Python 3.11, 3.12, and 3.13.

## Extension model

Applications register callable handlers with `Runtime.register_action`. The included agents are deterministic local business workers; MIMIC does not claim to ship an LLM or autonomous third-party integrations. External integrations must be explicitly implemented by the host application with their own authentication, timeouts, network policy, and side-effect idempotency.

## Security boundary

The service binds to loopback by default. Optional shared bearer authentication is available through `MIMIC_API_KEY` (minimum 32 characters); when enabled, API requests require `Authorization: Bearer <key>`. The workspace exposes an **API KEY** control and keeps the credential in page memory only. This is not per-user authorization or multi-tenant access control; use an authentication gateway and TLS for shared or internet-facing deployments. See the [security model](docs/security.md).

## Development

```bash
ruff check .
ruff format --check .
pytest
```

MIT licensed. See [LICENSE](LICENSE).
