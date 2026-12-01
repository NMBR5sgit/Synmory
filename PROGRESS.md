# PROGRESS — UAMI build log

> Power-loss-safe resume file. Update after every completed section.
> If a run is interrupted, read this file top to bottom and resume at the
> first unchecked item. Do not trust chat history over this file.

Last updated: 2026-12-01 (cold boot proven; post-reboot clients verified)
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
- [x] Editable install: `pip install -e .`; `uami` imports and
  `uami.exe --version` works with no `PYTHONPATH`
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

### Tests — 99 passed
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
- [x] adapters: descriptors for opencode, hermes, claude, codex, kiro,
  generic; client fragments parse in their native format
- [x] readiness gate: corrupt outbox in a scratch root, then a real MCP stdio
  client receives `service_not_ready`, `ready: false`, and
  `SYNC_BLOCKED_LOCAL_CORRUPTION` (7/7 checks; transcript in
  `docs/evidence/2026-12-01-readiness-gate.json`)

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

- [x] Adapter bootstrap CLI emits client fragments for `opencode`,
  `hermes`, `claude`, `codex`, `kiro`, and `generic`
- [x] Startup-task scripts written (`scripts/service/`), require explicit
  confirmation
- [x] Supervised heartbeat host (`uami host`, `diagnostics/host.json`)
- [x] Startup task **registered** as `UAMI Memory Host`: SYSTEM,
  ServiceAccount, Highest, AtStartup
- [x] Manual start of the task produced fresh `diagnostics/host.json`:
  `ONLINE_READY`, `ready: true`, pid 22684; task state `Running`, last result
  `267009` (0x41301 = currently running)
- [x] **Cold-boot proof (2026-12-01):** machine rebooted; task last run
  `13:23:17` local after last boot `13:22:49`; host process pid 12792 owned by
  `NT AUTHORITY\SYSTEM`, started `19:23:31Z`, state `ONLINE_READY`,
  `ready: true`, 3 records, integrity ok. No interactive login was used.
  Evidence: `docs/evidence/2026-12-01-post-reboot-task.txt` and
  `docs/evidence/post-reboot.json`.

### Multi-client wiring (2026-12-01)

All client configs were backed up first to
`H:\UAMI\backups\client-configs\20261201-110833`.

- [x] OpenCode — `C:\Users\User\.config\opencode\opencode.json`; hot-loaded
  in the running session, 9 UAMI tools live; **after reboot** `memory_status`
  returned `actor_id: agent:opencode`, `ONLINE_READY`, real root, integrity
  ok, new boot id `01a23328-84c6-7000-a455-7d77e2c26cad`
- [x] Hermes — `hermes mcp add`; saved 9/9 tools; after reboot
  `hermes mcp test uami` → `Connected (1452ms)`, 9 tools discovered
- [x] Claude Code — `claude mcp add -s user`; after reboot
  `claude mcp get uami` reports `Status: Connected`
- [x] Codex — `~/.codex/config.toml` contains `[mcp_servers.uami]`;
  `tomllib` parses it and `codex mcp list --json` shows `enabled: true`
- [x] Kiro — `~/.kiro/settings/mcp.json` contains `mcpServers.uami`;
  JSON validates with `UAMI_AGENT_ID=agent:kiro`, `disabled: false`.
  **Interactive `memory_status` verified** from a real Kiro session:
  `agent:kiro`, `ONLINE_READY`, boot id `01a2332a-4964-7000-a1ef-54a7a013f5bd`,
  started `19:52:19Z`, 3 records, 4 events, integrity ok. Kiro's own MCP log
  corroborates connect at `19:52:19` and `mcp.callTool.ok` at `20:09:07`
  (`docs/evidence/2026-12-01-kiro-mcp.log`).
- [ ] Codex interactive session — config is enabled, but the owner has no
  Codex credits right now, so `memory_status` could not be called from a
  real Codex session. This is an account limitation, not a UAMI failure.

### Docs
- [x] ARCHITECTURE.md
- [x] docs/data-model.md
- [x] docs/contracts/mcp.md
- [x] docs/install.md
- [x] docs/operations.md
- [x] docs/security/threat-model.md
- [x] docs/phase-1.0-report.md
- [x] README quick start

## Remaining owner actions (do not fake)

- [ ] Interactive Codex session call (`memory_status`); blocked by no Codex
  credits at 2026-12-01. Kiro is verified.
- [ ] Machine-level power loss (distinct from a clean cold boot; not run)
- [ ] Phase 0 / Phase 1.0 gate signatures
- [ ] Phase 1.1 start (blocked by the above)

## Resume instructions

1. Read this file and `docs/phase-1.0-report.md`.
2. Run `python -m pytest`; expect 99 passed.
3. Run `python -m uami demo --data-dir H:\UAMI\data`; expect
   `"passed": true`.
4. Run `python scripts/acceptance/readiness_gate.py`; expect
   `"all_passed": true` on 7 checks.
5. If the owner is present, run the remaining acceptance steps in
   `docs/phase-1.0-report.md` §Gate recommendation (Codex session + gate
   signatures).
   After a reboot, run
   `python scripts/acceptance/post_reboot_check.py` first; it writes
   `docs/evidence/post-reboot.json`.
6. Do not start Phase 1.1 before those pass.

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
- 2026-12-01: fixed a real blocker — `uami` was never installed in the venv;
  earlier runs masked it with `PYTHONPATH=src`. `pip install -e .` done and
  verified with no `PYTHONPATH`.
- 2026-12-01: adapter bootstrap extended to `opencode`, `hermes`, `claude`,
  `codex`, `kiro`, `generic`; 10 adapter tests added. 99 tests pass in
  10.64 s.
- 2026-12-01: wired OpenCode, Hermes, Claude Code, Codex, and Kiro to the
  real root; configs backed up first. OpenCode hot-loaded 9 tools and
  `memory_status` passed; Claude reports Connected; Hermes saved 9/9 tools;
  Codex config parses with the server enabled; Kiro JSON validates.
- 2026-12-01: registered the `UAMI Memory Host` startup task as SYSTEM
  (ServiceAccount, Highest, AtStartup). Manual start wrote fresh
  `ONLINE_READY` host health (pid 22684). Reboot proof still pending.
- 2026-12-01: readiness gate executed against a corrupted scratch outbox
  through a real MCP stdio client: retain refused with `service_not_ready`,
  status `ready: false`, state `SYNC_BLOCKED_LOCAL_CORRUPTION`, 7/7 checks.
  Transcript saved in `docs/evidence/2026-12-01-readiness-gate.json`.
- 2026-12-01: machine rebooted for cold-boot acceptance. Task last run
  13:23:17 local (boot 13:22:49); host pid 12792 owned by SYSTEM, started
  19:23:31Z, `ONLINE_READY`, ready, 3 records, integrity ok. Evidence:
  `docs/evidence/2026-12-01-post-reboot-task.txt`,
  `docs/evidence/post-reboot.json`.
- 2026-12-01: post-reboot client checks: OpenCode `memory_status` returned
  `agent:opencode` on a new boot id; Hermes `mcp test uami` connected in
  1452 ms with 9 tools; Claude reports Connected; Codex and Kiro configs
  remain enabled/valid. Codex/Kiro interactive session calls still pending.
- 2026-12-01: Kiro interactive session verified. Kiro reported
  `agent:kiro`, `ONLINE_READY`, boot id `01a2332a-...`, 3 records, 4 events,
  integrity ok. Kiro's MCP log shows connect at 19:52:19 and a tool call at
  20:09:07 (`docs/evidence/2026-12-01-kiro-mcp.log`). Codex remains
  config-only because the owner has no Codex credits.
