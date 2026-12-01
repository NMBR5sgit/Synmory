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
path derived from ``UAMI_DATA_DIR``.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

from .canonical import GENESIS_HASH, canonical_json, chain_hash, now_iso
from .errors import StorageError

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
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5(
                record_id UNINDEXED,
                namespace_id UNINDEXED,
                title,
                body,
                tokenize = 'unicode61'
            )
            """,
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
]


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
            self.applied_migrations = self.migrate()
        except Exception:
            self._conn.close()
            self._closed = True
            raise

    # --- connection setup -------------------------------------------------

    def _configure(self) -> None:
        cur = self._conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        mode = cur.fetchone()[0]
        if str(mode).lower() != "wal":
            cur.close()
            raise StorageError(
                f"could not enable WAL journal mode at {self.db_path}; got {mode!r}"
            )
        cur.execute("PRAGMA synchronous=FULL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=10000")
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

    def migrate(self) -> list[int]:
        applied: list[int] = []
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            done = {
                row[0]
                for row in self._conn.execute(
                    "SELECT version FROM schema_migrations"
                )
            }
            for version, statements in MIGRATIONS:
                if version in done:
                    continue
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    for statement in statements:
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
                    search_text, doc, content_hash, deleted
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)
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
                    body,
                    canonical_json(doc),
                    doc["integrity"]["content_hash"],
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
                "content_hash = ?, search_text = ? WHERE id = ?",
                (
                    doc["lifecycle"],
                    doc["updated_at"],
                    canonical_json(doc),
                    doc["integrity"]["content_hash"],
                    body,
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

    # --- relations --------------------------------------------------------

    def insert_relation(self, doc: dict[str, Any]) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO relations(id, from_id, to_id, rel_type, "
                "namespace_id, authority, confidence, lifecycle, created_at, "
                "created_by, doc) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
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

    # --- integrity / recovery --------------------------------------------

    def recovery_report(self) -> dict[str, Any]:
        """Checks run before the service reports ready."""
        with self._lock:
            integrity = self._conn.execute("PRAGMA integrity_check").fetchone()[0]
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
