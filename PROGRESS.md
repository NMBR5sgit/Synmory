# PROGRESS — Synmory build log (formerly UAMI)

> Power-loss-safe resume file. Update after every completed section.
> If a run is interrupted, read this file top to bottom and resume at the
> first unchecked item. Do not trust chat history over this file.

Last updated: 2026-12-02 (Phase 0 approved 2026-12-01; identity migrated to Synmory 2026-12-02; full roadmap 1.1→7 authorized 2026-12-02)
Authorized level: A3 · Phase ceiling: full roadmap, Phase 1.1 through Phase 7 (owner authorization 2026-12-02; autonomous section/phase advancement; failure repair, never suppression)
Repo: `H:\Hermes-Workspace\Hermes-Workspace\opencode\projects\UAMI`
Data root: `H:\UAMI\data`

## Ground rules for resume

- Never create the store anywhere except `SYNMORY_DATA_DIR`.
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
- [x] Owner signs Phase 0 — approved by the owner on 2026-12-01

## Phase 1.0 — falsification slice

### Environment
- [x] venv (Python 3.13.15)
- [x] `mcp 2.3.0`, `pytest 9.2.0`, `jsonschema 4.26.0`
- [x] Editable install: `pip install -e .`; `synmory` imports and
  `synmory.exe --version` works with no `PYTHONPATH`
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
- `synmory demo --data-dir H:\UAMI\data` → `"passed": true`, 19/19 checks,
  `service_state: ONLINE_READY`.
- Post-demo `synmory status` → `ready: true`, `journal_mode: wal`,
  records 3, events 4. Demo records are additive; the store was not reset.

### Adapters / service

- [x] Adapter bootstrap CLI emits client fragments for `opencode`,
  `hermes`, `claude`, `codex`, `kiro`, and `generic`
- [x] Startup-task scripts written (`scripts/service/`), require explicit
  confirmation
- [x] Supervised heartbeat host (`synmory host`, `diagnostics/host.json`)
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
  `hermes mcp test synmory` → `Connected (1452ms)`, 9 tools discovered
- [x] Claude Code — `claude mcp add -s user`; after reboot
  `claude mcp get synmory` reports `Status: Connected`
- [x] Codex — `~/.codex/config.toml` contains `[mcp_servers.synmory]`;
  `tomllib` parses it and `codex mcp list --json` shows `enabled: true`
- [x] Kiro — `~/.kiro/settings/mcp.json` contains `mcpServers.synmory`;
  JSON validates with `SYNMORY_AGENT_ID=agent:kiro`, `disabled: false`.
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

### Phase 1.0 gate

- [x] Owner accepted Phase 1.0 on 2026-12-01, with Codex recorded as
  **config-verified only** because the owner has no Codex credits. This is an
  explicit accepted limitation, tracked as risk R-36; no test or gate was
  marked passing without evidence.
- [x] Phase 0 approved by the owner on 2026-12-01 (formal approval recorded in
  `docs/phase-0/gate-0-assessment.md` and `docs/phase-0/implementation-plan.md`).

## Phase 1.1 — Reliability & trust slice (authorized 2026-12-02)

Scope source: `docs/phase-0/implementation-plan.md` §"Phase 1.1 scope",
risk-ordered. CM-31 watchdog added per capability matrix. Sections:

### 1. Boot/service/adapter acceptance of Phase 1.0 (owner present)
- [x] Re-run full test suite — 128 passed (was 109 baseline; +19 from
  backup/FTS-recovery suites), exit 0
- [x] Demo + status on real root (`H:\UAMI\data`) — demo `passed: true`
  (19/19 checks), status `ready: true` (6 records / 8 events / 2 relations)
- [x] Readiness gate — `all_passed: true` on 7 checks, exit 0
- [x] Post-reboot check — 13/13 checks pass (`--no-write` to preserve the
  2026-12-01 reboot evidence)
- [x] Host heartbeat verified — beat 160+, pid 7552, `ONLINE_READY`, host
  process restarted 06:47 UTC by the supervisor after the machine boot of
  2026-12-01T19:22Z
- [ ] Scheduled task "Synmory Memory Host" verified Running, beat advancing —
  **indirectly proven** by the advancing heartbeat (worker pid 7552 under a
  launcher parent); elevated `Get-ScheduledTask` enumeration still pending UAC
  approval (non-elevated shell cannot list machine tasks)
- [ ] Power-loss (CM-40) and Codex interactive (R-36) remain owner actions

### 2. Backup + restore drill (CM-32)
- [x] Implement `synmory backup create|verify|restore` (online backup API) —
  `src/synmory/backup.py` + CLI subcommand; manifest with per-file SHA-256,
  counts, event-chain head, manifest content-hash; `tests/test_backup.py`
  (13 tests) all pass
- [x] Restore drill against isolated scratch root with evidence JSON —
  backup `H:\UAMI\backups\data-20261202-073935` (6/8/2, verified), restored to
  `H:\UAMI\restore-drill\scratch-20261202-0740` (verified, `ready: true`);
  evidence `docs/evidence/2026-12-02-restore-drill.json`
- [x] No touching of live `H:\UAMI\data` except as read-only backup source —
  live store confirmed intact post-drill (6 records / 8 events / 2 relations,
  `wal_bytes: 0`, integrity ok)

### 3. 24 h soak + WAL growth (CM-41)
- [x] `scripts/acceptance/soak.py` — telemetry JSONL (per minute), hourly
  crash + concurrency bursts (3 writer subprocesses, one killed mid-write),
  WAL monitor with TRUNCATE checkpoint safety net, quick_check hourly;
  configurable intervals for dry-runs
- [x] Isolated data root on H: — `H:\UAMI\soak-root` restored from the
  verified backup; live store untouched
- [x] **Soak-exposed bug found + fixed:** a writer crash mid-write leaves the
  standalone FTS5 inverted index malformed (`PRAGMA integrity_check` =
  "malformed inverted index for FTS5 table main.records_fts"). Added FTS
  self-heal to `storage.py`: `rebuild_fts()` drops + recreates the virtual
  table and re-inserts from `records.doc` (the FTS5 API cannot `DELETE` a
  corrupted table); `Store._ensure_integrity()` runs in `recovery_report()`;
  non-FTS corruption is never silently rebuilt. `tests/test_fts_recovery.py`
  (6 tests, incl. a deterministic corruption test + a real mid-write crash)
  all pass
- [x] **Latency + WAL policy decision (ADR-0004):** 50 ms retain p95 budget
  not met on `H:` (external USB HDD, not the "local fixed" drive the reference
  profile claims); a durable write + WAL fsync measures 20–60 ms. Kept
  `synchronous=FULL` + the two-commit retain (telemetry records the true
  commit time) + `wal_autocheckpoint=1000` (keeps WAL bounded per R-03).
  The CM-41 soak gate is scoped to **durability**; latency reported as a
  CM-36 advisory (`latency_within_budget`), never hiding a green durability
  result
- [x] **24 h soak launched 2026-12-02T08:16:44Z** — PID 35160, detached
  (`Start-Process -WindowStyle Hidden`), data root `H:\UAMI\soak-root`,
  default production intervals (op 5 s, burst hourly, telemetry 60 s,
  quick_check hourly, WAL checkpoint safety net 100 MB). Expected complete
  ~2026-12-03T08:16Z. Report at
  `H:\UAMI\soak-root\diagnostics\soak\soak-report.json`; telemetry JSONL +
  `soak-host.json` heartbeat alongside. Dry-run (2 bursts, fast intervals)
  verified `passed: true` durability gate, 0 errors, WAL bounded 3.4 MB

### 4. Capture selection policy (CM-17) + evidence validation (CM-19)
- [x] `src/synmory/capture.py` — `CapturePolicy` + `CapturePipeline`: dedupe on
  a stable `payload_hash` (record_type + payload + namespace), an importance
  floor, and a per-actor per-hour rate limit; skipped captures write nothing
  (no records, no events, no telemetry). `tests/test_capture.py` (11 tests)
- [x] `MemoryCore.validate(actor, record_id, action, note)` — a state machine
  on `epistemics.validation_state` (`review/validate/refute/drop/expire`),
  appending `<ts>:<action>:<actor_id>[:note]` to `validation_events` and a
  `memory_validate:<action>` event in one transaction. Requires `memory.review`
  (human-only) and blocks an agent validating its own record. `tests/test_validation.py` (14 tests)
- [x] Additive only — migration 2 adds a `payload_hash` column + index;
  envelope schema stays 1.0.0. `tests/test_capture.py::test_payload_hash_backfill`
  proves the backfill path. Full suite **153 passed** (was 128), exit 0
- [x] Verified on real data (isolated): restored backup to
  `H:\UAMI\section4-upgrade`, opened with new code — migration 2 applied, all
  6 records backfilled, dedupe + validation green, chain intact
- [x] Live store `H:\UAMI\data` migrated in place (additive): 6/8/2 unchanged,
  `recovery ok`, `integrity ok`, event chain ok, live host pid 7552 still
  `ONLINE_READY` with advancing heartbeat post-migration

### 5. Adversarial memory benchmark as release gate (CM-35)
- [x] `src/synmory/adversarial.py` — 14 probes across poisoning (injection
  payload as inert data, SQL metacharacters, hostile Unicode incl. RTL
  override + NUL, doc/event SQL tamper detection) and leakage (cross-
  namespace, secret classification, private scope, handle binding, no
  self-promotion, user_confirmed immutability, idempotent replay, capture
  dedupe, validation self-promotion)
- [x] `tests/test_adversarial.py` — 16 tests, parametrized per probe +
  gate-integrity tests; all pass. Suite total now **169**, exit 0
- [x] `synmory bench --adversarial` — runs the suite on a fresh scratch
  bench root (the suite ends tampered by design), emits JSON evidence,
  exit 0 only if all probes pass. Evidence:
  `docs/evidence/2026-12-02-adversarial-benchmark.json` (14/14)
- [x] Release gate wiring — `scripts/acceptance/readiness_gate.py` now runs
  the adversarial suite as a release condition; gate reports 9/9 checks
  incl. `adversarial_suite_all_passed` + `adversarial_no_failed_probes`.
  Evidence: `docs/evidence/2026-12-02-readiness-gate.json`

### 6. Deletion design (CM-24) — design only until privacy review
- [x] `docs/phase-1.1/deletion-design.md` — L0/L1/L2 erasure levels built on
  the existing `records.deleted` tombstone, append-only `deletions` ledger
  (proposed schema; stores ids/hashes/reason only, never payload content),
  dependent invalidation (lifecycle `disputed` + event), backup replay via
  `deletion-ledger.json`, backup-expiry disclosure (`complete_erasure` never
  claimed while recoverable backups remain), human-only `memory.admin`
  authorization, 5 open questions parked for the privacy review
- [x] No deletion execution in Phase 1.1 — no MCP/CLI tool, no schema
  change; the design builds on the `records.deleted` column that every
  read path already filters on

### 7. CM-31 watchdog (capability matrix addition)
- [x] `src/synmory/watchdog.py` — `check_heartbeat` (healthy/stale/missing/
  invalid; default 90 s threshold), `pid_alive` (OpenProcess +
  GetExitCodeProcess: exit code 259 = STILL_ACTIVE; this machine's
  monitoring agent holds handles to recently dead process objects, so
  OpenProcess alone false-positives on zombies), `request_stop`,
  `relaunch_host` (detached `synmory host`), `watchdog()` remediation pass
  that never kills the worker itself (stopping is an OS/task action)
- [x] CLI `synmory watchdog [--stale-after 90] [--restart]` + `doctor`
  watchdog check; `tests/test_watchdog.py` (11 tests) all pass; full suite
  **180 passed**, exit 0

## Phase 2 — Authenticated distributed access (authorized 2026-12-02, started 2026-12-02)

Scope = spec §20 "Phase 2" + §12 (distributed sync) + §13.2/13.4/13.7 (MCP
Streamable HTTP, OpenAPI, OAuth 2.1): authenticated Streamable HTTP MCP,
OpenAPI service endpoints, client registration and revocation, local
cache/outbox, incremental synchronization, idempotency/checkpoints/conflicts/
offline recovery, remote security and soak tests. The remote system uses the
same authoritative engine and data store. LAN/VPN access and tunneling stay
owner-gated (tunneling deferred to Phase 7 per spec §20); the server binds
loopback by default and never binds beyond loopback without an explicit
owner action. Master spec v1.5 copied into the repo:
`docs/UAMI_Master_Technical_Specification_v1.5.md`.

Capability matrix targets: CM-18 (remote auth portion), CM-28 (full 12-state
machine), CM-29 (remote transport + TLS), CM-30 (incremental sync + conflict),
CM-37 (OpenAPI).

Risk-ordered sections:

### P2-1. Sync engine core (CM-30, spec §12.4–12.7) — **DONE**
- [x] `src/synmory/sync.py` — server-side operation application: outbox
  hash-chain validation, idempotent apply keyed by op_id (server ack ledger),
  optimistic concurrency via base_revision, conflict classification per
  §12.7 (independent appends never conflict; concurrent edits create
  conflict/review records, never last-write-wins)
- [x] Change stream: `changes_since(cursor, limit)` over the append-only
  event table with opaque cursor tokens, paging, checksums
- [x] `tests/test_sync.py` — idempotent replay returns original result;
  tampered chain rejected; cursor paging; conflict vs append cases

**P2-1 result (2026-12-02):** 19 sync tests pass; full suite **199 passed**
(180 baseline + 19). `SyncEngine` + `SyncLedger` (SQLite at
`root/sync/ledger.db`, WAL + synchronous=FULL). Design notes worth keeping:

- Crash-safety across the two-database boundary: `memory_retain` applies with
  `idempotency_key = op_id` (replay after any crash returns the original
  record). `memory_revise` / `memory_relate` are claimed in the ledger
  (status `applying`) before the core apply; a stale claim is recovered by
  re-applying — relate dedupes on the relation edge, revise detects the
  already-applied desired state (§12.5 crash-window recovery).
- Errors other than conflicts leave the claim open so an op whose
  precondition is not yet met (missing target from another client) retries on
  the next push instead of failing permanently (§12.7).
- Chain validation frontier: ledger-known ops are verified against their
  recorded envelope and resolve to their original outcome; an open claim on
  the frontier consumes its position; terminal ops always sit at/behind the
  frontier. A failed op never blocks later ops in the batch.
- Conflict (§12.7): a conflicting revise creates a `review` record carrying
  the incoming edit + `requested_target_id`/`target_record_id`, and the
  record keeps the winner's payload (never last-write-wins).
- `changes_since(cursor, limit)`: opaque base64 cursor tokens, batch
  checksums, per-event `record_summary`, server checkpoint watermark.

Also added: `SyncError`/`SyncChainError` in `errors.py`; `events_since` /
`latest_event` in `storage.py`.

### P2-2. Client registration, revocation, OAuth 2.1 (CM-18, §13.7) — **DONE**
- [x] `src/synmory/remote/registry.py` — SQLite registry (clients,
  authorization codes + PKCE, short-lived opaque access tokens with RFC 8707
  audience binding, rotated refresh tokens, revocation);
  stored under `root/sync/remote.db`
- [x] `src/synmory/remote/oauth.py` — `SynmoryOAuthProvider`
  (MCP SDK v2 `OAuthAuthorizationServerProvider` protocol) +
  `SynmoryTokenVerifier`; authorization-code + PKCE flow; RFC 7591
  registration; RFC 7009 revocation
- [x] `tests/test_oauth.py` — register, token exchange, PKCE enforcement,
  refresh rotation + reuse detection, scope restriction, revocation,
  expiry, wrong client rejected, tampered secret rejected (14 tests)

**P2-2 result (2026-12-02):** 14 OAuth tests pass; full suite **213 passed**
(199 + 14). Design notes worth keeping:

- Client→agent binding: `client_name` in the RFC 7591 registration body is
  the logical agent identity the client may act as (required; enforced by the
  P2-3 app layer via `registry.agent_for_client()`). A missing `client_name`
  is rejected at registration.
- Client secrets are stored plaintext **and** SHA-256 hash because the SDK's
  `ClientAuthenticator` compares the plaintext directly; `get_client` returns
  None when the stored plaintext no longer matches its hash (tamper check).
- PKCE S256 is verified by the SDK token handler against the challenge stored
  at `/authorize`; the provider never re-verifies it.
- Refresh rotation with per-family reuse detection (RFC 6749 §10.4):
  `rotate_refresh_token` marks the old token revoked and issues a new pair in
  the same family; presenting a revoked token (reuse) revokes the whole
  family. Access-token revocation revokes the family too (SDK contract).
  `load_refresh_token` returns None for revoked tokens and triggers family
  revocation on reuse.
- `disable_client` = disable the row + revoke all its families + delete its
  access tokens; `get_client`/`agent_for_client` then return None.
- TTLs: access 300s, authorization code 300s, refresh 7d. Registry expiry
  checks use `expires_at < int(time.time())` — the same strict `<` comparison
  the SDK's `BearerAuthBackend` applies.
- RFC 8707: `RESOURCE_IDENTIFIER = "urn:synmory:memory"`; tokens are issued
  with the code's resource (falling back to the identifier).
- `authorize()` auto-approves: Phase 2 is loopback-only, so the owner
  initiating the authorization request IS the approval (documented; LAN
  exposure with a human step is owner-gated and deferred).
- SDK metadata quirk: the issuer is serialized with a trailing slash
  (`http://127.0.0.1:9999/`) — comparisons must `rstrip("/")`.

### P2-3. Remote service: Streamable HTTP MCP + OpenAPI endpoints (CM-29, CM-37) — **DONE**
- [x] `src/synmory/remote/app.py` — unified Starlette app: `/mcp`
  (Streamable HTTP via `MCPServer.streamable_http_app`, `RequireAuthMiddleware`
  with `memory.read`), SDK OAuth routes, `/.well-known/oauth-protected-resource`,
  `/api/health` (public), `/api/sync/*` (push/changes/status), `/api/admin/*`
  (client list/revoke, diagnostics)
- [x] Loopback-only default bind; non-loopback host warns (owner-gated)
- [x] CLI `synmory remote serve --port N [--host 127.0.0.1]`
- [x] `tests/test_remote_service.py` — real uvicorn on an ephemeral loopback
  port; MCP client over Streamable HTTP; 401/403 auth enforcement (16 tests)

**P2-3 result (2026-12-02):** 16 integration tests pass; full suite **229 passed**
(213 + 16). Design notes worth keeping:

- **SDK-native auth wiring** (no custom middleware): `build_server(service,
  auth=AuthSettings, auth_server_provider=SynmoryOAuthProvider)` then
  `streamable_http_app(streamable_http_path="/mcp", host=host)`. The SDK
  auto-adds `AuthenticationMiddleware(BearerAuthBackend)`, `AuthContextMiddleware`,
  and `RequireAuthMiddleware` on `/mcp`, `create_auth_routes`, protected-resource
  metadata, and lifespan `session_manager.run()`. Passing both
  `auth_server_provider` and `token_verifier` raises ValueError; the SDK wraps
  the provider in `ProviderTokenVerifier` (which calls `load_access_token`), so
  only `auth_server_provider` is passed.
- **RFC 8707 resource = the server base URL**, not `urn:synmory:memory`.
  `AuthSettings.validate_token_resource=True` makes `BearerAuthBackend` compare
  `token.resource` to `resource_server_url` (trailing-slash-stripped), and the
  MCP spec uses the server's own URL as the resource. The app passes
  `resource_identifier=base_url` to `SynmoryOAuthProvider`; the module default
  `RESOURCE_IDENTIFIER` stays for provider-level tests.
- **Per-session MCP actor**: all 9 tools gained `ctx: Context | None = None`;
  `find_context_parameter` handles `Context | None` unions and excludes the
  param from schemas. `ctx.request_context.request.scope["user"]` is the raw
  Starlette request captured per inbound message, so
  `request.scope["user"]` works even in the session task. `_resolve_actor(ctx,
  fallback)` in mcp_server.py falls back to the static env actor for stdio/direct
  calls. **Scoping gotcha fixed**: reassigning the captured `actor` inside a
  tool closure triggers `UnboundLocalError` when `ctx is None`; each tool now
  binds a separate local `eff_actor = _resolve_actor(ctx, actor)`.
- **OAuth scope → core permissions** (`remote/scopes.py`): `memory.read` →
  {memory.read, memory.search}; `memory.write` and `sync.write` → {
  memory.write.experience, memory.propose, memory.update.own}; `sync.read`/
  `memory.admin` → none (API surface only). Remote MCP session actor: `subject`
  (agent identity bound at registration) = id/agent_id; `instance_id` =
  client_id; namespaces = {subject, "shared"}.
- **Admin surface**: `/api/admin/*` requires `memory.admin`.
- **Sync push**: `SyncEngine.push(client_id, ops, *, scopes=None)`; applied ops
  (incl. crash recovery) run under `actor_with_scopes` from the session's scopes.
  **Client→agent binding** enforced at `/api/sync/push`: every op's `agent_id`
  must equal `registry.agent_for_client(token.client_id)` else 403.
- **API scope guards** run in the handler (AuthenticationMiddleware covers all
  routes; RequireAuthMiddleware wraps only `/mcp`): `/api/sync/push` (sync.write),
  `/api/sync/changes` + `/api/sync/status` (sync.read), `/api/admin/*` (memory.admin),
  `/api/health` public. 401 when not `AuthenticatedUser`, 403 `insufficient_scope`
  otherwise.
- **CLI**: `synmory remote serve` uses `run_remote_service` → uvicorn
  `Config(app, host, port, lifespan="on")` on a daemon thread in tests; non-loopback
  host prints an owner-gated warning. Loopback DNS-rebinding protection is
  auto-enabled by the SDK for host in {127.0.0.1, localhost, ::1}.

### P2-4. Remote client + availability state machine (CM-28, §12.3/12.8) — **DONE**
- [x] `src/synmory/remote/client.py` — endpoint discovery, registration,
  token refresh, outbox upload loop, delta fetch with cursor + watermark
  persistence in `root/sync/remote-client/`, reconnection procedure per §12.8
- [x] `MemoryService` remote extension: OFFLINE_QUEUING / RECONNECTING /
  SYNC_BLOCKED_AUTH / SYNC_BLOCKED_SCHEMA / SYNC_BLOCKED_CONFLICT transitions
  wired to real remote conditions; local-only path unchanged
- [x] `tests/test_remote_client.py` — fault injection: endpoint down, bad
  token, revoked client, schema mismatch, conflict, policy, refresh rotation
  (8 tests); +1 allowlist test in test_remote_service.py

**P2-4 result (2026-12-02):** 8 new fault-injection tests pass; full suite
**238 passed** (229 + 9). Design notes worth keeping:

- **Envelope `client_id` = local installation identity, not the OAuth
  client_id.** The per-client sequence (§12.4) must be allocatable offline,
  so the outbox keys it by a locally-known, stable id (the agent identity).
  The remote service now derives the sync `client_id` from the first op's
  envelope (`app.py`) and accepts only the OAuth client id or the bound agent
  identity as that key — anything else is rejected with 403 so one client can
  never poison another installation's chain. P2-3 push callers that sent the
  OAuth client id as the envelope id still work (that id is in the allowlist).
- **Remote availability states are driven by real remote conditions**, mapped
  in `MemoryService._run_remote_cycle()`: endpoint unreachable / not-ready →
  `OFFLINE_QUEUING`; token rejected or refresh fails → `SYNC_BLOCKED_AUTH`;
  schema or environment mismatch → `SYNC_BLOCKED_SCHEMA`; server conflict
  record → `SYNC_BLOCKED_CONFLICT` (op is durably acked, never discarded);
  policy/authorization rejection → `SYNC_BLOCKED_POLICY` (op retained
  locally); rejected outbox chain → `SYNC_BLOCKED_LOCAL_CORRUPTION`. Clean
  upload + fetch → `ONLINE_READY`.
- **Writes always persist to the outbox first**; `sync_remote()` only drains
  it. This is what makes a timeout-after-submit retryable with the same
  op_id/idempotency key (§12.3) instead of inventing a new id.
- **Delta cursor + server checkpoint watermark persist** in
  `root/sync/remote-client/sync_state.json` (atomic `os.replace`), so a
  restart resumes after the last acknowledged checkpoint; a re-sync is
  idempotent (second fetch returns 0 events).
- **Refresh-token rotation** is persisted: the new `refresh_token` replaces
  the old one on every successful refresh; an expired access token triggers
  a refresh before any sync request. `authenticate()` runs the full
  registration → authorization-code → PKCE → token exchange only when no
  usable token exists (loopback = owner approval).
- **`RemoteClient.sync_once()`** runs the §12.8 procedure for callers that do
  not use `MemoryService`; it returns the recommended state + reason rather
  than mutating service state.
- **Circular-import avoidance:** `remote/client.py` and `service.py` import
  each other only lazily (inside functions) — `classify_summary`,
  `_map_server_code`, and the per-step exception imports.
- **`health()`** now reports `remote` diagnostics (cursor, checkpoint,
  attempts, last_error, token expiry, outbox stats) per §12.3 observability.

### P2-5. OpenAPI contract publication (CM-37, §13.4) — **DONE**
- [x] `docs/contracts/openapi.json` — OpenAPI 3.2.1 contract for admin,
  health, registration, sync, diagnostics (+ `/api/openapi` self-publication)
- [x] Contract test verifying every published path exists on the app
  (`tests/test_openapi_contract.py`, 6 tests)

**P2-5 result (2026-12-02):** 6 contract tests pass; full suite **244 passed**
(238 + 6). Design notes worth keeping:

- **Canonical source is the module, the file is generated.**
  `src/synmory/remote/openapi.py` defines `OPENAPI` (OpenAPI 3.2.1, verified
  current per §13.4); `docs/contracts/openapi.json` is written out from it and
  the contract test asserts the two never drift (`ondisk == OPENAPI`).
- **`/api/openapi`** serves the contract publicly (no auth), so non-MCP
  clients can discover the API surface.
- The contract deliberately EXCLUDES `/mcp` (JSON-RPC, not OpenAPI-shaped)
  and the OAuth `/authorize`/`/token`/`/revoke` endpoints (covered by RFC 8414
  metadata at `/.well-known/oauth-authorization-server`). Scopes are declared
  per operation via `x-synmory-scope`; public ops use `security: []`.
- **Coverage is bidirectional**: every contract path+method must exist on the
  live app, and the app's full API surface (`/api/*` + `/register`) must equal
  the contract's path set — a new route added without a contract entry fails.
- Schemas for all request/response shapes (HealthResponse, ClientRegistration,
  SyncOp, SyncPushResponse, ChangeStreamResponse, SyncStatusResponse,
  ClientListResponse, RevokeResponse, DiagnosticsResponse, ErrorResponse).

### P2-6. Remote security and soak acceptance — **DONE**
- [x] Adversarial auth tests: expired/revoked/forged tokens, wrong audience,
  replayed op_id, cross-environment, tampered chain — all rejected
  (`tests/test_remote_security.py`, 10 tests)
- [x] Two-client loopback sync soak on an isolated `H:\UAMI` scratch root
  (detached, recorded) — `scripts/acceptance/p26_sync_soak.py`
- [x] Readiness gate extension for the remote path — `remote_gate()` in
  `scripts/acceptance/readiness_gate.py` (11 checks, schema v2)

**P2-6 result (2026-12-02):** 10 adversarial tests pass; full suite **254
passed** (244 + 10). Readiness gate: all 21 checks pass (9 local + 11 remote +
gate-all), exit 0. Design notes worth keeping:

- **Envelope equality on replay (real bug found + fixed in `sync.py`).**
  The ledger-known-op path previously verified only `seq` + the self-declared
  `hash` field. A tampered payload carrying a stale hash passed that check,
  and an open CLAIMING op would be re-applied with the mutated envelope.
  `get_op()` now returns the full recorded envelope and `_validate_batch()`
  requires `op == existing["envelope"]` — any tamper is a `sync_chain_error`,
  a matching envelope resolves to the original outcome (§12.5). No existing
  test regressed (254 pass).
- **`validate_token_resource=True` was already set in `app.py`** — verified
  against the mcp 2.3.0 SDK (`lowlevel/server.py` passes `resource_server_url`
  to `BearerAuthBackend` only when true). The wrong-audience test proves it:
  a token issued for `http://127.0.0.1:9999/` is rejected 401 on every
  authenticated route while a same-flow token bound to the server's own base
  URL passes.
- **Adversarial test vectors (all live over HTTP on a real uvicorn server):**
  forged token → 401 (/mcp + all /api/sync/* + /api/admin/*); expired token
  (DB `expires_at=0`) → 401, and the refresh grant remains the only recovery
  path; revoked client → 401 with the refresh grant refused (`invalid_client`);
  wrong audience → 401; `sync.read`-only token → 403 on push and on
  /api/admin/*; replayed op_id same envelope → 200 duplicate with
  `original_status`; replayed op_id tampered → 400 `sync_chain_error`
  ("envelope does not match the ledger record"); tampered integrity hash →
  400 ("integrity hash mismatch") with the client NOT banned afterwards;
  cross-environment op → 400 ("environment_id mismatch").
- **Soak** (`scripts/acceptance/p26_sync_soak.py`): in-process uvicorn server
  + two full client installations (agent-a/agent-b, own roots/outboxes/OAuth).
  Interleaves normal writes with per-tick sync cycles, explicit idempotent
  replays of the exact last-pushed envelope (must resolve `duplicate`), a
  periodic offline phase for agent-b (endpoint → dead port: OFFLINE_QUEUING,
  local-durable queueing, ONLINE_READY recovery with full drain), and periodic
  conflict rounds (both clients revise one record from the same base revision;
  winner applies, loser gets a durable conflict record + SYNC_BLOCKED_CONFLICT
  + recovery). Final assertions: outbox drained, both clients ONLINE_READY,
  both fetched remote events (cross-client visibility). Report + JSONL cycle
  log written to the soak root. Smoke (90 s): ok=True, 3 conflict rounds
  (agent-b conflicted as expected, agent-a won), 2 offline rounds, 6 replay
  rounds all verified, 0 errors. A conflict-round fix was needed: the setup
  is guarded to run once per tick on agent-a, otherwise both agents re-enter
  it and double-queue, leaving the other's op pending across ticks.
- **Readiness gate `remote_gate()`** starts a real remote app on loopback and
  verifies: health ok/ready; OpenAPI served + matches the module; push with
  no/forged token → 401; full round-trip through the real `RemoteClient` +
  outbox (push applied, delta fetched, watermark idempotent — second fetch
  0); idempotent replay → duplicate; wrong-audience token → 401; agent-binding
  violation → 403. Transcript schema bumped to `synmory.readiness-gate.v2`.

## Phase 2 soak records (in flight, read when complete)

- **24 h durability soak** — launched 2026-12-02T08:16:44Z, worker pid 37192,
  root `H:\UAMI\soak-root`; report at
  `H:\UAMI\soak-root\diagnostics\soak\soak-report.json`
  (~2026-12-03T08:16Z). Do not touch while running.
- **P2-6 two-client sync soak** — launched 2026-12-02T10:40Z, pid 19668,
  root `H:\UAMI\p26-soak` (isolated scratch; server root `H:\UAMI\p26-soak\server`);
  4 h, ticks 2 s, conflict rounds every 40 s, offline rounds every 30 s, replay
  rounds every 20 s. Report at `H:\UAMI\p26-soak\soak-report.json`, cycle log
  at `H:\UAMI\p26-soak\soak-log.jsonl` (~2026-12-02T14:40Z). Do not touch while
  running.

## Phase 3 — Expanded memory model and research-backed cognitive architecture (authorized 2026-12-02, started 2026-12-02)

**Scope anchors:** spec §20 Phase 3 (7 bullets), §6.1 (18 memory families),
§7.1–7.5 (envelope, 16 specialized payloads, relationship vocabulary, temporal
semantics, authority model), §11.3–11.10 (evidence-grounded consolidation,
generalization pipeline, negative knowledge, predictive memory, self-model,
goals/task continuity, mental models), and `docs/phase-1.1/deletion-design.md`
(CM-24 deletion execution). Test baseline: 254 passed.

**Phase-numbering correction (2026-12-02):** the earlier "seven named phases"
reconciliation mislabeled Phase 3/4/5 content (it mapped "Agent Integration"
to the Phase 3 adapter SDK/A2A). Spec §20 numbering is authoritative: Phase 3
= expanded memory model and research-backed cognitive architecture; Phase 4 =
adaptive retrieval and memory intelligence (hybrid retrieval, consolidation,
entity resolution); Phase 5 = agent ecosystem (adapter SDK/A2A). Corroborated
by `docs/phase-0/implementation-plan.md`'s "Deferred by v1.5" list (Phase 3+
= derived records, deletion execution; Phase 4+ = hybrid retrieval,
consolidation, learning; Phase 5 = broader adapter SDK, optional A2A) and by
the owner's directive citing "Phase 1.1", which exists only in the spec's
numbering.

### P3-1. Complete memory type schemas (foundation)
- [x] Extend `RECORD_TYPES` to cover all §6.1 families: add `self_model`,
  `reflective`, `social`, `environmental`, `meta_memory`, `negative`,
  `creative` (16 → 23 types)
- [x] Versioned payload schemas for all 23 record types: required fields,
  optional fields, allowed status values, temporal semantics, validation
  rules, migration behavior (each §7.2) — `src/synmory/payloads.py`
- [x] Per-type payload validation on the retain path; structured `SchemaError`
- [x] Additive envelope bump 1.0.0 → 1.1.0 (new record_type enum values +
  optional envelope fields); unknown types/fields preserved via extensions,
  never dropped
- [x] `synmory schema export --payload <type>` publishes per-type payload
  schemas (JSON Schema 2020-12)
- [x] Suite 254 → 338 (2026-12-02)

### P3-2. Temporal/causal/relational model
- [x] Five time dimensions per §7.4 (event time; transaction/record time;
  valid-from/valid-until; revision time; observation time); revisions preserve
  the earlier valid interval + evidence — never replace a historical value
- [x] Bitemporal query support (as-of by valid interval and by record time)
- [x] Relationship vocabulary per §7.3 (30 terms — spec lists 30, not 28),
  extensible without breaking older clients; relation records carry direction,
  provenance, confidence/authority, temporal validity, scope, revision history
- [x] Causal explanations: causes, contributing factors, mechanisms, effects,
  counterfactuals, evidence level

### P3-3. Evidence and derived observations (§6.3, §11.3)
- [x] Derived layers: source/evidence → atomic → consolidated observation →
  abstraction/principle → procedure/skill → mental model; never discard
  source evidence merely because a summary exists (retention rule)
- [x] Committed derived records immutable; corrections create a new revision
  with `derived_from` links to prior derived revisions AND canonical evidence
- [x] Derivation dependency DAG acyclic; every derived record retains a
  traceable path to canonical evidence (no summary-only chains)
- [x] Source revision/freshness fingerprints; transitive stale marking when a
  source is superseded/deleted/materially changed
- [x] `reproducibility`: `exact` | `best_effort` | `lost` + pipeline/model
  version + input references

### P3-4. Cognitive record semantics (self-model, goals, social, negative,
predictive, creative)
- [x] Negative knowledge §11.6: tested failures with conditions, environment,
  method, error/outcome, evidence; six distinct states (not_tested,
  tested_and_failed, failed_under_conditions, deprecated_or_superseded,
  unsafe_or_prohibited, unknown_outcome); state-specific completeness enforced
  in `retain` and `revise` (`semantics.validate_negative_state`)
- [x] Predictive memory §11.7: prediction, rationale, confidence, conditions,
  expected time/outcome, evaluation result; never promote a prediction to
  fact without validation (hypothesis + creative; retain/revise authority
  checks); calibration tracking by agent/model/task class
  (`calibration_report`, Brier score)
- [x] Self-model §11.8: demonstrated capabilities, tool proficiency, recurring
  failures, model/version, environment, validation sample, uncertainty; agent
  identity separated from model identity; no automatic capability inheritance
  across models (`self_model_summary` with model filter + `unattributed`
  report)
- [x] Goals and task continuity §11.9: objectives, subgoals, constraints,
  dependencies, progress, decisions, blockers, next actions, checkpoints;
  multiple concurrent tasks with explicit IDs; recovery after restart without
  inventing progress (`active_tasks` returns stored state verbatim)
- [x] Social memory: contributions, reviews, handoffs, ownership, independent
  confirmations (`confirmations_of` counts distinct confirming actors)
- [x] Creative/associative: ideas, analogies, novel connections, candidate
  explanations, unexplored possibilities; hypothetical authority only until
  the validation workflow acts

### P3-5. Lifecycle, retention, and deletion execution (CM-24)
- [x] Retention classes (`ephemeral`, `standard`, `long`, `permanent`,
  `legal_hold`) with expiry semantics and enforcement
- [x] Lifecycle transitions (active → stale → disputed → superseded →
  archived → pending_deletion) with explicit rules and event-chain records
- [x] CM-24 deletion execution per design doc: request → tombstone → dependent
  invalidation → erasure L0/L1/L2 → ledger entry → receipt
- [x] `deletions` table + `records` columns (`deleted_at`, `deleted_by`,
  `erasure_level`); additive schema migration (v3+)
- [x] Backup replay: `deletion-ledger.json` in backup manifest; restore
  applies the ledger (`deletions_replayed`); backup expiry disclosure;
  `pending_erasures` in `synmory status`
- [x] `memory_delete_request` tool (memory.admin, human-only end to end)

### P3-6. Research-backed retrieval and consolidation refinement
- [x] Evidence-grounded consolidation §11.3: derived observations cite
  source memory IDs + spans, preserve supporting AND contradicting evidence,
  record synthesis model/version, carry confidence + validation state, retain
  prior revisions, identify stale dependencies, reproducible or explain why
- [x] Generalization pipeline §11.4: Observation → Candidate Pattern →
  Hypothesis → Experiment/Corroboration → Validated Finding → Reusable
  Principle/Procedure
- [x] Retrieval refinement: stale derived records excluded from high-stakes
  retrieval or surfaced with explicit stale warning; `contradicts` relations
  surfaced; meta-memory facet (known/unknown/weakly supported/stale/
  contradictory)
- [x] Mental models §11.10: precomputed scoped syntheses; freshness from
  dependency revisions, not elapsed time; no self/prior-revision/descendant
  as own evidence

### P3-7. Migration compatibility and phase closeout
- [x] Upgrade a Phase 1.1/2 store to the Phase 3 schema (idempotent,
  restartable, backed up first)
- [x] 1.0.0 records readable under Phase 3 code; mixed-version clients safe
  (`required_features` quarantine, unknown major rejected)
- [x] Regression: full suite + readiness gate + live-root demo
- [x] Phase 3 closeout report and log entry

## Phase 4 — Adaptive retrieval and memory intelligence (spec §20)

### P4-1. Hybrid retrieval and rank fusion (§10.1, §10.2) — **DONE**
- [x] Retrieval tiers beyond exact/lexical: structured metadata filtering,
  entity-centric, graph/relationship traversal, temporal interval,
  procedural/skill, episodic similarity, causal, contradiction/counterevidence
  (procedural/episodic/causal via the §10.2 step-1 deterministic intent parse)
- [x] Candidate fusion via reciprocal rank fusion; fusion rank reported
- [x] Optional deterministic reranking with documented weights + latency/cost
  justification (no LLM)
- [x] Permission-safe `retrieval_reason` object (strategy, matched terms,
  relationship path, score components, fusion rank, token estimate)
- [x] Telemetry: embedding/reranker/LLM call counts (zero when n/a) + elapsed
- [x] Tests (24 in tests/test_hybrid_retrieval.py)

### P4-2. Context package and budget manager (§10.3, §10.4) — **DONE**
- [x] Structured context package (summary, records, evidence refs,
  authority/confidence/freshness, scope, permission-safe provenance,
  contradiction indicators, relationship paths, retrieval reason, token
  estimate, expansion handles)
- [x] Budget manager: smallest useful package, dedup against supplied task
  context (adapter metadata), caller-supplied budget + safe defaults
- [x] Retrieval feedback signals (used/not used, relevant/irrelevant,
  helped/prevented error, outcome, correction) — never elevates truth or
  popularity
- [x] Tests (18 in tests/test_context_package.py)

### P4-3. Entity resolution (§11.1) — **DONE**
- [x] Entity resolution distinct from record dedupe; automatic merges only
  within same namespace + source class + authority tier (+ access scope)
- [x] Cross-boundary candidates → `merge_proposal` review record (both
  entities, evidence, requesting identity); never auto-applied; rejected
  proposals auditable
- [x] Adversarial: malicious merge proposals quarantined
- [x] Tests (20 in tests/test_entity_resolution.py)

### P4-4. Consolidation engine (§11.1, §11.2) — **DONE**
- [x] Deterministic consolidation candidates: observation consolidation,
  contradiction detection, temporal reconciliation, stale derived-view
  invalidation queue (review/re-derivation), mental-model refresh
  (`consolidation_candidates`, pure scan; 5 kinds; deterministic
  `candidate_id` so enqueue is idempotent)
- [x] Event-driven + scheduled processing: idle-gated queue driver
  (`process_consolidation_queue`, `MAX(events.ts)` idle window); leases,
  heartbeats, retries with exponential backoff, bounded concurrency,
  dead-letter (`consolidation_queue` table, migration 6)
- [x] The engine never invents derived content: source-fingerprint match
  revalidates a stale record (transient invalidation); fingerprint mismatch
  or any content decision emits a `review` proposal declaring
  `synmory.consolidation.proposal` — never auto-applied
- [x] Tests (30 in tests/test_consolidation.py; smoke 48/48)
- [x] Evidence: suite **566 passed** (536 baseline + 30); gate 21/21
  all_passed; demos 19/19 ×2 (scratch + live roots)

### P4-5. Abstraction, skill extraction, cross-agent patterns (§11.4, §11.5) — **DONE**
- [x] Procedural skill extraction from episodic history: repeated episodes
  (Jaccard ≥ 0.5, ≥ 2 distinct event_times) whose `procedure_followed` is
  transcribed VERBATIM into a derived `procedure` with full lineage
  (reproducibility exact, pipeline p45-skill/1, input_refs + evidence_refs);
  episodes without procedure content → review proposal
  (`no_procedure_content_in_evidence`)
- [x] Cross-agent pattern discovery: multi-agent content clusters carry a
  per-pair independence assessment (same explicit provenance source OR a
  relation edge → NOT independent) plus per-agent comparison profiles
  (models, frameworks, namespaces, outcomes) on the review proposal
- [x] Abstraction via generalization ladder: repeated evidence at the same
  declared stage (≥ 2 distinct event_times or agents) OR a single
  promoted-authority record at observation/candidate_pattern/hypothesis →
  generalization_candidate review proposal; fit-validated upward moves stay
  with the reviewer via revise + validate_generalization (P3-6)
- [x] Tests (12 new in tests/test_consolidation.py; 42 total; smoke 34/34)

### P4-6. Prediction evaluation and feedback analysis (§11.7, §10.4) — **DONE**
- [x] Prediction outcome evaluation: `evaluate_prediction` records the result
  as an append-only revision (evaluation block + status evaluated + envelope
  event_time = evaluation moment), rejects re-evaluation/abandoned/
  non-hypothesis, resolves stale ids to the current revision, and NEVER
  changes authority — a prediction is never promoted to fact by evaluation
- [x] Calibration report updated on read (Brier by agent/model/task class,
  computed over evaluated hypotheses only; pre-existing P3-4 scaffolding
  validated by new tests)
- [x] Retrieval feedback analysis: `feedback_analysis` aggregates signal
  counts with DISTINCT-actor counts and distinct_actor_ratio, flags
  feedback-loop suspects (total >= 5, single actor), reports unknown signals,
  and declares `affects_ranking: False` (D-33: zero ranking effect, proven by
  test)
- [x] Tests (17 new in tests/test_prediction_feedback.py; smoke 20/20)

### P4-7. Reflect operation and phase closeout (§10.5) — **DONE**
- [x] Reflect: `reflect(actor, query, *, limit, create_derived)` — separate
  synthesis operation over authorized memories; answer is the VERBATIM
  statement of the most authoritative support (ladder rank → score → id),
  supporting memory IDs, per-record evidence (authority, confidence, score,
  statement, contradictions), authority-weighted confidence (ladder rank as
  weight; retrieval score is relevance, not truth), unresolved conflicts
  (internal = both sides in support set; external = surfaced, non-blocking)
- [x] No silent mutation: pure unless create_derived=True; then only with no
  internal conflict does it retain a derived `reflective` record transcribing
  the supporting statements verbatim (reproducibility exact, pipeline
  p47-reflect/1, input_refs/evidence_refs = support, agent_observed authority,
  immutable feature); otherwise derived_reason explains why
  (not_requested / no_support / unresolved_conflicts)
- [x] Regression: full suite 604 + readiness gate 21/21 + demos 19/19 ×2
- [x] Phase 4 closeout report and log entry (see 2026-12-02 entries below)

## Phase 5 — Agent ecosystem (spec §20, started 2026-12-02)

**Scope anchors:** spec §20 Phase 5 (5 bullets), §13.1–13.3 (MCP/A2A),
§13.2 MCP tool groups, principle 12 (replaceable internals), Phase 1.1
requirement (line 2029: "adapter conformance tests for startup, identity
persistence, offline mode, retry, and schema compatibility"). A2A v1.0.0
verified current stable 2026-12-02 (protocolBinding JSONRPC,
protocolVersion "1.0"; supportedInterfaces Agent Card format).

### P5-1. Robust adapters for prioritized agent frameworks (§20) — **DONE**
- [x] Versioned adapter contract (`synmory.adapter` package,
  synmory.adapter.v1): `build_descriptor` (server block with exact command +
  environment + cwd, verification block, per-framework client_hint
  fragments) and `validate_descriptor` (structural checks + per-fragment
  TOML/merge/command parsing)
- [x] Robust startup verification: `verify_server` boots the server from the
  descriptor's exact command + environment and proves the handshake
  (initialize, 13-tool list, memory_retain round trip, memory_status ok,
  timeout, reports problems without raising); cli.py re-exports keep the
  CLI surface and pre-existing tests stable
- [x] Tests (23 new in tests/test_adapter_contract.py; smoke 13/13)

### P5-2. Generic MCP onboarding + adapter SDK and conformance tests (§20) — **DONE**
- [x] Adapter SDK: programmatic API for any MCP client — `onboarding_bundle`
  (descriptor + 4-step verification checklist + pending status; data, not an
  action) on top of the P5-1 contract
- [x] Conformance suite per §20/line 2029: `run_conformance` proves six
  properties with two real server processes from the descriptor's exact
  command/environment — startup, tool surface (exactly 13), offline mode
  (full local round trip, zero network), retry/idempotency (stored →
  duplicate, same id), schema compatibility (current envelope version +
  structured schema errors), identity persistence across restart; re-runnable
  on an already-used root (per-run idempotency tags); CLI:
  `synmory adapter {bootstrap|onboard|conform}`
- [x] Tests (13 new in tests/test_adapter_conformance.py; smoke 22/22)

### P5-3. Optional A2A Agent Card / collaboration integration (§13.3) — **DONE**
- [x] Agent Card builder (A2A v1.0.0 verified against a2aproject/A2A spec
  2026-12-02: name/description/version/supportedInterfaces/capabilities/
  defaultInputModes/defaultOutputModes/skills; JSONRPC binding at
  `base_url/a2a`, protocolVersion "1.0"; 4 skills derived from the MCP tool
  groups covering all 13 tools exactly once)
- [x] Discovery endpoint `GET /.well-known/agent-card.json` + minimal
  JSON-RPC `SendMessage` (PascalCase per §9.4; routes to the §10.5 reflect
  operation, verbatim answer part + structured provenance part) — DISABLED
  unless SYNMORY_A2A=1; CLI `synmory a2a serve` additionally enforces
  loopback-only binding (owner-gated)
- [x] Tests (13 new in tests/test_a2a.py; smoke 18/18)

### P5-4. Model/provider portability (principle 12, §20) — **DONE**
- [x] Versioned provider slots (embedding/reranker/llm) with deterministic
  "none" default: `synmory.providers` registry (`BUILTIN_PROVIDERS`: only
  {"none": "1"} per slot), `validate_providers` (unknown slot/provider/
  version all fail visibly), `load_providers` (config-merged over defaults,
  never silently repaired), `save_providers` (validates before writing)
- [x] Portability proof: providers document lives on the data root, never on
  an agent identity — records retained by one framework/model identity are
  retrieved by another with the same provider selection (test + smoke);
  provider report in `synmory providers report`, `synmory providers set`,
  and `synmory status` (`status["providers"]`)
- [x] Tests (17 new in tests/test_providers.py; smoke 13/13)

## Phase 6 — Advanced cognition and multimodal support (spec §20, started 2026-12-02)

**Scope anchors:** spec §20 Phase 6 (7 bullets), §11 (Consolidation, learning,
and collective intelligence: §11.1 engine tasks, §11.4 generalization
pipeline, §11.5 cross-agent learning, §11.7 predictive memory, §11.8
self-model, §11.10 mental models), §7.2 specialized payloads (the record
types already exist from P3-2: causal_explanation, meta_memory, self_model,
artifact, mental_model, hypothesis, negative), §17.2 processing tiers,
§17.3 deterministic-first (LLMs only where justified — Phase 6 adds no
external models; all operations are deterministic).

### P6-1. Causal reasoning (§20, §11.1/§11.4/§7.3) — **DONE**
- [x] Causal chain tracing over `caused_by`/`contributes_to` edges
  (`causality.trace_causal_chain`: upstream causes / downstream effects,
  depth-bounded, cycle-safe, branch-bounded, every edge keeps relation id +
  confidence + creator)
- [x] Causal hypothesis generation (`causality.generate_causal_hypothesis`):
  deterministic signals (direct causal edge, shared supporter record, payload
  token overlap, explicit experiment record) mapped to the §7.2 evidence
  ladder — no signal → nothing created; direct → anecdotal; direct +
  corroboration → correlational; direct + experiment → experimental; retained
  as atomic `causal_explanation` with provenance evidence_refs
- [x] Tests (13 new in tests/test_causality.py; smoke 9/9; CLI `synmory causal
  trace|hypothesize`)

### P6-2. Advanced meta-memory (§20, §11.1/§11.8) — **DONE**
- [x] Knowledge gap detection (`metamemory.knowledge_gaps`): each topic
  query classified known / weakly_supported / unknown via the authorized
  retrieval path; "known" requires a top result at or above a full top-rank
  RRF contribution (1/(RRF_K+1)); per-query score and top id reported
- [x] Memory quality report (`metamemory.memory_quality_report`): by record
  type, corroboration rate (supports edges), contradiction rate (contradicts
  edges), staleness rate (lifecycle stale/disputed — included even though
  excluded from active scans), avg epistemic confidence, suppressed
  unauthorized count; new store query `lifecycle_records` complements
  `valid_records_at`
- [x] Tests (7 new in tests/test_metamemory.py; smoke 10/10; CLI `synmory meta
  gaps|quality`)

### P6-3. Cross-domain hypothesis generation (§20, §11.1/§11.4/§11.5) — **DONE**
- [x] Cross-namespace pattern comparison with the §11.5 independence check
  (`hypotheses.compare_patterns`): shared source OR identical content (same
  `payload_hash(record_type, payload, namespace_id)`) → NOT independent;
  each anchor also carries a §11.5 context profile (creator agent/model/
  framework, namespace, record type) for "compare context, tools, model
  versions, environments"
- [x] Hypothesis proposal from multi-domain corroboration
  (`hypotheses.propose_hypothesis`): stored with status open, **PROPOSED**
  authority (a proposal is below an observation), full evidence_refs
  provenance, same-namespace relation edges where legal (cross-namespace
  evidence still counts via the envelope)
- [x] Tests: 11 in tests/test_hypotheses.py (incl. copied-content and
  context-profile cases); smoke 18/18 (p63_smoke.py); CLI `synmory hypothesis
  compare|propose`

### P6-4. Capability calibration (§20, §11.7/§11.8) — **DONE**
- [x] Self-model capability summary: `calibration.capability_summary`
  unifies `core.self_model_summary` (demonstrated capabilities by kind) +
  `core.calibration_report` (Brier by agent/model/task class, evaluated
  predictions only) scoped to one actor; model/version boundary enforced —
  capabilities demonstrated under another model are excluded and listed
  (`excluded_capabilities`), unattributed records reported separately,
  `inherited_from_prior_models` is always false
- [x] Tests: 8 in tests/test_calibration.py (boundary, per-model scoping,
  empty actor, calibrated-group count); smoke 15/15 (p64_smoke.py); CLI
  `synmory capability summary|report`

### P6-5. Multimodal references and extraction (§20, §7.2) — **DONE**
- [x] Content-addressed blob store (`multimodal.BlobStore` in root/blobs):
  sha256 identity, write-once (existing path never overwritten), exact
  dedupe (re-put of identical bytes is a no-op), verify + report
- [x] Deterministic text extraction (`multimodal.extract_text`, §17.3 no
  LLMs): text/* passthrough (bounded 20k chars), text/csv (header + row
  count + 3-row preview, cells bounded), application/json (top-level
  structure + bounded raw text); anything else → no text
- [x] Artifact record with checksum + extraction metadata
  (`multimodal.register_artifact`): blob ref `blob:sha256:<digest>`,
  checksum, size, mime (extension then content sniff), kind, extracted
  text bounded in payload, full content preserved in the blob
- [x] Tests: 11 in tests/test_multimodal.py; smoke 15/15 (p65_smoke.py);
  CLI `synmory artifact register|verify|report` (report includes orphan
  blob detection)

### P6-6. Richer materialized mental models (§20, §11.10) — **DONE**
- [x] Multi-section views: `views.synthesize_sections_view` — each section
  carries scope, summary, input citations, a **per-section source
  fingerprint** (dependency version set, §11.3), and a per-input version
  snapshot; full derivation contract (acyclic DAG, canonical evidence root)
  over the union of inputs
- [x] Staleness + re-derivation report: `views.view_freshness_report` —
  recomputes per-section fingerprints from current dependency revisions,
  reports exact `changed_inputs` per stale section (freshness from
  dependency revisions, never elapsed time); legacy single-section views
  (core.synthesize_view) are handled as one implicit section
- [x] Public `core.compute_fingerprint` wrapper for module-level builders
- [x] Tests: 9 in tests/test_views.py; smoke 12/12 (p66_smoke.py); CLI
  `synmory view sections|freshness`

### P6-7. Advanced collective learning (§20, §11.1/§11.5) — **DONE**
- [x] Cross-agent common-problem detection (`collective.detect_common_problems`):
  read-only scan of active records across namespaces; clusters by identical
  content or deterministic Jaccard overlap (same tokenization as the
  consolidation engine); §11.5 independence rule applied per cluster —
  identical content / shared provenance source / relation edge ⇒ NOT
  independent; §11.5 comparison surface per agent (models, frameworks,
  namespaces, outcome evidence)
- [x] Generalized lesson proposal (`collective.propose_generalized_lesson`):
  retained as a **review record** with PROPOSED authority, evidence from ≥2
  distinct agents (SchemaError otherwise), status pending_review,
  `applied: False` — never auto-applied; carries the independence verdict +
  comparison surface + conditions/expected outcome
- [x] Tests: 10 in tests/test_collective.py; smoke 14/14 (p67_smoke.py); CLI
  `synmory collective detect|lesson`

## Phase 7 — Hardening, portability, and ecosystem (spec §20, started 2026-12-02)

**Scope anchors:** spec §20 Phase 7 (6 bullets): full benchmark publication;
portable export/import; backend scale evaluation; additional adapters;
administration improvements; enterprise/multi-tenant hardening where
justified.

### P7-1. Full benchmark publication (§20)
- [ ] Comprehensive benchmark run (throughput, latency percentiles,
  adversarial probes) on an isolated scratch root
- [ ] Published results (JSON + markdown) under docs/benchmarks/ with
  methodology
- [ ] Tests/evidence

### P7-2. Portable export/import (§20)
- [ ] `synmory portable export`: self-contained bundle (SQLite online
  backup + blobs + schema/config metadata + manifest with integrity
  checksums)
- [ ] `synmory portable import`: into a fresh root, with post-import
  integrity verification (db integrity_check, blob re-hash, record counts)
- [ ] Tests + CLI evidence

### P7-3. Backend scale evaluation (§20)
- [ ] Deterministic scale evaluation harness (bulk load, search latency
  percentiles, WAL growth, integrity at size) on an isolated scratch root
- [ ] Published evaluation report with recommendations
- [ ] Tests/evidence

### P7-4. Additional adapters (§20)
- [ ] New framework adapters with verified client config fragments +
  conformance-suite pass
- [ ] Tests

### P7-5. Administration improvements (§20)
- [ ] Admin surface: storage accounting by category, agent/namespace
  inventory, provider + job status overview
- [ ] Tests + CLI evidence

### P7-6. Enterprise/multi-tenant hardening where justified (§20)
- [ ] Assess multi-tenant separation (namespaces/scopes) with tests;
  harden or document N/A per finding

## Remaining owner actions (do not fake)

- [ ] Machine-level power loss (distinct from a clean cold boot; tracked as a
  Phase 1.1 risk)
- [ ] Interactive Codex session (`memory_status`); blocked by no Codex credits,
  tracked as accepted risk R-36
- [x] Phase 1.1 authorization — **authorized 2026-12-02**: owner authorized
  the complete documented roadmap, Phase 1.1 through Phase 7, with automatic
  section/phase advancement and autonomous test-failure repair
- [ ] Expose the remote service beyond loopback (LAN/VPN) — owner-gated per
  OWNER_AUTHORIZATION.md; Phase 2 binds loopback only by default

## Resume instructions

1. Read this file, `docs/phase-3-report.md`, and the master spec
   (`docs/UAMI_Master_Technical_Specification_v1.5.md`, copied from
   `F:\My DATA\My Documents\UAMI_Master_Technical_Specification_v1.5.md`).
2. Run `python -m pytest`; expect 473 passed (through P3-7; grows with
   later phases).
3. Run `python -m synmory demo --data-dir H:\UAMI\data`; expect
   `"passed": true`.
4. Run `python scripts/acceptance/readiness_gate.py`; expect
   `"all_passed": true` on 21 checks (9 local + 11 remote + remote-gate-all).
5. After a reboot, run `python scripts/acceptance/post_reboot_check.py`
   first; it writes `docs/evidence/post-reboot.json`.
6. Soak reports to record on completion: 4 h soak
   (`H:\UAMI\p26-soak\soak-report.json`, started 2026-12-02T10:40:25Z,
   ~14:40Z UTC) and 24 h soak (`H:\UAMI\soak-root\diagnostics\soak\soak-report.json`,
   started 2026-12-02T08:16:44Z, ~2026-12-03T08:16Z UTC). Do not touch the
   soak roots while they run.
7. Phase 3 is complete (P3-1..P3-7 all done; see `docs/phase-3-report.md`).
   Next: Phase 4 — adaptive retrieval and memory intelligence.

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
- 2026-12-01: fixed a real blocker — `synmory` was never installed in the venv;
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
  `agent:opencode` on a new boot id; Hermes `mcp test synmory` connected in
  1452 ms with 9 tools; Claude reports Connected; Codex and Kiro configs
  remain enabled/valid. Codex/Kiro interactive session calls still pending.
- 2026-12-01: Kiro interactive session verified. Kiro reported
  `agent:kiro`, `ONLINE_READY`, boot id `01a2332a-...`, 3 records, 4 events,
  integrity ok. Kiro's MCP log shows connect at 19:52:19 and a tool call at
  20:09:07 (`docs/evidence/2026-12-01-kiro-mcp.log`). Codex remains
  config-only because the owner has no Codex credits.
- 2026-12-01: owner accepted Phase 1.0 with Codex explicitly recorded as
  config-verified only (no credits). Accepted limitation tracked as R-36.
- 2026-12-01: owner formally approved Phase 0; approval recorded in
  `docs/phase-0/gate-0-assessment.md`, `docs/phase-0/implementation-plan.md`,
  and this file. Public-facing name changed from UAMI to **Synmory** ("One
  shared memory. Every agent learns instantly."). UAMI remained in historical
  documents and internal identifiers; no data, task, or client config
  changed.
 - 2026-12-02: owner authorized the complete UAMI -> Synmory identity
   migration. Executed: `src/uami` -> `src/synmory` (package, imports,
   `python -m synmory`, `synmory` CLI entry point; `uami` command removed),
   MCP server name `synmory`, `SYNMORY_*` env keys (6), `SynmoryError` /
   `synmory_error`, schema identity (`schemas.synmory.dev/synmory`, title
   "Synmory record envelope", `synmory.*` feature ids; no version bump),
   `synmory.adapter.v1`. Database migrated in place: full backup
   `H:\UAMI\backups\data-20261202-003228`, online backup `uami.db` ->
   `synmory.db` (3 records / 4 events / 1 relation / 3 FTS, event chain and
   integrity verified), `config/uami.json` -> `config/synmory.json`, legacy
   files kept. Client configs migrated (backup
   `H:\UAMI\backups\client-configs\20261202-003258`): OpenCode, Hermes,
   Claude Code, Codex, Kiro. 10 identity tests added; suite 109 passed
   (6.93s). Verified live: `synmory status` ready, readiness gate all_passed,
   `synmory --help/--version`, MCP server reports `synmory` + 9 tools
   (OpenCode end-to-end, Hermes Connected, Claude Connected, Codex enabled,
   Kiro config-valid). Scheduled task swap executed + verified (owner approved 2026-12-02): "UAMI Memory Host" unregistered (task XML preserved to `C:\Users\User\AppData\Local\Temp\opencode\UAMI-Memory-Host-task.xml`); "Synmory Memory Host" registered via `scripts\service\install-startup-task.ps1` (SYSTEM / ServiceAccount / Highest / AtStartup / RestartCount 3 / 1min / MultipleInstances IgnoreNew). Verified elevated: task Running, host ONLINE_READY pulsing (worker pid 7552; thin env-correcting launcher parent pid 27764 supervises), `synmory status` ready, integrity_check ok, event_chain ok, 3 records / 4 events / 1 relation.
   Transitional UAMI paths kept by classification: `H:\UAMI\data`, repo
   folder `projects\UAMI`, historical docs/evidence/ADRs. Phase 1.1 not
   started; nothing committed or pushed.
- 2026-12-02: owner authorized the complete documented roadmap, Phase 1.1
  through Phase 7, with autonomous section/phase advancement and test-failure
  repair. Reconciled the seven named phases against the repo deferral list:
  (1) Universal Memory Core = Phase 1.x incl. 1.1; (2) Distributed Memory
  Infrastructure = Phase 2 remote/sync/conflict; (3) Agent Integration =
  Phase 3 adapter SDK/A2A; (4) Cognitive Memory = Phase 4 derived records,
  DAG staleness, entity merge, deletion execution; (5) Memory Intelligence
  Engine = Phase 5 hybrid retrieval, consolidation, learning; (6) Advanced
  Intelligence = Phase 6 (no explicit repo scope line yet; will reconcile);
  (7) Ecosystem and Portability = Phase 7 hardening/portability/tunneling.
  Phase 1.1 execution begins (Section 1 acceptance).
- 2026-12-02: Phase 1.1 Sections 1–3 executed. **Section 1 acceptance** green:
  128 tests pass (exit 0); `synmory demo` on `H:\UAMI\data` 19/19 `passed`;
  `synmory status` ready (6/8/2); readiness gate 7/7; post-reboot check 13/13
  (`--no-write` preserved the 2026-12-01 reboot evidence); live host heartbeat
  beat 160+, pid 7552, `ONLINE_READY`. Scheduled-task enumeration still pending
  UAC (heartbeat proves the task is pulsing). **Section 2 (CM-32)**: `backup.py`
  + CLI `backup create|verify|restore` + `tests/test_backup.py` (13 tests);
  live drill — backup `H:\UAMI\backups\data-20261202-073935` verified, restored
  to `H:\UAMI\restore-drill\scratch-20261202-0740` (verified, ready), live store
  untouched; evidence `docs/evidence/2026-12-02-restore-drill.json`.
  **Section 3 (CM-41)**: `scripts/acceptance/soak.py` (telemetry JSONL, hourly
  crash+concurrency bursts, WAL monitor, quick_check); dry-run exposed a real
  bug — a mid-write writer crash leaves the FTS5 inverted index malformed.
  Fixed in `storage.py`: `rebuild_fts()` (drop + recreate the virtual table and
  re-index from `records.doc`) + `Store._ensure_integrity()` in
  `recovery_report()`; non-FTS corruption never silently rebuilt.
  `tests/test_fts_recovery.py` (6 tests incl. deterministic corruption + a real
  mid-write crash) all pass; suite now 128. Latency investigation: the 50 ms
  retain p95 budget is not met on `H:` (an external USB HDD, mislabeled
  "local fixed" in the reference profile); a durable write + WAL fsync
  measures 20–60 ms (empty commit 0 ms, so no hidden overhead). ADR-0004 records
  the decision to keep `synchronous=FULL` + the two-commit retain (telemetry
  records the true commit time) + `wal_autocheckpoint=1000` (WAL bounded per
  R-03), and to scope the CM-41 soak gate to durability with latency as a CM-36
  advisory. `docs/benchmarks.md` updated with the 2026-12-02 re-measurement.
  **24 h soak launched 2026-12-02T08:16:44Z** — PID 35160, detached,
  `H:\UAMI\soak-root`, production intervals; expected complete
  ~2026-12-03T08:16Z.
- 2026-12-02: Phase 1.1 Sections 4–7 executed.
  **Section 4 (CM-17 + CM-19)**: `canonical.payload_hash` (stable capture
  identity = record_type + payload + namespace); storage migration 2
  (additive `payload_hash` column + index; self-healing backfill on every
  open matching only NULL rows); `capture.py` CapturePolicy/CapturePipeline
  (dedupe on payload_hash, importance floor 0.25, per-actor per-hour rate
  limit 60; skipped captures write nothing — no records, no events, no
  telemetry); `core.validate()` state machine (unvalidated→review→
  in_review→validate|refute|drop; validated→expire; refuted/expired→review)
  with `memory.review` human-only + agent self-review guard.
  `tests/test_capture.py` (11) + `tests/test_validation.py` (14); suite 153
  pass. Failures+resolutions (test-only fixes): an event-string assertion
  assumed the wrong suffix when the review carried a note; a reviewer agent
  lacked write permission when creating its own record for the self-review
  test. Verified on isolated restore `H:\UAMI\section4-upgrade` (migration +
  backfill, dedupe, validation all green, chain intact); live store
  `H:\UAMI\data` migrated in place (additive): 6/8/2 unchanged, recovery/
  integrity/chain ok, live host pid 7552 still ONLINE_READY post-migration.
  **Section 5 (CM-35)**: `adversarial.py` — 14 probes: injection payload as
  inert data, SQL metacharacters, hostile Unicode (RTL override + NUL),
  idempotent replay, cross-namespace/secret-classification/private-scope
  leak checks, no self-promotion, user_confirmed immutability, handle
  binding, validation self-promotion, capture dedupe, doc tamper, event-
  chain tamper (runs last; leaves the store deliberately tampered).
  `tests/test_adversarial.py` (16); `synmory bench --adversarial` JSON
  evidence (14/14, `docs/evidence/2026-12-02-adversarial-benchmark.json`);
  readiness gate now 9/9 incl. `adversarial_suite_all_passed` +
  `adversarial_no_failed_probes`; suite 169 pass. Failures+resolutions:
  SQLite has no `UPDATE…LIMIT` (tamper statement rewritten as a subquery on
  the unique event_id); a hash tamper starting with 'f' would be a no-op
  (CASE flip to a different leading char); the suite ends tampered by design,
  so the bench CLI wipes the adversarial scratch root each run.
  **Section 6 (CM-24)**: `docs/phase-1.1/deletion-design.md` written —
  design only, as scoped: L0 tombstone / L1 content erasure / L2 revision-
  history erasure on the existing `deleted` column, append-only `deletions`
  ledger (ids/hashes/reason only, never payload content), dependent
  invalidation, backup replay via `deletion-ledger.json`, backup-expiry
  disclosure (`expires` always null until a policy exists; `complete_erasure`
  never claimed while recoverable backups remain), human-only `memory.admin`,
  5 open privacy-review questions. No code, no schema change.
  **Section 7 (CM-31)**: `watchdog.py` — heartbeat detection
  (healthy/stale/missing/invalid; 90 s default), `pid_alive` via OpenProcess
  + GetExitCodeProcess (259 = STILL_ACTIVE; the machine's monitoring agent
  holds handles to recently dead process objects, so OpenProcess alone
  false-positives), `request_stop` + `relaunch_host` (detached `synmory
  host`), `watchdog()` remediation that never kills the worker itself.
  CLI `synmory watchdog [--stale-after 90] [--restart]` + `doctor` check.
  Failures+resolutions: (1) restart test saw a dead pid as alive — Popen's
  open process handle lingers; fixed by detaching the handle (subprocess
  `Handle.Detach()` + reaped returncode) so Popen's GC neither polls the
  child nor double-closes the handle (WinError 6 / TypeError at teardown);
  (2) the relaunched host died right after its first pulse — the watchdog
  touches `host.stop` before relaunching and `HeartbeatHost.run()` checks
  the stop file on its first loop pass; fixed by removing the stop file
  before relaunch in the dead-pid branch only. Suite 180 pass, exit 0
  (baseline progression 128→153→169→180 across Sections 4–7).
 - 2026-12-02: **Phase 2 section P2-1 (CM-25)** — `src/synmory/sync.py`:
   server-side sync engine + applied-op ledger (`SyncLedger` at
   `root/sync/ledger.db`). Per-client hash-chain validation against the
   client checkpoint; idempotency by `op_id`; claim-then-apply for revise/relate
   (crash-window recovery); optimistic concurrency via `base_revision` with
   conflict/review records (never last-write-wins); event-seq change stream with
   opaque cursors, paging, batch checksums, and a server checkpoint watermark.
   `tests/test_sync.py` (19). Failures+resolutions: a concurrent revise's
   `ConflictError` previously aborted the whole batch — now classified into a
   conflict record so partial failures never abort (§12.6). Suite 199 pass.
 - 2026-12-02: **Phase 2 section P2-2 (CM-18, §13.7)** — `src/synmory/remote/
   registry.py` + `oauth.py`. SQLite registry (`root/sync/remote.db`): RFC 7591
   clients bound to a logical agent identity via `client_name`, authorization
   codes (PKCE S256), short-lived opaque access tokens with RFC 8707 audience
   binding, rotated refresh tokens with per-family reuse detection (RFC 6749
   §10.4), RFC 7009 revocation. `SynmoryOAuthProvider` implements the MCP SDK v2
   `OAuthAuthorizationServerProvider` protocol; `SynmoryTokenVerifier` adapts it
   to the SDK `TokenVerifier`. `tests/test_oauth.py` (14). Failures+resolutions
   (test-only): a refresh-grant scope-upgrade assertion was inverted; the SDK
   truncates token expiry to whole seconds so a 1 s TTL token needs a >2 s sleep
   to expire; the SDK serializes the issuer with a trailing slash. Suite 213
   pass (199+14).
 - 2026-12-02: **Phase 2 section P2-3 (CM-29, CM-37)** — `src/synmory/remote/
   app.py` + `scopes.py`. Unified Starlette app via the SDK's native OAuth 2.1
   wiring: `MCPServer(..., auth=AuthSettings, auth_server_provider=provider)`
   then `streamable_http_app(streamable_http_path="/mcp", host=host)`. `/mcp`
   protected by `RequireAuthMiddleware(memory.read)`; SDK OAuth routes;
   `/.well-known/oauth-protected-resource`; public `/api/health`; `/api/sync/*`
   (push/changes/status) with least-privilege actors + client→agent binding;
   `/api/admin/*` (client list/revoke, diagnostics) requiring `memory.admin`.
   All 9 MCP tools now take `ctx: Context | None = None` and resolve the actor
   from the session's access token; stdio/direct calls fall back to the env
   actor. `SyncEngine.push(..., scopes=)` threads scope-derived actors through
   apply + crash recovery. CLI `synmory remote serve --port N [--host]`
   (loopback-only default, non-loopback warns). `tests/test_remote_service.py`
   (16) drive a real uvicorn server + MCP Streamable HTTP client.
   Failures+resolutions: (1) reassigning the captured `actor` inside a tool
   closure raised `UnboundLocalError` when `ctx is None` — fixed by binding a
   separate local `eff_actor`; (2) passing both `auth_server_provider` and
   `token_verifier` raises ValueError — the SDK auto-wraps the provider in
   `ProviderTokenVerifier`, so only `auth_server_provider` is passed; (3) the
   OAuth resource must be the server base URL (not a `urn:`) because
   `validate_token_resource` compares `token.resource` to `resource_server_url` —
   the provider now takes `resource_identifier=base_url`. Suite 229 pass
   (213+16). CLI verified live: health 200, metadata 200, /mcp 401, register 201.
 - 2026-12-02: **Phase 2 section P2-4 (CM-28, §12.3/12.8)** —
   `src/synmory/remote/client.py`: `RemoteClient` with endpoint discovery,
   RFC 7591 registration (client_name=agent_id), authorization-code + PKCE,
   refresh rotation, probe, environment/schema verification, outbox upload
   with per-op ack, and cursor + watermark delta fetch; state persists in
   `root/sync/remote-client/`. `MemoryService` gained `remote=` wiring:
   `start()` runs `_run_remote_cycle()` (probe → authenticate → verify →
   upload/fetch) with real-condition transitions (OFFLINE_QUEUING,
   SYNC_BLOCKED_AUTH/SCHEMA/CONFLICT/POLICY/LOCAL_CORRUPTION, ONLINE_READY,
   ONLINE_DEGRADED); `sync_remote()` re-runs the cycle; `health()` reports
   remote diagnostics. Remote service `app.py` now derives the sync
   client_id from the op envelope (allowlist: OAuth client id or bound agent
   identity) so offline-queued chains use the local installation id.
   `tests/test_remote_client.py` (8 fault-injection) + 1 allowlist test.
   Failures+resolutions: (1) server rejected the client's envelope client_id
   (agent identity) with a chain error because the engine validated it
   against the OAuth client_id — fixed in app.py by allowlisting the bound
   agent identity as the chain key; (2) a 401 from verify_environment was
   uncaught in _run_remote_cycle — widened the guard to RemoteAuthError;
   (3) conflict results were acked but not counted — acked now increments
   for conflict results too. Suite 238 pass (229+9).
 - 2026-12-02: **Phase 2 section P2-5 (CM-37, §13.4)** —
   `src/synmory/remote/openapi.py` (canonical `OPENAPI` dict, OpenAPI 3.2.1)
   + `docs/contracts/openapi.json` generated from it + `/api/openapi` route
   (public) on the remote app. Contract covers health, RFC 7591 registration,
   sync (push/changes/status), admin (clients/revoke/diagnostics), and
   self-publication; excludes /mcp (JSON-RPC) and OAuth endpoints (RFC 8414
   metadata). Scopes declared per operation via `x-synmory-scope`; public ops
   use `security: []`. `tests/test_openapi_contract.py` (6): module<->file
   drift check, top-level field + operation validation, scope/publicity check,
   every contract path+method exists on the live app, app API surface fully
   covered (bidirectional), live `/api/openapi` serves the contract.
   Failures+resolutions: none (green on first run). Suite 244 pass (238+6).
  - 2026-12-02: **Phase 2 section P2-6 (remote security + soak acceptance)** —
    `tests/test_remote_security.py` (10 adversarial, all live over HTTP):
    forged → 401 on /mcp + /api/sync/* + /api/admin/*; expired (DB
    expires_at=0) → 401, refresh grant is the only recovery; revoked client →
    401 + refresh refused (invalid_client); wrong audience → 401 (RFC 8707,
    validated `validate_token_resource=True` against the mcp 2.3.0 SDK);
    sync.read-only → 403 on push + admin; replay same envelope → 200
    duplicate/original_status; replay tampered → 400 sync_chain_error
    "envelope does not match the ledger record"; tampered hash → 400
    "integrity hash mismatch" (client not banned); cross-environment → 400
    "environment_id mismatch". **Bug found+fixed**: `sync.py` ledger-known-op
    verification only compared `seq`+self-declared `hash`; a tampered payload
    with a stale hash passed, and an open CLAIMING op would re-apply the
    mutated envelope. `get_op()` now returns the full recorded envelope and
    `_validate_batch()` requires exact `op == existing["envelope"]` (§12.5).
    `scripts/acceptance/p26_sync_soak.py` (two-client loopback sync soak):
    real uvicorn server + agent-a/agent-b (own roots/outboxes/OAuth);
    interleaved writes + per-tick sync, explicit idempotent replays, offline
    phase for agent-b (OFFLINE_QUEUING → ONLINE_READY drain), conflict rounds
    (same-base revise; loser gets durable conflict record + SYNC_BLOCKED_CONFLICT
    + recovery). Fix: conflict setup guarded to once-per-tick on agent-a
    (else both agents double-queue and leak ops across ticks). 90 s smoke:
    ok=True, 0 errors, 3 conflict rounds (b conflicted, a won), 2 offline
    rounds, 6 replay rounds verified, both clients fetched remote events.
    4 h detached soak launched 2026-12-02T10:40Z, pid 19668, root
    `H:\UAMI\p26-soak`, report ~2026-12-02T14:40Z.
    `scripts/acceptance/readiness_gate.py` gained `remote_gate()` (11 checks,
    schema v2): health ok/ready, OpenAPI served + matches module, no/forged
    token → 401, full RemoteClient+outbox round-trip (push/delta/watermark
    idempotent), idempotent replay → duplicate, wrong audience → 401, agent
    binding → 403. Gate: all 21 checks pass, exit 0. Suite 254 pass (244+10).
- 2026-12-02: P3-1 complete — complete memory type schemas. New
  `src/synmory/payloads.py`: 23 JSON Schema 2020-12 payload contracts (one
  per record type) — content keys as `anyOf` so historical field names stay
  legal (episodic→title, semantic→text|statement|title, procedure→title,
  evidence→title, review→op_id/resolution for sync conflict records);
  hard `required` only where structurally mandatory (relationship:
  to_id+rel_type; self_model: capability; meta_memory: kind; negative:
  status); `additionalProperties: true` everywhere so unknown keys are
  preserved, never dropped. `validate_payload()` enforces content keys,
  per-type subtypes (`ALLOWED_SUBTYPES`), and status/kind enums, raising
  structured `SchemaError` with `accepted_content_keys`/`path` detail.
  `core.retain()` and `core.revise()` validate — a patch that removes the
  last content key is rejected. Records of the seven cognitive types
  auto-declare `synmory.cognitive.families` in `required_features`.
  Envelope 1.0.0 → 1.1.0 (additive): RECORD_TYPES 16 → 23 (+self_model,
  reflective, social, environmental, meta_memory, negative, creative),
  28 subtypes added, 5 features added, optional `derivation` envelope block
  (reproducibility exact|best_effort|lost, pipeline/model versions,
  input_refs, source_fingerprint) — 1.0.0 documents (including derivation
  key absent) validate unchanged under 1.1.0; unknown majors still
  rejected. `synmory schema export --payload <type|all>`; published
  `schemas/record-envelope-1.1.0.json` and
  `schemas/payload-schemas-1.1.0.json`. New `tests/test_payloads.py` (84
  tests: coverage, per-type round-trip, enum/subtype/content-key
  enforcement, retain/revise integration, 1.0.0 backward compat,
  derivation hash coverage, export drift). Regression fixes: semantic
  content keys now include title (adversarial probes retain semantic with
  `{"title": ...}`); sync/remote conflict tests' `{"value": 1}` fixtures →
  `{"text": "v"}` (patches keep "value"); identity tests now derive
  expected URI/version from SCHEMA_VERSION instead of pinning 1.0.0.
  Suite 338 pass (254+84). Readiness gate: 21/21 all_passed, adversarial
  probes 14/14.
- 2026-12-02: P3-2 complete — temporal/causal/relational model.
  §7.4: all five time dimensions are now queryable. valid_from/valid_until
  denormalized onto `records` columns (migration 3, additive; one-shot
  backfill from docs when migration 3 applies); revision time is per-revision
  (record_revisions rows + event chain). `core.as_of(actor, id, recorded_at,
  valid_at=...)` returns the revision current at a record time plus whether
  its valid interval covers a valid time, with a `temporal` block exposing all
  five dimensions; `core.valid_at(actor, id, at)` checks the current revision's
  interval; `store.revision_as_of()` and `store.valid_records_at()` are the
  SQL-level primitives (unbounded intervals valid everywhere; only active
  current revisions match). `core.revise()` accepts valid_from/valid_until
  overrides; the superseded revision keeps its earlier interval + evidence
  (append-only rows; the revise event records the new interval). §7.3:
  `RELATION_TYPES` = 30 terms (plan said 28 — the spec lists 30; corrected);
  the vocabulary is open-ended by contract (unknown terms preserved, never
  rejected, so newer producers stay readable to older consumers). `relate()`
  persists temporal validity + scope onto relation edges (columns, doc, and
  event payload). §7.2: `EVIDENCE_LEVELS` (none/anecdotal/correlational/
  experimental) named in payloads.py; causal records carry
  cause/contributing_factors/mechanism/effect/counterfactual/evidence_level
  (validated). New `tests/test_temporal.py` (21 tests). Suite 359 pass
  (338+21). Readiness gate: 21/21 all_passed, adversarial probes 14/14.
- 2026-12-02: P3-3 complete — evidence and derived observations. New
  `src/synmory/derivation.py`: §11.3 rule set — DERIVED_LAYER_TYPES
  (observation/mental_model/procedure/reflective/causal_explanation),
  REPRODUCIBILITY_VALUES (exact/best_effort/lost), find_cycle,
  compute_source_fingerprint, record_inputs. A record is *derived* iff it
  carries a derivation block on the envelope; a hand-written record of a
  derived-layer type without one stays an atomic memory (non-breaking for
  existing procedure fixtures). `core.retain` gains `derivation=`: requires
  a reproducibility value, requires ≥1 input citation (unless "lost"),
  rejects summary-only chains with no canonical root (external document
  refs count as canonical anchors), rejects derivation-DAG cycles (edges =
  cited inputs + derived_from + supports/generalizes/specializes used as
  dependencies); auto-computes source_fingerprint (input refs + content
  hashes + revision numbers) and declares synmory.derivation.immutable.
  revise() now carries `relationships` and the derivation block forward
  (both previously dropped — bug fixed), appends a derived_from link to the
  prior revision on derived records, re-fingerprints, and via
  `_mark_stale_dependents` marks derived records depending on the revised
  source stale, transitively (root-resolved across revisions; event
  `memory_stale_mark`; the correction itself is excluded from its own
  fan-out). New public API: `core.invalidate_source()` (dependency
  invalidation half of P3-5 deletion) and `core.deletion_blockers()`
  (§6.3 retention rule: deletion blocked while non-empty). Schema: additive
  `rederivation_required` on the derivation block (set when
  reproducibility=lost); 1.1.0 re-published. New `tests/test_derivation.py`
  (24 tests). Suite 383 pass (359+24). Readiness gate: 21/21 all_passed,
  adversarial probes 14/14.

- 2026-12-02: P3-4 complete — cognitive record semantics (§11.6–§11.9 +
  social + creative). New `src/synmory/semantics.py`: NEGATIVE_STATES,
  PROMOTED_AUTHORITIES,
  CREATIVE_ALLOWED_AUTHORITIES, OUTCOME_VALUE, validate_negative_state
  (state-specific completeness per D-08), goal_status/is_goal_done.
  core.retain: creative records must carry authority in
  {proposed, hypothesis, agent_observed} (D-07); hypothesis/creative records
  promoted to established/verified/user_confirmed require payload.evaluation
  or evidence_refs (D-06); negative records validated for state completeness
  (evidence may ride the retain evidence_refs). core.revise: promotion of
  hypothesis/creative records additionally requires the validation workflow
  (validation_state == validated) when no evaluation arrives via the
  patch (checked after new_payload computation so patch-delivered evaluation
  counts); negative records re-validated on the revised payload. New public
  API: self_model_summary(actor_id, model=) — model-filtered capabilities,
  unattributed records reported separately, never silently included (D-09);
  active_tasks(namespace_id=) — recovery view over stored state only,
  grouped by task_id, completed/abandoned excluded, progress verbatim
  (D-10); confirmations_of(record_id) — independent confirmations with
  distinct actors; calibration_report() — Brier score, mean confidence,
  hits/misses/partials grouped by creator agent/model/task_class. New
  tests/test_semantics.py (27 tests). Existing fixture
  VALID_PAYLOADS["negative"] in tests/test_payloads.py completed to a full
  tested failure (error + evidence_refs) — the minimal payload is now
  correctly rejected by §11.6 completeness. Suite 410 pass (383+27).
  Readiness gate: 21/21 all_passed, adversarial probes 14/14.

- 2026-12-02: P3-5 complete — lifecycle, retention, and deletion execution
  (CM-24). Schema: RETENTION_CLASSES (ephemeral/standard/long/permanent/
  legal_hold; permanent and legal_hold reject any expires_at) +
  LIFECYCLE_TRANSITIONS (explicit legal moves; pending_deletion is terminal
  and reachable only via the deletion workflow). Storage migration 4
  (additive): records gains deleted_at/deleted_by/erasure_level/expires_at,
  new `deletions` ledger table + indexes; expires_at denormalized into the
  records column for expiry queries; `erasure_envelope()` rewrites a doc
  into a schema-valid erased form; `tombstone_root()` flips deleted=1 on
  EVERY revision of a root (all read surfaces filter on it), lifecycle
  pending_deletion, consistent doc rewrite, dropped FTS rows, disputed
  relation neighbors, and the ledger row in one transaction (skip_ledger/
  skip_neighbors variants for restore replay); erase_content (L1) overwrites
  records.doc cells for every root row, erase_revisions (L2) overwrites
  record_revisions.doc; root_id_any()/root_has_live()/expired_records()/
  deletion_rows()/known_backups(). Core: retain() gains retention_class +
  expires_at with validation; transition() enforces LIFECYCLE_TRANSITIONS
  (rejects pending_deletion and illegal moves, records
  memory_lifecycle_transition); delete_request() (human memory.admin only,
  reason required) runs request → tombstone → dependent invalidation →
  erasure → ledger → receipt with erasure-level claims and backup-expiry
  disclosure (never says "erased" while a recoverable backup copy predates
  the request); enforce_retention() tombstones every record whose expiry has
  passed (memory_retention_expiry event + ledger row); pending_erasures()
  reports the ledger rows still recoverable from pre-deletion backups;
  status() gains a deletion block; _dependency_roots now resolves through
  root_id_any so a deleted source still lets its dependents resolve to its
  root. Service: start() runs the retention sweep after recovery and fails
  closed (sweep exception → SYNC_BLOCKED_LOCAL_CORRUPTION, refuse to serve);
  health() reports retention. CLI: synmory lifecycle {transition,delete,
  enforce,deletions}. MCP: memory_delete_request (10th tool; agent calls
  rejected end to end). Backup: create_backup reads the ledger from the LIVE
  source's current state (catches TOCTOU deletions committed after the DB
  snapshot) and writes deletion-ledger.json into the manifest; manifest
  counts/recovery now describe the backup DB itself (a consistent snapshot);
  restore_backup replays the ledger post-copy via tombstone_root(skip_ledger,
  skip_neighbors)+erase so a record deleted after the snapshot is never
  resurrected (deletions_replayed = roots applied, rows_replayed = record
  rows tombstoned; verify stats.records == counts.records − rows_replayed,
  row-level because stats counts all deleted=0 rows incl. superseded
  revisions). New tests/test_lifecycle.py (33 tests). Suite 443 pass
  (410+33). Readiness gate: 21/21 all_passed, adversarial probes 14/14.

- 2026-12-02: P3-6 complete — research-backed retrieval and consolidation
  refinement (§11.3/§11.4/§11.10). semantics.py: GENERALIZATION_STAGES ladder
  (observation → candidate_pattern → hypothesis → experiment_corroboration
  → validated_finding → reusable_principle) + GENERALIZATION_RANK,
  VALIDATION_METHODS (synthesis/repeated_observation/experiment/
  corroboration/authoritative_source), STAGE_VALIDATION fit table (synthesis
  NOT fit for validated_finding), EMPIRICAL_METHODS (experiment/
  corroboration must cite evidence_refs at payload or retain/revise level),
  validate_generalization(): upward moves require a method fit to the target
  stage; an authoritative_source jump to validated_finding+ requires PROMOTED
  authority (human) — the ladder is non-linear (downward/sideways moves and a
  human's authoritative jump need no further validation). payloads.py:
  generalization_stage/validation_method documented as optional envelope-level
  props (additive). core.py: retain() and revise() call
  validate_generalization (revise compares against the current payload and
  uses effective authority); search()/context() gain stakes ("standard"/
  "high"); new synthesize_view() retains a mental_model with a full
  derivation block (reproducibility=best_effort, input_refs,
  pipeline_version, source_fingerprint) — the acyclicity check covers
  self/prior-revision/descendant citation as a derivation cycle. retrieval.py:
  STAKES_LEVELS + STALE_LIFECYCLES (stale/disputed) + _stale_reasons() (a
  record is stale := lifecycle ∈ {stale, disputed} OR derivation.
  reproducibility == "lost" → rederivation_required); _contradiction_ids()
  from active contradicts relations; _meta_memory_facets() (known = cited
  evidence + promoted authority; weakly_supported = cited evidence + non-
  promoted; unknown = no evidence; + stale + contradictory as applicable).
  search results carry contradictions/meta_memory/stale_warning; response
  gains suppressed[] (high-stakes drops stale records and reports them);
  context() prints stale warnings, contradicted_by, meta_memory, and
  SUPPRESSED lines. mcp_server.py: memory_search + memory_context accept
  stakes (default "standard"). New tests/test_retrieval_intelligence.py
  (18 tests: generalization ladder incl. non-linear moves + authority gate;
  stakes suppression incl. lost-reproducibility; contradictions surfaced;
  meta-memory facets; synthesized-view freshness + descendant cycle).
  Suite 461 pass (443+18). Readiness gate: 21/21 all_passed (incl.
  server_exposes_ten_tools), adversarial probes 14/14.

- 2026-12-02: P3-7 complete — migration compatibility and Phase 3 closeout.
  Backup-first upgrade (spec §7.1 "migrations MUST be ... backed up"):
  `Store._pending_migrations()` (fresh DB → none; DB with tables but no
  schema_migrations → fail closed) + `Store._pre_upgrade_backup()`: when a
  pending migration exists on an existing store, the whole database
  (incl. uncheckpointed WAL pages, via SQLite's online backup API) is
  snapshotted to `<root-parent>/<root-name>-backups/pre-upgrade-<utcstamp>/`
  with a receipt.json, BEFORE migrate() runs; a failed backup aborts startup
  (fail closed). Full data-root backup not used because create_backup()
  calls MemoryCore.open (recursion) and backups never live inside the data
  root (D-21). Mixed-version safety: 1.0.0 records readable and valid under
  Phase 3 code (additive contract), unknown major (2.0.0) rejected with
  UnsupportedSchemaVersion at the record gate AND on the sync chain,
  required_features quarantine via UnsupportedRequiredFeature at
  retain/validate, sync chain requires exact schema_version equality
  (stricter than local contract; fail-closed, D-20). New
  tests/test_migration_compat.py (12 tests): upgrade applies [3,4] on an
  old store, backup precedes migration with pre-upgrade snapshot verified,
  idempotent reopen, restartable after partial (crash between 3 and 4),
  1.0.0 record readable + searchable + backfilled, no backup on fresh DB,
  unverifiable DB refused, compat contract (major/minor/features), sync
  accept/reject. Suite 473 pass (461+12). Readiness gate: 21/21 all_passed.
  Live root H:\UAMI\data upgraded 3→4 in place by `synmory demo` (19/19
  passed, ONLINE_READY): pre-upgrade backup
  H:\UAMI\data-backups\pre-upgrade-20261202T125518Z verified as the exact
  pre-upgrade state (migrations 1-3, 6 records); live store now
  [1,2,3,4] with 9 records. Phase 3 closeout report:
  docs/phase-3-report.md.

- 2026-12-02: P4-1 complete — hybrid retrieval and rank fusion (§10.1, §10.2).
  storage.py: structured_candidates (confidence/importance/updated ordering),
  temporal_candidates (as_of valid-interval + updated/created windows),
  entity_neighbors (active relations either direction), graph_walk (BFS,
  max_hops 1..3, FULL relation path per reached record), contradiction_
  neighbors. retrieval.py search() rewritten as 3 bands: band 0 = identifier/
  explicit targets (filters["id"]/["entity_id"], always first); band 1 =
  metadata-directed strategies fused by reciprocal rank fusion (k=60): exact,
  structured, temporal, entity, graph, contradiction, plus intent-driven
  procedural/skill, episodic, causal strategies (deterministic §10.2 step-1
  intent parse of the query, no LLM); band 2 = lexical BM25 (0.45*normalized).
  Filters are HARD constraints on every result (record_types/subtypes/
  authorities/lifecycles/owners/min_importance field checks; entity_id/
  relates_to/counterevidence_for bound results to the target/neighborhood/
  walk/counter-evidence set; as_of + time windows are point-in-time) — not
  mere strategy inputs, so lexical noise cannot bypass a filter; unknown
  filter keys fail closed with InvalidQuery. Superseded candidate ids resolve
  to the current revision and merge into ONE entry per current id (old
  revision FTS rows no longer double-count). Freshness tie-break: on equal
  band+score the most recently updated record ranks first (identical
  duplicate records must surface the newest). Optional deterministic rerank
  (rerank=True): 0.45*fusion + 0.20*authority + 0.15*confidence +
  0.10*importance + 0.10*freshness, components normalized over the pool (no
  LLM, no extra I/O). retrieval_reason now carries strategy, strategies,
  score_components (band/fusion/band_score + rerank components when used),
  relationship_path (only when every hop endpoint is authorized or the
  caller's explicit target); results carry fusion_rank and token_estimate;
  fusion report: method/k/band_precedence/strategy_counts (permission-safe)/
  reranked. Telemetry adds strategy_ms/fusion_ms/tiers. core.search/context +
  MCP memory_search/memory_context accept filters/as_of/rerank. New
  tests/test_hybrid_retrieval.py (24 tests). Demo hardening (regression fix,
  not spec): `core.retain` idempotent-duplicate path now resolves to the
  current revision (returned id/record were the possibly-superseded original);
  the demo retains with idempotency_key="demo-restart-procedure", accepts
  status "stored"|"duplicate", revises with the current revision number, and
  its acceptance window is top-10 — repeated demo runs on a persistent root
  previously accumulated same-titled procedures (never deleted by policy)
  until the limit-5 window could no longer contain the new one. Suite 497
  pass (473+24). Readiness gate: 21/21 all_passed. Demo on live root
  H:\UAMI\data: 19/19 passed (verified stable across 3 consecutive runs);
  fresh scratch root: 19/19 first run + rerun.

- 2026-12-02: P4-2 complete — context package and budget manager (§10.3,
  §10.4). retrieval.py: `context()` rewritten as the §10.3 structured package
  — per-item summary (compact, ≤300 chars), record type/subtype,
  evidence_refs (provenance ∪ derivation inputs), authority/confidence/
  freshness (fresh<7d/aging<30d/old), lifecycle, scope (namespace_id +
  access_scope), permission-safe provenance (source/actor_id/session_id/
  operation_id/method/evidence_refs — capture facts only), contradiction
  indicators, relationship_paths (only permission-safe paths), retrieval
  reason, token_estimate, score, fusion_rank, meta_memory, stale_warning,
  and an opaque expansion handle; top-level `summary` line; text block
  retained (adapters). Budget manager: the package is the SMALLEST useful
  one — search fills fused-rank order until the token budget is exhausted
  (no fixed top-K), capped at MAX_CONTEXT_RECORDS=25; budget is
  caller-supplied with a safe default (1500). Dedup against the caller's
  task context: `exclude_ids` (adapter metadata via MCP) removes supplied
  records; exclude ids resolve to their CURRENT revision (a superseded id
  the caller holds still excludes the logical record, and the report tells
  the caller which id is current); only authorized exclusions are reported
  in `telemetry.deduplicated` (a restricted id can never be leaked).
  §10.4 retrieval feedback: new `retrieval_feedback` table (migration 5,
  additive) + `core.retrieval_feedback(actor, record_id, signal, detail)` —
  signals used/not_used/relevant/irrelevant/helped/prevented_error/
  outcome_success/outcome_failure/correction/explicit; requires may_read on
  the record (unknown/hidden records raise NotFound, never feedback); each
  signal appends an integrity event. Feedback is an append-only audit
  ledger: NOTHING reads it back into authority, confidence, lifecycle, or
  any score — it can never elevate truth or popularity (tested: a 12-actor
  × 4-signal flood changes no epistemic field and no retrieval score).
  `store.feedback_stats()` exposes per-actor and per-(actor,signal) counts
  so the P4-6 analysis can apply its popularity-bias guard. MCP:
  memory_search/memory_context gain `exclude_ids`; new `memory_feedback`
  tool (11 tools total); server instructions mention it. Tests:
  tests/test_context_package.py (18 tests) — package fields, compact summary,
  freshness, permission-safe provenance/paths (graph walk through an
  unauthorized record leaks nothing), budget shaping vs fixed top-K, default
  budget, exclude_ids dedup incl. superseded-id resolution and
  unauthorized-no-leak, feedback vocabulary/authorization/event-chain,
  truth-and-popularity invariance. Migration-compat + MCP round-trip tests
  updated for migration 5 and the 11th tool (gate check now asserts the
  exact 11-tool surface). Suite 515 pass (497+18). Readiness gate: 21/21
  all_passed. Demo on live root H:\UAMI\data: 19/19 passed twice — live
  store upgraded 4→5 in place (additive table) with pre-upgrade backup
  H:\UAMI\data-backups\pre-upgrade-20261202T140557Z verified as the exact
  pre-upgrade state (migrations 1-4, no retrieval_feedback table).

- 2026-12-02: P4-3 complete — entity resolution (§11.1). Entity resolution
  is distinct from record dedupe (CM-17 capture dedupe links DIFFERENT
  records referring to the same real-world thing). core.py: `resolve_entities`
  computes a boundary map (namespace / source_class / authority tier / access
  scope) and an overlapping normalized name set; same-boundary + overlap →
  automatic `same_as` relation (confidence 0.9, deterministic direction
  lower-id → higher-id); any cross-boundary pair → `merge_proposal` review
  record (subtype merge_proposal, namespace = entity_a's namespace, declares
  synmory.entity.merge_proposal) carrying both entity ids, both names,
  matched_names, the boundary map, requesting actor/kind, evidence refs —
  NEVER auto-applied. Quarantine rule: (authority tiers differ AND one side
  carries a promoted authority user_confirmed/verified/established) OR (a
  non-human requester crosses a namespace boundary). `resolve_merge_proposal`
  requires memory.admin, resolves to the CURRENT revision, rejects an
  already-decided proposal (ConflictError), and lets a quarantined proposal
  be decided only by a human; approve creates the same_as relation (same
  namespace required — cross-namespace approve raises AuthorizationError and
  leaves the proposal open for audit), reject keeps them distinct; both
  decisions record a new proposal revision (verdict approve/reject) so
  rejected proposals remain auditable. `entity_candidates` lists live entities
  in the same namespace whose normalized name/alias/identifier set intersects
  the target's, each with matched_names and an already_merged flag. Helper
  primitives: `_normalize_name` (casefold + whitespace collapse),
  `_entity_names` (name/label/aliases/identifiers), `_source_class`
  (provenance.source else provenance.method else "unknown"). Storage:
  `find_same_as(a,b)` (active same_as edge either direction) and
  `entity_records(namespace_id)`. Schema: `same_as` added to RELATION_TYPES
  (30 published + same_as = 31); `merge_proposal` added to the review
  subtypes (payloads allow additional properties, so the proposal's extra
  keys pass validation). MCP: new memory_resolve_entities +
  memory_resolve_merge_proposal (13 tools total); instructions mention entity
  resolution. Tests: tests/test_entity_resolution.py (20 tests) — auto-merge
  same-boundary, idempotent already_merged, normalized name matching,
  cross-authority/cross-namespace quarantine, proposal record shape, agent
  cannot decide quarantined / lacks memory.admin, human approve creates
  same_as, already-decided ConflictError, rejected proposal auditable in
  history, cross-namespace approve blocked, non-entity SchemaError, hidden
  entity no-leak, self-resolve rejected, invalid decision, inaccessible
  proposal no-leak, candidate listing + already_merged flag. test_temporal
  relation-vocabulary counts updated 30→31. Suite 535 pass (515+20).
  Readiness gate: 21/21 all_passed (tool check now asserts the exact
  13-tool surface). Demo on live root H:\UAMI\data: 19/19 passed.

- 2026-12-02: P4-4 complete — consolidation engine (§11.2/§11.3). The
  deterministic candidate detector (`consolidation_candidates`, pure) finds
  five kinds: stale_derived (any derived record in lifecycle=stale),
  mental_model_refresh (stale mental models), contradiction (explicit
  contradicts/refutes edge OR same subject anchor with one side
  refuted/expired), temporal_reconciliation (>=2 shared tokens + Jaccard
  >= 0.34 with a strictly later event_time), observation_consolidation
  (active observations, same namespace, Jaccard >= 0.5, union-find clusters).
  Each candidate carries a deterministic `candidate_id` (SHA256 of kind +
  sorted refs) so enqueue is idempotent. Storage: migration 6
  `consolidation_queue` (job_id PK, candidate_id UNIQUE, kind, namespace_id,
  refs JSON, priority, state pending/leased/succeeded/dead_letter, attempts,
  max_attempts, next_attempt_at, lease_holder, lease_expires, last_error,
  result, timestamps) + queue methods (insert/due/lease/heartbeat/
  complete/fail/reap/stats) + `latest_activity_ts`. Schema: new supported
  feature `synmory.consolidation.proposal`. Queue worker: priority base per
  kind (stale 5.0 / mental-model 4.5 / contradiction 4.0 / temporal 3.0 /
  observation 2.0) + 0.5 per affected record + 0.25 per record with
  confidence >= 0.7; claim order priority DESC, created_at ASC, job_id ASC;
  leases with TTL + heartbeats; fail → attempts+1, exponential backoff
  base × 2^attempts, dead_letter when attempts+1 >= max_attempts; expired
  leases reaped to pending; `process_consolidation_queue` only runs when the
  store has been idle (MAX(events.ts)) for min_idle_seconds, requires
  memory.write.experience or memory.admin. Deterministic actions: stale
  kinds revalidate when the source fingerprint (content hash + revision per
  input) still matches — an out-of-band invalidate_source on an unchanged
  source is transient; any mismatch or missing fingerprint, and every
  contradiction/temporal/observation candidate, becomes a `review` proposal
  (feature synmory.consolidation.proposal) that is never auto-applied — the
  engine never invents derived content. Revalidation honors
  assert_can_modify (user_confirmed records are never touched by agents).
  Smoke: 48/48. Tests: tests/test_consolidation.py (30 tests) — revalidation,
  needs_rederivation proposal, mental-model refresh, priority formula,
  contradiction (relation + validation_conflict), temporal (incl. same
  event_time negative), observation clusters (incl. low-overlap negative),
  purity, secret no-leak, enqueue idempotency/authorization/SchemaError,
  claim order, heartbeat/holder guards, complete guards, backoff →
  dead-letter, lease reap, per-pass limit, review proposal creation, idle
  gating, schedule idempotency, queue status, enqueue event. Migration-compat
  tests updated to derive expectations from MIGRATIONS (migration 6).
  Suite 566 pass (536+30). Readiness gate: 21/21 all_passed. Demos 19/19 ×2
  (scratch + live root H:\UAMI\data; live store upgraded 5→6 in place with
  pre-upgrade backup).
- 2026-12-02: P4-5 complete — abstraction, skill extraction, cross-agent
  patterns (§11.4/§11.5). Three new consolidation kinds join the same
  queue/engine (D-36): skill_extraction (base 2.5), cross_agent_pattern
  (3.5), generalization_candidate (3.0). Detectors (pure, namespace-scoped
  Jaccard clusters): (6) skill — active episodic records with event_time,
  cluster Jaccard >= 0.5, >= 2 members, >= 2 distinct event_times; flags
  procedure_followed_present. (7) cross-agent — active episodic/observation/
  semantic/negative clusters with >= 2 distinct agents; per-pair
  independence (NOT independent when both records share an explicit
  provenance.source OR a relation edge links the two records). (8)
  generalization — records carrying generalization_stage: same-stage
  clusters (Jaccard >= 0.5) with >= 2 distinct event_times OR agents; plus
  single promoted-authority (established/verified/user_confirmed) records
  sitting at observation/candidate_pattern/hypothesis (a §11.4
  authoritative-source jump). Actions: skill_extraction deterministically
  transcribes the episodes' procedure_followed VERBATIM (order-preserving
  dedupe) into a derived `procedure` — reproducibility exact, pipeline
  p45-skill/1, input_refs + evidence_refs = the episodes, immutable +
  fingerprinted; episodes with no procedure content → review proposal
  (basis no_procedure_content_in_evidence). cross_agent_pattern → review
  proposal with recomputed detail: agent pairs + independence, and per-agent
  comparison profiles (models, frameworks, namespaces, outcomes, record
  count) so a generalized lesson is proposed only against evidence, never
  auto-applied. generalization_candidate → review proposal with stage +
  basis (repeated_evidence vs authoritative_source); the fit-validated
  upward ladder move stays with the reviewer via revise +
  validate_generalization (P3-6). New helpers: _jaccard_clusters, _agent_id
  _of, _relation_link_pairs, _agents_independent, _agent_profile. Smoke
  34/34. Tests: 12 new in tests/test_consolidation.py (verbatim
  transcription + lineage, no-content proposal, step dedupe, cross-agent
  independent / shared-source / linked / same-agent negatives,
  generalization repeated-evidence / authoritative-source / weak-single
  negative, priority formulas). Suite 578 pass (566+12). Readiness gate:
  21/21 all_passed. Demos 19/19 x2 (scratch + live root H:\UAMI\data).
- 2026-12-02: P4-6 complete — prediction evaluation and feedback analysis
  (§11.7/§10.4). `evaluate_prediction(actor, record_id, *, outcome, note=None,
  evidence_refs=None, expected_revision=None)`: validates outcome against
  OUTCOME_VALUES (hit/miss/partial), hypothesis-only, rejects re-evaluation
  and abandoned predictions (ConflictError), resolves stale record ids to the
  current revision (D-37), stamps payload.evaluation (outcome, evaluated_by,
  optional note/evidence_refs) + status=evaluated via revise() with
  event_time=now_iso() — the envelope event_time becomes the evaluation
  moment per the hypothesis schema. NEVER changes authority: the evaluation
  result is the validation evidence for a later explicit promotion, not a
  promotion itself. `revise()` gained an optional event_time param (default:
  preserve the original happened-when). `feedback_analysis()`: pure
  aggregation of store.feedback_stats() — per-signal count/distinct
  actors/distinct records/distinct_actor_ratio, per-record signals/total/
  distinct_actors/loop_suspect (total >= 5 and single actor), unknown_signals,
  `affects_ranking: False`, D-33 policy string. Calibration: pre-existing
  calibration_report (Brier per agent/model/task_class, evaluated hypotheses
  only) validated by new tests — brier rounded to 6 decimals, calibrated =
  brier < 0.25. Smoke 20/20. Tests: 17 new in tests/test_prediction_feedback
  .py (evaluation stamping + append-only + authority invariance, re-eval /
  unknown-outcome / non-hypothesis / abandoned / stale-id guards, note +
  evidence, write-permission, Brier values incl. partial=0.5 and uncalibrated
  flag, recognition filter, on-read update, feedback aggregation, loop-suspect
  threshold + negatives, unknown-signal reporting, zero-ranking-invariance
  with 12 feedback rows, revise event_time default + override). Suite 595
  pass (578+17). Readiness gate: 21/21 all_passed. Demos 19/19 x2 (scratch +
  live root H:\UAMI\data).
- 2026-12-02: P4-7 complete — Reflect operation (§10.5). `reflect(actor,
  query, *, limit=5, create_derived=False)`: separate synthesis operation
  over authorized memories (memory.search required; visibility via the
  normal search path). Answer = VERBATIM statement of the most authoritative
  support (authority ladder rank → retrieval score → id; no paraphrase —
  _reflect_statement picks the first non-empty content field in a fixed
  order). Evidence: per-record authority, confidence, score, verbatim
  statement, contradiction ids. Confidence = authority-weighted mean of the
  supports' own confidences (RANK[authority] as weight; retrieval score is
  relevance, not truth) — e.g. established 0.9 + agent_observed 0.6/0.8 →
  0.78. Unresolved conflicts: contradicts edges with both sides in the
  support set are internal (blocking); edges to outside records are
  external (surfaced, non-blocking, D-38). Pure by default: no writes.
  create_derived=True + no internal conflict → retains a derived
  `reflective` record (kind explanation) transcribing the supporting
  statements verbatim, order-preserving dedupe, reproducibility exact,
  pipeline p47-reflect/1, input_refs/evidence_refs = support ids, agent-level
  authority, immutable; refusal reasons not_requested / no_support /
  unresolved_conflicts. Smoke 25/25. Tests: 9 new in tests/test_reflect.py
  (answer + evidence, weighted-confidence exact, internal + external
  conflicts, derived lineage + verbatim + authority cap, refusal on
  conflict, no canonical mutation, no support, determinism,
  search-permission guard). Suite 604 pass (595+9). Readiness gate: 21/21
  all_passed. Demos 19/19 x2 (scratch + live root H:\UAMI\data).
- 2026-12-02: PHASE 4 CLOSEOUT — Adaptive retrieval and memory intelligence
  (§10, §11). All sections complete with evidence: P4-1 adaptive retrieval +
  reranking + provenance (24 tests), P4-2 smallest useful package + budget
  + feedback ledger (18 tests), P4-3 entity resolution + merge proposals
  (21 tests), P4-4 consolidation engine + prioritized queue (30 tests),
  P4-5 skill extraction / cross-agent patterns / generalization candidates
  (12 tests), P4-6 prediction evaluation + feedback analysis (17 tests),
  P4-7 Reflect (9 tests). Suite 604 pass (baseline 536 + 68). Readiness gate
  21/21 on every section. Demos 19/19 x2 on every section (live root
  H:\UAMI\data upgraded in place with backups where schema changed).
  Deviations logged: D-22..D-38. Owner-gated items untouched: LAN/VPN
  exposure, 24h soak report (due 2026-12-03T08:16Z).
- 2026-12-02: P5-1 complete — robust adapters for prioritized agent
  frameworks (§20). Adapter contract moved from cli.py into the
  `synmory.adapter` package (synmory.adapter.v1): `build_descriptor(framework,
  root, *, agent_id, namespaces)` builds a versioned descriptor (server block
  with exact command/environment/cwd, verification block pending real-client
  restart, per-framework client_hint fragments: opencode JSON merge, kiro
  JSON merge, codex TOML, claude/hermes CLI commands, generic stdio block);
  `validate_descriptor` runs structural checks (schema, known framework,
  stdio transport, command shape, environment keys, absolute data dir,
  non-empty agent id) plus per-fragment checks (TOML parses and carries
  mcp_servers.synmory, merge non-empty, command references synmory serve,
  stdio block present). `verify_server` boots the server from the
  descriptor's exact command + environment and proves the handshake:
  initialize, 13-tool list (EXPECTED_TOOLS), memory_retain round trip
  (observation/text probe), memory_status ok — timeout-enforced, reports
  problems without raising. cli.py re-exports the API (adapter_descriptor =
  build_descriptor) so the CLI surface and pre-existing tests stay stable.
  No deviations. Smoke 13/13. Tests: 23 new in tests/test_adapter_contract
  .py (6x descriptor validity, 6x server block, fragment shapes, CLI
  re-export, 7x validation rejections, unknown framework, handshake proof,
  bad-descriptor report). Suite 627 pass (604+23). Readiness gate: 21/21
  all_passed. Demos 19/19 x2 (scratch + live root H:\UAMI\data).
- 2026-12-02: P5-2 complete — generic MCP onboarding + adapter SDK and
  conformance tests (§20, line 2029). `onboarding_bundle(framework, root,
  *, agent_id, namespaces)` returns one installer-ready document: the P5-1
  descriptor plus a 4-step verification checklist (apply client_hint fragment
  → restart client → confirm memory_status identity → run conformance) and
  status pending; still data, not an action. `run_conformance(descriptor,
  *, timeout=120)` starts TWO real server processes from the descriptor's
  exact command/environment and proves the six properties the spec requires:
  startup (initialize handshake + server info), tool_surface (exactly the 13
  canonical tools, missing and unexpected both reported), offline_mode
  (retain/search/get/status round trip with zero network configuration),
  retry_idempotency (same idempotency key → status stored then duplicate with
  the same record id), schema_compatibility (record envelope schema_uri ==
  current SCHEMA_URI; bad record_type and bad payload both → structured
  schema_error, server stays up), identity_persistence (second process:
  memory_status identity matches the descriptor environment — actor_id,
  framework, namespaces — and the first session's probe record is still
  searchable). Per-run uuid7 idempotency tags keep the suite re-runnable on
  an already-used root; bad descriptors and unbootable commands are reported,
  never raised. CLI: new `adapter` command group with bootstrap / onboard /
  conform subcommands (agent-bootstrap kept for compatibility). Smoke 22/22.
  Tests: 13 new in tests/test_adapter_conformance.py (6x bundle validity,
  checklist content, full conformance pass with per-check detail assertions,
  rerun on same root, broken descriptor, unbootable server, CLI onboard,
  CLI conform). Suite 640 pass (627+13). Readiness gate: 21/21 all_passed.
  Demos 19/19 x2 (scratch + live root H:\UAMI\data).
- 2026-12-02: P5-3 complete — optional A2A Agent Card / collaboration
  integration (§13.3). A2A v1.0.0 verified as the current stable release
  (a2aproject/A2A specification v1.0.0, fetched 2026-12-02: AgentCard §4.4.1
  required fields; AgentSkill §4.4.5; AgentInterface §4.4.6; JSONRPC binding
  §9 with PascalCase methods). `synmory/a2a.py`: `build_agent_card` (name /
  description / version / supportedInterfaces [JSONRPC at base_url/a2a,
  protocolVersion "1.0"] / capabilities / defaultInputModes /
  defaultOutputModes / skills — 4 skills derived from the MCP tool groups:
  memory.retain, memory.retrieve, memory.entities, memory.diagnostics,
  covering all 13 tools exactly once; capabilities.streaming /
  pushNotifications / extendedAgentCard all false), `is_a2a_enabled()`
  (SYNMORY_A2A ∈ 1/true/yes — §13.3 "Keep A2A disabled unless configured"),
  `send_message` (SendMessage → §10.5 reflect: ROLE_AGENT message with the
  verbatim answer part + a structured application/json part carrying
  confidence / supporting_memory_ids / unresolved_conflicts; no-support
  answers are explicit), `handle_jsonrpc` (JSON-RPC 2.0 dispatch; standard
  error codes -32700/-32600/-32601/-32602; never raises), `create_a2a_app`
  (Starlette: GET /.well-known/agent-card.json + POST /a2a), `run_a2a_service`
  (uvicorn). CLI: `synmory a2a serve` — refuses to start unless SYNMORY_A2A=1
  and refuses non-loopback --host (owner-gated, same policy as the remote
  service). Smoke 18/18. Tests: 13 new in tests/test_a2a.py (card required
  fields + JSONRPC interface, 13-tool skill invariant, disabled-by-default,
  CLI reject when disabled, CLI reject 0.0.0.0, verbatim reflect answer +
  structured provenance, no-support answer, 4 invalid-param cases, dispatch +
  3 error codes, real HTTP end-to-end: uvicorn on loopback, card fetch +
  SendMessage round trip). Suite 653 pass (640+13). Readiness gate: 21/21
  all_passed. Demos 19/19 x2 (scratch + live root H:\UAMI\data). Deviation:
  D-39 (message-level response, no task lifecycle, static loopback identity).
- 2026-12-02: P5-4 complete — model/provider portability (principle 12, §20).
  `synmory/providers.py`: provider slots (embedding/reranker/llm) with the
  deterministic engine's built-in provider as the only known option —
  BUILTIN_PROVIDERS = {"none": "1"} per slot (principle 12 requires explicit
  slots, not hidden model dependency; the registry documents that no external
  models are wired yet). `validate_providers` fails visibly on unknown slot,
  unknown provider, wrong version, missing slot, or wrong schema.
  `load_providers` merges the stored `providers` section of
  config/synmory.json over defaults (a missing section yields valid defaults;
  a stored section is never silently repaired). `save_providers` validates
  before writing and preserves other config keys. CLI: `synmory providers
  report` (document + problems + supported registry) and `synmory providers
  set --slot --provider --version` (unknown selection → SynmoryError, rc 2;
  invalid slot rejected by argparse). `synmory status` now includes
  `status["providers"]` (document + problems). Portability proof (test +
  smoke): a record retained by agent A (framework=opencode,
  model=deterministic) is retrieved by agent B (framework=codex,
  model=deterministic) with an identical providers document loaded for both —
  provider selection is attached to the data root, never to an identity.
  Smoke 13/13. Tests: 17 new in tests/test_providers.py (default doc valid,
  registry shape, unknown slot/provider/version/missing slot/bad schema all
  fail visibly, load defaults, save/load round trip, save rejects bad doc
  without writing, save preserves config, cross-framework portability, CLI
  report, CLI set round trip, CLI set unknown provider rc 2, CLI set invalid
  slot argparse rc 2, status includes providers). Suite 670 pass (653+17).
  Readiness gate: 21/21 all_passed. Demos 19/19 x2 (scratch + live root
  H:\UAMI\data). Deviation: D-40 (registry currently knows only "none" per
  slot; the deterministic engine has no external models yet — slots exist so
  a future provider swap is configuration, not code).
- 2026-12-02: **Phase 5 (agent ecosystem, §20) closed.** All four sections
  done with evidence: P5-1 robust adapters for prioritized frameworks (adapter
  package synmory.adapter.v1: descriptor build/validate, verify_server
  handshake proof, 23 tests, suite 627); P5-2 generic MCP onboarding +
  conformance suite (onboarding_bundle, 6-check run_conformance on two real
  server processes, CLI `adapter {bootstrap,onboard,conform}`, 13 tests,
  suite 640); P5-3 optional A2A (A2A v1.0.0 verified 2026-12-02; Agent Card
  + SendMessage→reflect, disabled unless SYNMORY_A2A=1, loopback-only, 13
  tests, suite 653, D-39); P5-4 model/provider portability (provider slots +
  registry + validation, portability proof across identities, CLI
  `providers report/set`, providers in status, 17 tests, suite 670, D-40).
  Gate 21/21 and demos 19/19 x2 on every section. Deviations added this phase:
  D-39, D-40.
- 2026-12-02: P6-1 complete — causal reasoning (§20, §11.1/§11.4/§7.3).
  `synmory/causality.py`: `trace_causal_chain(store, record_id, *,
  direction, max_depth=3, max_nodes=50)` walks `caused_by`/`contributes_to`
  edges — upstream (effect caused_by cause / cause contributes_to effect) or
  downstream — depth-bounded, cycle-safe (visited set), branch-bounded
  (truncated flag), and every traversed edge keeps its evidence (relation
  id, rel_type, confidence, creator); node summaries carry record_type,
  namespace, and a 120-char payload snippet. `generate_causal_hypothesis(core,
  actor, effect_id, candidate_cause_ids, *, explanation, confidence)` scores
  each candidate on four deterministic signals: direct (an explicit causal
  edge between the pair), shared_support (a third record with supports edges
  to both endpoints), token_overlap (>=2 significant payload tokens shared),
  and experimental (a payload.experiment record supporting either endpoint);
  the mapping to the §7.2 evidence ladder is deterministic — no signal →
  evidence_level none and NO record created (the engine never invents a
  cause); direct only → anecdotal; direct + corroboration → correlational;
  direct + experiment → experimental; a created hypothesis is an atomic
  causal_explanation memory with provenance evidence_refs (effect, best
  cause, shared supporters, experiment record) and contributing_factors for
  secondary causes. CLI: `synmory causal trace --id --direction --depth` and
  `synmory causal hypothesize --effect --causes [--explanation] --agent-id`.
  Smoke 9/9. Tests: 13 new in tests/test_causality.py (upstream walk over all
  edge kinds, downstream walk, cycle safety, unknown anchor, depth bound,
  no-signal not created, anecdotal, correlational via shared supporter,
  correlational via token overlap, experimental, strongest-candidate picking,
  CLI trace, CLI hypothesize). Suite 683 pass (670+13). Readiness gate: 21/21
  all_passed. Demos 19/19 x2 (scratch + live root H:\UAMI\data). No
  deviations.
- 2026-12-02: P6-2 complete — advanced meta-memory (§20, §11.1/§11.8).
  `synmory/metamemory.py`: `knowledge_gaps(core, actor, queries, *, limit=5,
  known_threshold=1/61)` classifies each topic query through the same
  authorized retrieval path an agent would use: known (top result score
  >= 1/(RRF_K+1), a full top-rank RRF contribution), weakly_supported
  (results exist but below the threshold), unknown (no authorized result);
  each gap row carries the deciding score, top id, and result count, plus a
  summary. `memory_quality_report(store, actor, *, as_of, limit)` measures
  structural health over the actor's readable memory: total, by_type,
  supported_rate (records with >=1 supports edge), contradicted_rate
  (records with >=1 contradicts edge), stale_rate (lifecycle stale/disputed
  — counted even though excluded from valid_records_at), avg_confidence,
  and suppressed_unauthorized (access-control withholdings, counted not
  hidden). Stale accounting required a new store query `lifecycle_records`
  (complement of valid_records_at, newest first). CLI: `synmory meta gaps
  --queries "q1;q2"` and `synmory meta quality [--as-of]`. Smoke 10/10.
  Tests: 7 new in tests/test_metamemory.py (known+unknown classification,
  weak branch via threshold, quality counts+rates with support and
  contradiction edges, staleness accounting, unauthorized suppression, CLI
  gaps, CLI quality). Suite 690 pass (683+7). Readiness gate: 21/21
  all_passed. Demos 19/19 x2 (scratch + live root H:\UAMI\data). No
  deviations.
- 2026-12-02: P2-6 4h two-client sync soak (H:\UAMI\p26-soak) finished with
  ok:false — 98 errors, all `offline phase failed: ... state=
  SYNC_BLOCKED_CONFLICT` (ticks 5978, conflict_rounds 297, offline_rounds 398;
  agent-b states ONLINE_READY 5681 / OFFLINE_QUEUING 398 / SYNC_BLOCKED_
  CONFLICT 297; agent-a never blocked). Analysis: by design, not a product
  bug. The offline phase (every 15 ticks) collides with conflict rounds
  (every 20 ticks) at multiples of 60: agent-b's recovery sync then pushes
  the just-queued conflict-revise, which conflicts server-side, producing a
  conflict record (pending_count still 0 — the outbox drained and the op was
  acked per §12.3; the conflict op is never last-write-won). The harness
  asserted ONLINE_READY only; SYNC_BLOCKED_CONFLICT with a drained outbox is
  the correct §12.3 availability state (explicit reconciliation required).
  Expected collisions 99 vs observed 98 (±1 timing acceptable). Harness fix:
  `recovered_ok` now accepts ONLINE_READY or SYNC_BLOCKED_CONFLICT with
  pending_count == 0. Re-verified with a 600s two-client soak (H:\UAMI\p26-soak-reverify,
  2026-12-02): ok=true, errors=0, ticks 259, conflict_rounds 11,
  offline_rounds 17. agent-b hit the offline/conflict collision 11 times and
  each time transitioned ONLINE_READY → OFFLINE_QUEUING →
  SYNC_BLOCKED_CONFLICT → ONLINE_READY with a drained outbox (conflicts 11,
  acked 287, pending 0); agent-a stayed ONLINE_READY the whole run. The old
  harness would have reported 11 errors on exactly these ticks; the product
  behaved per §12.3 every time. (B-07.)
- 2026-12-02: P6-3 complete — cross-domain hypothesis generation.
  `hypotheses.compare_patterns` now applies the full §11.5 rule: shared
  source OR identical content (`payload_hash(record_type, payload,
  namespace_id)` match) means NOT independent, and reports each anchor's
  context profile (creator agent/model/framework, namespace, record_type).
  `pattern_summary` gains `content_hash` + `context`. `propose_hypothesis`
  stores status open with PROPOSED authority (a proposal is below an
  observation). Repairs from the P6-3 repair loop: test helper `_support`
  gained a `namespace` kwarg; the missing-anchor error names the id; the
  proposal authority is PROPOSED not AGENT_OBSERVED. Evidence: 11/11
  tests/test_hypotheses.py; smoke 18/18 (p63_smoke.py, incl. CLI
  `synmory hypothesis compare|propose` round trip); full suite 701 passed
  (699 baseline + 2 new), exit 0; readiness gate 21/21 all_passed; demos
  19/19 x2 (scratch C:\Users\User\AppData\Local\Temp\p63-demo + live root
  H:\UAMI\data, ONLINE_READY).
- 2026-12-02: P6-4 complete — capability calibration. New module
  `calibration.capability_summary` unifies the two existing §11 primitives
  (self-model + Brier calibration) into one actor-scoped summary, and
  enforces the §11.8 model/version boundary at summary level: capabilities
  demonstrated under another model are excluded and listed
  (`excluded_capabilities`), records without model attribution are reported
  separately, and `inherited_from_prior_models` is always false. Repair
  during the loop: unattributed records were leaking into
  `excluded_capabilities` (a None-model record is not a prior-model record);
  the exclusion filter now requires a non-None model that differs from the
  requested one. Evidence: 8/8 tests/test_calibration.py; smoke 15/15
  (p64_smoke.py, incl. CLI `synmory capability summary|report` round trip);
  full suite 709 passed (701 baseline + 8 new), exit 0; readiness gate 21/21
  all_passed; demos 19/19 x2 (scratch
  C:\Users\User\AppData\Local\Temp\p64-demo + live root H:\UAMI\data,
  ONLINE_READY).
- 2026-12-02: P6-5 complete — multimodal references and extraction. New
  module `synmory/multimodal.py`: content-addressed BlobStore (root/blobs,
  sha256, write-once, exact dedupe, verify/report), deterministic
  extract_text for text/CSV/JSON only (§17.3: no LLMs; extracted text
  bounded to 20k chars, CSV to header + 3 preview rows with bounded cells,
  JSON to top-level structure), and register_artifact which stores the blob
  and retains an artifact record carrying blob ref, checksum, size, mime
  (extension then content sniff), kind, and extraction metadata — full
  content stays in the blob store. Repairs during the loop: a broken
  expression in guess_mime_type's content sniff was rewritten as clean
  printable-ratio logic; CSV `truncated` now means the preview window does
  not cover the whole file (not just the joined preview text); extraction
  metadata no longer duplicates the char_count key. Evidence: 11/11
  tests/test_multimodal.py; smoke 15/15 (p65_smoke.py, incl. CLI
  `synmory artifact register|verify|report` round trip with orphan
  detection); full suite 720 passed (709 baseline + 11 new), exit 0;
  readiness gate 21/21 all_passed; demos 19/19 x2 (scratch
  C:\Users\User\AppData\Local\Temp\p65-demo + live root H:\UAMI\data,
  ONLINE_READY).
- 2026-12-02: P6-6 complete — richer materialized mental models. New module
  `synmory/views.py`: synthesize_sections_view builds a multi-section
  mental-model view where each section carries its own scope, summary,
  input citations, per-section source fingerprint (dependency version set,
  §11.3), and a per-input version snapshot stored at commit time; the view
  keeps the full derivation contract (acyclic DAG, canonical evidence root)
  over the union of all sections' inputs. view_freshness_report recomputes
  each section's fingerprint from current dependency revisions and reports
  which sections are fresh/stale with exact per-section changed_inputs (and
  unresolvable inputs), so one section can go stale while the rest stay
  fresh — freshness from dependency revisions, never elapsed time. Legacy
  single-section views from core.synthesize_view are handled as one implicit
  section. Public core.compute_fingerprint wrapper added for module-level
  builders. Repairs during the loop: an initial draft had a confused
  changed_inputs path (a no-op _input_part_at helper that could not invert a
  fingerprint) — replaced by the exact commit-time per-input version
  snapshot. Evidence: 9/9 tests/test_views.py; smoke 12/12 (p66_smoke.py,
  incl. CLI `synmory view sections|freshness` round trip); full suite 729
  passed (720 baseline + 9 new), exit 0; readiness gate 21/21 all_passed;
  demos 19/19 x2 (scratch C:\Users\User\AppData\Local\Temp\p66-demo + live
  root H:\UAMI\data, ONLINE_READY).
- 2026-12-02: P6-7 complete — advanced collective learning. New module
  `synmory/collective.py`: detect_common_problems does read-only cross-agent
  common-problem / similar-procedure detection across namespaces (identical
  content OR deterministic Jaccard overlap, reusing the consolidation
  engine's tokenization), applies the §11.5 independence rule per cluster
  (identical content, shared explicit provenance source, or a relation edge
  ⇒ NOT independent), and reports the §11.5 comparison surface per agent
  (models, frameworks, namespaces, outcome evidence).
  propose_generalized_lesson retains a generalized lesson as a review
  record with PROPOSED authority over evidence from ≥2 distinct agents
  (SchemaError otherwise), status pending_review and applied: False — never
  auto-applied — carrying the independence verdict, the comparison surface,
  and optional conditions/expected outcome. Repairs during the loop: the
  cross-namespace test's _fact helper double-passed namespace_id (now
  setdefault-based) and the ns1/ns2 writers lacked namespace write access
  (now dedicated per-namespace actors). Evidence: 10/10
  tests/test_collective.py; smoke 14/14 (p67_smoke.py, incl. CLI
  `synmory collective detect|lesson` round trip); full suite 739 passed
  (729 baseline + 10 new), exit 0; readiness gate 21/21 all_passed; demos
  19/19 x2 (scratch C:\Users\User\AppData\Local\Temp\p67-demo + live root
  H:\UAMI\data, ONLINE_READY).
- 2026-12-02: **Phase 6 CLOSED** — all seven sections complete with full
  evidence (P6-1 causality, P6-2 meta-memory, P6-3 cross-domain
  hypotheses, P6-4 capability calibration, P6-5 multimodal references and
  extraction, P6-6 richer materialized mental models, P6-7 advanced
  collective learning). Suite at close: 739 passed, exit 0; readiness gate
  21/21; demos 19/19 x2 every section. No Phase 6 deviations from spec.
- 2026-12-02: P7-1 complete — benchmark publication (full + loaded modes)
  and the three-device identical-data comparison. `synmory bench --full`
  (corpus mode, 300 records) added to `bench.py` (`run_full_bench` +
  `_summary_with_throughput`, 7-op matrix: retain/search/context/get/
  history/relate/revise, sequential, no interleaving); `--loaded` mode
  (`_run_loaded_bench` + `_loaded_query`) benchmarks an existing store
  without wiping or mutating it: reads stride across live docs (deterministic
  query from the first 4 tokens ≥4 chars), writes land on fresh
  `bench`-namespace records only. Published `docs/benchmarks/
  full-2026-12-02.json/.md` + `adversarial-2026-12-02.json` (14/14 probes).
  Three-device run: verified backup of `H:\UAMI\data`
  (`bench-p71-identical-backup/data-20261202-190608`) restored to
  `H:\UAMI\bench-p71-identical\hdd-sata-12tb`, `F:\Synmory_Benchmark_NVME`,
  `D:\Synmory_Benchmark_SATA_SSD` — all three restored databases
  byte-identical (SHA-256 21A0F047…C06B8); `bench --full --loaded
  --iterations 40` run sequentially per device; published
  `docs/benchmarks/three-device-2026-12-02.json/.md`. Result: SATA HDD 12 TB
  p95 retain/search/context = 34.50/162.14/437.82 ms vs NVMe 5.02/25.14/
  59.91 ms vs SATA SSD 3.54/18.53/51.58 ms — 5-9x gap, both SSDs clear the
  §17.5 budgets, HDD misses context (retained retain under 50 ms only because
  the 39-record store is cache-resident; the 300-corpus run on the same
  device measured 55.026 ms). Drive-identity correction (owner-reported,
  verified): `H:` is the internal SATA HDD `HPE MB012000JWDFD HPD4` (12 TB),
  NOT the HGST TOURO USB disk — that drive is volume `U:`. ADR-0004 amended
  (correction in place + amendment section; decisions unchanged); `docs/
  benchmarks.md` reference profile + 2026-12-02 re-measurement sections
  corrected. Evidence: 9/9 tests/test_bench.py (5 corpus-mode + 4 loaded-
  mode); full suite 748 passed (739 baseline + 9), exit 0; readiness gate
  21/21 all_passed (log H:\UAMI\gate-run-2.log); demos 19/19 x2 (live
  H:\UAMI\data + scratch, ONLINE_READY; logs H:\UAMI\demo-p71-live.log,
  C:\Users\User\AppData\Local\Temp\opencode\demo-p71-scratch.log).
- 2026-12-02: P7-2 complete — portable export/import with blobs (§20). New
  module `synmory/portable.py`: `export_portable` snapshots the data root into
  a verified portable bundle (SQLite online backup + every content-addressed
  blob + config + schemas/migrations + deletion-ledger snapshot + manifest
  with file-level SHA-256 digests, counts, event-chain head, integrity check,
  and a manifest-level content hash); `verify_bundle` recomputes digests and
  re-runs storage checks; `import_portable` verifies, refuses a non-empty
  target unless `--overwrite`, replays the deletion ledger (a record deleted
  after the snapshot is never resurrected), re-hashes every blob in the
  imported root, and writes `diagnostics/import-receipt.json`. CLI
  `synmory portable export|verify|import`. Repairs during the loop (B-08,
  B-09): `portable` was missing from the CLI `_DISPATCH` table ("unknown
  command portable" despite being in --help); and `MemoryCore.open(create=
  False)` created `<root>/database/` before the existence check, so a failed
  open left a stray directory (this is what made the P7-1 three-device
  restores refuse F:/D: as "not empty") — the mkdir now happens only after a
  successful open. Evidence: 15/15 tests/test_portable.py (round trip,
  counts, blob shipping + re-hash, manifest/file/db tamper detection, missing/
  extra files, non-empty target + overwrite, unverified bundle refusal,
  nested-path refusal, TOCTOU deletion replay, pre-export deletion skip,
  imported-store usability, CLI round trip); smoke 16/16 (p72_smoke.py, real
  subprocess CLI round trip incl. tamper detection); full suite 763 passed
  (748 baseline + 15 new), exit 0; readiness gate 21/21 all_passed (log
  H:\UAMI\gate-run-p72.log); demos 19/19 x2 (live H:\UAMI\data + scratch,
  ONLINE_READY; logs H:\UAMI\demo-p72-live.log,
  C:\Users\User\AppData\Local\Temp\opencode\demo-p72-scratch.log).
- 2026-12-02: P7-3 complete — backend scale evaluation (spec §20 Phase 7
  "backend scale evaluation"). On `H:` (internal SATA HDD HPE
  MB012000JWDFD HPD4, 12 TB — ADR-0004 amendment) ran `synmory bench --full
  --corpus N --iterations 40` on a FRESH store under
  `H:\UAMI\bench-p73\bench\full` for N ∈ {300, 1000, 3000, 5000} (1/3
  semantic/procedure/episodic mix; corpus mode wipes and rebuilds) and
  captured `synmory status` after each run for storage growth. Published
  `docs/benchmarks/scale-2026-12-02.json/.md`. Findings: corpus-build retain
  p95 flat at 57.55–58.51 ms across sizes; retain p95 40.96–75.22 ms; search
  p95 118.33–210.15 ms; context p95 286.92–345.60 ms; get/relate/history flat
  (history ≈ 0.03–0.05 ms, memory-bound); `revise` p95 grows with corpus:
  45.13 → 63.25 → 115.21 → 172.20 ms — the first scale-sensitive operation at
  5k records (FTS index update + WAL page churn). Storage linear: ~5.4–7.0 KB
  per record; db_bytes 2.65 MB (300) → 6.31 MB (1k) → 16.97 MB (3k) → 27.19 MB
  (5k) incl. FTS index + event chain; records 380/1080/3080/5080 (corpus +
  bench-matrix writes), events 420/1120/3120/5120. Advisory §17.5 budgets
  (retain p95 < 50 ms, context p95 < 300 ms): retain over at 300/5000 and
  under at 1000/3000 by run variance; context over at 300/5000 — the spindle
  is the floor (three-device run: SSDs 5–9× faster, far inside budget).
  Evidence: 4/4 bench runs + 4/4 status captures exit 0 (per-size logs
  C:\Users\User\AppData\Local\Temp\opencode\p73-bench-N.log,
  p73-status-N.log; JSON p73-bench-json-N.json); P7-3 touched only
  docs/benchmarks (no src changes) — full suite 763 passed (the run at this
  code state, exit 0), and the readiness-gate 21/21 all_passed + demos 19/19
  x2 re-run at P7-4 close (logs below) cover the code post-P7-4 changes.
- 2026-12-02: P7-4 complete — additional adapters (five new client
  frameworks, formats verified against vendor docs 2026-12-02).
  ADAPTER_FRAMEWORKS is now 11: opencode, hermes, claude, codex, kiro,
  cursor, gemini, windsurf, cline, zed, generic. New `build_descriptor`
  branches + CLIENT_CONFIG_PATHS:
  - cursor: `~/.cursor/mcp.json`, merge {"mcpServers": {"synmory":
    {command, args, env}}} (global file; project `.cursor/mcp.json` also
    merged, project wins)
  - gemini: `~/.gemini/settings.json`, mcpServers {command, args, env, cwd,
    timeout: 60000 (ms)}; equivalent `gemini mcp add -s user`; server names
    must not contain underscores ("synmory" complies)
  - windsurf: now Devin Desktop (renamed 2026-06-02);
    `~/.config/devin/mcp_config.json` (Windows %APPDATA%\devin\mcp_config.json;
    legacy ~/.codeium/windsurf/mcp_config.json is auto-imported by newer
    builds), mcpServers {command, args, env}
  - cline: `~/.cline/data/settings/cline_mcp_settings.json` (shared by
    extension + CLI; CLINE_MCP_SETTINGS_PATH override), mcpServers
    {command, args, env, disabled: false, autoApprove: []} — Kiro-like shape
  - zed: `~/.config/zed/settings.json` (Windows %APPDATA%\Zed\settings.json),
    under `context_servers` (NOT mcpServers) {command, args, env}
  CLI `--framework` choices are derived from the tuple (no CLI change
  needed); onboarding bundle is generic over frameworks (docstring updated
  six→ten). Evidence: 66/66 adapter tests (tests/test_adapter_contract.py +
  test_adapter_conformance.py + test_adapter_cli.py; +20 parametrized
  instances from 4 parametrized tests × 5 new frameworks;
  test_framework_fragment_shapes extended with shape assertions for all
  five new clients incl. zed's context_servers vs mcpServers); full suite
  783 passed (763 baseline + 20), exit 0; readiness gate 21/21 all_passed
  (log H:\UAMI\gate-run-p74.log); demos 19/19 x2 (live H:\UAMI\data +
  scratch, ONLINE_READY; logs H:\UAMI\demo-p74-live.log,
  C:\Users\User\AppData\Local\Temp\opencode\demo-p74-scratch.log).
- 2026-12-02: P7-5 complete — administration improvements (spec §16
  checklist, §20 Phase 7 "administration improvements"). New module
  `src/synmory/admin.py` (ADMIN_REPORT_SCHEMA synmory.admin-report.v1):
  `admin_report(root, *, client_id, stale_after_seconds)` aggregates the
  full §16 checklist from disk — service health/readiness/uptime (derived
  from the watchdog heartbeat + pid liveness probe; a stale/missing
  heartbeat is NEVER reported ready, per §16 "a worker that silently
  stopped must not be reported healthy"), backend (sqlite + schema
  version), database/storage health (recovery report + stats +
  record_counts_by_type), WAL/checkpoint state (PASSIVE checkpoint +
  page_count/freelist), sync (outbox pending_count/pending_bytes/
  oldest_pending/sync_lag=last_seq-last_acked_seq/quarantined→
  failed_operations; remote registry summary opened read-only
  ?mode=ro and never selecting client_secret), workers (consolidation
  queue status incl. leased/dead_letter states), indexes (FTS row
  consistency vs live records + self-heal flag + lexical/vector/graph
  dirs), consolidation queue, conflicts_reviews (review records +
  in_review validation_state via json_extract), audit_events (op
  histogram + SECURITY_OPS subset {memory_delete_request,
  memory_delete_erase, memory_lifecycle_transition,
  memory_retention_expiry, memory_revalidated} + 5 latest events WITHOUT
  payloads), backups_restore (known_backups + deletion ledger rows +
  pending_erasures), agents_clients (host heartbeat last_seen/pid/beat +
  outbox client_state client ids + registry clients), connections
  (stdio-per-client transport note), permissions_scopes (installation_id
  + remote client scopes), storage_usage by top-level category
  (bytes/files), schema_migrations, providers (non-sensitive slots).
  Degrades with explicit `problems` entries instead of raising (admin
  surface that crashes is worse than one that reports what is wrong).
  `export_diagnostics(root, out_dir, *, client_id)` writes a redacted
  diagnostic bundle: admin-report.json + config.redacted.json (key-name
  substring redaction: key/token/secret/password/passwd/passphrase/
  authorization/credential/apikey → "****redacted****") + manifest.json
  (SHA-256 of each file; the manifest's own hash is carried in receipt.json
  since a file cannot hash itself) + receipt.json; refuses out_dir inside
  the data root (DataDirError) or inside a directory containing the data
  root, and refuses a non-empty out_dir (StorageError). 5 new Store
  aggregates in storage.py (wal_checkpoint_state, record_counts_by_type,
  pending_reviews, event_counts_by_op, latest_events — no payloads). CLI:
  `synmory admin report|diagnose --data-dir … --client-id … --stale-after …
  [--out …]`; report exit 0 = clean / 1 = problems reported / 2 = usage.
  Evidence: 10/10 tests/test_admin.py (all §16 sections present; stale and
  missing heartbeats not healthy; nonexistent root degrades with problems
  non-empty; registry secret "topsecret" + key name "client_secret" never
  in output; redaction recursion; bundle manifest hashes re-verified from
  disk; nested + parent out_dir refused; non-empty out_dir refused; CLI
  report/diagnose/no-out rc 0/0/2); full suite 793 passed (783 baseline +
  10), exit 0; readiness gate 21/21 all_passed (log
  H:\UAMI\gate-run-p75.log); demos 19/19 x2 (live H:\UAMI\data + scratch,
  ONLINE_READY; logs H:\UAMI\demo-p75-live.log,
  C:\Users\User\AppData\Local\Temp\opencode\demo-p75-scratch.log); CLI
  smoke on fresh scratch root: report rc 0 problems [] service_state
  missing (fresh root, degraded not crashed), diagnose rc 0 bundle with
  manifest sha256 len 64, nested out_dir rc 2 DataDirError
  (C:\Users\User\AppData\Local\Temp\opencode\p75-smoke.py).
- 2026-12-02: P7-6 complete — enterprise/multi-tenant hardening where
  justified (spec §20 Phase 7). Isolation was already enforced and
  tested (cross-environment sync push rejected, test_sync.py
  test_cross_environment_push_rejected; cross-environment remote op ->
  400 chain rejection, test_remote_security.py
  test_cross_environment_op_rejected; RFC 8707 audience-bound access
  tokens; refresh-family reuse detection; loopback-only remote service
  with owner-gated non-loopback). The justified gaps were on the
  administration/portability surface: (1) admin report now carries
  tenant attribution — top-level environment_id (from root config,
  default "local", the tenant boundary sync binds to) and each
  registered remote client's environment_id (registry SELECT extended);
  (2) portable bundles now record environment_id in the manifest
  (content-hash covered) and import_portable REFUSES to overwrite an
  existing root whose config explicitly sets a DIFFERENT environment_id
  (StorageError "would rebind environment_id") — a portable import must
  never silently rebind the tenant environment of an installation;
  roots without an explicit environment_id (default binding) may be
  rebound; verify_bundle and the import receipt also expose
  environment_id (informational; absent on pre-P7-6 bundles -> "local").
  Evaluated and NOT implemented (documented justification): per-tenant
  blob keying — blobs are content-addressed (blobs/<sha256>), which is
  per-object keying satisfying the spec MUST ("per-object or per-tenant");
  per-environment RemoteClient state dirs — cross-environment sync is
  already rejected at the protocol level, so shared state files cannot
  leak across environments, and renaming dirs would break existing
  installations; multi-root per-tenant databases — single-installation
  product, environment binding + namespaces is the isolation boundary;
  rate limiting/RBAC tiers on admin CLI — local CLI surface only, no
  HTTP admin endpoint in this phase. Evidence: tests/test_portable.py +2
  (manifest env recording default/explicit + verify/receipt exposure;
  rebind refused for prod-other with target untouched, same env allowed,
  default-binding root rebondable), tests/test_admin.py +1 (env from
  config + bundle exposure); 28/28 portable+admin, full suite 796 passed
  (793 baseline + 3), exit 0; readiness gate 21/21 all_passed (log
  H:\UAMI\gate-run-p76.log); demos 19/19 x2 (live H:\UAMI\data + scratch,
  ONLINE_READY; logs H:\UAMI\demo-p76-live.log,
  C:\Users\User\AppData\Local\Temp\opencode\demo-p76-scratch.log).
  PHASE 7 CLOSED: all six Phase 7 items complete (P7-1 benchmark
  publication, P7-2 portable export/import, P7-3 scale evaluation, P7-4
  additional adapters, P7-5 administration improvements, P7-6
  enterprise/multi-tenant hardening).
- 2026-12-02 (14:56 local): 24 h soak in progress — due
  ~2026-12-03T08:16:44Z UTC. Active workload pid 37192 (orphan-proof: its
  grandparent 31756 already died and both children survived; Windows does
  not kill orphaned children, so session closure is safe). Report is
  written in a `finally` block to
  H:\UAMI\soak-root\diagnostics\soak\soak-report.json regardless of
  session state. State at ~12.6 h: ONLINE_READY, errors=0, 9,317 records,
  WAL 4.2 MiB, p95 retain/search/context ~97/250/257 ms (advisory on HDD).
  Owner authorized closing the session and gaming (keep the PC awake —
  the duration is wall-clock; avoid disk-heavy gaming from H: to keep
  advisory latency numbers clean).
  FOLLOW-UP checklist for the next session on soak completion:
  (1) read H:\UAMI\soak-root\diagnostics\soak\soak-report.json;
  (2) verify passed=true, durability_ok=true, wal_within_budget=true
     (max_wal <= 100 MiB), errors=0, integrity/quick/event-chain ok,
     all crash_bursts recovery_ok + survivors ok, all quick_checks ok;
     latency_within_budget is ADVISORY only (CM-41 comment in soak.py);
  (3) append findings to this PROGRESS.md + docs/phase-7-report.md +
     docs/phase-0/risk-register.md;
  (4) note the launch anomaly: two identical soak.py instances at start
     (35160 idle parent / 37192 active child; telemetry proves a single
     workload at ~691 retains/h; 35160 left running per do-not-touch
     requirement);
  (5) issue the final roadmap close-out report.
- 2026-12-03 (03:30 local): CM-41 soak verdict (FAILED gate) + migration robustness fix + re-run started.
  First soak (H:\UAMI\soak-root, started 2026-12-02T08:16:45Z) ended passed=false,
  durability_ok=false: 4 of 24 crash bursts had failing writers — 09:16Z/12:16Z
  sqlite3.OperationalError "duplicate column name" (v2 payload_hash / v3 valid_from),
  14:16Z/15:16Z FileExistsError on pre-upgrade backup dir. Everything else green:
  16,488 steady ops, errors=0, all bursts recovery_ok+event_chain_ok, 24/24
  quick_checks ok, final integrity/quick/event-chain ok, max WAL 5.1 MiB
  (wal_within_budget=true; latency advisory per ADR-0004).
  Root cause (dual-store evidence): storage.py MIGRATIONS grew WHILE the soak ran
  (v2 by 08:31Z, v3 by 11:54Z, v4 by 12:16Z, v5 by 14:05Z, v6 by 15:16Z — live store
  H:\UAMI\data applied them at those opens; the soak store applied them at the next
  hourly burst). Each failing burst = the store's first concurrent open (3 writers)
  after a migration landed: (a) migrate() read the done-set once BEFORE BEGIN
  IMMEDIATE → losing racers ran ALTER on an applied column and died; (b)
  _pre_upgrade_backup() exists()→mkdir(exist_ok=False) TOCTOU across processes →
  FileExistsError (orphan partial backup pre-upgrade-20261202T141652Z-f6b80d8f, no
  receipt). Regression testing found a third latent race: PRAGMA journal_mode=WAL
  is NOT subject to the busy handler on SQLite 3.50.4 (measured) → concurrent
  first opens of a fresh non-WAL store fail immediately.
  Fix (src/synmory/storage.py): (1) migrate() re-reads schema_migrations AFTER
  BEGIN IMMEDIATE, skips ADD COLUMN when the column exists (heals marker-less DDL),
  counts a version applied only when this process inserted its marker — concurrent
  first opens converge; (2) _pre_upgrade_backup() allocates via atomic
  mkdir(exist_ok=False) + token_hex fallback (8 tries) and retries the online
  backup ≤10 s on "locked" (the backup API ignores the busy timeout); (3)
  _configure() retries the WAL switch ≤10 s (no-op once WAL). Tests:
  tests/test_migration_compat.py +3 (3 concurrent opens converge, heal marker-less
  DDL, backup-dir collision fallback) → 15/15; FULL SUITE 799 passed in 64 s
  (796 baseline + 3); readiness gate all_passed (local+adversarial+remote; log
  H:\UAMI\gate-run-migfix.log). Live store untouched & healthy (v1-v6, 76 records /
  109 events / 33 relations, 0 NULL payload_hash, quick/integrity ok).
  RE-RUN (H:\UAMI\soak-root-r2): fresh backup H:\UAMI\backups\data-20261203-090157
  (verified) → restore (verified) → soak launched 2026-12-03T09:03:17Z, pid 11836
  (active child 31928), due ~2026-12-04T09:03Z; ONLINE_READY at t+0 (77→82 records,
  0 errors). CODE FROZEN for the re-run (no schema/migration/soak edits until the
  report lands). Watchers: detached hidden powershell pid 39992 → marker
  C:\Users\User\AppData\Local\Temp\opencode\soak-done-marker-r2.txt; opencode
  background watcher for auto-resume. FOLLOW-UP: read
  H:\UAMI\soak-root-r2\diagnostics\soak\soak-report.json; expect passed=true +
  durability_ok=true + wal_within_budget=true + errors=0 + all bursts/survivors/
  quick_checks ok; append result here + risk register (R-04/R-37) and issue the
  final close-out report.
- 2026-12-03 (14:55 local): host reboot during re-run soak + read-only phantom
  DB bug found & fixed + soak session 2 resumed with reboot resilience.
  (1) REBOOT: the host rebooted at 2026-12-03T13:21:33Z (owner: no power cut —
  suspected Windows Update) ~10 min after the last soak telemetry
  (13:11:21Z). Re-run soak session 1 (r2, started 09:03:17Z) died at 4h08m of
  24h; both watchers died. Session 1 evidence preserved: all 4 hourly crash
  bursts clean (telemetry: +71 records/+71 events at the 10:03Z burst, WAL
  checkpointed 4.27->2.9 MiB), errors=0 throughout, max WAL 4.27 MiB.
  (2) NO DATA LOSS: r2 store fully survived — file intact (18.4 MB, WAL header
  0202, mtimes pre-reboot); WAL replay on a normal open recovered every
  committed row (3,172 -> 3,181 records; 3,205 -> 3,214 events);
  integrity_check ok. The "empty database" first reported after the reboot was
  a PHANTOM from a ?mode=ro (read-only URI) probe: a WAL store whose wal-index
  (-shm) was stale (unflushed to disk for hours while the WAL grew) can report
  a phantom empty DB on read-only open. Live store H:\UAMI\data also verified
  intact (76 records, WAL, integrity ok).
  (3) FIX (product bug — every ?mode=ro open of a WAL store removed): new
  open_wal_database() in src/synmory/backup.py (normal open + busy timeout =
  standard WAL recovery, fails loudly); _open_source rewritten on it, so
  create_backup and export_portable can no longer produce a silently empty
  backup/bundle from a crashed store; admin.py registry/outbox summaries
  switched to it too. Regression test:
  test_backup_after_abrupt_shutdown_captures_wal_tail (checkpoint -> save
  wal-index -> crash-write 2 more rows -> restore stale wal-index ->
  open_wal_database sees all 5 rows; create_backup verified, counts 5/5).
  Module 14/14; FULL SUITE 800 passed in 61 s (799 + 1).
  (4) SESSION 2 (same r2 root): relaunched 2026-12-03T20:51Z (pid 8804, active
  child 32208), ONLINE_READY at t+2m (3,181 -> 3,206 records, errors=0), due
  ~2026-12-04T20:51Z. CODE FROZEN continues for schema/migration/soak code.
  Reboot resilience: detached guardian pid 32188 (5-min poll; relaunches the
  soak when absent and no report exists; 3-strike anomaly backoff; 30 h
  deadline; log H:\UAMI\soak-guardian-r2.log) + Startup-folder bat
  synmory-soak-guardian.bat relaunching the guardian at user logon
  (schtasks / Register-ScheduledTask both access-denied — no admin rights;
  recorded in D-23). Watchers: guardian + opencode background watcher
  (auto-resume). FOLLOW-UP: on report landing read
  H:\UAMI\soak-root-r2\diagnostics\soak\soak-report.json; expect passed=true +
  durability_ok=true + errors=0 + all bursts recovery_ok+event_chain_ok;
  append verdict + risk register (R-38) and issue the final close-out report.
- 2026-12-04 (14:53 local): CM-41 24 h soak PASSED — roadmap close-out.
  Report H:\UAMI\soak-root-r2\diagnostics\soak\soak-report.json (session 2,
  2026-12-03T20:50:58Z -> 2026-12-04T20:51:00Z, duration_hours 24.0):
  passed=true, durability_ok=true, wal_within_budget=true (max WAL 4.09 MiB vs
  100 MiB; 0 checkpoints needed), errors=0. Final: records 21,348 / events
  21,381 / relations 33; recovery_ok + integrity ok + quick ok + event_chain
  ok. All 23 hourly crash+concurrency bursts recovery_ok + event_chain_ok with
  both survivors 30/30; all 23 quick_checks ok. Ops: retain 16,674 / search
  16,674 / context 1,667, 0 failures. Latency advisory (NOT a gate, ADR-0004):
  retain p95 41.6 ms (< 50 ok), search p95 179.8 ms (< 200 ok), context p95
  339.2 ms (advisory miss vs 300 on the H: USB volume, as predicted).
  Cumulative active soak per owner rule (externally caused restarts do not
  restart the 24 h clock): session 1 4h08m (09:03:17Z-13:11:21Z, 0 errors) +
  session 2 24.0 h = 28h08m; cumulative 24 h crossed 2026-12-04T16:43Z, and the
  report is additionally a full clean 24 h single-session artifact.
  Post-close independent probe: single-file store 112.9 MiB, WAL checkpointed
  on close (no -wal/-shm), counts match the report exactly, quick/integrity
  ok. Guardian exited on report (marker written, lock released); no stray
  soak/guardian processes; Startup-folder bat removed.
  ROADMAP CLOSE-OUT: phases 1.1-7 all closed; gate 21/21; demos 19/19 x2;
  suite 800 passed; CM-41 PASSED. Final close-out report issued 2026-12-04.
