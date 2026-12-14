# MIMIC

<p align="center">
  <img src="docs/media/mimic-mark.svg" width="112" alt="MIMIC mark">
</p>

<h1 align="center">MIMIC</h1>
<p align="center"><strong>Make work move. Keep every action accountable.</strong></p>
<p align="center">
  <img src="docs/media/workflow-loop.svg" width="100%" alt="MIMIC workflow lifecycle">
</p>

MIMIC is an operations platform for turning repeatable business procedures into controlled, observable workflows. Design a process, run it against sample data, approve consequential steps, and execute registered actions with a durable event history.

<p align="center">
  <img src="docs/media/console-preview.gif" width="100%" alt="Animated MIMIC operations console preview">
</p>

## Why MIMIC

Most automation tools make it easy to connect actions. MIMIC focuses on what happens **between** them:

- **Explicit workflow contracts** — typed inputs, dependencies, retry policy, and approval requirements.
- **Dry-run simulation** — inspect the execution plan without invoking external actions.
- **Controlled execution** — only explicitly registered action handlers can run.
- **Human approvals** — pause before sensitive or irreversible steps.
- **Durable history** — inspect run state and ordered events after a process finishes.
- **Idempotent starts** — safely recognize repeated requests using caller-provided keys.

## Product tour

| Workflow design | Simulation | Controlled execution |
|---|---|---|
| ![Design](docs/media/design.svg) | ![Simulation](docs/media/simulation.svg) | ![Execution](docs/media/execution.svg) |

[Watch the short product walkthrough](docs/media/mimic-walkthrough.mp4).

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
# Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"
pytest
mimic serve
```

Open http://127.0.0.1:8000/docs for the API.

## Example workflow

```json
{
  "name": "order-intake",
  "version": "1",
  "steps": [
    {
      "id": "record",
      "action": "echo",
      "input": {"message": "Order received"}
    },
    {
      "id": "review",
      "action": "manual_task",
      "depends_on": ["record"],
      "requires_approval": true,
      "input": {"description": "Review the order"}
    }
  ]
}
```

Create a simulation:

```bash
curl -X POST http://127.0.0.1:8000/runs \
  -H 'content-type: application/json' \
  -d '{"mode":"simulate","workflow":{...}}'
```

Use `"mode":"execute"` to run registered handlers. An approval-required step pauses the run until an operator approves it through `POST /runs/{run_id}/approve`.

## Runtime contract

1. Validate the workflow and dependency graph before creating a run.
2. Resolve the complete execution order deterministically.
3. In simulation mode, produce a plan without calling handlers.
4. In execution mode, invoke only registered actions.
5. Pause at approval gates; resume only after an explicit approval.
6. Persist state transitions and audit events together.

The initial release includes safe local actions (`echo`, `manual_task`). It does not connect to third-party accounts or perform external business actions by default. Integrations are added by registering an action handler in the host application.

## API

- `GET /health` — service health.
- `POST /runs` — create a simulated or executable run.
- `GET /runs/{run_id}` — inspect workflow and step state.
- `POST /runs/{run_id}/approve` — approve a paused step.
- `GET /runs/{run_id}/events` — read the ordered audit trail.

Interactive API documentation is available at `/docs`.

## Development

```bash
ruff check .
ruff format --check .
pytest
```

See [Architecture](docs/architecture.md), [Security model](docs/security.md), and [Contributing](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
