"""Durable per-client outbox with an atomic sequence.

Specification §12.4. A queued write is acknowledged only after the sequence
counter, operation envelope, outbox entry, and integrity hash are committed
in one local transaction. Recovery validates the counter and hash chain
against durable entries; a corrupt tail is quarantined while valid earlier
entries remain synchronizable.

The outbox is a client-side component with its own database file. It never
lives inside the canonical memory database, because a client must be able to
queue writes while the central service is unavailable.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from .canonical import GENESIS_HASH, canonical_json, chain_hash, now_iso
from .errors import OutboxCorruption, OutboxError
from .ids import is_uuid7, uuid7_str
from .schema import SCHEMA_VERSION

QUEUED = "queued_locally"
ACKED = "acked"
QUARANTINED = "quarantined"

_SQL = (
    """
    CREATE TABLE IF NOT EXISTS client_state (
        client_id TEXT PRIMARY KEY,
        last_seq INTEGER NOT NULL DEFAULT 0,
        last_acked_seq INTEGER NOT NULL DEFAULT 0,
        quarantined INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS outbox (
        client_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        op_id TEXT NOT NULL UNIQUE,
        op TEXT NOT NULL,
        prev_hash TEXT NOT NULL,
        hash TEXT NOT NULL,
        state TEXT NOT NULL,
        created_at TEXT NOT NULL,
        acked_at TEXT,
        result TEXT,
        PRIMARY KEY (client_id, seq)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ack_ledger (
        op_id TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        acked_at TEXT NOT NULL,
        result TEXT
    )
    """,
)


class Outbox:
    def __init__(self, path: Path, client_id: str) -> None:
        if not client_id:
            raise OutboxError("client_id is required")
        self.path = Path(path)
        self.client_id = client_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.path), timeout=10.0, isolation_level=None, check_same_thread=False
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA busy_timeout=10000")
        for statement in _SQL:
            self._conn.execute(statement)
        self._conn.execute(
            "INSERT INTO client_state(client_id, last_seq, last_acked_seq, "
            "quarantined, updated_at) VALUES (?,0,0,0,?) "
            "ON CONFLICT(client_id) DO NOTHING",
            (client_id, now_iso()),
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "Outbox":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # --- enqueue ----------------------------------------------------------

    def enqueue(
        self,
        op_type: str,
        *,
        target_record_id: str | None = None,
        payload: dict[str, Any] | None = None,
        base_revision: int | None = None,
        namespace_id: str = "shared",
        environment_id: str = "local",
        agent_id: str | None = None,
        runtime_id: str | None = None,
        idempotency_key: str | None = None,
        authorization_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Commit one operation durably, then report ``queued_locally``."""
        if not op_type:
            raise OutboxError("op_type is required")
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                state = self._conn.execute(
                    "SELECT last_seq, quarantined FROM client_state "
                    "WHERE client_id = ?",
                    (self.client_id,),
                ).fetchone()
                if state is None:
                    raise OutboxError(f"client {self.client_id!r} is not initialized")
                if state["quarantined"]:
                    raise OutboxCorruption(
                        "outbox is quarantined; resolve the corrupt tail before "
                        "queueing new operations"
                    )
                seq = int(state["last_seq"]) + 1
                last = self._conn.execute(
                    "SELECT hash FROM outbox WHERE client_id = ? "
                    "ORDER BY seq DESC LIMIT 1",
                    (self.client_id,),
                ).fetchone()
                prev_hash = GENESIS_HASH if last is None else str(last["hash"])
                op_id = uuid7_str()
                body = {
                    "op_id": op_id,
                    "seq": seq,
                    "environment_id": environment_id,
                    "client_id": self.client_id,
                    "agent_id": agent_id,
                    "runtime_id": runtime_id,
                    "namespace_id": namespace_id,
                    "op_type": op_type,
                    "target_record_id": target_record_id,
                    "base_revision": base_revision,
                    "schema_version": SCHEMA_VERSION,
                    "payload": payload or {},
                    "created_at": now_iso(),
                    "idempotency_key": idempotency_key or uuid7_str(),
                    "authorization_context": authorization_context or {},
                }
                digest = chain_hash(prev_hash, body)
                op = {**body, "prev_hash": prev_hash, "hash": digest}
                self._conn.execute(
                    "INSERT INTO outbox(client_id, seq, op_id, op, prev_hash, "
                    "hash, state, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        self.client_id,
                        seq,
                        op_id,
                        canonical_json(op),
                        prev_hash,
                        digest,
                        QUEUED,
                        body["created_at"],
                    ),
                )
                self._conn.execute(
                    "UPDATE client_state SET last_seq = ?, updated_at = ? "
                    "WHERE client_id = ?",
                    (seq, now_iso(), self.client_id),
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
        return {"state": QUEUED, "seq": seq, "op_id": op_id, "op": op}

    # --- acknowledgement --------------------------------------------------

    def mark_acked(self, op_id: str, result: dict[str, Any] | None = None) -> dict[str, Any]:
        """Record an acknowledgement and advance the checkpoint atomically."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT seq, state FROM outbox WHERE op_id = ? AND client_id = ?",
                    (op_id, self.client_id),
                ).fetchone()
                if row is None:
                    raise OutboxError(f"unknown operation {op_id!r}")
                existing = self._conn.execute(
                    "SELECT result, acked_at FROM ack_ledger WHERE op_id = ?",
                    (op_id,),
                ).fetchone()
                if existing is not None:
                    payload = (
                        json.loads(existing["result"])
                        if existing["result"]
                        else {}
                    )
                    return {
                        "state": ACKED,
                        "op_id": op_id,
                        "duplicate": True,
                        "result": payload,
                        "acked_at": existing["acked_at"],
                    }
                stamp = now_iso()
                self._conn.execute(
                    "UPDATE outbox SET state = ?, acked_at = ?, result = ? "
                    "WHERE op_id = ?",
                    (ACKED, stamp, canonical_json(result or {}), op_id),
                )
                self._conn.execute(
                    "INSERT INTO ack_ledger(op_id, client_id, seq, acked_at, result) "
                    "VALUES (?,?,?,?,?)",
                    (op_id, self.client_id, int(row["seq"]), stamp, canonical_json(result or {})),
                )
                self._conn.execute(
                    "UPDATE client_state SET last_acked_seq = MAX(last_acked_seq, ?), "
                    "updated_at = ? WHERE client_id = ?",
                    (int(row["seq"]), stamp, self.client_id),
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
        return {
            "state": ACKED,
            "op_id": op_id,
            "duplicate": False,
            "result": result or {},
            "acked_at": stamp,
        }

    # --- recovery ---------------------------------------------------------

    def validate(self) -> dict[str, Any]:
        """Validate counter and hash chain; quarantine a corrupt tail.

        Valid entries before the first anomaly remain available. The result
        maps directly to the availability state machine.
        """
        with self._lock:
            state = self._conn.execute(
                "SELECT last_seq, last_acked_seq, quarantined FROM client_state "
                "WHERE client_id = ?",
                (self.client_id,),
            ).fetchone()
            if state is None:
                raise OutboxError(f"client {self.client_id!r} is not initialized")
            rows = self._conn.execute(
                "SELECT seq, op_id, op, prev_hash, hash, state FROM outbox "
                "WHERE client_id = ? ORDER BY seq ASC",
                (self.client_id,),
            ).fetchall()
            last_seq = int(state["last_seq"])
            max_seq = int(rows[-1]["seq"]) if rows else 0
            problem: str | None = None
            bad_seq: int | None = None
            if int(state["quarantined"]):
                problem = "outbox was already quarantined"
                bad_seq = next(
                    (int(r["seq"]) for r in rows if r["state"] == QUARANTINED),
                    None,
                )
            elif last_seq != max_seq:
                problem = (
                    f"sequence counter {last_seq} does not match durable "
                    f"entries {max_seq}"
                )
                bad_seq = max_seq + 1
            else:
                prev = GENESIS_HASH
                expected_seq = 1
                for row in rows:
                    op = json.loads(row["op"])
                    seq = int(row["seq"])
                    if seq != expected_seq:
                        problem = f"sequence gap at {expected_seq}, found {seq}"
                        bad_seq = expected_seq
                        break
                    if row["prev_hash"] != prev:
                        problem = f"hash chain break at seq {seq}"
                        bad_seq = seq
                        break
                    body = {
                        key: value
                        for key, value in op.items()
                        if key not in {"hash", "prev_hash"}
                    }
                    expected_hash = chain_hash(prev, body)
                    if row["hash"] != expected_hash or op.get("hash") != expected_hash:
                        problem = f"integrity hash mismatch at seq {seq}"
                        bad_seq = seq
                        break
                    if not is_uuid7(str(row["op_id"])):
                        problem = f"operation id at seq {seq} is not a UUIDv7"
                        bad_seq = seq
                        break
                    if op.get("seq") != seq or op.get("client_id") != self.client_id:
                        problem = f"operation envelope mismatch at seq {seq}"
                        bad_seq = seq
                        break
                    prev = str(row["hash"])
                    expected_seq += 1

            if problem and bad_seq is not None:
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    self._conn.execute(
                        "UPDATE outbox SET state = ? WHERE client_id = ? AND seq >= ?",
                        (QUARANTINED, self.client_id, bad_seq),
                    )
                    self._conn.execute(
                        "UPDATE client_state SET quarantined = 1, updated_at = ? "
                        "WHERE client_id = ?",
                        (now_iso(), self.client_id),
                    )
                except BaseException:
                    self._conn.execute("ROLLBACK")
                    raise
                else:
                    self._conn.execute("COMMIT")

        return {
            "ok": problem is None,
            "state": "ONLINE_READY" if problem is None else "SYNC_BLOCKED_LOCAL_CORRUPTION",
            "problem": problem,
            "quarantined_from": bad_seq,
            "valid_prefix": (bad_seq - 1) if bad_seq is not None else last_seq,
            "last_seq": last_seq,
            "max_seq": max_seq,
            "entries": len(rows),
            "last_acked_seq": int(state["last_acked_seq"]),
        }

    # --- queries ----------------------------------------------------------

    def pending(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT op FROM outbox WHERE client_id = ? AND state = ? "
                "ORDER BY seq ASC LIMIT ?",
                (self.client_id, QUEUED, limit),
            ).fetchall()
        return [json.loads(row["op"]) for row in rows]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(op)),0) AS bytes, "
                "MIN(created_at) AS oldest FROM outbox "
                "WHERE client_id = ? AND state = ?",
                (self.client_id, QUEUED),
            ).fetchone()
            state = self._conn.execute(
                "SELECT last_seq, last_acked_seq, quarantined FROM client_state "
                "WHERE client_id = ?",
                (self.client_id,),
            ).fetchone()
        return {
            "client_id": self.client_id,
            "pending_count": int(row["n"]),
            "pending_bytes": int(row["bytes"]),
            "oldest_pending": row["oldest"],
            "last_seq": int(state["last_seq"]),
            "last_acked_seq": int(state["last_acked_seq"]),
            "quarantined": bool(state["quarantined"]),
            "journal_mode": str(
                self._conn.execute("PRAGMA journal_mode").fetchone()[0]
            ),
        }
