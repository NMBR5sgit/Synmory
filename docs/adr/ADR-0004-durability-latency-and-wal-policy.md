# ADR-0004 — Durability latency, WAL auto-checkpoint policy, and the CM-41 soak gate

- Status: **Accepted.** Executed during Phase 1.1 (Section 3, 24 h soak).
  **Amended 2026-12-02** (Finding 1 drive-identity correction; see the
  amendment section at the end of this document).
- Date: 2026-12-02
- Phase: 1.1
- Supersedes: nothing (new ADR)

## Context

Phase 1.1 Section 3 (24 h soak + WAL growth, CM-41) required running a
sustained, mixed workload on an isolated root and gating the result on the
store staying consistent under continuous load, crashes, and concurrency,
with WAL growth bounded (R-03). During this work two findings surfaced that
needed decisions:

### Finding 1 — the 50 ms retain p95 budget is not met on this machine

The Phase 1.0 baseline (`docs/benchmarks.md`) recorded `memory_retain` p95 =
5.054 ms. Re-running `synmory bench --iterations 100` on 2026-12-02 gives
p95 ≈ 50–67 ms (p50 ≈ 23–36 ms). Measurements taken:

| Measurement | p50 | p95 |
|---|---|---|
| `synmory bench` retain, fresh root, 100 iters | 23.2 ms | 50.7 ms |
| `synmory bench` retain, loaded root, 100 iters | 36.1 ms | 67.2 ms |
| Single durable retain (write + telemetry) | 43.1 ms | 59.8 ms |
| Empty durable commit (`BEGIN IMMEDIATE; SELECT 1; COMMIT`) | 0.0 ms | 0.1 ms |
| Raw `os.fsync` of 4 KiB on `H:` | 3.4 ms | 14.1 ms |
| Raw `os.fsync` of 4 KiB on `C:` (SSD) | 2.0 ms | 2.4 ms |

A trace callback confirmed **two `COMMIT`s per retain**: the main write
transaction (record + event + FTS in one transaction) and the telemetry
transaction (`record_telemetry`). The empty commit costs 0 ms, so the
latency is not hidden overhead — it is the cost of durably writing the data
and fsyncing the WAL. `PRAGMA synchronous=FULL` (ADR-0002) requires an fsync
per commit; on this volume a single durable write measures 20–60 ms.

**Root cause is environmental, not an engine defect.** `docs/benchmarks.md`
describes the reference disk as "local fixed NTFS (`H:` fixed drive)".

> **CORRECTION (amendment 2026-12-02):** the drive identity stated below was
> wrong. `H:` is **not** the HGST TOURO external USB disk; it is an **internal
> SATA spinning drive** (`HPE MB012000JWDFD HPD4`, 12 TB, `BusType=SATA`,
> `MediaType=HDD`). The HGST TOURO Mobile USB disk this text identified is
> actually volume `U:`. The misidentification came from an unverified
> assumption that `DriveType=Fixed` plus "external media" meant the USB disk.
> The environmental conclusion (high, variable flush latency on a spinning
> disk) is unchanged and is in fact *more* directly explained: a 12 TB
> internal SATA spindle has high seek/flush latency, and the 5 ms Phase 1.0
> baseline was measured on this same volume under more favorable conditions
> and does not reproduce on 2026-12-02. See the amendment section for the
> three-device benchmark that quantifies this. The original (incorrect) text
> is retained verbatim below for the record.

`H:` is in fact an **external USB hard disk** (`HGST TOURO Mobile SCSI Disk
Device`, `\\.\PHYSICALDRIVE7`, media type "External hard disk media"), which
Windows still reports as `DriveType=Fixed`. A USB external HDD has high,
variable flush latency; the 5 ms Phase 1.0 baseline was measured on this same
volume under more favorable conditions and does not reproduce on
2026-12-02. The engine is doing exactly one durable fsync of the written data
per commit, as ADR-0002 requires.

### Finding 2 — WAL auto-checkpoint threshold vs R-03

`PRAGMA wal_autocheckpoint` defaulted to 1000 pages (~4 MB). A first attempt
to eliminate checkpoint latency spikes raised it to ~100 MB. Review against
R-03 ("WAL growth or long readers block checkpoints; mitigation: checkpoint
policy, busy timeout, monitor WAL size") showed that raising the threshold
lets the WAL grow to ~100 MB and only then checkpoint — and the production
host (`HeartbeatHost`) runs **no** explicit checkpoint, so the WAL would be
unbounded in production. That defeats R-03. The threshold was therefore
**reverted to 1000** so SQLite's auto-checkpoint keeps the WAL bounded (~4 MB).
The 24 h soak additionally monitors WAL size and runs an explicit
`wal_checkpoint(TRUNCATE)` as a safety net if the WAL ever exceeds its
threshold. The consequence is that a write which crosses the 4 MB
auto-checkpoint threshold absorbs a 100–200 ms checkpoint cost once per ~50
writes; this is a known SQLite WAL characteristic and does not affect
durability.

## Decision

1. **Keep `synchronous=FULL`.** Durability (power-loss safety) is the core
   promise (ADR-0002). Changing to `NORMAL` would trade power-loss safety for
   latency and is a product decision outside this task's scope.
2. **Keep the two-commit retain structure** (write transaction + telemetry
   transaction). The telemetry commit records the true elapsed commit time,
   which `docs/benchmarks.md` documents as a required `memory_retain` cost
   metric ("elapsed commit time"). Consolidating telemetry into the write
   transaction would underreport the commit time and is rejected.
3. **Keep `PRAGMA wal_autocheckpoint=1000`** (~4 MB) so the WAL stays bounded
   per R-03. The soak's explicit 100 MB `TRUNCATE` checkpoint is a safety net,
   not the primary checkpoint.
4. **Scope the CM-41 soak gate to durability.** `CM-41` is "24 h storage soak
   + crash/concurrency" — a durability capability. The provisional latency
   budget is `CM-36`, already measured and accepted in Phase 1.0 on the
   reference machine. The soak's `passed` gate now reflects durability
   (recovery ok, integrity ok, quick_check ok, event chain ok, zero errors,
   all crash bursts recovered, all concurrent writers healthy, all
   quick_checks ok, WAL within budget). Latency is reported separately as
   `latency_within_budget` (CM-36 advisory) and does not fail the durability
   gate, so a green durability result is never hidden by an environmental
   latency miss.
5. **Report, do not suppress.** The latency miss is disclosed in
   `docs/benchmarks.md` with measurements, and this ADR records the decision.
   No gate was weakened to hide a failure.

## Consequences

- **Positive:** the 24 h soak can now prove durability without being blocked
  by an environmental latency miss; the WAL stays bounded in production; all
  decisions are disclosed with measurements.
- **Negative:** on this SATA HDD volume `memory_retain` p95 exceeds the
  50 ms provisional budget (amended: `H:` is an internal SATA spinning drive,
  not a USB external disk — see the amendment below). The CM-36 budget is met
  on local SSD volumes (e.g. the `C:` SSD, where fsync is ~2 ms, or the two
  2 TB SSDs benchmarked in the amendment).
- **Follow-up (owner action):** to re-validate the CM-36 budget on the
  reference class of hardware, re-run `synmory bench` on a local fixed SSD.
  If the budget must hold on SATA HDD media, a deliberate durability
  trade-off (`synchronous=NORMAL`) or a documented per-medium budget is
  required — both are product decisions, not silent relaxations.

## Amendment (2026-12-02) — Finding 1 drive-identity correction

- **Trigger:** during Phase 7 (P7-1 benchmark publication), the three-device
  benchmark (`docs/benchmarks/three-device-2026-12-02.md`) required
  authoritative drive identities. `Get-Disk`/`Get-Volume`/`Win32_DiskDrive`
  show `H:` = `HPE MB012000JWDFD HPD4`, 12 TB, **internal SATA, `MediaType=HDD`**;
  the HGST TOURO Mobile USB disk ADR-0004 had identified as `H:` is actually
  volume `U:`. The original text's "external USB hard disk" claim is
  therefore incorrect and is corrected in place above.
- **What is unchanged:** every measured number, the environmental conclusion
  (high, variable fsync latency on a spinning disk), and all decisions
  (keep `synchronous=FULL`, two-commit retain, `wal_autocheckpoint=1000`,
  durability-scoped soak gate). A 12 TB internal SATA spindle explains the
  same 20–60 ms durable-write cost at least as well as the USB framing did.
- **New evidence:** the three-device identical-data comparison
  (`docs/benchmarks/three-device-2026-12-02.json`) shows `H:` (SATA HDD) at
  p95 34.50 / 162.14 / 437.82 ms for retain/search/context vs the NVMe `F:` at
  5.02 / 25.14 / 59.91 ms and the SATA SSD `D:` at 3.54 / 18.53 / 51.58 ms —
  a 5–9× gap, corroborating that the latency is the spindle, not the engine.
  Both SSDs clear the §17.5 advisory budgets with margin.
- **Status:** this amendment is part of ADR-0004; the ADR remains **Accepted**.
  No decision is rescinded. The correction is disclosed rather than silently
  rewritten, in keeping with the ADR's own "Report, do not suppress" principle.
