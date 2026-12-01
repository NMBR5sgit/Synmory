# PROGRESS — UAMI build log

> Power-loss-safe resume file. Update after every completed section.
> If a run is interrupted, read this file top to bottom and resume at the
> first unchecked item. Do not trust chat history over this file.

Last updated: 2026-12-01 (night run, checkpoint 4)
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
- [x] Capability matrix finalized (42 rows, evidence-linked)
- [x] Risk register seeded (35 risks)
- [x] Review disposition log seeded
- [x] Standards register verified (MCP `2026-07-28`, `mcp 2.3.0`, SQLite `3.50.4`)
- [x] Benchmarks reference profile + measured baseline
- [x] Competitor comparison written (no benchmark claims)
- [x] ADR-0002 accepted for core; boot-start row left open
- [x] Migration/compatibility plan
- [x] Phase 0 gate self-assessment written
- [ ] Owner signs Phase 0

## Phase 1.0 — falsification slice

### Environment
- [x] venv (Python 3.13.15)
- [x] `mcp 2.3.0`, `pytest 9.2.0`, `jsonschema 4.26.0`
- [x] Data root write probe passed (H:\UAMI\data)

### Core (implemented)
- [x] `ids.py` UUIDv7 + monotonic guard
- [x] `errors.py` structured codes
- [x] `canonical.py` canonical JSON, hashes, timestamps
- [x] `config.py` data-dir resolution, no fallback, layout
- [x] `schema.py` envelope, semver, required_features, JSON Schema
- [x] `authority.py` ladder, human-only `user_confirmed`
- [x] `identity.py` actors, permissions, permission-safe read check
- [x] `storage.py` SQLite WAL + FULL, migrations, event hash chain, FTS5
- [x] `core.py` retain/get/revise/relate/traverse/history/status
- [x] `retrieval.py` exact+FTS5, reason, handles, telemetry
- [x] `outbox.py` atomic seq+entry+hash, validation, quarantine
- [x] `service.py` 12 states, readiness, heartbeat supervisor
- [x] `mcp_server.py` 9 stdio tools
- [x] `cli.py` init/serve/host/status/doctor/demo/confirm/bench/outbox/agent-bootstrap/schema
- [x] `demo.py` agent A → agent B slice (19 checks)

### Tests — 89 passed
- [x] unit: ids, schema, authority, config
- [x] integration: retain/get/revise/history, relations ≤1 hop, authz
- [x] retrieval: exact + lexical, budget, reason, handle authz + expiry
- [x] outbox: persistence, atomic seq, corrupt-tail quarantine, 80-thread concurrency
- [x] crash: abrupt process kill keeps acknowledged write; uncommitted write rolls back
- [x] service: readiness, corruption block, heartbeat, stop file
- [x] MCP: initialize + tools/list + tools/call over real stdio subprocess
- [x] e2e: agent A retains procedure, agent B retrieves + applies
- [x] perf: retain p95 / context p95 vs provisional budgets
- [x] authz: write to an ungranted namespace is denied
- [x] handles: expired handles purged every 64 issues without failing issuance
- [x] multi-process: three OS processes commit 30 records to one WAL store,
  chain and FTS consistent

### Measured baseline (2026-12-01)
Profile: Windows 11 10.0.26300, Python 3.13.15, SQLite 3.50.4, WAL, 100 iterations.
- `memory_retain` p50 4.999 / p95 5.054 / p99 10.977 / max 49.987 ms
- `memory_context` p50 23.966 / p95 24.976 / p99 29.100 ms
- Targets 50 ms / 300 ms → within targets. Recorded in `docs/benchmarks.md`.

### Real installation evidence (2026-12-01)
- Data root `H:\UAMI\data`, installation id
  `01a23155-6df2-7000-83b7-8f21972e1442`.
- `uami demo --data-dir H:\UAMI\data` → `"passed": true`, 19/19 checks,
  `service_state: ONLINE_READY`.
- Post-demo `uami status` → `ready: true`, `journal_mode: wal`,
  records 3, events 4. Demo records are additive; the store was not reset.

### Adapters / service
- [x] Adapter bootstrap CLI emits OpenCode + generic descriptors
- [x] Startup-task scripts written (`scripts/service/`), require explicit confirm
- [x] Supervised heartbeat host (`uami host`, `diagnostics/host.json`)
- [ ] Startup task registration + reboot verification (owner only)
- [ ] Real OpenCode/Hermes restart verification (owner only)

### Docs
- [x] ARCHITECTURE.md
- [x] docs/data-model.md
- [x] docs/contracts/mcp.md
- [x] docs/install.md
- [x] docs/operations.md
- [x] docs/security/threat-model.md
- [x] docs/phase-1.0-report.md
- [x] README quick start

## Blocked on owner (do not fake)

- [ ] Cold-boot / machine power-loss test
- [ ] Startup task registration + reboot verification
- [ ] Real OpenCode/Hermes/Codex/Claude restart tests
- [ ] Phase 0 / Phase 1.0 gate signatures
- [ ] Phase 1.1 start (blocked by the above)

## Resume instructions

1. Read this file and `docs/phase-1.0-report.md`.
2. Run `python -m pytest`; expect 89 passed.
3. Run `uami demo --data-dir H:\UAMI\data`; expect `"passed": true`.
4. If the owner is present, run the four acceptance steps in
   `docs/phase-1.0-report.md` §Gate recommendation.
5. Do not start Phase 1.1 before those pass.

## Log

- 2026-12-01: repo scaffolded, v1.5 aligned, data root created, venv built,
  MCP spec revision verified.
- 2026-12-01: core + storage + retrieval + outbox + service + MCP + CLI
  implemented. 84 tests pass. Demo A→B passes. Baseline within budgets.
- 2026-12-01: heartbeat host, service scripts, architecture/data-model/
  contracts/install/operations/threat-model/phase-1.0 report written.
  86 tests pass in 5.32 s.
- 2026-12-01: namespace write authorization tightened, periodic expired
  handle purge added, standards wording corrected to what was verified.
  88 tests pass in 7.41 s. Real-root demo passes 19/19; status ready.
- 2026-12-01: added a three-process concurrent-write test (30 records, one
  WAL store, chain + FTS verified). 89 tests pass in 6.15 s.
