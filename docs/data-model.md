# Data Model — version 1.0.0

The published interchange contract is
`schemas/record-envelope-1.0.0.json` (JSON Schema 2020-12). The runtime
constant in `src/synmory/schema.py` is the source of truth; a test asserts the
published file is byte-for-byte equivalent after export.

## Envelope

| Field | Meaning | Notes |
|---|---|---|
| `id` | immutable record id | UUIDv7 (RFC 9562) |
| `record_type` / `subtype` | coarse and specific kind | lexical match includes both |
| `schema_uri` / `schema_version` | versioned contract | semver |
| `required_features` | non-optional capabilities | unknown values reject the record |
| `namespace_id` | logical partition | authorization boundary |
| `access_scope` | `private`, `agent`, `namespace`, `shared`, `restricted`, `exported` | enforced in core |
| `owner_id` | owning actor | does not change on revision |
| `creator` | actor, agent, framework, runtime instance, model | who wrote *this* revision |
| `created_at`, `updated_at` | transaction time | UTC RFC 3339, milliseconds |
| `event_time` | when the event happened | optional |
| `observed_at` | when an agent observed the state | optional |
| `valid_from`, `valid_until` | claim applicability interval | optional |
| `payload` | type-specific body | JSON object |
| `provenance` | actor, operation id, session, source, evidence refs, method | |
| `epistemics` | claim type, confidence, authority, validation state, uncertainty | separate values, never fused |
| `relationships` | inline typed references | external relation rows are authoritative |
| `revision` | number, root id, parent id, supersedes id | append-only chain |
| `lifecycle` | active, stale, disputed, superseded, archived, pending deletion | |
| `integrity` | content hash, previous hash, event ids | hash excludes this block |
| `retention` | retention class, expiry | |
| `security` | classification, policy reference | |
| unknown optional fields | preserved verbatim | a newer producer's data is not dropped |

Content hash: SHA-256 over canonical JSON (sorted keys, no whitespace,
ASCII-safe) of the envelope **excluding** `integrity`. Any post-commit
modification is detectable.

## Identifiers and ordering

- Records and operations use UUIDv7.
- UUIDv7 timestamps sort approximately by creation time. They are **not**
  causal order.
- The outbox carries a per-client monotonic sequence. Clock rollback cannot
  reuse a sequence because the counter is durable and independent.
- Idempotency: `retain` accepts a caller key; a duplicate returns the
  original record. Outbox acknowledgements are idempotent by operation id.

## Revisions and history

A revision is a new immutable record. The old record is retained with
lifecycle `superseded`. `revision.root_id` groups the chain.

```text
root record r1 (superseded)
  └── r2 (superseded)  parent=r1 supersedes=r1
       └── r3 (active) parent=r2 supersedes=r2
```

`memory_history` returns every revision the caller may read.
`memory_get(old_id)` returns that revision, with `current_id` pointing at the
newest one. Retrieval resolves candidates to the current revision so a query
for old wording still surfaces the live record.

## Authority ladder

`user_confirmed > verified > established > agent_observed > proposed >
hypothesis`, plus terminal `rejected` and `superseded`.

- Agents may assign at most `agent_observed`.
- Only an authenticated human action may assign `user_confirmed`.
- Agents cannot lower authority or modify a `user_confirmed` record.
- Rejected and superseded records remain retrievable.
- Authority is not confidence, importance, recency, or retrieval score.

## Temporal semantics

`event_time`, `created_at`/`updated_at`, `valid_from`/`valid_until`, and
`observed_at` are stored separately. A historical value is never replaced in
place; the earlier interval and evidence remain in the revision chain.
Bitemporal query helpers are later-phase, but the fields exist now.

## Relationships

Relations are first-class rows (`relations` table) with direction,
provenance, authority, confidence, lifecycle, and timestamps. Phase 1.0
enforces:

- both endpoints must be visible to the actor;
- both must share a namespace (cross-namespace edges require later policy);
- traversal is one hop and filters hidden targets;
- unknown relationship types are stored and preserved.

Vocabulary in the spec is extensible; no closed enum is enforced.

## Payload families

Record types implemented as open payloads in Phase 1.0:

`episodic`, `semantic`, `entity`, `relationship`, `procedure`, `task_state`,
`observation`, `hypothesis`, `causal_explanation`, `goal`, `decision`,
`review`, `evidence`, `mental_model`, `artifact`, `feedback`.

Procedure payloads conventionally carry `title`, `prerequisites`, `steps`
(each `{action}`), `expected_result`, `failure_modes`, and `tags`. Later
phases add per-type schemas and validation.

## Derived records (Phase 3, not implemented)

The envelope already has the fields needed: revisions, provenance,
`required_features`, and integrity. When derived records land they must be
immutable, form an acyclic `derived_from` DAG rooted in canonical evidence,
carry reproducibility (`exact` / `best_effort` / `lost`), and propagate stale
invalidation transitively. No such records exist yet.
