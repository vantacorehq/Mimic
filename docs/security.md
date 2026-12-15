# Security model

MIMIC is deliberately opt-in.

- No external integrations are enabled by default.
- Only registered action names can execute.
- Simulation never invokes action handlers.
- Approval-gated steps pause before their handler is called.
- Workflow models reject undeclared fields.
- Run state and audit events are persisted transactionally.
- The service binds to loopback by default.

## Deployment responsibilities

The initial service has no user authentication or multi-tenant authorization layer. Keep it on a trusted local network until an authentication gateway and per-user authorization are configured. Do not expose the API publicly as-is.

Action handlers must enforce their own least-privilege credentials, outbound network restrictions, timeouts, and side-effect idempotency. Audit records are append-only through the application API, but a privileged database operator can still modify the SQLite file.


## Workflow input limits

Workflow input is untrusted data. MIMIC enforces a 32 KiB serialized limit per step and a 128 KiB aggregate limit per workflow. Nested values are limited to 12 levels and 5,000 values per step. Object keys are strings capped at 128 characters; non-finite numbers and values outside the JSON data model are rejected during validation, before a run is persisted. The ASGI layer also rejects request bodies larger than 1 MiB, including chunked bodies without a declared content length. These bounds reduce accidental memory and storage amplification but do not replace network-level rate limiting, connection limits, or upstream timeout controls.
