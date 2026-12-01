# ADR-0002 — Phase 1 storage and runtime stack

- Status: **Accepted for the Phase 1.0 local core.** The Windows
  boot-start row was validated by an owner-present cold boot on 2026-12-01.
- Date: 2026-12-01
- Phase: 0 decision, validated in Phase 1.0
- Supersedes: the proposed candidate in this file's history

## Context

Phase 1 needs a local-first, single-host canonical memory service with an
MCP interface, transactional storage, full-text search, crash recovery, and
a Windows boot-start supervisor. The specification forbids heavyweight
infrastructure without evidence and forbids assuming one storage engine
fits every medium.

## Decision

1. **Runtime:** Python **3.13.15** in a project-local virtual environment.
   Python 3.12+ is required by `pyproject.toml`; 3.15 is not used.
2. **Canonical store:** SQLite **3.50.4**, one database per installation at
   `<UAMI_DATA_DIR>/database/uami.db`, WAL journal, `synchronous=FULL`,
   `busy_timeout=10000`, process-level write lock plus SQLite locking.
3. **Lexical retrieval:** SQLite FTS5 with BM25 ordering, maintained in the
   same transaction as the record.
4. **Integrity:** append-only `events` table chained with SHA-256, verified
   on startup before readiness.
5. **Transport:** MCP stdio (`mcp 2.3.0`, `MCPServer`) for local agents.
   Authenticated Streamable HTTP stays deferred to an authorized phase.
6. **Service host:** the Windows startup task is registered as SYSTEM
   (ServiceAccount, Highest, AtStartup) and **validated at cold boot**: it ran
   at `13:23:17` after boot `13:22:49`, and the host process was owned by
   `NT AUTHORITY\SYSTEM` with `ONLINE_READY`. Readiness semantics are
   implemented in `service.py`.
7. **Data root:** owner-selected `UAMI_DATA_DIR`, never defaulted
   (ADR-0003).

## Evidence

| Required evidence | Result |
|---|---|
| Verified MCP revision and SDK | `2026-07-28`, `mcp 2.3.0`, see `docs/standards.md` |
| WAL on the actual filesystem class | fixed NTFS; `PRAGMA journal_mode` returns `wal`; unsupported network paths refused |
| `synchronous=FULL` durability | abrupt `os._exit` after an acknowledged retain preserves the record (`tests/test_crash.py`) |
| Uncommitted transaction | rolled back on reopen; no partial row (`tests/test_crash.py`) |
| FTS5 availability | BM25 lexical retrieval exercised (`tests/test_retrieval.py`) |
| Storage abstraction | `Store` isolates SQL; a later backend can replace it without changing `MemoryCore` semantics |
| Performance | retain p95 5.054 ms, context p95 24.976 ms (100 iterations) — within provisional budgets |
| Windows auto-start without login | **not tested**; owner-present step required |

## Alternatives considered

- **PostgreSQL from day one** — deferred: operational weight not justified
  for a single-host local-first start; the `Store` boundary keeps it open.
- **Markdown/files as canonical** — rejected: not machine-native, weak
  transactional guarantees, poor concurrent-write behavior.
- **Embedded document DB (LMDB-based)** — no FTS5/BM25 equivalent without
  extra components; higher integration cost.
- **Vector DB first** — rejected: embeddings are optional and selective,
  not a foundation.

## Consequences

- Fast local iteration and a simple backup story.
- Must enforce single-writer ownership and monitor WAL growth.
- Must refuse unsupported network filesystems rather than downgrade.
- The service-host row is closed by the 2026-12-01 cold-boot test: the SYSTEM
  task ran at boot and the host reported `ONLINE_READY`.
  Phase 1.0 still awaits interactive Codex/Kiro proof and owner signatures.
- A schema change requires the migration procedure in
  `docs/phase-0/migration-plan.md`.
