"""SQLite storage: canonical records, revisions, relations, events, indexes.

Durability choices (ADR-0002, still proposed):

* WAL journal so readers never block the writer, with ``synchronous=FULL``
  so a committed transaction survives power loss on the storage device.
* One writer guarded by a process lock; SQLite provides cross-process
  locking and a busy timeout.
* Append-only ``events`` table chained with SHA-256. The chain is verified
  on startup; a broken chain fails readiness instead of pretending health.
* FTS5 lexical index maintained in the same transaction as the record.

The store never chooses its own location. The caller passes an absolute
path derived from ``SYNMORY_DATA_DIR``.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

from .canonical import (
    GENESIS_HASH,
    canonical_json,
    chain_hash,
    content_hash,
    now_iso,
    payload_hash,
)
from .errors import StorageError

# Single source of truth for the lexical index definition. Used both by the
# migration and by the FTS self-heal (which must recreate the exact same
# virtual table after dropping a corrupted one).
FTS5_CREATE = """
    CREATE VIRTUAL TABLE records_fts USING fts5(
        record_id UNINDEXED,
        namespace_id UNINDEXED,
        title,
        body,
        tokenize = 'unicode61'
    )
    """

MIGRATIONS: list[tuple[int, tuple[str, ...]]] = [
    (
        1,
        (
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS records (
                id TEXT PRIMARY KEY,
                record_type TEXT NOT NULL,
                subtype TEXT,
                namespace_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                lifecycle TEXT NOT NULL,
                authority TEXT NOT NULL,
                confidence REAL,
                importance REAL,
                revision INTEGER NOT NULL,
                root_id TEXT NOT NULL,
                parent_id TEXT,
                supersedes_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                event_time TEXT,
                search_text TEXT NOT NULL DEFAULT '',
                doc TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            )
            """,
            "CREATE INDEX IF NOT EXISTS records_ns ON records(namespace_id, deleted)",
            "CREATE INDEX IF NOT EXISTS records_root ON records(root_id, revision)",
            "CREATE INDEX IF NOT EXISTS records_type ON records(record_type)",
            """
            CREATE TABLE IF NOT EXISTS record_revisions (
                record_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                doc TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (record_id, revision)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS relations (
                id TEXT PRIMARY KEY,
                from_id TEXT NOT NULL,
                to_id TEXT NOT NULL,
                rel_type TEXT NOT NULL,
                namespace_id TEXT NOT NULL,
                authority TEXT,
                confidence REAL,
                lifecycle TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                created_by TEXT NOT NULL,
                doc TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS relations_from ON relations(from_id)",
            "CREATE INDEX IF NOT EXISTS relations_to ON relations(to_id)",
            """
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                ts TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                op TEXT NOT NULL,
                record_id TEXT,
                payload TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                hash TEXT NOT NULL
            )
            """,
            FTS5_CREATE.replace("TABLE records_fts", "TABLE IF NOT EXISTS records_fts"),
            """
            CREATE TABLE IF NOT EXISTS handles (
                token TEXT PRIMARY KEY,
                record_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                namespace_id TEXT NOT NULL,
                purpose TEXT NOT NULL,
                issued_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                op TEXT NOT NULL,
                actor_id TEXT,
                detail TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """,
        ),
    ),
    (
        # Phase 1.1 (CM-17): stable capture identity for the dedupe policy.
        # Envelope schema stays 1.0.0; this is an additive column.
        2,
        (
            "ALTER TABLE records ADD COLUMN payload_hash TEXT",
            "CREATE INDEX IF NOT EXISTS records_payload "
            "ON records(payload_hash, namespace_id, deleted)",
        ),
    ),
    (
        # Phase 3 (P3-2): bitemporal query support. The valid interval moves
        # onto `records` columns so as-of queries by valid time are answered
        # in SQL; relation edges gain temporal validity and scope per §7.3.
        # Additive columns; the envelope schema stays 1.1.0.
        3,
        (
            "ALTER TABLE records ADD COLUMN valid_from TEXT",
            "ALTER TABLE records ADD COLUMN valid_until TEXT",
            "CREATE INDEX IF NOT EXISTS records_valid "
            "ON records(valid_from, valid_until)",
            "ALTER TABLE relations ADD COLUMN valid_from TEXT",
            "ALTER TABLE relations ADD COLUMN valid_until TEXT",
            "ALTER TABLE relations ADD COLUMN scope TEXT",
        ),
    ),
    (
        # Phase 3 (P3-5): deletion execution (CM-24) + retention enforcement.
        # Tombstone metadata and the deletion ledger live on the store; the
        # envelope schema stays 1.1.0 (all additive).
        4,
        (
            "ALTER TABLE records ADD COLUMN deleted_at TEXT",
            "ALTER TABLE records ADD COLUMN deleted_by TEXT",
            "ALTER TABLE records ADD COLUMN erasure_level INTEGER",
            "ALTER TABLE records ADD COLUMN expires_at TEXT",
            """
            CREATE TABLE IF NOT EXISTS deletions (
                deletion_id TEXT PRIMARY KEY,
                ts TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                record_id TEXT NOT NULL,
                root_id TEXT NOT NULL,
                namespace_id TEXT NOT NULL,
                erasure_level INTEGER NOT NULL,
                reason TEXT,
                prior_content_hash TEXT,
                event_id TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS deletions_root ON deletions(root_id)",
            "CREATE INDEX IF NOT EXISTS records_expiry "
            "ON records(expires_at, deleted)",
        ),
    ),
    (
        # Phase 4 (P4-2, §10.4): retrieval feedback signals. Feedback rows are
        # a telemetry/audit ledger, never a ranking input: nothing in the
        # store or the retrieval engine reads them back into scores, authority,
        # confidence, or lifecycle, so feedback can never elevate truth or
        # popularity.
        5,
        (
            """
            CREATE TABLE IF NOT EXISTS retrieval_feedback (
                feedback_id TEXT PRIMARY KEY,
                record_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                signal TEXT NOT NULL,
                detail TEXT,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS retrieval_feedback_record "
            "ON retrieval_feedback(record_id)",
            "CREATE INDEX IF NOT EXISTS retrieval_feedback_actor "
            "ON retrieval_feedback(actor_id)",
        ),
    ),
    (
        6,
        (
            """
            CREATE TABLE IF NOT EXISTS consolidation_queue (
                job_id TEXT PRIMARY KEY,
                candidate_id TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL,
                namespace_id TEXT,
                refs TEXT NOT NULL,
                priority REAL NOT NULL,
                reason TEXT,
                state TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                next_attempt_at TEXT,
                lease_holder TEXT,
                lease_expires TEXT,
                last_error TEXT,
                result TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS consolidation_queue_due "
            "ON consolidation_queue(state, next_attempt_at, priority)",
            "CREATE INDEX IF NOT EXISTS consolidation_queue_kind "
            "ON consolidation_queue(kind, state)",
        ),
    ),
]

# Matches the only non-idempotent statement kind in MIGRATIONS (every CREATE
# is IF NOT EXISTS). Used to make migration re-runs converge instead of
# raising "duplicate column name" when the DDL already landed.
_ADD_COLUMN_RE = re.compile(
    r"^\s*ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(\w+)", re.IGNORECASE
)


def _column_already_present(conn: sqlite3.Connection, statement: str) -> bool:
    """True when an ``ADD COLUMN`` targets a column that already exists.

    Only ever matches migration statements authored in this module, so the
    table and column names are module constants, never external input.
    """
    match = _ADD_COLUMN_RE.match(statement)
    if match is None:
        return False
    table, column = match.group(1), match.group(2)
    for row in conn.execute(f"PRAGMA table_info({table})"):
        if row[1] == column:
            return True
    return False


def erasure_envelope(doc: dict[str, Any], ts: str, actor_id: str) -> dict[str, Any]:
    """CM-24 L1/L2: the erasure envelope replacing a deleted record's doc.

    The envelope structure is preserved so the erased doc stays schema-valid
    (``validate_record``) and auditable; the payload — the record's content —
    is emptied, and an ``erased`` marker rides the extensions path. The
    pre-erasure content hash is preserved in the deletion ledger for audit.
    """
    erased = {key: value for key, value in doc.items() if key != "payload"}
    erased["payload"] = {}
    extensions = dict(erased.get("extensions") or {})
    extensions["erased"] = {"erased_at": ts, "erased_by": actor_id}
    erased["extensions"] = extensions
    body = {key: value for key, value in erased.items() if key != "integrity"}
    erased["integrity"] = dict(erased.get("integrity") or {})
    erased["integrity"]["content_hash"] = content_hash(body)
    return erased


class Store:
    """One canonical SQLite database."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self.applied_migrations: list[int] = []
        self._conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            isolation_level=None,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._configure()
        try:
            # Phase 3 (P3-7, spec §7.1): schema migrations MUST be backed up
            # before they run. If this store has pending migrations (an
            # upgrade of an older store), take a consistent snapshot of the
            # database into a directory adjacent to the data root first.
            # A failure here aborts startup before the schema changes
            # (fail-closed).
            pending = self._pending_migrations()
            if pending:
                self._pre_upgrade_backup(pending)
            self.applied_migrations = self.migrate()
            self._backfill_payload_hash()
            if 3 in self.applied_migrations:
                self._backfill_valid_intervals()
            if 4 in self.applied_migrations:
                self._backfill_expiry()
        except Exception:
            self._conn.close()
            self._closed = True
            raise

    # --- connection setup -------------------------------------------------

    def _configure(self) -> None:
        cur = self._conn.cursor()
        cur.execute("PRAGMA busy_timeout=10000")
        # The WAL transition takes an exclusive lock, and SQLite does not
        # invoke the busy handler while waiting for it (measured on 3.50.4):
        # concurrent first opens of a fresh (non-WAL) store can fail
        # immediately. Retry the switch; once the store is WAL, the pragma
        # is a cheap no-op, so the loop only spins during the transition
        # window (up to ~10 s, matching the busy timeout).
        mode = None
        for _attempt in range(40):
            try:
                cur.execute("PRAGMA journal_mode=WAL")
                mode = cur.fetchone()[0]
                break
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower():
                    raise
                time.sleep(0.25)
        if mode is None:
            raise StorageError(
                f"could not enable WAL journal mode at {self.db_path}: "
                "database stayed locked after 40 attempts"
            )
        if str(mode).lower() != "wal":
            cur.close()
            raise StorageError(
                f"could not enable WAL journal mode at {self.db_path}; got {mode!r}"
            )
        cur.execute("PRAGMA synchronous=FULL")
        cur.execute("PRAGMA foreign_keys=ON")
        # R-03: keep the WAL bounded by SQLite's default auto-checkpoint
        # (~4 MB); the 24 h soak additionally monitors WAL size and runs an
        # explicit TRUNCATE checkpoint as a safety net. A long reader can
        # temporarily block a checkpoint; busy_timeout + the monitor cover it.
        cur.execute("PRAGMA wal_autocheckpoint=1000")
        cur.close()

    @property
    def conn(self) -> sqlite3.Connection:
        if self._closed:
            raise StorageError("store is closed")
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            self._conn.close()
            self._closed = True

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # --- transactions -----------------------------------------------------

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Serializable write transaction. Nested calls join the outer one."""
        with self._lock:
            if self._conn.in_transaction:
                yield self._conn
                return
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    # --- migrations -------------------------------------------------------

    def _pending_migrations(self) -> list[int]:
        """Migration versions not yet applied to this store.

        A fresh database file (no tables at all) has nothing to protect and
        simply gets its initial schema. An existing database that has tables
        but no ``schema_migrations`` record cannot be verified, so it is
        refused rather than guessed at (fail closed).
        """
        tables = {
            row[0]
            for row in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if not tables:
            return []
        if "schema_migrations" not in tables:
            raise StorageError(
                "database has tables but no schema_migrations record; "
                "refusing to migrate an unverifiable store"
            )
        done = {
            row[0]
            for row in self._conn.execute("SELECT version FROM schema_migrations")
        }
        return [version for version, _statements in MIGRATIONS if version not in done]

    def _pre_upgrade_backup(self, pending: list[int]) -> Path:
        """Consistent pre-migration snapshot of this database (spec §7.1).

        Copies the whole database — including uncheckpointed WAL pages — via
        SQLite's online backup API into a fresh file under a directory
        ADJACENT to the data root (never inside it, so it is never swept by
        recursive backup/restore operations). A receipt records what was
        protected and which migrations were about to run. Returns the backup
        directory.

        Directory allocation is atomic (``mkdir`` with ``exist_ok=False`` in
        a retry loop): the mkdir itself is the existence check, so concurrent
        first-time opens each win their own snapshot directory instead of
        racing on an exists() test followed by a shared name.
        """
        root = self.db_path.parent.parent  # <root>/database/synmory.db
        backups_root = root.parent / f"{root.name}-backups"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_dir: Path | None = None
        for attempt in range(8):
            name = (
                f"pre-upgrade-{stamp}"
                if attempt == 0
                else f"pre-upgrade-{stamp}-{secrets.token_hex(4)}"
            )
            candidate = backups_root / name
            try:
                candidate.mkdir(parents=True, exist_ok=False)
            except FileExistsError:
                continue
            backup_dir = candidate
            break
        if backup_dir is None:
            raise StorageError(
                "could not allocate a pre-upgrade backup directory under "
                f"{backups_root} after 8 attempts"
            )
        with self._lock:
            # The online backup API does not honor the connection busy
            # timeout: a concurrent writer mid-transaction makes it fail
            # immediately, so retry with backoff instead of losing the
            # pre-upgrade snapshot.
            for _attempt in range(40):
                dest_conn = sqlite3.connect(str(backup_dir / "synmory.db"))
                try:
                    try:
                        self._conn.backup(dest_conn)
                    except sqlite3.OperationalError as exc:
                        if "locked" not in str(exc).lower():
                            raise
                        time.sleep(0.25)
                        continue
                    break
                finally:
                    dest_conn.close()
            else:
                raise StorageError(
                    "pre-upgrade backup could not complete: database locked"
                )
        receipt = {
            "at": now_iso(),
            "source_db": str(self.db_path),
            "pending_versions": pending,
            "db_copy": "synmory.db",
            "sqlite_version": sqlite3.sqlite_version,
        }
        (backup_dir / "receipt.json").write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return backup_dir

    def migrate(self) -> list[int]:
        """Apply pending schema migrations, one version per transaction.

        Idempotent and safe under concurrent first-time opens:

        * the applied-versions set is re-read *after* ``BEGIN IMMEDIATE``
          has acquired the write lock, so a process that computed a stale
          pending list before its rival committed sees the fresh state and
          skips the version instead of dying on already-applied DDL;
        * ``ALTER TABLE ... ADD COLUMN`` statements are skipped when the
          column already exists, so a store whose DDL landed without its
          marker (a half-upgraded store) heals instead of raising
          ``duplicate column name``;
        * every ``CREATE`` statement in MIGRATIONS is ``IF NOT EXISTS``.

        A version is reported as applied only when this process inserted
        its marker, so concurrent first opens converge on the same schema.
        """
        applied: list[int] = []
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            for version, statements in MIGRATIONS:
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    done = {
                        row[0]
                        for row in self._conn.execute(
                            "SELECT version FROM schema_migrations"
                        )
                    }
                    if version in done:
                        self._conn.execute("COMMIT")
                        continue
                    for statement in statements:
                        if not _column_already_present(self._conn, statement):
                            self._conn.execute(statement)
                    self._conn.execute(
                        "INSERT INTO schema_migrations(version, applied_at) "
                        "VALUES (?, ?)",
                        (version, now_iso()),
                    )
                except BaseException:
                    self._conn.execute("ROLLBACK")
                    raise
                else:
                    self._conn.execute("COMMIT")
                    applied.append(version)
        return applied

    def _backfill_payload_hash(self) -> int:
        """Fill ``payload_hash`` for rows written before migration 2.

        Runs on every open and matches only rows whose value is still NULL
        (fresh databases and steady-state stores have none), so it heals a
        crash mid-backfill on the next open. Insert and update paths always
        set the column, so this is a migration backfill, not steady work.
        """
        import json

        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT id, record_type, namespace_id, doc FROM records "
                "WHERE payload_hash IS NULL"
            ).fetchall()
            for row in rows:
                doc = json.loads(row["doc"])
                conn.execute(
                    "UPDATE records SET payload_hash = ? WHERE id = ?",
                    (
                        payload_hash(
                            row["record_type"],
                            doc.get("payload", {}),
                            row["namespace_id"],
                        ),
                        row["id"],
                    ),
                )
        return len(rows)

    def _backfill_valid_intervals(self) -> None:
        """Fill ``valid_from``/``valid_until`` for rows written before migration 3.

        Runs only when migration 3 is newly applied (the Phase 3 upgrade of a
        Phase 1.1/2 store). The insert/update paths always set the columns,
        so this is a one-shot migration backfill, not steady work.
        """
        import json

        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT id, doc FROM records WHERE valid_from IS NULL "
                "OR valid_until IS NULL"
            ).fetchall()
            for row in rows:
                doc = json.loads(row["doc"])
                valid_from = doc.get("valid_from")
                valid_until = doc.get("valid_until")
                if valid_from is not None or valid_until is not None:
                    conn.execute(
                        "UPDATE records SET valid_from = ?, valid_until = ? "
                        "WHERE id = ?",
                        (valid_from, valid_until, row["id"]),
                    )

    def _backfill_expiry(self) -> None:
        """Fill ``expires_at`` for rows written before migration 4.

        Runs only when migration 4 is newly applied (the Phase 3 upgrade of a
        Phase 1.1/2 store). The insert/update paths always set the column,
        so this is a one-shot migration backfill, not steady work.
        """
        import json

        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT id, doc FROM records WHERE expires_at IS NULL"
            ).fetchall()
            for row in rows:
                doc = json.loads(row["doc"])
                expires_at = (doc.get("retention") or {}).get("expires_at")
                if expires_at is not None:
                    conn.execute(
                        "UPDATE records SET expires_at = ? WHERE id = ?",
                        (expires_at, row["id"]),
                    )

    # --- meta -------------------------------------------------------------

    def get_meta(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
        return None if row is None else str(row[0])

    def set_meta(self, key: str, value: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    # --- records ----------------------------------------------------------

    @staticmethod
    def _flatten(value: Any, out: list[str]) -> None:
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                Store._flatten(item, out)
        elif isinstance(value, list):
            for item in value:
                Store._flatten(item, out)

    def index_text(self, doc: dict[str, Any]) -> tuple[str, str, str]:
        title = ""
        for key in ("title", "name", "subject", "heading", "summary"):
            value = doc.get("payload", {}).get(key)
            if isinstance(value, str) and value:
                title = value
                break
        chunks: list[str] = [doc["record_type"], doc.get("subtype") or ""]
        self._flatten(doc.get("payload", {}), chunks)
        body = "\n".join(part for part in chunks if part)
        tags = " ".join(
            str(tag) for tag in doc.get("payload", {}).get("tags", []) or []
        )
        return title, body, tags

    def insert_record(self, doc: dict[str, Any], *, actor_id: str) -> None:
        revision = doc["revision"]
        revision_number = int(revision["number"])
        root_id = str(revision["root_id"])
        title, body, _tags = self.index_text(doc)
        epistemics = doc.get("epistemics", {})
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO records(
                    id, record_type, subtype, namespace_id, owner_id, lifecycle,
                    authority, confidence, importance, revision, root_id,
                    parent_id, supersedes_id, created_at, updated_at, event_time,
                    valid_from, valid_until, expires_at,
                    search_text, doc, content_hash, payload_hash, deleted
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)
                """,
                (
                    doc["id"],
                    doc["record_type"],
                    doc.get("subtype"),
                    doc["namespace_id"],
                    doc["owner_id"],
                    doc["lifecycle"],
                    epistemics.get("authority", "proposed"),
                    epistemics.get("confidence"),
                    doc.get("payload", {}).get("importance"),
                    revision_number,
                    root_id,
                    revision.get("parent_id"),
                    revision.get("supersedes_id"),
                    doc["created_at"],
                    doc["updated_at"],
                    doc.get("event_time"),
                    doc.get("valid_from"),
                    doc.get("valid_until"),
                    (doc.get("retention") or {}).get("expires_at"),
                    body,
                    canonical_json(doc),
                    doc["integrity"]["content_hash"],
                    payload_hash(
                        doc["record_type"],
                        doc.get("payload", {}),
                        doc["namespace_id"],
                    ),
                ),
            )
            conn.execute(
                "INSERT INTO record_revisions(record_id, revision, doc, "
                "content_hash, actor_id, created_at) VALUES (?,?,?,?,?,?)",
                (
                    doc["id"],
                    revision_number,
                    canonical_json(doc),
                    doc["integrity"]["content_hash"],
                    actor_id,
                    now_iso(),
                ),
            )
            conn.execute(
                "INSERT INTO records_fts(record_id, namespace_id, title, body) "
                "VALUES (?,?,?,?)",
                (doc["id"], doc["namespace_id"], title, body),
            )

    def update_record(self, doc: dict[str, Any], *, actor_id: str) -> None:
        """Replace the current document for an existing record id.

        Only used for lifecycle transitions (superseding, staleness) that do
        not change payload content. Payload changes create a new revision.
        """
        title, body, _tags = self.index_text(doc)
        with self.transaction() as conn:
            conn.execute(
                "UPDATE records SET lifecycle = ?, updated_at = ?, doc = ?, "
                "content_hash = ?, search_text = ?, payload_hash = ?, "
                "expires_at = ? WHERE id = ?",
                (
                    doc["lifecycle"],
                    doc["updated_at"],
                    canonical_json(doc),
                    doc["integrity"]["content_hash"],
                    body,
                    payload_hash(
                        doc["record_type"],
                        doc.get("payload", {}),
                        doc["namespace_id"],
                    ),
                    (doc.get("retention") or {}).get("expires_at"),
                    doc["id"],
                ),
            )
            conn.execute("DELETE FROM records_fts WHERE record_id = ?", (doc["id"],))
            conn.execute(
                "INSERT INTO records_fts(record_id, namespace_id, title, body) "
                "VALUES (?,?,?,?)",
                (doc["id"], doc["namespace_id"], title, body),
            )
            # Revision snapshots are immutable: lifecycle transitions are
            # recorded in the events table, never by rewriting history.

    def get_record_row(self, record_id: str) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM records WHERE id = ? AND deleted = 0", (record_id,)
            ).fetchone()

    def get_record(self, record_id: str) -> dict[str, Any] | None:
        row = self.get_record_row(record_id)
        if row is None:
            return None
        import json

        return json.loads(row["doc"])

    def current_id(self, record_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT root_id FROM records WHERE id = ? AND deleted = 0",
                (record_id,),
            ).fetchone()
            if row is None:
                return None
            current = self._conn.execute(
                "SELECT id FROM records WHERE root_id = ? AND deleted = 0 "
                "ORDER BY revision DESC LIMIT 1",
                (row["root_id"],),
            ).fetchone()
        return None if current is None else str(current["id"])

    def find_duplicate(self, hash_value: str, namespace_id: str) -> dict[str, str] | None:
        """First live record with the same capture identity, if any.

        Used by the CM-17 dedupe policy. Matching is scoped to the namespace
        because the same content captured in two namespaces is two memories.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT id, root_id, created_at FROM records "
                "WHERE payload_hash = ? AND namespace_id = ? AND deleted = 0 "
                "ORDER BY created_at ASC, id ASC LIMIT 1",
                (hash_value, namespace_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": str(row["id"]),
            "root_id": str(row["root_id"]),
            "created_at": str(row["created_at"]),
        }

    def history(self, root_or_record_id: str) -> list[dict[str, Any]]:
        import json

        with self._lock:
            row = self._conn.execute(
                "SELECT root_id FROM records WHERE id = ?", (root_or_record_id,)
            ).fetchone()
            root_id = root_or_record_id if row is None else str(row["root_id"])
            rows = self._conn.execute(
                "SELECT doc FROM records WHERE root_id = ? AND deleted = 0 "
                "ORDER BY revision ASC",
                (root_id,),
            ).fetchall()
        return [json.loads(r["doc"]) for r in rows]

    def iter_live_docs(self) -> list[dict[str, Any]]:
        """Documents of every live record: not deleted and not superseded.

        Superseded revisions are excluded, so this is effectively one row
        per root — the current snapshot the derivation DAG is built from
        (Phase 3, P3-3).
        """
        import json

        with self._lock:
            rows = self._conn.execute(
                "SELECT doc FROM records WHERE deleted = 0 "
                "AND lifecycle != 'superseded' ORDER BY id ASC"
            ).fetchall()
        return [json.loads(r["doc"]) for r in rows]

    def iter_relation_rows(self) -> list[dict[str, Any]]:
        """Every relation edge (id, from_id, to_id, rel_type), stable order."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, from_id, to_id, rel_type FROM relations "
                "WHERE lifecycle != 'superseded' ORDER BY id ASC"
            ).fetchall()
        return [
            {
                "id": str(r["id"]),
                "from_id": str(r["from_id"]),
                "to_id": str(r["to_id"]),
                "rel_type": str(r["rel_type"]),
            }
            for r in rows
        ]

    def revision_as_of(self, root_id: str, as_of: str) -> dict[str, Any] | None:
        """The revision of this root that was current at record time ``as_of``.

        Bitemporal "record time" dimension: returns the document of the latest
        revision stored at or before ``as_of``. ``None`` when the record was
        not yet stored by then. Earlier revisions keep their earlier valid
        intervals and evidence — this query only selects among them.
        """
        import json

        with self._lock:
            row = self._conn.execute(
                "SELECT doc FROM records WHERE root_id = ? AND deleted = 0 "
                "AND created_at <= ? ORDER BY created_at DESC, revision DESC "
                "LIMIT 1",
                (root_id, as_of),
            ).fetchone()
        return None if row is None else json.loads(row["doc"])

    def valid_records_at(
        self,
        as_of: str,
        *,
        namespaces: Sequence[str] | None = None,
        limit: int = 50,
    ) -> list[str]:
        """IDs of active records whose valid interval covers ``as_of``.

        Bitemporal "valid time" dimension. A record with no valid bounds is
        applicable at all times. Only the current revision of each root can
        match: superseded revisions carry lifecycle 'superseded'.
        """
        where = [
            "deleted = 0",
            "lifecycle = 'active'",
            "(valid_from IS NULL OR valid_from <= ?)",
            "(valid_until IS NULL OR ? < valid_until)",
        ]
        params: list[Any] = [as_of, as_of]
        if namespaces:
            placeholders = ",".join("?" for _ in namespaces)
            where.append(f"namespace_id IN ({placeholders})")
            params.extend(namespaces)
        params.append(limit)
        sql = (
            "SELECT id FROM records WHERE "
            + " AND ".join(where)
            + " ORDER BY created_at DESC LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [str(r["id"]) for r in rows]

    def lifecycle_records(
        self,
        lifecycles: Sequence[str],
        *,
        namespaces: Sequence[str] | None = None,
        limit: int = 50,
    ) -> list[str]:
        """IDs of records in one of the given lifecycles (stale/disputed/...),
        newest first. The complement of ``valid_records_at`` for reports that
        must see non-active records (e.g. staleness accounting)."""
        placeholders = ",".join("?" for _ in lifecycles)
        where = ["deleted = 0", f"lifecycle IN ({placeholders})"]
        params: list[Any] = list(lifecycles)
        if namespaces:
            ns = ",".join("?" for _ in namespaces)
            where.append(f"namespace_id IN ({ns})")
            params.extend(namespaces)
        params.append(limit)
        sql = (
            "SELECT id FROM records WHERE "
            + " AND ".join(where)
            + " ORDER BY updated_at DESC LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [str(r["id"]) for r in rows]

    def mark_superseded(self, record_id: str) -> None:
        doc = self.get_record(record_id)
        if doc is None:
            return
        from .canonical import content_hash

        doc["lifecycle"] = "superseded"
        doc["updated_at"] = now_iso()
        body = {key: value for key, value in doc.items() if key != "integrity"}
        doc["integrity"] = dict(doc["integrity"])
        doc["integrity"]["content_hash"] = content_hash(body)
        self.update_record(doc, actor_id="system")

    # --- deletion and erasure (P3-5, CM-24) --------------------------------

    def tombstone_root(
        self,
        root_id: str,
        *,
        ts: str,
        actor_id: str,
        erasure_level: int,
        deletion_id: str,
        event_id: str,
        reason: str | None,
        skip_ledger: bool = False,
        skip_neighbors: bool = False,
    ) -> dict[str, Any]:
        """CM-24 step 2+3+5: tombstone a whole root in one transaction.

        Every live revision of the root gets ``deleted = 1`` (all read
        surfaces filter on it, so the record vanishes immediately),
        lifecycle ``pending_deletion``, the tombstone metadata, a consistent
        doc rewrite, and dropped FTS rows. Relation neighbors (R-30) get
        lifecycle ``disputed`` with a tamper-evident event; the deletion
        ledger row is appended in the same transaction.

        ``skip_ledger``/``skip_neighbors`` are used by restore replay, where
        the ledger row already exists (PRIMARY KEY) and the disputed state is
        part of the snapshot.
        """
        import json

        invalidated: list[str] = []
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT id, doc, content_hash FROM records "
                "WHERE root_id = ? AND deleted = 0 ORDER BY revision ASC",
                (root_id,),
            ).fetchall()
            if not rows:
                raise StorageError(f"no live revisions for root {root_id!r}")
            row_ids = [str(r["id"]) for r in rows]
            row_id_set = set(row_ids)
            head_doc = json.loads(rows[-1]["doc"])
            prior_hash = str(rows[-1]["content_hash"])
            for row in rows:
                doc = json.loads(row["doc"])
                doc["lifecycle"] = "pending_deletion"
                body = {
                    key: value for key, value in doc.items() if key != "integrity"
                }
                doc["integrity"] = dict(doc.get("integrity") or {})
                doc["integrity"]["content_hash"] = content_hash(body)
                conn.execute(
                    "UPDATE records SET lifecycle = 'pending_deletion', "
                    "deleted = 1, deleted_at = ?, deleted_by = ?, "
                    "erasure_level = ?, doc = ?, content_hash = ? WHERE id = ?",
                    (
                        ts,
                        actor_id,
                        erasure_level,
                        canonical_json(doc),
                        doc["integrity"]["content_hash"],
                        row["id"],
                    ),
                )
            placeholders = ",".join("?" for _ in row_ids)
            conn.execute(
                f"DELETE FROM records_fts WHERE record_id IN ({placeholders})",
                row_ids,
            )
            if not skip_ledger:
                conn.execute(
                    "INSERT INTO deletions(deletion_id, ts, actor_id, record_id, "
                    "root_id, namespace_id, erasure_level, reason, "
                    "prior_content_hash, event_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        deletion_id,
                        ts,
                        actor_id,
                        rows[-1]["id"],
                        root_id,
                        head_doc.get("namespace_id", "shared"),
                        erasure_level,
                        reason,
                        prior_hash,
                        event_id,
                    ),
                )
            if skip_neighbors:
                return {
                    "tombstoned": row_ids,
                    "invalidated": invalidated,
                    "prior_content_hash": prior_hash,
                }
            rel_rows = conn.execute(
                "SELECT from_id, to_id FROM relations WHERE "
                f"(from_id IN ({placeholders}) OR to_id IN ({placeholders})) "
                "AND lifecycle != 'superseded'",
                [*row_ids, *row_ids],
            ).fetchall()
            neighbor_ids = sorted(
                {
                    str(r["from_id"]) if r["to_id"] in row_id_set else str(r["to_id"])
                    for r in rel_rows
                }
                - row_id_set
            )
            for neighbor_id in neighbor_ids:
                nrow = conn.execute(
                    "SELECT doc, lifecycle FROM records "
                    "WHERE id = ? AND deleted = 0",
                    (neighbor_id,),
                ).fetchone()
                if nrow is None or nrow["lifecycle"] == "pending_deletion":
                    continue
                ndoc = json.loads(nrow["doc"])
                ndoc["lifecycle"] = "disputed"
                ndoc["updated_at"] = ts
                nbody = {
                    key: value for key, value in ndoc.items() if key != "integrity"
                }
                ndoc["integrity"] = dict(ndoc.get("integrity") or {})
                ndoc["integrity"]["content_hash"] = content_hash(nbody)
                conn.execute(
                    "UPDATE records SET lifecycle = 'disputed', updated_at = ?, "
                    "doc = ?, content_hash = ? WHERE id = ?",
                    (
                        ts,
                        canonical_json(ndoc),
                        ndoc["integrity"]["content_hash"],
                        neighbor_id,
                    ),
                )
                self.append_event(
                    op="memory_deletion_dependent_invalidated",
                    actor_id=actor_id,
                    record_id=neighbor_id,
                    payload={
                        "deletion_id": deletion_id,
                        "deleted_root": root_id,
                    },
                )
                invalidated.append(neighbor_id)
        return {
            "tombstoned": row_ids,
            "invalidated": invalidated,
            "prior_content_hash": prior_hash,
        }

    def erase_content(self, record_id: str, *, ts: str, actor_id: str) -> bool:
        """L1 content erasure: overwrite the live doc cell with the erasure
        envelope, blank the search text, and drop the FTS row. Revision
        snapshots are not touched (that is L2)."""
        import json

        with self.transaction() as conn:
            row = conn.execute(
                "SELECT doc FROM records WHERE id = ?", (record_id,)
            ).fetchone()
            if row is None:
                return False
            doc = json.loads(row["doc"])
            erased = erasure_envelope(doc, ts, actor_id)
            conn.execute(
                "UPDATE records SET doc = ?, content_hash = ?, payload_hash = ?, "
                "search_text = '' WHERE id = ?",
                (
                    canonical_json(erased),
                    erased["integrity"]["content_hash"],
                    payload_hash(
                        erased["record_type"], {}, erased["namespace_id"]
                    ),
                    record_id,
                ),
            )
            conn.execute(
                "DELETE FROM records_fts WHERE record_id = ?", (record_id,)
            )
        return True

    def erase_revisions(
        self, record_ids: Sequence[str], *, ts: str, actor_id: str
    ) -> int:
        """L2 history erasure: overwrite the revision snapshots (and the
        per-revision ``records`` doc cells, which are also history) for every
        id of the root with the erasure envelope."""
        import json

        erased = 0
        with self.transaction() as conn:
            for record_id in record_ids:
                row = conn.execute(
                    "SELECT doc FROM records WHERE id = ?", (record_id,)
                ).fetchone()
                if row is None:
                    continue
                doc = json.loads(row["doc"])
                envelope = erasure_envelope(doc, ts, actor_id)
                conn.execute(
                    "UPDATE record_revisions SET doc = ?, content_hash = ? "
                    "WHERE record_id = ?",
                    (
                        canonical_json(envelope),
                        envelope["integrity"]["content_hash"],
                        record_id,
                    ),
                )
                conn.execute(
                    "UPDATE records SET doc = ?, content_hash = ? WHERE id = ?",
                    (
                        canonical_json(envelope),
                        envelope["integrity"]["content_hash"],
                        record_id,
                    ),
                )
                erased += 1
        return erased

    def root_id_any(self, record_id: str) -> str | None:
        """The root id for any revision of a record, live or tombstoned.

        Used by the dependency graph so that deletion of a source still lets
        its dependents resolve to the source's root (for stale marking).
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT root_id FROM records WHERE id = ? LIMIT 1", (record_id,)
            ).fetchone()
        return None if row is None else str(row["root_id"])

    def root_has_live(self, root_id: str) -> bool:
        """True when the root still has any live (deleted=0) revision."""
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM records WHERE root_id = ? AND deleted = 0 LIMIT 1",
                (root_id,),
            ).fetchone()
        return row is not None

    def expired_records(self, now: str) -> list[dict[str, Any]]:
        """Live records whose retention expiry has passed (P3-5).

        Superseded revisions are already out of the live view; the tombstone
        covers the whole root, so the caller dedupes by ``root_id``.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, root_id, namespace_id FROM records "
                "WHERE deleted = 0 AND lifecycle != 'superseded' "
                "AND expires_at IS NOT NULL AND expires_at <= ? "
                "ORDER BY expires_at ASC, id ASC",
                (now,),
            ).fetchall()
        return [
            {
                "id": str(r["id"]),
                "root_id": str(r["root_id"]),
                "namespace_id": str(r["namespace_id"]),
            }
            for r in rows
        ]

    def deletion_rows(self) -> list[dict[str, Any]]:
        """Every deletion ledger row, oldest first. Never purged."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM deletions ORDER BY ts ASC, deletion_id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def known_backups(self) -> list[dict[str, Any]]:
        """Backups this store registered at creation time (meta `backup:*`)."""
        import json

        with self._lock:
            rows = self._conn.execute(
                "SELECT key, value FROM meta WHERE key LIKE 'backup:%' "
                "ORDER BY key ASC"
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                out.append(json.loads(row["value"]))
            except (ValueError, TypeError):
                continue
        return out

    # --- relations --------------------------------------------------------

    def insert_relation(self, doc: dict[str, Any]) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO relations(id, from_id, to_id, rel_type, "
                "namespace_id, authority, confidence, lifecycle, created_at, "
                "created_by, valid_from, valid_until, scope, doc) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    doc["id"],
                    doc["from_id"],
                    doc["to_id"],
                    doc["rel_type"],
                    doc["namespace_id"],
                    doc.get("authority"),
                    doc.get("confidence"),
                    doc.get("lifecycle", "active"),
                    doc["created_at"],
                    doc["created_by"],
                    doc.get("valid_from"),
                    doc.get("valid_until"),
                    doc.get("scope"),
                    canonical_json(doc),
                ),
            )

    def relations_for(self, record_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        import json

        with self._lock:
            rows = self._conn.execute(
                "SELECT doc FROM relations WHERE (from_id = ? OR to_id = ?) "
                "AND lifecycle = 'active' ORDER BY created_at ASC LIMIT ?",
                (record_id, record_id, limit),
            ).fetchall()
        return [json.loads(r["doc"]) for r in rows]

    # --- entity resolution (P4-3, §11.1) ----------------------------------

    def find_same_as(self, a: str, b: str) -> dict[str, Any] | None:
        """The active ``same_as`` edge between two records, either direction."""
        import json

        with self._lock:
            rows = self._conn.execute(
                "SELECT doc FROM relations WHERE rel_type = 'same_as' "
                "AND lifecycle = 'active' AND ((from_id = ? AND to_id = ?) "
                "OR (from_id = ? AND to_id = ?))",
                (a, b, b, a),
            ).fetchall()
        if not rows:
            return None
        return json.loads(rows[0]["doc"])

    def entity_records(
        self,
        *,
        namespace_id: str,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """All live entity records in one namespace (candidate scan)."""
        import json

        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM records WHERE record_type = 'entity' "
                "AND deleted = 0 AND lifecycle = 'active' "
                "AND namespace_id = ? ORDER BY id ASC LIMIT ?",
                (namespace_id, limit * 3),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            doc = self.get_record(row["id"])
            if doc is not None:
                out.append(doc)
                if len(out) >= limit:
                    break
        return out

    # --- lexical search ---------------------------------------------------

    @staticmethod
    def _match_expression(query: str) -> str:
        import re

        terms = re.findall(r"[\w\u00c0-\uffff]+", query, flags=re.UNICODE)
        if not terms:
            return ""
        # Quote every term: user input never reaches FTS5 as syntax.
        return " OR ".join('"' + term.replace('"', '""') + '"' for term in terms[:32])

    def fts_search(
        self, query: str, *, namespaces: Sequence[str], limit: int = 20
    ) -> list[dict[str, Any]]:
        match = self._match_expression(query)
        if not match:
            return []
        placeholders = ",".join("?" for _ in namespaces)
        sql = (
            "SELECT records_fts.record_id AS record_id, "
            "bm25(records_fts) AS score, r.search_text AS search_text "
            "FROM records_fts JOIN records r ON r.id = records_fts.record_id "
            "WHERE records_fts MATCH ? AND r.deleted = 0 "
            f"AND r.namespace_id IN ({placeholders}) "
            "ORDER BY score ASC LIMIT ?"
        )
        params: list[Any] = [match, *namespaces, limit]
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [
            {
                "record_id": str(row["record_id"]),
                "score": float(-row["score"]),
                "search_text": str(row["search_text"]),
            }
            for row in rows
        ]

    def exact_search(
        self, query: str, *, namespaces: Sequence[str], limit: int = 20
    ) -> list[dict[str, Any]]:
        placeholders = ",".join("?" for _ in namespaces)
        sql = (
            "SELECT id, search_text FROM records WHERE deleted = 0 "
            f"AND namespace_id IN ({placeholders}) "
            "AND instr(lower(search_text), lower(?)) > 0 "
            "ORDER BY length(search_text) ASC, updated_at DESC LIMIT ?"
        )
        params = [*namespaces, query, limit]
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [
            {
                "record_id": str(row["id"]),
                "score": 1.0,
                "search_text": str(row["search_text"]),
            }
            for row in rows
        ]

    # --- structured / temporal / relational candidates (Phase 4, P4-1) -----

    _CANDIDATE_COLS = (
        "id, record_type, subtype, authority, confidence, importance, "
        "updated_at, lifecycle"
    )

    @staticmethod
    def _candidate_rows(rows) -> list[dict[str, Any]]:
        return [
            {
                "record_id": str(r["id"]),
                "record_type": str(r["record_type"]),
                "subtype": r["subtype"],
                "authority": r["authority"],
                "confidence": r["confidence"],
                "importance": r["importance"],
                "updated_at": str(r["updated_at"]),
                "lifecycle": str(r["lifecycle"]),
            }
            for r in rows
        ]

    def structured_candidates(
        self,
        *,
        record_types: Sequence[str] | None = None,
        subtypes: Sequence[str] | None = None,
        authorities: Sequence[str] | None = None,
        lifecycles: Sequence[str] | None = None,
        owners: Sequence[str] | None = None,
        min_importance: float | None = None,
        namespaces: Sequence[str],
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Structured metadata filtering (spec §10.1 tier 2).

        Deterministic ordering: confidence desc (nulls last), importance desc
        (nulls last), updated_at desc, id asc. Superseded revisions are
        included like the lexical tiers; the caller resolves current ids.
        """
        clauses = ["deleted = 0"]
        params: list[Any] = []

        def _in(column: str, values: Sequence[str]) -> None:
            marks = ",".join("?" for _ in values)
            clauses.append(f"{column} IN ({marks})")
            params.extend(values)

        if record_types:
            _in("record_type", record_types)
        if subtypes:
            _in("subtype", subtypes)
        if authorities:
            _in("authority", authorities)
        if lifecycles:
            _in("lifecycle", lifecycles)
        if owners:
            _in("owner_id", owners)
        if namespaces is not None:
            _in("namespace_id", namespaces)
        if min_importance is not None:
            clauses.append("importance >= ?")
            params.append(float(min_importance))
        sql = (
            f"SELECT {self._CANDIDATE_COLS} FROM records WHERE "
            + " AND ".join(clauses)
            + " ORDER BY (confidence IS NULL), confidence DESC, "
            "  (importance IS NULL), importance DESC, updated_at DESC, id ASC"
            + " LIMIT ?"
        )
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return self._candidate_rows(rows)

    def temporal_candidates(
        self,
        *,
        as_of: str | None = None,
        updated_since: str | None = None,
        updated_before: str | None = None,
        created_since: str | None = None,
        created_before: str | None = None,
        namespaces: Sequence[str],
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Temporal search and interval filtering (spec §10.1 tier 6).

        ``as_of`` selects records whose valid interval covers the instant
        (records without a valid interval are always considered valid). The
        other windows are applied as additional conjunctions.
        """
        clauses = ["deleted = 0"]
        params: list[Any] = []
        if as_of is not None:
            clauses.append("(valid_from IS NULL OR valid_from <= ?)")
            clauses.append("(valid_until IS NULL OR valid_until > ?)")
            params.extend((as_of, as_of))
        if updated_since is not None:
            clauses.append("updated_at >= ?")
            params.append(updated_since)
        if updated_before is not None:
            clauses.append("updated_at < ?")
            params.append(updated_before)
        if created_since is not None:
            clauses.append("created_at >= ?")
            params.append(created_since)
        if created_before is not None:
            clauses.append("created_at < ?")
            params.append(created_before)
        if namespaces is not None:
            marks = ",".join("?" for _ in namespaces)
            clauses.append(f"namespace_id IN ({marks})")
            params.extend(namespaces)
        sql = (
            f"SELECT {self._CANDIDATE_COLS} FROM records WHERE "
            + " AND ".join(clauses)
            + " ORDER BY updated_at DESC, id ASC LIMIT ?"
        )
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return self._candidate_rows(rows)

    def entity_neighbors(
        self,
        entity_id: str,
        *,
        namespaces: Sequence[str] | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Entity-centric retrieval (spec §10.1 tier 4): every active record
        linked to ``entity_id`` by an active relation, either direction."""
        clauses = ["lifecycle = 'active'", "(from_id = ? OR to_id = ?)"]
        params: list[Any] = [entity_id, entity_id]
        if namespaces is not None:
            marks = ",".join("?" for _ in namespaces)
            clauses.append(f"namespace_id IN ({marks})")
            params.extend(namespaces)
        sql = (
            "SELECT id, from_id, to_id, rel_type, confidence FROM relations "
            "WHERE " + " AND ".join(clauses) + " LIMIT ?"
        )
        params.append(limit * 2)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            other = row["to_id"] if row["from_id"] == entity_id else row["from_id"]
            out.append(
                {
                    "other_id": str(other),
                    "relation_id": str(row["id"]),
                    "relation_type": str(row["rel_type"]),
                    "confidence": row["confidence"],
                    "direction": "out" if row["from_id"] == entity_id else "in",
                }
            )
        out.sort(
            key=lambda item: (
                item["confidence"] is None,
                -(item["confidence"] or 0.0),
                item["other_id"],
            )
        )
        return out[:limit]

    def graph_walk(
        self,
        start_id: str,
        *,
        max_hops: int = 1,
        namespaces: Sequence[str] | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Graph/relationship traversal (spec §10.1 tier 5).

        Breadth-first over active relations, up to ``max_hops`` edges. Returns
        reached records with their FULL relation path (one edge dict per hop).
        Deterministic: hops first, then relation id; the first path found for
        a record wins (no cycles, no duplicate records).
        """
        clauses = ["lifecycle = 'active'", "(from_id = ? OR to_id = ?)"]
        ns_marks = ",".join("?" for _ in namespaces) if namespaces is not None else None
        sql = (
            "SELECT id, from_id, to_id, rel_type, confidence FROM relations "
            "WHERE " + " AND ".join(clauses)
            + (f" AND namespace_id IN ({ns_marks})" if ns_marks else "")
            + " ORDER BY id ASC"
        )
        visited = {str(start_id)}
        frontier: list[tuple[str, list[dict[str, Any]]]] = [(str(start_id), [])]
        found: list[dict[str, Any]] = []
        with self._lock:
            for _hop in range(1, max(1, max_hops) + 1):
                next_frontier: list[tuple[str, list[dict[str, Any]]]] = []
                for node, parent_path in frontier:
                    params: list[Any] = [node, node]
                    if ns_marks:
                        params.extend(namespaces)
                    for row in self._conn.execute(sql, params):
                        other = row["to_id"] if row["from_id"] == node else row["from_id"]
                        other = str(other)
                        if other in visited:
                            continue
                        edge = {
                            "relation_id": str(row["id"]),
                            "relation_type": str(row["rel_type"]),
                            "from_id": str(row["from_id"]),
                            "to_id": str(row["to_id"]),
                            "direction": "out" if row["from_id"] == node else "in",
                        }
                        path = parent_path + [edge]
                        found.append(
                            {
                                "record_id": other,
                                "path": path,
                                "confidence": row["confidence"],
                            }
                        )
                        next_frontier.append((other, path))
                        visited.add(other)
                if len(found) >= limit or not next_frontier:
                    break
                frontier = next_frontier
        return found[:limit]

    def contradiction_neighbors(
        self,
        record_ids: Sequence[str],
        *,
        namespaces: Sequence[str] | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Contradiction/counterevidence search (spec §10.1 tier 11): active
        `contradicts` relations incident to any of the given records."""
        if not record_ids:
            return []
        marks = ",".join("?" for _ in record_ids)
        clauses = [
            "lifecycle = 'active'",
            "rel_type = 'contradicts'",
            f"(from_id IN ({marks}) OR to_id IN ({marks}))",
        ]
        params: list[Any] = [*record_ids, *record_ids]
        if namespaces is not None:
            ns_marks = ",".join("?" for _ in namespaces)
            clauses.append(f"namespace_id IN ({ns_marks})")
            params.extend(namespaces)
        sql = (
            "SELECT id, from_id, to_id, confidence FROM relations WHERE "
            + " AND ".join(clauses)
            + " ORDER BY confidence DESC, id ASC LIMIT ?"
        )
        params.append(limit)
        wanted = set(record_ids)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            if row["from_id"] in wanted:
                record_id, other = str(row["from_id"]), str(row["to_id"])
            else:
                record_id, other = str(row["to_id"]), str(row["from_id"])
            out.append(
                {
                    "record_id": record_id,
                    "other_id": other,
                    "relation_id": str(row["id"]),
                    "confidence": row["confidence"],
                }
            )
        return out

    # --- events -----------------------------------------------------------

    def append_event(
        self,
        *,
        op: str,
        actor_id: str,
        record_id: str | None,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        from .ids import uuid7_str

        with self.transaction() as conn:
            row = conn.execute(
                "SELECT hash FROM events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = GENESIS_HASH if row is None else str(row["hash"])
            event_body = {
                "op": op,
                "actor_id": actor_id,
                "record_id": record_id,
                "payload": payload,
                "ts": now_iso(),
            }
            event_id = uuid7_str()
            digest = chain_hash(prev_hash, event_body)
            conn.execute(
                "INSERT INTO events(event_id, ts, actor_id, op, record_id, "
                "payload, prev_hash, hash) VALUES (?,?,?,?,?,?,?,?)",
                (
                    event_id,
                    event_body["ts"],
                    actor_id,
                    op,
                    record_id,
                    canonical_json(payload),
                    prev_hash,
                    digest,
                ),
            )
            return {
                "event_id": event_id,
                "hash": digest,
                "prev_hash": prev_hash,
                "ts": event_body["ts"],
            }

    def verify_event_chain(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT seq, event_id, ts, actor_id, op, record_id, payload, "
                "prev_hash, hash FROM events ORDER BY seq ASC"
            ).fetchall()
        prev = GENESIS_HASH
        for row in rows:
            import json

            body = {
                "op": row["op"],
                "actor_id": row["actor_id"],
                "record_id": row["record_id"],
                "payload": json.loads(row["payload"]),
                "ts": row["ts"],
            }
            expected = chain_hash(prev, body)
            if row["prev_hash"] != prev or row["hash"] != expected:
                return {
                    "ok": False,
                    "events": len(rows),
                    "first_bad_seq": int(row["seq"]),
                }
            prev = str(row["hash"])
        return {"ok": True, "events": len(rows), "first_bad_seq": None}

    def events_since(self, seq: int, limit: int) -> list[dict[str, Any]]:
        """Change stream: events with seq strictly greater than ``seq``.

        Used by the sync engine (spec §12.6) to serve incremental fetches
        keyed on an opaque cursor derived from the event sequence number.
        """
        import json

        with self._lock:
            rows = self._conn.execute(
                "SELECT seq, event_id, ts, actor_id, op, record_id, payload, "
                "prev_hash, hash FROM events WHERE seq > ? ORDER BY seq ASC "
                "LIMIT ?",
                (seq, limit),
            ).fetchall()
        return [
            {
                "seq": int(r["seq"]),
                "event_id": r["event_id"],
                "ts": r["ts"],
                "actor_id": r["actor_id"],
                "op": r["op"],
                "record_id": r["record_id"],
                "payload": json.loads(r["payload"]),
                "prev_hash": r["prev_hash"],
                "hash": r["hash"],
            }
            for r in rows
        ]

    def latest_event(self) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return {"seq": int(row["seq"]), "hash": str(row["hash"])}

    # --- handles ----------------------------------------------------------

    def insert_handle(self, row: dict[str, Any]) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO handles(token, record_id, actor_id, namespace_id, "
                "purpose, issued_at, expires_at) VALUES (?,?,?,?,?,?,?)",
                (
                    row["token"],
                    row["record_id"],
                    row["actor_id"],
                    row["namespace_id"],
                    row["purpose"],
                    row["issued_at"],
                    row["expires_at"],
                ),
            )

    def get_handle(self, token: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM handles WHERE token = ?", (token,)
            ).fetchone()
        return None if row is None else {key: row[key] for key in row.keys()}

    def purge_expired_handles(self) -> int:
        with self.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM handles WHERE expires_at < ?", (now_iso(),)
            )
        return int(cur.rowcount)

    # --- telemetry --------------------------------------------------------

    def record_telemetry(self, op: str, actor_id: str | None, detail: dict[str, Any]) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO telemetry(ts, op, actor_id, detail) VALUES (?,?,?,?)",
                (now_iso(), op, actor_id, canonical_json(detail)),
            )

    def telemetry_since(self, op: str, actor_id: str, since_iso: str) -> int:
        """Count telemetry rows for (op, actor) at or after a UTC timestamp.

        ISO timestamps share one format, so string comparison orders them.
        Used by the CM-17 rate limit.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM telemetry "
                "WHERE op = ? AND actor_id = ? AND ts >= ?",
                (op, actor_id, since_iso),
            ).fetchone()
        return int(row["n"]) if row is not None else 0

    def recent_telemetry(self, limit: int = 50) -> list[dict[str, Any]]:
        import json

        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, op, actor_id, detail FROM telemetry "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "ts": row["ts"],
                "op": row["op"],
                "actor_id": row["actor_id"],
                "detail": json.loads(row["detail"]),
            }
            for row in rows
        ]

    # --- retrieval feedback (P4-2, §10.4) --------------------------------
    #
    # Feedback rows are append-only audit/telemetry. NOTHING reads them back
    # into ranking, authority, confidence, or lifecycle, which is what keeps
    # feedback from elevating truth or popularity.

    def insert_feedback(self, row: dict[str, Any]) -> dict[str, Any]:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO retrieval_feedback(feedback_id, record_id, "
                "actor_id, signal, detail, created_at) VALUES (?,?,?,?,?,?)",
                (
                    row["feedback_id"],
                    row["record_id"],
                    row["actor_id"],
                    row["signal"],
                    row.get("detail"),
                    row["created_at"],
                ),
            )
        return {
            "feedback_id": row["feedback_id"],
            "record_id": row["record_id"],
            "actor_id": row["actor_id"],
            "signal": row["signal"],
            "detail": row.get("detail"),
            "created_at": row["created_at"],
        }

    def feedback_rows(self, record_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT feedback_id, record_id, actor_id, signal, detail, "
                "created_at FROM retrieval_feedback WHERE record_id = ? "
                "ORDER BY created_at ASC, feedback_id ASC",
                (record_id,),
            ).fetchall()
        return [
            {
                "feedback_id": r["feedback_id"],
                "record_id": r["record_id"],
                "actor_id": r["actor_id"],
                "signal": r["signal"],
                "detail": r["detail"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def feedback_stats(self, record_id: str | None = None) -> dict[str, Any]:
        """Aggregate feedback for P4-6 analysis.

        The stats expose per-actor and per-(actor, signal) counts on purpose:
        a popularity-bias guard needs to see how many DISTINCT actors sent a
        signal, not just the raw signal volume.
        """
        with self._lock:
            if record_id is None:
                rows = self._conn.execute(
                    "SELECT record_id, actor_id, signal FROM retrieval_feedback"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT record_id, actor_id, signal FROM retrieval_feedback "
                    "WHERE record_id = ?",
                    (record_id,),
                ).fetchall()
        per_record: dict[str, dict[str, Any]] = {}
        for r in rows:
            entry = per_record.setdefault(
                r["record_id"],
                {"signals": {}, "actors": {}, "actor_signals": {}},
            )
            entry["signals"][r["signal"]] = entry["signals"].get(r["signal"], 0) + 1
            entry["actors"][r["actor_id"]] = entry["actors"].get(r["actor_id"], 0) + 1
            pair = f"{r['actor_id']}::{r['signal']}"
            entry["actor_signals"][pair] = entry["actor_signals"].get(pair, 0) + 1
        return {
            "records": per_record,
            "total_rows": len(rows),
        }

    # --- consolidation queue (P4-4, §11.2) ---------------------------------

    def insert_consolidation_job(self, row: dict[str, Any]) -> dict[str, Any]:
        """Insert a queue job. Idempotent by ``candidate_id``: a second insert
        for the same candidate returns the existing job instead of a duplicate."""
        import json

        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO consolidation_queue("
                "job_id, candidate_id, kind, namespace_id, refs, priority, "
                "reason, state, attempts, max_attempts, next_attempt_at, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,0,?,?,?,?)",
                (
                    row["job_id"],
                    row["candidate_id"],
                    row["kind"],
                    row.get("namespace_id"),
                    json.dumps(row["refs"], sort_keys=True),
                    row["priority"],
                    row.get("reason"),
                    row["state"] if "state" in row else "pending",
                    row.get("max_attempts", 3),
                    row.get("next_attempt_at"),
                    row["created_at"],
                    row["created_at"],
                ),
            )
            fetched = self._conn.execute(
                "SELECT * FROM consolidation_queue WHERE candidate_id = ?",
                (row["candidate_id"],),
            ).fetchone()
        return self._consolidation_job_row(fetched)

    def consolidation_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM consolidation_queue WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        return self._consolidation_job_row(row)

    def due_consolidation_jobs(
        self, now_iso: str, *, limit: int = 10
    ) -> list[dict[str, Any]]:
        """Pending jobs whose next_attempt_at has arrived, highest priority
        first, then FIFO by created_at, then job_id (fully deterministic)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM consolidation_queue "
                "WHERE state = 'pending' AND (next_attempt_at IS NULL "
                "OR next_attempt_at <= ?) "
                "ORDER BY priority DESC, created_at ASC, job_id ASC LIMIT ?",
                (now_iso, limit),
            ).fetchall()
        return [self._consolidation_job_row(r) for r in rows]

    def lease_consolidation_job(
        self, job_id: str, holder: str, expires: str
    ) -> bool:
        """pending -> leased, guarded so a race loses cleanly."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE consolidation_queue SET state = 'leased', "
                "lease_holder = ?, lease_expires = ?, updated_at = ? "
                "WHERE job_id = ? AND state = 'pending'",
                (holder, expires, expires, job_id),
            )
        return cur.rowcount == 1

    def heartbeat_consolidation_job(
        self, job_id: str, holder: str, expires: str
    ) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE consolidation_queue SET lease_expires = ?, updated_at = ? "
                "WHERE job_id = ? AND state = 'leased' AND lease_holder = ?",
                (expires, expires, job_id, holder),
            )
        return cur.rowcount == 1

    def complete_consolidation_job(
        self, job_id: str, holder: str, result: Any, ts: str
    ) -> bool:
        import json

        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE consolidation_queue SET state = 'succeeded', "
                "result = ?, lease_holder = NULL, lease_expires = NULL, "
                "updated_at = ? WHERE job_id = ? AND state = 'leased' "
                "AND lease_holder = ?",
                (json.dumps(result, sort_keys=True) if result is not None else None,
                 ts, job_id, holder),
            )
        return cur.rowcount == 1

    def fail_consolidation_job(
        self,
        job_id: str,
        holder: str,
        *,
        error: str,
        next_attempt_at: str | None,
        dead_letter: bool,
        ts: str,
    ) -> bool:
        """leased -> pending (with backoff) or dead_letter, attempts+1."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE consolidation_queue SET state = ?, attempts = attempts + 1, "
                "next_attempt_at = ?, lease_holder = NULL, lease_expires = NULL, "
                "last_error = ?, updated_at = ? WHERE job_id = ? AND state = 'leased' "
                "AND lease_holder = ?",
                (
                    "dead_letter" if dead_letter else "pending",
                    next_attempt_at,
                    error,
                    ts,
                    job_id,
                    holder,
                ),
            )
        return cur.rowcount == 1

    def reap_expired_consolidation_jobs(self, now_iso: str) -> list[str]:
        """Leases whose expiry passed return to pending (attempts kept)."""
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT job_id FROM consolidation_queue "
                "WHERE state = 'leased' AND lease_expires IS NOT NULL "
                "AND lease_expires <= ?",
                (now_iso,),
            ).fetchall()
            for row in rows:
                self._conn.execute(
                    "UPDATE consolidation_queue SET state = 'pending', "
                    "lease_holder = NULL, lease_expires = NULL, updated_at = ? "
                    "WHERE job_id = ?",
                    (now_iso, row["job_id"]),
                )
        return [r["job_id"] for r in rows]

    def consolidation_job_stats(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT state, COUNT(*) AS n FROM consolidation_queue "
                "GROUP BY state"
            ).fetchall()
            pending_by_kind = self._conn.execute(
                "SELECT kind, COUNT(*) AS n FROM consolidation_queue "
                "WHERE state IN ('pending', 'leased') GROUP BY kind"
            ).fetchall()
        return {
            "by_state": {r["state"]: r["n"] for r in rows},
            "open_by_kind": {r["kind"]: r["n"] for r in pending_by_kind},
        }

    @staticmethod
    def _consolidation_job_row(row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        import json

        return {
            "job_id": row["job_id"],
            "candidate_id": row["candidate_id"],
            "kind": row["kind"],
            "namespace_id": row["namespace_id"],
            "refs": json.loads(row["refs"]),
            "priority": row["priority"],
            "reason": row["reason"],
            "state": row["state"],
            "attempts": row["attempts"],
            "max_attempts": row["max_attempts"],
            "next_attempt_at": row["next_attempt_at"],
            "lease_holder": row["lease_holder"],
            "lease_expires": row["lease_expires"],
            "last_error": row["last_error"],
            "result": (
                json.loads(row["result"]) if row["result"] is not None else None
            ),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def latest_activity_ts(self) -> str | None:
        """Most recent event timestamp (idle detection, §11.2)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT MAX(ts) AS ts FROM events"
            ).fetchone()
        return None if row is None else row["ts"]

    # --- integrity / recovery --------------------------------------------

    def rebuild_fts(self) -> int:
        """Atomically rebuild the FTS5 index from the ``records`` table.

        The FTS index is fully derived from ``records`` (``doc`` is stored as
        the canonical envelope), so a rebuild is deterministic and safe. It is
        used as a self-heal after a writer crash mid-write leaves the FTS5
        inverted index malformed; it is never used for ordinary writes.

        A corrupted FTS5 table cannot be repaired by ``DELETE``/``INSERT``
        through the FTS5 API (the API itself raises "database disk image is
        malformed"), so the virtual table is dropped and recreated; the drop
        discards the corrupted shadow tables.
        """
        import json

        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT id, namespace_id, doc FROM records WHERE deleted = 0"
            ).fetchall()
            conn.execute("DROP TABLE IF EXISTS records_fts")
            conn.execute(FTS5_CREATE)
            inserted = 0
            for row in rows:
                doc = json.loads(row["doc"])
                title, body, _tags = self.index_text(doc)
                conn.execute(
                    "INSERT INTO records_fts(record_id, namespace_id, title, body) "
                    "VALUES (?,?,?,?)",
                    (row["id"], row["namespace_id"], title, body),
                )
                inserted += 1
        return inserted

    @staticmethod
    def _is_fts_corruption(integrity: str) -> bool:
        low = integrity.lower()
        return "fts5" in low or "records_fts" in low

    def _ensure_integrity(self) -> tuple[str, bool]:
        """Run ``PRAGMA integrity_check`` and self-heal FTS5 corruption.

        Returns ``(integrity, self_healed)``. A writer that crashes mid-write
        can leave the standalone FTS5 inverted index malformed even though
        the ``records`` rows and their FTS rows are consistent; rebuilding the
        derived index restores integrity deterministically. Non-FTS corruption
        is reported unchanged.
        """
        with self._lock:
            row = self._conn.execute("PRAGMA integrity_check").fetchone()
        integrity = str(row[0]) if row and row[0] is not None else "ok"
        if integrity == "ok":
            return "ok", False
        if self._is_fts_corruption(integrity):
            self.rebuild_fts()
            with self._lock:
                row = self._conn.execute("PRAGMA integrity_check").fetchone()
            integrity = str(row[0]) if row and row[0] is not None else "ok"
            return integrity, True
        return integrity, False

    def recovery_report(self) -> dict[str, Any]:
        """Checks run before the service reports ready."""
        integrity, self_healed = self._ensure_integrity()
        with self._lock:
            fts_rows = self._conn.execute(
                "SELECT COUNT(*) FROM records_fts"
            ).fetchone()[0]
            record_rows = self._conn.execute(
                "SELECT COUNT(*) FROM records WHERE deleted = 0"
            ).fetchone()[0]
        chain = self.verify_event_chain()
        ok = integrity == "ok" and chain["ok"] and int(fts_rows) == int(record_rows)
        return {
            "ok": bool(ok),
            "integrity_check": integrity,
            "fts_self_healed": self_healed,
            "event_chain": chain,
            "records": int(record_rows),
            "fts_rows": int(fts_rows),
            "journal_mode": self.journal_mode(),
        }

    def journal_mode(self) -> str:
        with self._lock:
            return str(self._conn.execute("PRAGMA journal_mode").fetchone()[0])

    def stats(self) -> dict[str, Any]:
        with self._lock:
            records = self._conn.execute(
                "SELECT COUNT(*) FROM records WHERE deleted = 0"
            ).fetchone()[0]
            relations = self._conn.execute(
                "SELECT COUNT(*) FROM relations WHERE lifecycle = 'active'"
            ).fetchone()[0]
            events = self._conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            db_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
            wal_path = Path(str(self.db_path) + "-wal")
            wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
        return {
            "records": int(records),
            "relations": int(relations),
            "events": int(events),
            "db_bytes": int(db_bytes),
            "wal_bytes": int(wal_bytes),
            "journal_mode": self.journal_mode(),
            "database": str(self.db_path),
        }

    # --- Phase 7 (P7-5, §16): administration aggregates ----------------------

    def wal_checkpoint_state(self) -> dict[str, Any]:
        """WAL/checkpoint state for the §16 administration report.

        A PASSIVE checkpoint is non-blocking: it copies completed WAL frames
        to the main database without waiting on readers, and only reports
        what the checkpoint achieved (busy / frames / checkpointed)."""
        with self._lock:
            row = self._conn.execute(
                "PRAGMA wal_checkpoint(PASSIVE)"
            ).fetchone()
            page_count = self._conn.execute("PRAGMA page_count").fetchone()[0]
            freelist = self._conn.execute("PRAGMA freelist_count").fetchone()[0]
        return {
            "busy": int(row[0]),
            "wal_frames": int(row[1]),
            "checkpointed_frames": int(row[2]),
            "page_count": int(page_count),
            "freelist_pages": int(freelist),
        }

    def record_counts_by_type(self) -> dict[str, int]:
        """Live (non-deleted) record counts grouped by record type."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT record_type, COUNT(*) FROM records "
                "WHERE deleted = 0 GROUP BY record_type"
            ).fetchall()
        return {str(r[0]): int(r[1]) for r in rows}

    def pending_reviews(self) -> dict[str, int]:
        """Open conflicts and pending validation reviews (§16).

        Sync conflicts surface as ``review`` records whose epistemic
        validation_state is ``in_review`` (see sync conflict handling)."""
        with self._lock:
            reviews = self._conn.execute(
                "SELECT COUNT(*) FROM records "
                "WHERE deleted = 0 AND record_type = 'review'"
            ).fetchone()[0]
            in_review = self._conn.execute(
                "SELECT COUNT(*) FROM records "
                "WHERE deleted = 0 AND record_type = 'review' "
                "AND json_extract(doc, '$.epistemics.validation_state') = 'in_review'"
            ).fetchone()[0]
        return {
            "review_records": int(reviews),
            "in_review": int(in_review),
        }

    def event_counts_by_op(self) -> dict[str, int]:
        """Event-chain op histogram (audit/security events, §16)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT op, COUNT(*) FROM events GROUP BY op"
            ).fetchall()
        return {str(r[0]): int(r[1]) for r in rows}

    def latest_events(self, limit: int = 5) -> list[dict[str, Any]]:
        """Most recent events WITHOUT payloads (diagnostic hygiene)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT seq, ts, actor_id, op, record_id, hash FROM events "
                "ORDER BY seq DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {
                "seq": int(r[0]),
                "ts": str(r[1]),
                "actor_id": str(r[2]),
                "op": str(r[3]),
                "record_id": (str(r[4]) if r[4] is not None else None),
                "hash": str(r[5]),
            }
            for r in rows
        ]
