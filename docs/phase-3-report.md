# Phase 3 Report — Expanded Memory Model and Research-Backed Cognitive Architecture

Date: 2026-12-02 · Spec: v1.5 · Status: **Phase 3 COMPLETE (P3-1…P3-7). Phase 4
(authorized next) may begin. Test baseline 473 passing; readiness gate
21/21 all_passed.**

## Scope (spec §20 "Phase 3")

- complete memory type schemas;
- temporal/causal/relational model;
- self-model, goals, social, negative, predictive, creative memory;
- evidence and derived observations;
- memory lifecycle and retention policies;
- research-backed retrieval and consolidation refinement;
- migration compatibility.

Phase numbering note (P-01): a plan draft mislabeled Phase 3/4/5 content;
spec §20 is authoritative. Phase 4 = adaptive retrieval and memory
intelligence; Phase 5 = agent ecosystem (adapter SDK/A2A).

## What was executed

| Section | Mechanism | Evidence |
|---|---|---|
| P3-1 | 23 record types (16 → 23: + self_model, reflective, social, environmental, meta_memory, negative, creative); versioned payload schema per §7.2 for every type; additive envelope bump **1.0.0 → 1.1.0**; `synmory schema export --payload <type>` | Suite 254 → 338 |
| P3-2 | Five time dimensions (§7.4); bitemporal as-of queries (valid interval + record time); 30-term relation vocabulary with direction/provenance/validity/scope; causal explanations with evidence ladder; storage migration 3 | Suite 338 → 359 |
| P3-3 | `derivation.py`: derived-record immutability, acyclic derivation DAG, canonical-evidence roots (no summary-only chains), source fingerprints, transitive stale marking, reproducibility exact/best_effort/lost | Suite 359 → 383 |
| P3-4 | Cognitive semantics §11.6–§11.9: negative-knowledge state completeness (six states), predictive calibration (Brier report), self-model (agent ≠ model identity, no cross-model inheritance), goals (concurrent tasks, verbatim recovery), social confirmations, creative hypothetical authority; retain/revise enforcement | Suite 383 → 410 |
| P3-5 | Lifecycle/retention + CM-24 deletion execution: 5 retention classes, explicit lifecycle transition table, request → tombstone → dependent invalidation → erasure L0/L1/L2 → ledger → receipt, backup ledger replay on restore, fail-closed retention sweep, 10th MCP tool (human-only); storage migration 4 | Suite 410 → 443 |
| P3-6 | §11.4 generalization ladder (non-linear; validation method must fit claim stage; empirical methods cite evidence; authoritative jump needs promoted authority); §11.3 stakes-based retrieval (high = suppress stale + report, standard = include + warn), contradictions surfaced, meta-memory facets; §11.10 mental models / `synthesize_view` (derived, dependency-freshness, descendant-cycle rejected) | Suite 443 → 461 |
| P3-7 | Backup-first migration upgrade (snapshot to adjacent `<root>-backups/` before pending migrations run; fail closed); 1.0.0 records readable under Phase 3 code; unknown major rejected; `required_features` quarantine; strict sync-chain schema gate; **live root upgraded 3 → 4 in place** | Suite 461 → 473 |

## Evidence

- **Full suite:** 473 passed (baseline progression 254 → 338 → 359 → 383 →
  410 → 443 → 461 → 473 across P3-1…P3-7).
- **Readiness gate:** `scripts/acceptance/readiness_gate.py` → 21/21
  `all_passed` (9 local + 11 remote + remote-gate-all), including
  `server_exposes_ten_tools`, adversarial probes 14/14, and the remote gate.
- **Live-root regression:** `python -m synmory demo --data-dir <data-root>`
  → `"passed": true`, 19/19 checks, service `ONLINE_READY`. The demo run
  also executed the real upgrade: `<data-root>` moved from storage
  migrations [1,2,3] to [1,2,3,4] (6 → 9 records), with a pre-upgrade
  backup at `<data-root>-backups\pre-upgrade-20261202T125518Z` verified to
  hold the exact pre-upgrade state (migrations 1–3, 6 records).
- **Soak (pending, recorded on completion):** 4 h soak started
  2026-12-02T10:40:25Z (`<root>\p26-soak`, report ~14:40Z UTC); 24 h soak
  started 2026-12-02T08:16:44Z (`<root>\soak-root`, report ~2026-12-03T08:16Z
  UTC).

## Storage/schema changes (all additive)

- Envelope schema 1.0.0 → 1.1.0: seven cognitive record types, subtypes,
  optional `derivation` block, `generalization_stage`/`validation_method`
  props. 1.0.0 records remain valid 1.1.0 documents (proven by
  `tests/test_migration_compat.py`).
- Migration 3: bitemporal columns on records + relations (+ scope).
- Migration 4: deletion/retention columns, `deletions` ledger table, expiry
  index.
- Upgrade safety (P3-7): `Store._pending_migrations()` +
  `Store._pre_upgrade_backup()` — a consistent DB snapshot (online backup
  API, WAL included) with receipt, taken **before** any pending migration
  runs; backup failure aborts startup. Verified synthetic (1+2 → [3,4],
  partial crash → [4], idempotent reopen, unverifiable DB refused) and live.

## Deviations

All spec interpretations, plan corrections, and implementation gaps are in
the project's deviations register. Phase 3 entries: D-01…D-21 (interpretation decisions),
P-01 (phase-numbering correction), B-01…B-06 (implementation bugs found and
fixed). Notable: D-17 (generalization ladder values + method-fit table),
D-18 (high-stakes suppression semantics), D-19 (meta-memory facet
definitions), D-20 (strict sync-chain schema equality), D-21 (pre-upgrade
DB-snapshot backup location and shape).

## Remaining owner actions (not faked)

- Machine-level power loss (CM-40) — still open from Phase 1.1.
- Interactive Codex session (R-36) — blocked by no Codex credits.
- LAN/VPN exposure — owner-gated; service binds loopback only.
- UAC-gated scheduled-task enumeration — script staged at
  `<home>\AppData\Local\Temp\opencode\synmory-task-verify-1.1.ps1`.

## Next

Phase 4 — Adaptive retrieval and memory intelligence (hybrid retrieval,
rank fusion/reranking, context-budget manager, entity resolution,
consolidation, abstraction, skill extraction, contradiction/stale-memory
detection), per spec §20.
