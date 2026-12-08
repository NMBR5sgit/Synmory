# Phase 7 Report — Hardening, Portability, and Ecosystem

Date: 2026-12-02 · Spec: v1.5 · Status: **Phase 7 COMPLETE (P7-1…P7-6).
This was the final roadmap phase (spec §20). Test baseline 796 passing;
readiness gate 21/21 all_passed; demos 19/19 x2 ONLINE_READY.**

## Scope (spec §20 "Phase 7")

- full benchmark publication;
- portable export/import;
- backend scale evaluation;
- additional adapters;
- administration improvements;
- enterprise/multi-tenant hardening where justified.

## What was executed

| Section | Mechanism | Evidence |
|---|---|---|
| P7-1 | Benchmark publication: 3-device identical-data comparison (HDD / NVMe / SATA SSD) via verified backup/restore of one 39-record store (SHA-256 proven equal across devices); corpus + loaded bench modes; ADR-0004 amended (H: is a SATA HDD, budgets advisory on that volume); `docs/benchmarks.md` corrected | Suite 739 → 748; `three-device-2026-12-02.json/.md` |
| P7-2 | `src/synmory/portable.py` + CLI `portable export\|verify\|import`: SQLite online-backup DB snapshot, blobs shipped verbatim, config/schemas/migrations, deletion-ledger replay on import (post-snapshot deletions never resurrected), full blob re-hash post-import, manifest with per-file SHA-256 + content hash + tamper verification | 15/15 test_portable; suite 748 → 763 |
| P7-3 | Backend scale evaluation on `<root>\bench-p73`: corpus 300/1000/3000/5000, `bench --full --iterations 40` + `status` per size. retain flat (p95 40.96–75.22 ms), search 118–210 ms, context 287–346 ms; `revise` the first scale-sensitive op (p95 45 → 172 ms); storage linear ~5.4–7.0 KB/record | `scale-2026-12-02.json/.md`; docs-only, no src change |
| P7-4 | Five new adapter frameworks (cursor, gemini, windsurf/Devin Desktop, cline, zed) verified against 2026-12-02 vendor docs; ADAPTER_FRAMEWORKS 6 → 11; zed under `context_servers` (not mcpServers); gemini `timeout` in ms + cwd; CLI choices derived from the tuple | 66/66 adapter tests; suite 763 → 783 |
| P7-5 | `src/synmory/admin.py`: `admin_report()` covering the full spec §16 checklist (service/uptime, backend, db health, WAL checkpoint, sync lag + outbox + quarantine, worker/consolidation queues, indexes, conflicts + pending reviews, audit/security events without payloads, backups + pending erasures, agents/clients last-seen, connections, permissions/scopes, storage by category, migrations, providers); degrades with `problems` instead of raising; `export_diagnostics()` redacted bundle (key-name-substring redaction incl. passphrase; manifest SHA-256 + receipt; refuses in-root and non-empty out_dirs). 5 new Store aggregates. CLI `synmory admin report\|diagnose` | 10/10 test_admin; suite 783 → 793 |
| P7-6 | Tenant attribution + portable rebind guard: `environment_id` in admin report (installation + per-registry-client), portable manifest records `environment_id`, `import_portable(overwrite=True)` refuses to rebind an existing root to a different explicit environment (StorageError). Isolation itself was already enforced (cross-environment sync/ops rejected, RFC 8707 audience tokens, refresh-family reuse detection) | suite 793 → 796 |

## Evidence (Phase 7 close, 2026-12-02)

- **Full suite:** 796 passed, exit 0. Progression across the phase:
  739 (Phase 6 close) → 748 (P7-1) → 763 (P7-2) → 783 (P7-4; P7-3 docs-only)
  → 793 (P7-5) → 796 (P7-6).
- **Readiness gate:** 21/21 `all_passed` at every section close
  (final logs: `<root>\gate-run-p75.log`, `<root>\gate-run-p76.log`).
- **Live-root regression:** `synmory demo --data-dir <data-root>` and a
  scratch root → `"passed": true`, 19/19 checks, service `ONLINE_READY`
  (final logs: `<root>\demo-p76-live.log`,
  `<home>\AppData\Local\Temp\opencode\demo-p76-scratch.log`).
- **Soak (pending, reported on completion):** 24 h soak started
  2026-12-02T08:16:44Z (`<root>\soak-root`, PID 35192 host
  `host_mode=soak`, report due ~2026-12-03T08:16Z UTC). At 12.3 h elapsed
  (20:33:50Z) the heartbeat reads `ONLINE_READY` and the store is actively
  writing (db/WAL timestamps current); DB size 47.4 MiB.

## Cross-cutting notes

- **§16 administration** is now satisfied end-to-end: one JSON report plus
  a redacted diagnostic bundle for any data root, exit codes for
  automation, and "a worker that silently stopped must not be reported
  healthy" enforced via the watchdog heartbeat + pid liveness probe.
- **Deviations** B-08 (portable missing from `_DISPATCH`) and B-09
  (`MemoryCore.open(create=False)` mkdir'd `database/` before its
  existence check) were found, fixed in code, and logged in the deviations
  register during P7-2.
- **Multi-tenant hardening (P7-6)** kept to the justified scope: tenant
  attribution on the admin surface + refusal of silent environment rebind
  on portable import. Evaluated and not implemented (rationale recorded in
  the phase log): per-tenant blob keying (content-addressed per-object
  keying already satisfies the spec MUST), per-environment RemoteClient
  state dirs (protocol already rejects cross-environment sync),
  multi-root tenancy (single-installation product), admin-CLI rate
  limiting/RBAC (no HTTP admin surface in this phase).
- **No commits or pushes** were made during the phase, per owner
  requirement; working tree remains dirty by design.

## Deliverable checklist (spec §21, Phase 7 delta)

- benchmark harness and baseline results — published (three-device +
  scale + corpus baselines in `docs/benchmarks/`);
- diagnostics guide — extended: `synmory admin report|diagnose` documented
  via the P7-5 entries and admin module docstring;
- phase completion report — this document;
- known limitations and risk register — soak findings to be appended on
  completion (~2026-12-03T08:16Z UTC).
- **Post-close amendment (2026-12-03):** the Phase 1.1 Section 3 soak (CM-41)
  this report anticipated FAILED its gate on the first run and has been re-run
  against fixed code.
  * First run (<root>\soak-root, 2026-12-02T08:16:45Z→2026-12-03T08:16:45Z):
    passed=false, durability_ok=false — 4 of 24 crash bursts had failing
    writers (duplicate-column ALTER race ×2 at 09:16Z/12:16Z; pre-upgrade
    backup-dir collision ×2 at 14:16Z/15:16Z). All other metrics green: 16,488
    steady ops, errors=0, recovery_ok+event_chain_ok in every burst, max WAL
    5.1 MiB (within budget). Root cause: schema code (MIGRATIONS v2–v6) was
    edited while the soak ran, so each new version's first concurrent open
    raced three writer subprocesses on the migration path; the store survived
    every burst (SQLite recovery + the backup the winner took). Deviation
    recorded as D-22 in the deviations register); risks R-04/R-37 (risk register).
  * Fix: idempotent concurrent-safe migrate() (marker re-read under the write
    lock; skip existing ADD COLUMN, heal marker-less DDL), atomic pre-upgrade
    backup-dir allocation + online-backup retry, WAL-switch retry (SQLite
    3.50.4 busy-handler gap, measured). 3 regression tests added; full suite
    799 passed; readiness gate all_passed (log <root>\gate-run-migfix.log).
  * Re-run (<root>\soak-root-r2) launched 2026-12-03T09:03:17Z on a fresh
    verified backup of the live store, CODE FROZEN for the duration; report
    due ~2026-12-04T09:03Z. Verdict to be appended here on
    completion.
  * Addendum (2026-12-03, second): the re-run soak's session 1 was killed at
    4h08m by a host reboot (suspected Windows Update; owner: no power cut).
    The store survived the reboot intact — zero data loss, WAL replay,
    integrity ok — and the reboot exposed a latent product bug: read-only URI
    opens of WAL stores with a stale wal-index can report a phantom empty
    database (fixed: `open_wal_database()` in backup.py, adopted by
    create_backup/export_portable/admin; regression test added; suite 800
    passed). Soak session 2 resumed on the same root at 2026-12-03T20:51Z
    under a reboot-resilient guardian (due ~2026-12-04T20:51Z). See
    DEVIATIONS register entry D-23.
  * Final addendum (2026-12-04): CM-41 24 h soak PASSED. Session 2
    (2026-12-03T20:50:58Z -> 2026-12-04T20:51:00Z, duration_hours 24.0)
    completed on schedule: passed=true, durability_ok=true,
    wal_within_budget=true (max WAL 4.09 MiB / 100 MiB), errors=0; final
    records 21,348 / events 21,381, integrity + quick + recovery + event-chain
    all ok; 23/23 hourly crash bursts and 23/23 quick_checks clean. Latency
    advisory: context p95 339.2 ms vs 300 ms target on the H: USB volume
    (not a gate; ADR-0004). Cumulative active soak incl. session 1's 4h08m:
    28h08m (owner cumulative-time rule; 24 h cumulative crossed
    2026-12-04T16:43Z). Report:
    <root>\soak-root-r2\diagnostics\soak\soak-report.json. This closes the
    last acceptance gate; the roadmap is complete.
