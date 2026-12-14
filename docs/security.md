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
