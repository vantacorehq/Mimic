# Operations runbook

This guide covers the shipped SQLite-backed service. MIMIC is a single-process application with local deterministic handlers; it is not a distributed worker service.

## Start and verify

Install the package and start the API. The default bind address is loopback. The CLI blocks non-loopback binding unless a strong `MIMIC_API_KEY` is configured:

```bash
python -m pip install -e .
mimic serve --host 127.0.0.1 --port 8000
```

To intentionally listen on a network interface, configure a high-entropy API key first (at least 32 non-whitespace characters), then bind explicitly:

```bash
# Linux / macOS
export MIMIC_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
mimic serve --host 0.0.0.0 --port 8000

# PowerShell
$env:MIMIC_API_KEY = python -c "import secrets; print(secrets.token_urlsafe(48))"
mimic serve --host 0.0.0.0 --port 8000
```

The API key is required on every protected API request as `Authorization: Bearer <key>`. Use TLS and a trusted network gateway for shared deployments; the shared key is not per-user authorization.

Set `MIMIC_DB` before startup to choose a database file:

```bash
# Linux / macOS
MIMIC_DB=/var/lib/mimic/mimic.db mimic serve

# PowerShell
$env:MIMIC_DB = "C:\\mimic\\mimic.db"
mimic serve
```

Check process liveness and storage readiness separately:

```bash
curl --fail http://127.0.0.1:8000/health
curl --fail http://127.0.0.1:8000/ready
```

A healthy readiness response reports the database connection and SQLite integrity check. HTTP 503 means the service should not receive new work until storage is available and healthy.

## Back up the database

Use SQLite's online backup API rather than copying a live database file. It produces a consistent backup while the service is running:

```python
import sqlite3

with sqlite3.connect("mimic.db") as source:
    with sqlite3.connect("mimic-backup.db") as destination:
        source.backup(destination)
```

Replace the source and destination paths with the values used by the deployment. Store backups outside the application directory and restrict access because workflow inputs, results, approvals, and audit events may contain business data.

## Restore

1. Stop the MIMIC process.
2. Preserve the current database file for investigation.
3. Replace it with a known-good SQLite backup.
4. Start MIMIC and check `/ready`.
5. Verify the audit chain for important runs before resuming operations.

Do not restore a database while the service is writing to it.

## Recover an interrupted action

A step left in `running` is intentionally not replayed by normal resume. The handler may have completed an external side effect before the process stopped.

1. Identify the affected run and step with `GET /runs/{run_id}`.
2. Reconcile the step against the external system that the handler calls.
3. If the prior attempt had no effect, explicitly authorize retry with a reason and `confirmed_no_effect: true`.
4. If the external effect did occur, do not retry; reconcile the business state before continuing.

Example retry request after reconciliation:

```bash
curl --fail -X POST \
  http://127.0.0.1:8000/runs/RUN_ID/steps/retry \
  -H "Content-Type: application/json" \
  -d '{"step_id":"STEP_ID","reason":"Provider checked; previous attempt had no effect","confirmed_no_effect":true}'
```

The retry authorization is written to the run's audit history. A local database cannot guarantee exactly-once effects across arbitrary external systems; handlers should use provider-side idempotency keys whenever available.

## Verify and export audit history

Verify the complete per-run hash chain:

```bash
curl --fail http://127.0.0.1:8000/runs/RUN_ID/audit/verify
```

Download the versioned JSONL archive only after verification succeeds:

```bash
curl --fail --output run-audit.jsonl \
  http://127.0.0.1:8000/runs/RUN_ID/audit/export
```

The export is generated from the same SQLite read snapshot used for verification. A failed chain returns HTTP 409 and no archive.

## Network boundary

The API does not provide user authentication or multi-tenant authorization. Keep it bound to loopback or place it behind a properly configured authentication and authorization gateway on a trusted network. Do not expose it directly to the public internet.
