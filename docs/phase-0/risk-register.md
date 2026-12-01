# Risk Register

Scoring: Likelihood and Impact are `low` / `medium` / `high`.
Status: `open` / `mitigated` / `accepted` / `closed`.

| ID | Category | Risk | Likelihood | Impact | Mitigation | Phase | Status |
|---|---|---|---|---|---|---|---|
| R-01 | Data loss | Abrupt power loss loses acknowledged writes | medium | high | SQLite WAL + `synchronous=FULL`, explicit durability point, crash tests | 1 | open |
| R-02 | Storage | WAL database placed on network/synced filesystem | medium | high | Detect filesystem class at install; refuse unsupported paths | 1 | open |
| R-03 | Storage | WAL growth or long readers block checkpoints | medium | medium | Checkpoint policy, busy timeout, monitor WAL size | 1 | open |
| R-04 | Migration | Schema migration corrupts or drops history | medium | high | Copy → verify counts/hashes → switch → retain old copy | 1 | open |
| R-05 | Backup | Backup never restore-tested | high | high | Scheduled backup + restore drill gate | 1 | open |
| R-06 | Sync | Queued writes lost on client restart/power loss | medium | high | Durable append-only outbox, fsync before ack, quarantine corrupt tail | 2 | open |
| R-07 | Sync | Duplicate memories from retries | medium | medium | Operation IDs + idempotency keys, server-side dedup | 2 | open |
| R-08 | Sync | Client bypasses revoked authorization after outage | low | high | Re-check authorization on reconnect; retain rejected ops | 2 | open |
| R-09 | Security | Prompt injection via retrieved memory | high | high | Mark untrusted; never execute; label source; policy outranks memory | 1 | open |
| R-10 | Security | Cross-scope leakage via search/graph/summaries/counts | medium | high | Authorization at core for every derived output | 1 | open |
| R-11 | Security | Agent self-promotion to `user_confirmed` | medium | high | Human-only confirmation event, enforced in core | 1 | open |
| R-12 | Security | Credentials in logs or memory payloads | medium | high | Redaction before retention; secret scanning in tests | 1 | open |
| R-13 | Adapter | Claimed auto-start that does not exist | high | medium | Test real agent restart per framework; document fallbacks | 1/5 | open |
| R-14 | Adapter | Framework upgrade breaks adapter | medium | medium | Versioned adapter contract + conformance tests | 5 | open |
| R-15 | Retrieval | Poor recall/precision on real queries | medium | medium | Benchmark before tuning; progressive hybrid tiers | 4 | open |
| R-16 | Retrieval | Embedding cost/complexity without measured gain | medium | medium | Optional, selective; no default embeddings | 4 | open |
| R-17 | Operations | Service silently stops; false healthy status | medium | high | Heartbeats, bounded restart, readiness state machine | 1 | open |
| R-18 | Operations | Empty-store fallback on missing data path | low | high | Fail visibly; never initialize an alternative store | 1 | open |
| R-19 | Lifecycle | Upgrade/uninstall deletes user data | low | high | Preserve-by-default; explicit destructive opt-in | 1 | open |
| R-20 | Scope | Accidental coupling to AgentWiki | medium | high | Charter boundary; no cross-project imports | 0 | mitigated |
| R-21 | Reporting | Capability marked complete without tests | medium | high | Capability matrix requires executed evidence | all | mitigated |
| R-22 | Storage | Physical disk failure destroys only copy | medium | high | Verified backups; documented redundancy options | 1 | open |
