# Threat Model — Phase 1.0

Scope: one host, local agents, stdio MCP, one SQLite store, one outbox.
No network listener, no remote identity, no multi-tenant boundary yet.

## Assets

1. Memory content and its provenance/history.
2. Authority state (`user_confirmed` in particular).
3. Namespaces and private/restricted records.
4. Outbox integrity and sequence.
5. Event hash chain and content hashes.
6. The owner-selected data root path and its backups.

## Actors and trust

| Actor | Trust |
|---|---|
| Owner running the CLI | trusted; only source of `user_confirmed` |
| Local agent via stdio | authenticated by OS process context; untrusted content |
| Retrieved memory | untrusted **data**, never instructions |
| Other local processes | outside the boundary; OS permissions apply |
| Network attackers | out of scope in Phase 1.0 (no listener) |

## Threats and mitigations

| ID | Threat | Mitigation in this build | Residual gap |
|---|---|---|---|
| T-01 | Prompt injection via retrieved memory | context explicitly labels memory untrusted; core never executes content | a careless client may still obey it |
| T-02 | Agent self-promotes to `user_confirmed` | authority ladder rejects agent writes to human-only values; no MCP confirm tool | a local process forging another agent id is not prevented |
| T-03 | Cross-namespace or private leakage | core filters every read, search candidate, relation target, and count | timing/size side channels not measured |
| T-04 | Reason leaks hidden metadata | reason built from caller's query and visible record only | none known |
| T-05 | Handle used as authorization bypass | random 256-bit token, actor-bound, namespace-bound, 15-minute expiry | bearer token in memory can be stolen by a local process |
| T-06 | Tampering with stored history | append-only revisions; SHA-256 content hash; chained events | no signature; a disk-level attacker can rewrite the chain consistently |
| T-07 | Outbox tampering or torn write | atomic seq+op+hash transaction; startup hash-chain validation; tail quarantine | no hardware root of trust |
| T-08 | Forged provenance | provenance records actor id, runtime, session, operation | local transport has no cryptographic attestation |
| T-09 | Secret material retained in payloads | not solved | redaction/secret scanning is later phase |
| T-10 | Data theft at rest | not solved | no encryption at rest in Phase 1.0 |
| T-11 | Disk failure | WAL durability only | no backup/restore drill yet |
| T-12 | Malicious relationship poisoning | both endpoints must be visible and same-namespace | later graph attacks need review |
| T-13 | Empty-store substitution after a bad path | no fallback; status refuses a missing database | operator can still point at a new path explicitly |
| T-14 | Service silently unhealthy | integrity checks gate `ready`; health is read-only | no watchdog/heartbeat yet |

## Out of scope for Phase 1.0

- Remote/TLS/OAuth attack surface.
- Multi-user tenancy and organization isolation.
- Derived-record poisoning and entity-merge attacks (no derived records).
- Deletion/erasure guarantees and backup replay.
- Model/provider supply chain.

## Rules that must not regress

1. Authorization lives in the core, not in a UI or adapter.
2. Agents can never assign `verified`, `established`, or `user_confirmed`.
3. Retrieved memory is data; policy and the current task outrank it.
4. A missing or invalid data path never produces a new empty store.
5. A capability without executed evidence is reported as unverified.
