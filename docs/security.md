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

The service supports a shared bearer API key. The `mimic serve` command refuses non-loopback bind addresses unless `MIMIC_API_KEY` is configured with at least 32 non-whitespace characters; this prevents an accidental `--host 0.0.0.0` launch with the default unauthenticated configuration. Set MIMIC_API_KEY to a randomly generated secret of at least 32 characters; when configured, every route except /health, /ready, the workspace shell, and static workspace assets requires Authorization: Bearer <key>. Missing or incorrect credentials receive HTTP 401; a configured key shorter than 32 characters fails closed with HTTP 503. The browser workspace's API KEY control keeps the key in page memory only and sends it in the Authorization header; reloading clears it. Never put the key in a URL, source file, or committed configuration.

This is a single shared credential, not user identity, role-based access control, or multi-tenant authorization. For multiple operators or internet-facing deployments, use an authentication gateway with per-user authorization and TLS. Keep the service on a trusted network; do not expose it publicly without those controls.

Action handlers must enforce their own least-privilege credentials, outbound network restrictions, timeouts, and side-effect idempotency. Audit records are append-only through the application API, but a privileged database operator can still modify the SQLite file.


## Workflow input limits

Workflow input is untrusted data. MIMIC enforces a 32 KiB serialized limit per step and a 128 KiB aggregate limit per workflow. Nested values are limited to 12 levels and 5,000 values per step. Object keys are strings capped at 128 characters; non-finite numbers and values outside the JSON data model are rejected during validation, before a run is persisted. The ASGI layer also rejects request bodies larger than 1 MiB, including chunked bodies without a declared content length. These bounds reduce accidental memory and storage amplification but do not replace network-level rate limiting, connection limits, or upstream timeout controls.
