# PROGRESS — UAMI build log

> Power-loss-safe resume file. Update after every completed section.
> If a run is interrupted, read this file top to bottom and resume at the
> first unchecked item. Do not trust chat history over this file.

Last updated: 2026-12-01 (night run, checkpoint 2)
Authorized level: A3 · Phase ceiling: 1.0
Repo: `H:\Hermes-Workspace\Hermes-Workspace\opencode\projects\UAMI`
Data root: `H:\UAMI\data`

## Ground rules for resume

- Never create the store anywhere except `UAMI_DATA_DIR`.
- Never reboot or register a Windows service unattended.
- Update this file + `git commit` after each green test run.
- A feature is done only with an executed test recorded here.

## Phase 0 — closeout

- [x] Read v1.5 spec + prompt fully
- [x] Standalone project boundary recorded (ADR-0001)
- [x] Data root decided + install prompt policy (ADR-0003)
- [x] Capability matrix seeded (v1.5, 42 rows)
- [x] Risk register seeded (35 risks)
- [x] Review disposition log seeded
- [x] Standards register created (`docs/standards.md`)
- [x] Benchmarks plan + provisional budgets (`docs/benchmarks.md`)
- [x] MCP spec revision verified live: `2026-07-28`
- [x] MCP Python SDK verified: `mcp 2.3.0` (`MCPServer`, not `FastMCP`)
- [x] jsonschema `4.26.0` installed for 2020-12 validation
- [ ] Competitor comparison (Hindsight)
- [ ] ADR-0002 accepted with storage/durability evidence
- [ ] Migration/compatibility plan detail
- [ ] Phase 0 gate self-assessment written

## Phase 1.0 — falsification slice

### Environment
- [x] venv (Python 3.13.15)
- [x] `mcp 2.3.0`, `pytest 9.2.0`, `jsonschema 4.26.0`
- [x] Data root write probe passed (H:\UAMI\data)

### Core (all implemented)
- [x] `ids.py` UUIDv7 + monotonic guard — tests/test_ids.py
- [x] `errors.py` structured codes
- [x] `canonical.py` canonical JSON, hashes, timestamps
- [x] `config.py` data-dir resolution, no fallback, layout — tests/test_config.py
- [x] `schema.py` envelope, semver, required_features, JSON Schema — tests/test_schema.py
- [x] `authority.py` ladder, human-only `user_confirmed` — tests/test_authority.py
- [x] `identity.py` actors, permissions, permission-safe read check
- [x] `storage.py` SQLite WAL + FULL, migrations, event hash chain, FTS5
- [x] `core.py` retain/get/revise/relate/traverse/history/status — tests/test_core.py
- [x] `retrieval.py` exact+FTS5, reason, handles, telemetry — tests/test_retrieval.py
- [x] `outbox.py` atomic seq+entry+hash, validation, quarantine — tests/test_outbox.py
- [x] `service.py` 12-state machine, readiness after recovery — tests/test_service.py
- [x] `mcp_server.py` 9 stdio tools — tests/test_mcp.py
- [x] `cli.py` init/serve/status/doctor/demo/confirm/bench/outbox/agent-bootstrap/schema
- [x] `demo.py` agent A → agent B falsification slice — tests/test_e2e.py

### Tests — 84 passed
- [x] unit: ids, schema, authority, config
- [x] integration: retain/get/revise/history, relations ≤1 hop, authz
- [x] retrieval: exact + lexical, budget, reason, handle authz + expiry
- [x] outbox: persistence, atomic seq, corrupt-tail quarantine, 80-thread concurrency
- [x] crash: abrupt process kill keeps acknowledged write; uncommitted write rolls back
- [x] MCP: initialize + tools/list + tools/call over real stdio subprocess
- [x] e2e: agent A retains procedure, agent B retrieves + applies (20 checks)
- [x] perf: retain p95 / context p95 vs provisional budgets

### Measured baseline (2026-12-01)
Profile: Windows 11 10.0.26300, Python 3.13.15, SQLite 3.50.4, WAL, 100 iterations.
- `memory_retain` p50 4.999 ms / p95 5.054 ms / p99 10.977 ms / max 49.987 ms
- `memory_context` (warm, lexical) p50 23.966 ms / p95 24.976 ms / p99 29.1 ms
- Target: retain p95 < 50 ms, context p95 < 300 ms → **within targets**
- Recorded in `docs/benchmarks.md`.

### Adapters / service
- [x] Adapter bootstrap CLI emits OpenCode + generic descriptors
- [ ] OpenCode/Hermes real client restart verification (needs owner)
- [ ] Windows service scripts (install/uninstall) — build, do NOT register
- [ ] Startup conformance documented; real-framework restart test pending owner

### Docs
- [ ] ARCHITECTURE.md
- [ ] docs/data-model.md
- [ ] docs/contracts/mcp.md
- [ ] docs/install.md
- [ ] docs/operations.md
- [ ] Phase 1.0 report with actual results

## Blocked on owner (do not fake)

- [ ] Cold-boot / power-loss test (needs machine access)
- [ ] Windows service registration + reboot verification
- [ ] Real OpenCode/Hermes/Codex/Claude restart tests
- [ ] Phase 0 / Phase 1.0 gate signatures

## Log

- 2026-12-01: repo scaffolded, v1.5 aligned, data root created, venv built,
  MCP spec revision verified.
- 2026-12-01: core + storage + retrieval + outbox + service + MCP + CLI
  implemented. 84 tests pass in 5.18 s. Demo A→B passes. Baseline measured
  within provisional budgets.
