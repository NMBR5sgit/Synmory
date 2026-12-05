"""Server-side sync engine: idempotent op application and change stream.

Specification §12.4–12.7. The authoritative service applies client outbox
operations with:

* per-client hash-chain validation (sequence continuity plus chain hash —
  the same envelope and chain rules the client outbox enforces locally);
* idempotency keyed by ``op_id`` in an applied-op ledger (§12.4): a duplicate
  operation returns the original result and never creates a second record;
* optimistic concurrency via ``base_revision``; a conflicting revise never
  becomes last-write-wins — it produces a conflict/review record and both
  versions remain preserved for human or policy resolution (§12.7);
* an event-seq change stream with opaque cursor tokens, paging, and batch
  checksums (§12.6).

The ledger lives in a separate database (``root/sync/ledger.db``) because an
operation touches two databases: the canonical store and the ledger. Crash
safety across that boundary:

* ``memory_retain`` is applied with ``idempotency_key = op_id``, so a replay
  after any crash point returns the original record.
* ``memory_revise`` / ``memory_relate`` are claimed in the ledger (status
  ``applying``) before the core apply. If the process dies before the
  confirm, the next push recovers the stale claim by re-applying: relate
  dedupes on the relation edge, and revise detects that the desired state
  already matches (crash-window recovery, §12.5).
* Errors other than conflicts leave the claim open, so an operation whose
  precondition is not yet met (missing target record from another client)
  retries on the next push instead of failing permanently (§12.7).

Conflict classification per §12.7: independent appends never conflict;
concurrent edits to the same record create conflict records; protected
authority and user-confirmed records can only be escalated through the
normal authority rules in the core.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .canonical import (
    GENESIS_HASH,
    canonical_json,
    chain_hash,
    content_hash,
    now_iso,
    sha256_hex,
)
from .errors import ConflictError, SchemaError, SyncChainError, SynmoryError
from .identity import Actor, agent_actor
from .ids import is_uuid7
from .schema import SCHEMA_VERSION

SUPPORTED_OPS = ("memory_retain", "memory_revise", "memory_relate")

# Ledger row statuses.
CLAIMING = "applying"  # in-flight claim; outcome unknown or not yet met
APPLIED = "applied"
CONFLICT = "conflict"


# --- cursor tokens ----------------------------------------------------------

def encode_cursor(seq: int) -> str:
    """Opaque change-stream cursor token (spec §12.6)."""
    token = canonical_json({"v": 1, "seq": int(seq)})
    return base64.urlsafe_b64encode(token.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    if cursor is None or cursor == "":
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        value = json.loads(raw)
        if value.get("v") != 1 or not isinstance(value.get("seq"), int) or value["seq"] < 0:
            raise ValueError("bad cursor")
        return value["seq"]
    except Exception:
        raise SchemaError("invalid change-stream cursor") from None


# --- applied-op ledger ------------------------------------------------------

_LEDGER_SQL = (
    """
    CREATE TABLE IF NOT EXISTS applied_ops (
        op_id TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        op_type TEXT NOT NULL,
        target_record_id TEXT,
        env_id TEXT NOT NULL,
        op TEXT NOT NULL,
        status TEXT NOT NULL,
        result TEXT,
        created_at TEXT NOT NULL,
        confirmed_at TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS applied_ops_client ON applied_ops(client_id, seq)",
    """
    CREATE TABLE IF NOT EXISTS client_checkpoints (
        client_id TEXT PRIMARY KEY,
        env_id TEXT NOT NULL,
        last_seq INTEGER NOT NULL DEFAULT 0,
        last_hash TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
)


class SyncLedger:
    """Durable applied-op ledger and per-client chain checkpoints.

    Separate database from the canonical store (WAL + synchronous=FULL).
    The ledger is the idempotency authority (§12.4): every pushed op_id is
    recorded before its outcome is final, and confirmations advance the
    client's checkpoint atomically with the ledger row.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.path), timeout=10.0, isolation_level=None, check_same_thread=False
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA busy_timeout=10000")
        for statement in _LEDGER_SQL:
            self._conn.execute(statement)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- claims and confirmations -----------------------------------------

    def claim_op(self, op: dict[str, Any]) -> bool:
        """Record an in-flight claim. Returns False if already claimed."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    "INSERT INTO client_checkpoints(client_id, env_id, last_seq, "
                    "last_hash, updated_at) VALUES (?,?,0,?,?) "
                    "ON CONFLICT(client_id) DO NOTHING",
                    (
                        str(op["client_id"]),
                        str(op.get("environment_id", "")),
                        GENESIS_HASH,
                        now_iso(),
                    ),
                )
                cur = self._conn.execute(
                    "INSERT INTO applied_ops(op_id, client_id, seq, op_type, "
                    "target_record_id, env_id, op, status, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(op_id) DO NOTHING",
                    (
                        str(op["op_id"]),
                        str(op["client_id"]),
                        int(op["seq"]),
                        str(op["op_type"]),
                        op.get("target_record_id"),
                        str(op.get("environment_id", "")),
                        canonical_json(op),
                        CLAIMING,
                        now_iso(),
                    ),
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
            return cur.rowcount > 0

    def confirm_op(self, op_id: str, outcome: dict[str, Any]) -> None:
        """Finalize an outcome and advance the client checkpoint atomically."""
        status = str(outcome.get("status", APPLIED))
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT seq, op FROM applied_ops WHERE op_id = ?", (op_id,)
                ).fetchone()
                if row is None:
                    raise SchemaError(f"unknown op {op_id!r} in ledger")
                self._conn.execute(
                    "UPDATE applied_ops SET status = ?, result = ?, confirmed_at = ? "
                    "WHERE op_id = ?",
                    (status, canonical_json(outcome), now_iso(), op_id),
                )
                envelope = json.loads(str(row["op"]))
                self._conn.execute(
                    "INSERT INTO client_checkpoints(client_id, env_id, last_seq, "
                    "last_hash, updated_at) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(client_id) DO UPDATE SET "
                    "last_seq = MAX(last_seq, excluded.last_seq), "
                    "last_hash = excluded.last_hash, "
                    "updated_at = excluded.updated_at",
                    (
                        str(envelope["client_id"]),
                        str(envelope.get("environment_id", "")),
                        int(row["seq"]),
                        str(envelope["hash"]),
                        now_iso(),
                    ),
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    # --- reads --------------------------------------------------------------

    def get_op(self, op_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM applied_ops WHERE op_id = ?", (op_id,)
            ).fetchone()
        if row is None:
            return None
        envelope = json.loads(str(row["op"]))
        return {
            "op_id": row["op_id"],
            "client_id": row["client_id"],
            "seq": int(row["seq"]),
            "op_type": row["op_type"],
            "target_record_id": row["target_record_id"],
            "status": row["status"],
            "op_hash": envelope.get("hash"),
            "envelope": envelope,
            "result": json.loads(row["result"]) if row["result"] else None,
            "confirmed_at": row["confirmed_at"],
        }

    def checkpoint(self, client_id: str) -> tuple[int, str] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT last_seq, last_hash FROM client_checkpoints WHERE client_id = ?",
                (client_id,),
            ).fetchone()
        if row is None:
            return None
        return int(row["last_seq"]), str(row["last_hash"])

    def list_claims(self, client_id: str, status: str = CLAIMING) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT op_id, seq, op FROM applied_ops WHERE client_id = ? AND "
                "status = ? ORDER BY seq ASC",
                (client_id, status),
            ).fetchall()
        return [
            {"op_id": r["op_id"], "seq": int(r["seq"]), "op": json.loads(str(r["op"]))}
            for r in rows
        ]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            counts = self._conn.execute(
                "SELECT status, COUNT(*) AS n FROM applied_ops GROUP BY status"
            ).fetchall()
            checkpoints = self._conn.execute(
                "SELECT client_id, last_seq, last_hash, updated_at "
                "FROM client_checkpoints ORDER BY client_id"
            ).fetchall()
        return {
            "ops": {row["status"]: int(row["n"]) for row in counts},
            "checkpoints": [
                {
                    "client_id": r["client_id"],
                    "last_seq": int(r["last_seq"]),
                    "last_hash": r["last_hash"],
                    "updated_at": r["updated_at"],
                }
                for r in checkpoints
            ],
        }


# --- sync engine ------------------------------------------------------------

class SyncEngine:
    """Applies client outbox operations to the canonical store.

    ``core`` is the authoritative :class:`~synmory.core.MemoryCore`. The
    engine binds one logical environment (spec §12.1); cross-environment
    pushes are rejected at the envelope level.
    """

    def __init__(
        self,
        core: Any,
        ledger: SyncLedger,
        *,
        environment_id: str = "local",
    ) -> None:
        self.core = core
        self.ledger = ledger
        self.environment_id = environment_id
        self._lock = threading.RLock()

    def close(self) -> None:
        self.ledger.close()

    # --- push ---------------------------------------------------------------

    def push(
        self,
        client_id: str,
        ops: list[dict[str, Any]],
        *,
        scopes: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        """Validate and apply one batch of outbox operations.

        Fresh operations (never seen by the ledger) are chain-validated as a
        unit against the client checkpoint; any break rejects the whole
        fresh chain (§12.4). Operations already in the ledger are verified
        against their recorded envelope and resolve to their original
        outcome (§12.5 idempotent replay); an op whose precondition is not
        yet met stays an open claim that retries on the next push (§12.7)
        and never blocks later ops in the chain. Each op produces a per-op
        result so partial failures never abort the batch (§12.6).

        ``scopes`` carries the authenticated session's OAuth scopes; when
        given, applied ops run under a least-privilege actor derived from
        those scopes instead of the full agent permission set (§13.7).
        """
        if not client_id:
            raise SchemaError("client_id is required")
        with self._lock:
            recovered = self._recover_stale(client_id, scopes)
            self._validate_batch(client_id, ops)
            results = [self._process_op(client_id, op, scopes) for op in ops]
            checkpoint = self.ledger.checkpoint(client_id) or (0, GENESIS_HASH)
            return {
                "ok": True,
                "environment_id": self.environment_id,
                "client_id": client_id,
                "results": results,
                "recovered": recovered,
                "checkpoint": {
                    "last_seq": checkpoint[0],
                    "last_hash": checkpoint[1],
                },
            }

    def _validate_batch(self, client_id: str, ops: Any) -> None:
        if not isinstance(ops, list):
            raise SyncChainError("ops must be a list")
        checkpoint = self.ledger.checkpoint(client_id)
        expected_seq = (checkpoint[0] + 1) if checkpoint else 1
        prev = checkpoint[1] if checkpoint else GENESIS_HASH
        for op in ops:
            if not isinstance(op, dict):
                raise SyncChainError(
                    f"op envelope must be an object, got {type(op).__name__}"
                )
            op_id = str(op.get("op_id") or "")
            existing = self.ledger.get_op(op_id)
            if existing is not None:
                # Ledger-known op: the re-pushed envelope must be exactly the
                # recorded one. A field-by-field check would miss a tampered
                # payload carrying a stale hash, and an open CLAIMING op
                # would be re-applied with the mutated envelope; full
                # equality closes both. A matching envelope consumes its
                # chain position only if it sits exactly on the frontier
                # (an open claim); a terminal op is at or behind the
                # frontier.
                if op != existing["envelope"]:
                    raise SyncChainError(
                        f"op {op_id}: envelope does not match the ledger record"
                    )
                if int(op["seq"]) > expected_seq:
                    raise SyncChainError(
                        f"op {op_id}: sequence gap at {expected_seq}, "
                        f"found {op['seq']!r}"
                    )
                if int(op["seq"]) == expected_seq:
                    expected_seq += 1
                    prev = str(op["hash"])
                continue
            if not is_uuid7(op_id):
                raise SyncChainError(f"op_id is not a UUIDv7: {op_id!r}")
            if op.get("client_id") != client_id:
                raise SyncChainError(f"op {op_id}: client_id mismatch")
            if op.get("environment_id") != self.environment_id:
                raise SyncChainError(
                    f"op {op_id}: environment_id mismatch "
                    "(cross-environment push rejected)"
                )
            if op.get("schema_version") != SCHEMA_VERSION:
                raise SyncChainError(
                    f"op {op_id}: unsupported schema_version "
                    f"{op.get('schema_version')!r}"
                )
            seq = op.get("seq")
            if isinstance(seq, bool) or not isinstance(seq, int) or seq != expected_seq:
                raise SyncChainError(
                    f"op {op_id}: sequence gap at {expected_seq}, found {seq!r}"
                )
            if op.get("prev_hash") != prev:
                raise SyncChainError(f"op {op_id}: hash chain break at seq {seq}")
            body = {k: v for k, v in op.items() if k not in ("hash", "prev_hash")}
            expected_hash = chain_hash(prev, body)
            if op.get("hash") != expected_hash:
                raise SyncChainError(
                    f"op {op_id}: integrity hash mismatch at seq {seq}"
                )
            if op.get("op_type") not in SUPPORTED_OPS:
                raise SyncChainError(
                    f"op {op_id}: unsupported op_type {op.get('op_type')!r}"
                )
            expected_seq += 1
            prev = str(op["hash"])

    def _process_op(
        self,
        client_id: str,
        op: dict[str, Any],
        scopes: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        op_id = str(op["op_id"])
        seq = int(op["seq"])
        existing = self.ledger.get_op(op_id)
        if existing is not None and existing["status"] != CLAIMING:
            original = dict(existing["result"] or {})
            original_status = original.pop("status", None)
            original.pop("duplicate", None)
            return {
                **original,
                "op_id": op_id,
                "seq": seq,
                "status": "duplicate",
                "duplicate": True,
                "original_status": original_status,
            }
        self.ledger.claim_op(op)
        try:
            outcome = self._apply_op(op, scopes)
        except SynmoryError as exc:
            # Leave the claim open: an unmet precondition retries on the next
            # push, and the batch result reports the error to the client.
            return {
                "op_id": op_id,
                "seq": seq,
                "status": "error",
                "code": exc.code,
                "message": exc.message,
                "retryable": True,
            }
        self.ledger.confirm_op(op_id, outcome)
        return {"op_id": op_id, "seq": seq, **outcome}

    # --- crash recovery ------------------------------------------------------

    def _recover_stale(
        self,
        client_id: str,
        scopes: tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        """Re-apply in-flight claims from a previous (possibly crashed) push."""
        recovered: list[dict[str, Any]] = []
        for claim in self.ledger.list_claims(client_id, CLAIMING):
            op = claim["op"]
            try:
                outcome = self._apply_op(op, scopes)
            except SynmoryError as exc:
                recovered.append(
                    {
                        "op_id": op["op_id"],
                        "seq": int(op["seq"]),
                        "status": "retry_pending",
                        "code": exc.code,
                        "message": exc.message,
                    }
                )
                continue
            self.ledger.confirm_op(op["op_id"], outcome)
            recovered.append(
                {
                    "op_id": op["op_id"],
                    "seq": int(op["seq"]),
                    "status": outcome.get("status"),
                    "record_id": outcome.get("record_id"),
                }
            )
        return recovered

    # --- operation application -----------------------------------------------

    def _apply_op(
        self, op: dict[str, Any], scopes: tuple[str, ...] | None = None
    ) -> dict[str, Any]:
        op_type = str(op.get("op_type"))
        if op_type == "memory_retain":
            return self._apply_retain(op, scopes)
        if op_type == "memory_revise":
            return self._apply_revise(op, scopes)
        return self._apply_relate(op, scopes)

    def _apply_retain(
        self,
        op: dict[str, Any],
        scopes: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        actor = self._actor_for(op, scopes)
        payload = op.get("payload")
        if not isinstance(payload, dict):
            raise SchemaError("retain op payload must be an object")
        record_type = payload.get("record_type")
        record_payload = payload.get("payload")
        if not isinstance(record_payload, dict):
            raise SchemaError("retain payload must include a 'payload' object")
        result = self.core.retain(
            actor,
            record_type,
            record_payload,
            subtype=payload.get("subtype"),
            namespace_id=str(op.get("namespace_id", "shared")),
            access_scope=payload.get("access_scope"),
            authority=payload.get("authority"),
            confidence=payload.get("confidence", 0.5),
            importance=payload.get("importance"),
            claim_type=payload.get("claim_type"),
            validation_state=payload.get("validation_state", "unvalidated"),
            source=payload.get("source"),
            session_id=payload.get("session_id"),
            operation_id=str(op["op_id"]),
            idempotency_key=str(op["op_id"]),
            retention_class=payload.get("retention_class", "standard"),
            classification=payload.get("classification", "internal"),
            extensions=payload.get("extensions"),
        )
        return {
            "status": APPLIED,
            "record_id": result["id"],
            "duplicate": bool(result.get("duplicate")),
            "result": result,
        }

    def _apply_revise(
        self,
        op: dict[str, Any],
        scopes: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        actor = self._actor_for(op, scopes)
        target = op.get("target_record_id")
        if not target:
            raise SchemaError("revise op requires target_record_id")
        payload = op.get("payload")
        if not isinstance(payload, dict):
            raise SchemaError("revise op payload must be an object")
        store = self.core.store
        head_id = store.current_id(str(target)) or str(target)
        try:
            result = self.core.revise(
                actor,
                head_id,
                payload=payload.get("payload"),
                patch=payload.get("patch"),
                authority=payload.get("authority"),
                confidence=payload.get("confidence"),
                lifecycle=payload.get("lifecycle"),
                expected_revision=op.get("base_revision"),
                reason=payload.get("reason"),
                evidence_refs=payload.get("evidence_refs"),
            )
            return {
                "status": APPLIED,
                "record_id": result["id"],
                "supersedes_id": result.get("supersedes_id"),
                "result": result,
            }
        except ConflictError as exc:
            if self._desired_state_already_applied(op, head_id, payload):
                current = store.get_record(head_id)
                return {
                    "status": APPLIED,
                    "record_id": current["id"] if current else head_id,
                    "duplicate": True,
                    "result": {
                        "status": "revised_duplicate",
                        "id": current["id"] if current else head_id,
                    },
                }
            conflict_id = self._create_conflict_record(
                op, head_id, exc, payload, scopes
            )
            return {
                "status": CONFLICT,
                "conflict_record_id": conflict_id,
                "expected_revision": op.get("base_revision"),
                "actual_revision": exc.detail.get("actual_revision"),
                "message": exc.message,
            }

    def _apply_relate(
        self,
        op: dict[str, Any],
        scopes: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        actor = self._actor_for(op, scopes)
        from_id = op.get("target_record_id")
        payload = op.get("payload")
        if not isinstance(payload, dict):
            raise SchemaError("relate op payload must be an object")
        to_id = payload.get("to_id")
        rel_type = payload.get("rel_type")
        if not from_id or not to_id or not rel_type:
            raise SchemaError(
                "relate op requires target_record_id and payload.to_id and "
                "payload.rel_type"
            )
        existing = self._find_relation(from_id, to_id, str(rel_type), actor.id)
        if existing is not None:
            return {
                "status": APPLIED,
                "relation_id": existing["id"],
                "duplicate": True,
                "result": {"status": "related_duplicate", "relation": existing},
            }
        result = self.core.relate(
            actor,
            str(from_id),
            str(to_id),
            str(rel_type),
            confidence=payload.get("confidence", 0.5),
            authority=payload.get("authority"),
        )
        return {
            "status": APPLIED,
            "relation_id": result["relation"]["id"],
            "result": result,
        }

    # --- conflict handling (§12.7) --------------------------------------------

    def _desired_state_already_applied(
        self, op: dict[str, Any], head_id: str, payload: dict[str, Any]
    ) -> bool:
        """True when a crashed/replayed revise already reached its target state.

        Crash-window recovery (§12.5): if the previous apply committed to the
        store but the ledger confirm did not, the base revision has advanced
        past the op's base_revision. If the current payload is exactly what
        this op would have produced, the op already took effect.
        """
        base_revision = op.get("base_revision")
        if base_revision is None:
            return False
        patch = payload.get("patch")
        new_payload = payload.get("payload")
        if patch is None and new_payload is None:
            return False
        store = self.core.store
        history = store.history(head_id)
        base = next(
            (
                d
                for d in history
                if int(d["revision"]["number"]) == int(base_revision)
            ),
            None,
        )
        if base is None:
            return False
        if new_payload is not None:
            expected = new_payload
        else:
            expected = {**base["payload"], **patch}
        current = store.get_record(head_id)
        return current is not None and current["payload"] == expected

    def _create_conflict_record(
        self,
        op: dict[str, Any],
        head_id: str,
        exc: ConflictError,
        payload: dict[str, Any],
        scopes: tuple[str, ...] | None = None,
    ) -> str:
        """Create the conflict/review record for a concurrent edit (§12.7).

        Both versions remain preserved in history; the review record carries
        the incoming edit for human or policy resolution. It never applies
        the incoming edit (no last-write-wins).
        """
        actor = self._actor_for(op, scopes)
        store = self.core.store
        base_revision = op.get("base_revision")
        current = store.get_record(head_id)
        history = store.history(head_id) if current else []
        base = None
        if base_revision is not None:
            base = next(
                (
                    d
                    for d in history
                    if int(d["revision"]["number"]) == int(base_revision)
                ),
                None,
            )
        conflict_payload = {
            "target_record_id": head_id,
            "requested_target_id": str(op.get("target_record_id")),
            "expected_revision": base_revision,
            "actual_revision": exc.detail.get("actual_revision"),
            "incoming": {
                "op_id": op.get("op_id"),
                "client_id": op.get("client_id"),
                "agent_id": op.get("agent_id"),
                "seq": op.get("seq"),
                "patch": payload.get("patch"),
                "payload": payload.get("payload"),
                "reason": payload.get("reason"),
            },
            "base_payload_hash": (
                content_hash(base["payload"]) if base is not None else None
            ),
            "current_payload_hash": (
                content_hash(current["payload"]) if current is not None else None
            ),
            "resolution": "pending_review",
        }
        result = self.core.retain(
            actor,
            "review",
            conflict_payload,
            namespace_id=(
                current["namespace_id"]
                if current is not None
                else str(op.get("namespace_id", "shared"))
            ),
            subtype="evaluation",
            validation_state="in_review",
            operation_id=str(op.get("op_id")),
        )
        return result["id"]

    # --- change stream (§12.6) ------------------------------------------------

    def changes_since(
        self, cursor: str | None = None, limit: int = 100
    ) -> dict[str, Any]:
        """Incremental fetch of the event change stream.

        ``cursor`` is an opaque token from a previous response (or None for
        the beginning). The response includes a batch checksum so the client
        can verify completeness, and the server checkpoint for watermarking.
        """
        seq = decode_cursor(cursor)
        limit = max(1, min(int(limit), 1000))
        rows = self.core.store.events_since(seq, limit + 1)
        has_more = len(rows) > limit
        batch = rows[:limit]
        events = []
        for row in batch:
            entry = dict(row)
            record_id = row.get("record_id")
            if record_id:
                entry["record_summary"] = self._record_summary(record_id)
            events.append(entry)
        entries = [[e["seq"], e["hash"]] for e in batch]
        return {
            "cursor": cursor,
            "next_cursor": encode_cursor(batch[-1]["seq"]) if batch else encode_cursor(seq),
            "events": events,
            "count": len(events),
            "has_more": has_more,
            "batch_checksum": content_hash({"cursor_seq": seq, "entries": entries}),
            "server_checkpoint": self._server_checkpoint(),
        }

    def _record_summary(self, record_id: str) -> dict[str, Any] | None:
        store = self.core.store
        current_id = store.current_id(record_id) or record_id
        doc = store.get_record(current_id)
        if doc is None:
            return None
        return {
            "id": doc["id"],
            "record_type": doc["record_type"],
            "namespace_id": doc["namespace_id"],
            "revision": int(doc["revision"]["number"]),
            "authority": doc["epistemics"]["authority"],
            "lifecycle": doc["lifecycle"],
            "payload_hash": content_hash(doc["payload"]),
            "content_hash": doc["integrity"]["content_hash"],
        }

    def _server_checkpoint(self) -> dict[str, Any]:
        latest = self.core.store.latest_event()
        if latest is None:
            return {"seq": 0, "hash": GENESIS_HASH}
        return {"seq": latest["seq"], "hash": latest["hash"]}

    # --- helpers --------------------------------------------------------------

    def _actor_for(
        self,
        op: dict[str, Any],
        scopes: tuple[str, ...] | None = None,
    ) -> Actor:
        agent_id = str(op.get("agent_id") or op.get("client_id"))
        namespace_id = str(op.get("namespace_id", "shared"))
        if scopes is not None:
            # Least-privilege actor derived from the session's OAuth scopes
            # (spec §13.7). See synmory.remote.scopes.
            from .remote.scopes import actor_with_scopes

            return actor_with_scopes(
                agent_id,
                instance_id=op.get("runtime_id"),
                scopes=scopes,
                namespace_id=namespace_id,
            )
        return agent_actor(
            agent_id,
            instance_id=op.get("runtime_id"),
            namespaces=frozenset({namespace_id, "shared"}),
        )

    def _find_relation(
        self, from_id: str, to_id: str, rel_type: str, created_by: str
    ) -> dict[str, Any] | None:
        for relation in self.core.store.relations_for(str(from_id)):
            if (
                relation["to_id"] == to_id
                and relation["rel_type"] == rel_type
                and relation.get("created_by") == created_by
            ):
                return relation
        for relation in self.core.store.relations_for(str(to_id)):
            if (
                relation["from_id"] == from_id
                and relation["rel_type"] == rel_type
                and relation.get("created_by") == created_by
            ):
                return relation
        return None

    def status(self) -> dict[str, Any]:
        return {
            "environment_id": self.environment_id,
            "schema_version": SCHEMA_VERSION,
            "ledger": self.ledger.stats(),
        }


def open_sync_engine(
    data_dir: str | Path | None = None,
    *,
    root: Path | None = None,
    environment_id: str = "local",
) -> SyncEngine:
    """Convenience constructor: canonical core plus ledger at ``root/sync``."""
    from .core import open_core
    from .config import resolve_data_dir

    base = root or resolve_data_dir(data_dir)
    core = open_core(base)
    ledger = SyncLedger(Path(base) / "sync" / "ledger.db")
    return SyncEngine(core, ledger, environment_id=environment_id)
