# Risk Register

Scoring: Likelihood and Impact are `low` / `medium` / `high`.
Status: `open` / `mitigated` / `accepted` / `closed`.

| ID | Category | Risk | Likelihood | Impact | Mitigation | Phase | Status |
|---|---|---|---|---|---|---|---|
| R-01 | Data loss | Abrupt power loss loses acknowledged writes | medium | high | WAL + `synchronous=FULL`, explicit durability point, crash tests | 1 | open |
| R-02 | Storage | WAL database placed on network/synced filesystem | medium | high | Detect filesystem class; refuse unsupported paths | 1 | open |
| R-03 | Storage | WAL growth or long readers block checkpoints | medium | medium | Checkpoint policy, busy timeout, monitor WAL size | 1 | open |
| R-04 | Migration | Schema migration corrupts or drops history | medium | high | Copy → verify → switch → retain old copy | 1 | open |
| R-05 | Backup | Backup never restore-tested | high | high | Scheduled backup + restore drill gate | 1 | open |
| R-06 | Sync | Queued writes lost on client restart/power loss | medium | high | Durable outbox, fsync before ack, quarantine corrupt tail | 2 | open |
| R-07 | Sync | Duplicate memories from retries | medium | medium | Operation IDs + idempotency keys | 2 | open |
| R-08 | Sync | Client bypasses revoked authorization after outage | low | high | Re-check authorization on reconnect | 2 | open |
| R-09 | Security | Prompt injection via retrieved memory | high | high | Mark untrusted; never execute; policy outranks memory | 1 | open |
| R-10 | Security | Cross-scope leakage via search/graph/summaries/counts | medium | high | Authorization at core for every derived output | 1 | open |
| R-11 | Security | Agent self-promotion to `user_confirmed` | medium | high | Human-only confirmation event enforced in core | 1 | open |
| R-12 | Security | Credentials in logs or memory payloads | medium | high | Redaction before retention; secret scanning | 1 | open |
| R-13 | Adapter | Claimed auto-start that does not exist | high | medium | Real agent restart per framework; document fallbacks | 1/5 | open |
| R-14 | Adapter | Framework upgrade breaks adapter | medium | medium | Versioned adapter contract + conformance tests | 5 | open |
| R-15 | Retrieval | Poor recall/precision on real queries | medium | medium | Benchmark before tuning; progressive tiers | 4 | open |
| R-16 | Retrieval | Embedding cost without measured gain | medium | medium | Optional, selective; no default embeddings | 4 | open |
| R-17 | Operations | Service silently stops; false healthy status | medium | high | Heartbeats, bounded restart, readiness state | 1 | open |
| R-18 | Operations | Empty-store fallback on missing data path | low | high | Fail visibly; never initialize an alternative store | 1 | open |
| R-19 | Lifecycle | Upgrade/uninstall deletes user data | low | high | Preserve-by-default; explicit destructive opt-in | 1 | open |
| R-20 | Scope | Accidental coupling to AgentWiki | medium | high | Charter boundary; no cross-project imports | 0 | mitigated |
| R-21 | Reporting | Capability marked complete without tests | medium | high | Capability matrix requires executed evidence | all | mitigated |
| R-22 | Storage | Physical disk failure destroys only copy | medium | high | Verified backups; documented redundancy | 1 | open |
| R-23 | Data model | UUIDv7 clock rollback causes ordering ambiguity | medium | medium | Per-client monotonic sequence is authoritative | 1.0 | open |
| R-24 | Sync | Outbox sequence advances without operation (or vice versa) | medium | high | Single durable transaction for seq+entry+hash; startup validation | 1.0/2 | open |
| R-25 | Schema | Mixed-version client misinterprets unknown required feature | medium | high | `required_features` + reject unknown majors + preserve optionals | 1.0 | open |
| R-26 | Cognition | Derived-record cycle or summary self-citation | medium | high | Enforce acyclic derivation DAG; canonical evidence root required | 3 | open |
| R-27 | Cognition | Stale derived record presented as current | medium | high | Transitive invalidation from dependency fingerprints | 3 | open |
| R-28 | Poisoning | Malicious cross-boundary entity merge | medium | high | `merge_proposal` review only; never automatic | 3 | open |
| R-29 | Privacy | Deletion claims erasure while backups retain copies | medium | high | Deletion ledger + backup expiry disclosure + restore replay | 1.1/3 | open |
| R-30 | Privacy | Derived records survive deletion of only evidence | medium | high | Tombstone or invalidate dependents | 3 | open |
| R-31 | Performance | Phase 1 budgets missed (retain 50 ms / context 300 ms) | medium | medium | Baseline first; publish target vs observed; ADR for relaxation | 1.0 | open |
| R-32 | Performance | Context request hangs without explicit degradation | low | medium | 2 s hard deadline → `degraded_timeout` | 1.0 | open |
| R-33 | Security | Retrieved `retrieval_reason` leaks restricted metadata | medium | high | Permission-safe reason object; no restricted terms/paths | 1.0 | open |
| R-34 | Security | Expansion handle used as authorization bypass | low | high | Handles scoped to identity + authz context, time-bounded | 1.0 | open |
| R-35 | Release | Phase 1.0 falsification evidence skipped under schedule pressure | medium | high | Gate blocks Phase 1.1; owner sign-off | 1.0 | open |
