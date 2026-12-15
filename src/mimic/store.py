from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class Store:
    """SQLite persistence for run state and append-only audit events."""

    def __init__(self, path: str = "mimic.db") -> None:
        self.path = path
        self._memory = path == ":memory:"
        self._database = (
            f"file:mimic-{uuid.uuid4().hex}?mode=memory&cache=shared" if self._memory else path
        )
        self._keeper = (
            sqlite3.connect(self._database, uri=True, check_same_thread=False)
            if self._memory
            else None
        )
        if not self._memory:
            Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._database, timeout=15, uri=self._memory)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            if not self._memory:
                db.execute("PRAGMA journal_mode = WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    workflow_name TEXT NOT NULL,
                    mode TEXT NOT NULL CHECK (mode IN ('simulate', 'execute')),
                    status TEXT NOT NULL,
                    workflow_json TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE,
                    workflow_digest TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS steps (
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    step_id TEXT NOT NULL,
                    ordinal INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    result_json TEXT,
                    PRIMARY KEY (run_id, step_id)
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    step_id TEXT NOT NULL,
                    approved_by TEXT NOT NULL,
                    approved_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, step_id),
                    FOREIGN KEY (run_id, step_id) REFERENCES steps(run_id, step_id)
                );
                CREATE TABLE IF NOT EXISTS inventory (
                    sku TEXT PRIMARY KEY,
                    quantity INTEGER NOT NULL CHECK (quantity >= 0)
                );
                CREATE TABLE IF NOT EXISTS inventory_reservations (
                    reservation_key TEXT PRIMARY KEY,
                    request_json TEXT NOT NULL,
                    remaining_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL DEFAULT '',
                    event_hash TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS events_by_run ON events(run_id, sequence);
                """
            )
            columns = {row["name"] for row in db.execute("PRAGMA table_info(events)")}
            legacy_hash_schema = "previous_hash" not in columns or "event_hash" not in columns
            if "previous_hash" not in columns:
                db.execute("ALTER TABLE events ADD COLUMN previous_hash TEXT NOT NULL DEFAULT ''")
            if "event_hash" not in columns:
                db.execute("ALTER TABLE events ADD COLUMN event_hash TEXT NOT NULL DEFAULT ''")
            if legacy_hash_schema:
                self._backfill_event_hashes(db)
            db.executescript(
                """
                CREATE TRIGGER IF NOT EXISTS events_no_update
                BEFORE UPDATE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'audit events are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS events_no_delete
                BEFORE DELETE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'audit events are immutable');
                END;
                """
            )

    @staticmethod
    def _hash_event(
        sequence: int,
        run_id: str,
        event_type: str,
        payload_json: str,
        created_at: str,
        previous_hash: str,
    ) -> str:
        record = {
            "sequence": sequence,
            "run_id": run_id,
            "type": event_type,
            "payload_json": payload_json,
            "created_at": created_at,
            "previous_hash": previous_hash,
        }
        encoded = json.dumps(
            record, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @classmethod
    def _backfill_event_hashes(cls, db: sqlite3.Connection) -> None:
        rows = db.execute(
            "SELECT sequence, run_id, event_type, payload_json, created_at, "
            "previous_hash, event_hash FROM events ORDER BY sequence"
        ).fetchall()
        heads: dict[str, str] = {}
        for row in rows:
            previous_hash = heads.get(row["run_id"], "")
            event_hash = cls._hash_event(
                row["sequence"],
                row["run_id"],
                row["event_type"],
                row["payload_json"],
                row["created_at"],
                previous_hash,
            )
            if row["event_hash"] != event_hash or row["previous_hash"] != previous_hash:
                db.execute(
                    "UPDATE events SET previous_hash = ?, event_hash = ? WHERE sequence = ?",
                    (previous_hash, event_hash, row["sequence"]),
                )
            heads[row["run_id"]] = event_hash

    @classmethod
    def _event(
        cls,
        db: sqlite3.Connection,
        run_id: str,
        event_type: str,
        payload: dict[str, Any],
        created_at: str,
    ) -> None:
        payload_json = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
        previous = db.execute(
            "SELECT event_hash FROM events WHERE run_id = ? ORDER BY sequence DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        previous_hash = previous["event_hash"] if previous else ""
        sequence = db.execute("SELECT COALESCE(MAX(sequence), 0) + 1 FROM events").fetchone()[0]
        event_hash = cls._hash_event(
            sequence, run_id, event_type, payload_json, created_at, previous_hash
        )
        db.execute(
            "INSERT INTO events(sequence, run_id, event_type, payload_json, created_at, "
            "previous_hash, event_hash) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                sequence,
                run_id,
                event_type,
                payload_json,
                created_at,
                previous_hash,
                event_hash,
            ),
        )

    def create_run(self, run: dict[str, Any]) -> None:
        with self._connect() as db:
            with db:
                db.execute(
                    """INSERT INTO runs
                    (id, workflow_name, mode, status, workflow_json, idempotency_key,
                     workflow_digest, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        run["id"],
                        run["workflow_name"],
                        run["mode"],
                        run["status"],
                        json.dumps(run["workflow"], sort_keys=True, allow_nan=False),
                        run["idempotency_key"],
                        run["workflow_digest"],
                        run["created_at"],
                    ),
                )
                db.executemany(
                    (
                        "INSERT INTO steps(run_id, step_id, ordinal, status) "
                        "VALUES (?, ?, ?, 'pending')"
                    ),
                    [
                        (run["id"], step_id, ordinal)
                        for ordinal, step_id in enumerate(run["step_ids"])
                    ],
                )
                self._event(db, run["id"], "run.created", {"mode": run["mode"]}, run["created_at"])

    def health_check(self) -> dict[str, str]:
        """Check database connectivity, required schema, and SQLite page integrity."""
        try:
            with self._connect() as db:
                integrity = db.execute("PRAGMA quick_check(1)").fetchone()[0]
                if integrity != "ok":
                    return {"status": "degraded", "database": "error", "integrity": "failed"}
                tables = {
                    row["name"]
                    for row in db.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                }
                required = {"runs", "steps", "approvals", "inventory", "events"}
                if not required.issubset(tables):
                    return {"status": "degraded", "database": "error", "integrity": "ok"}
                db.execute("SELECT 1 FROM runs LIMIT 1").fetchone()
            return {"status": "ok", "database": "ok", "integrity": "ok"}
        except sqlite3.Error:
            return {"status": "degraded", "database": "error", "integrity": "unknown"}

    def initialize_inventory(self, initial: dict[str, int]) -> None:
        for sku, quantity in initial.items():
            if not isinstance(sku, str) or not sku.strip():
                raise ValueError("inventory SKU keys must be non-empty strings")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
                raise ValueError(f"inventory quantity for {sku!r} must be a non-negative integer")
        with self._connect() as db, db:
            db.executemany(
                "INSERT OR IGNORE INTO inventory(sku, quantity) VALUES (?, ?)",
                sorted(initial.items()),
            )

    def inventory_snapshot(self, skus: list[str] | None = None) -> dict[str, int]:
        with self._connect() as db:
            if skus is None:
                rows = db.execute("SELECT sku, quantity FROM inventory ORDER BY sku").fetchall()
            else:
                rows = db.execute(
                    "SELECT sku, quantity FROM inventory WHERE sku IN "
                    + "("
                    + ",".join("?" for _ in skus)
                    + ") ORDER BY sku",
                    skus,
                ).fetchall()
            return {row["sku"]: row["quantity"] for row in rows}

    def reserve_inventory(self, requested: dict[str, int], reservation_key: str) -> dict[str, int]:
        if not isinstance(reservation_key, str) or not reservation_key.strip():
            raise ValueError("reservation key must be a non-empty string")
        if not requested:
            raise ValueError("inventory reservation must contain at least one SKU")
        for sku, quantity in requested.items():
            if not isinstance(sku, str) or not sku.strip():
                raise ValueError("inventory SKU keys must be non-empty strings")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                raise ValueError(f"reservation quantity for {sku!r} must be a positive integer")

        request_json = json.dumps(requested, sort_keys=True, separators=(",", ":"))
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT request_json, remaining_json FROM inventory_reservations "
                "WHERE reservation_key = ?",
                (reservation_key,),
            ).fetchone()
            if existing is not None:
                if existing["request_json"] != request_json:
                    raise ValueError("reservation key was already used for a different request")
                remaining = json.loads(existing["remaining_json"])
                db.commit()
                return remaining
            rows = db.execute(
                "SELECT sku, quantity FROM inventory WHERE sku IN "
                + "("
                + ",".join("?" for _ in requested)
                + ")",
                list(requested),
            ).fetchall()
            available = {row["sku"]: row["quantity"] for row in rows}
            shortages = {
                sku: {"requested": quantity, "available": available.get(sku, 0)}
                for sku, quantity in requested.items()
                if available.get(sku, 0) < quantity
            }
            if shortages:
                raise ValueError(f"insufficient inventory: {shortages}")
            for sku, quantity in requested.items():
                cursor = db.execute(
                    "UPDATE inventory SET quantity = quantity - ? WHERE sku = ?",
                    (quantity, sku),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError(f"inventory row disappeared during reservation: {sku}")
            remaining = {
                row["sku"]: row["quantity"]
                for row in db.execute(
                    "SELECT sku, quantity FROM inventory WHERE sku IN "
                    + "("
                    + ",".join("?" for _ in requested)
                    + ") ORDER BY sku",
                    list(requested),
                ).fetchall()
            }
            db.execute(
                "INSERT INTO inventory_reservations "
                "(reservation_key, request_json, remaining_json, created_at) "
                "VALUES (?, ?, ?, ?)",
                (
                    reservation_key,
                    request_json,
                    json.dumps(remaining, sort_keys=True),
                    datetime.now(UTC).isoformat(),
                ),
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return remaining

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                return None
            steps = db.execute(
                "SELECT step_id, status, result_json FROM steps WHERE run_id = ? ORDER BY ordinal",
                (run_id,),
            ).fetchall()
            return {
                "id": row["id"],
                "workflow_name": row["workflow_name"],
                "mode": row["mode"],
                "status": row["status"],
                "workflow": json.loads(row["workflow_json"]),
                "steps": [
                    {
                        "step_id": step["step_id"],
                        "status": step["status"],
                        "result": json.loads(step["result_json"])
                        if step["result_json"] is not None
                        else None,
                    }
                    for step in steps
                ],
            }

    def find_idempotent(self, key: str) -> dict[str, str] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id, workflow_digest FROM runs WHERE idempotency_key = ?", (key,)
            ).fetchone()
            return dict(row) if row else None

    def set_run_status(
        self, run_id: str, status: str, event: str, payload: dict[str, Any], at: str
    ) -> None:
        with self._connect() as db, db:
            cursor = db.execute("UPDATE runs SET status = ? WHERE id = ?", (status, run_id))
            if cursor.rowcount != 1:
                raise KeyError(run_id)
            self._event(db, run_id, event, payload, at)

    def claim_step(self, run_id: str, step_id: str, at: str) -> bool:
        """Atomically claim a pending step before invoking its external handler."""
        with self._connect() as db:
            with db:
                cursor = db.execute(
                    "UPDATE steps SET status = 'running' "
                    "WHERE run_id = ? AND step_id = ? "
                    "AND status IN ('pending', 'awaiting_approval')",
                    (run_id, step_id),
                )
                if cursor.rowcount != 1:
                    return False
                self._event(
                    db,
                    run_id,
                    "step.started",
                    {"step_id": step_id, "status": "running"},
                    at,
                )
        return True

    def reset_interrupted_step(self, run_id: str, step_id: str, reason: str, at: str) -> None:
        """Explicitly authorize retry after an operator reconciles external effects."""
        with self._connect() as db:
            with db:
                cursor = db.execute(
                    "UPDATE steps SET status = 'pending', result_json = NULL "
                    "WHERE run_id = ? AND step_id = ? AND status = 'running'",
                    (run_id, step_id),
                )
                if cursor.rowcount != 1:
                    raise ValueError("step is not in an interrupted running state")
                self._event(
                    db,
                    run_id,
                    "step.retry_authorized",
                    {"step_id": step_id, "reason": reason},
                    at,
                )

    def set_step_status(
        self,
        run_id: str,
        step_id: str,
        status: str,
        result: dict[str, Any] | None,
        event: str,
        at: str,
    ) -> None:
        with self._connect() as db, db:
            cursor = db.execute(
                "UPDATE steps SET status = ?, result_json = ? WHERE run_id = ? AND step_id = ?",
                (
                    status,
                    json.dumps(result, sort_keys=True, allow_nan=False)
                    if result is not None
                    else None,
                    run_id,
                    step_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"{run_id}/{step_id}")
            event_payload: dict[str, Any] = {"step_id": step_id, "status": status}
            if result is not None:
                encoded_result = json.dumps(result, sort_keys=True, allow_nan=False).encode("utf-8")
                event_payload["result_sha256"] = hashlib.sha256(encoded_result).hexdigest()
            self._event(db, run_id, event, event_payload, at)

    def approve(self, run_id: str, step_id: str, approved_by: str, at: str) -> None:
        with self._connect() as db, db:
            db.execute(
                "INSERT INTO approvals(run_id, step_id, approved_by, approved_at) "
                "VALUES (?, ?, ?, ?)",
                (run_id, step_id, approved_by, at),
            )
            self._event(
                db, run_id, "step.approved", {"step_id": step_id, "approved_by": approved_by}, at
            )

    def is_approved(self, run_id: str, step_id: str) -> bool:
        with self._connect() as db:
            return (
                db.execute(
                    "SELECT 1 FROM approvals WHERE run_id = ? AND step_id = ?",
                    (run_id, step_id),
                ).fetchone()
                is not None
            )

    def events_page(self, run_id: str, limit: int = 100, after_sequence: int = 0) -> dict[str, Any]:
        """Read a bounded audit page using the last sequence as an opaque cursor."""
        if not 1 <= limit <= 500:
            raise ValueError("event page limit must be between 1 and 500")
        if after_sequence < 0:
            raise ValueError("event cursor must be a non-negative sequence")

        with self._connect() as db:
            rows = db.execute(
                "SELECT sequence, event_type, payload_json, created_at, previous_hash, event_hash "
                "FROM events WHERE run_id = ? AND sequence > ? ORDER BY sequence LIMIT ?",
                (run_id, after_sequence, limit + 1),
            ).fetchall()

        has_more = len(rows) > limit
        page = rows[:limit]
        events = [
            {
                "sequence": row["sequence"],
                "type": row["event_type"],
                "payload": json.loads(row["payload_json"]),
                "created_at": row["created_at"],
                "previous_hash": row["previous_hash"],
                "event_hash": row["event_hash"],
            }
            for row in page
        ]
        return {
            "events": events,
            "next_cursor": events[-1]["sequence"] if has_more and events else None,
            "has_more": has_more,
        }

    def events(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT sequence, event_type, payload_json, created_at, previous_hash, event_hash "
                "FROM events WHERE run_id = ? ORDER BY sequence",
                (run_id,),
            ).fetchall()
            return [
                {
                    "sequence": row["sequence"],
                    "type": row["event_type"],
                    "payload": json.loads(row["payload_json"]),
                    "created_at": row["created_at"],
                    "previous_hash": row["previous_hash"],
                    "event_hash": row["event_hash"],
                }
                for row in rows
            ]

    def audit_export_snapshot(self, run_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Verify and read an audit archive from one consistent SQLite snapshot."""
        with self._connect() as db:
            db.execute("BEGIN")
            rows = db.execute(
                "SELECT sequence, run_id, event_type, payload_json, created_at, "
                "previous_hash, event_hash FROM events WHERE run_id = ? ORDER BY sequence",
                (run_id,),
            ).fetchall()

            previous_hash = ""
            verification: dict[str, Any] = {
                "valid": True,
                "event_count": len(rows),
                "head_hash": None,
                "error": None,
            }
            events: list[dict[str, Any]] = []
            for row in rows:
                if row["previous_hash"] != previous_hash:
                    verification = {
                        "valid": False,
                        "event_count": len(rows),
                        "head_hash": previous_hash or None,
                        "error": f"event {row['sequence']} has an invalid previous hash",
                    }
                    break
                expected = self._hash_event(
                    row["sequence"],
                    row["run_id"],
                    row["event_type"],
                    row["payload_json"],
                    row["created_at"],
                    previous_hash,
                )
                if row["event_hash"] != expected:
                    verification = {
                        "valid": False,
                        "event_count": len(rows),
                        "head_hash": previous_hash or None,
                        "error": f"event {row['sequence']} hash does not match its contents",
                    }
                    break
                previous_hash = expected
                events.append(
                    {
                        "sequence": row["sequence"],
                        "type": row["event_type"],
                        "payload": json.loads(row["payload_json"]),
                        "created_at": row["created_at"],
                        "previous_hash": row["previous_hash"],
                        "event_hash": row["event_hash"],
                    }
                )

            if verification["valid"]:
                verification["head_hash"] = previous_hash or None
            return verification, events

    def verify_audit_chain(self, run_id: str) -> dict[str, Any]:
        """Verify the per-run SHA-256 chain and return its checked head."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT sequence, run_id, event_type, payload_json, created_at, "
                "previous_hash, event_hash FROM events WHERE run_id = ? ORDER BY sequence",
                (run_id,),
            ).fetchall()

        previous_hash = ""
        for row in rows:
            if row["previous_hash"] != previous_hash:
                return {
                    "valid": False,
                    "event_count": len(rows),
                    "head_hash": previous_hash or None,
                    "error": f"event {row['sequence']} has an invalid previous hash",
                }
            expected = self._hash_event(
                row["sequence"],
                row["run_id"],
                row["event_type"],
                row["payload_json"],
                row["created_at"],
                previous_hash,
            )
            if row["event_hash"] != expected:
                return {
                    "valid": False,
                    "event_count": len(rows),
                    "head_hash": previous_hash or None,
                    "error": f"event {row['sequence']} hash does not match its contents",
                }
            previous_hash = expected

        return {
            "valid": True,
            "event_count": len(rows),
            "head_hash": previous_hash or None,
            "error": None,
        }
