# Synmory Architecture — Phase 1.0 (formerly UAMI)

This document describes what is actually implemented in this repository at
the Phase 1.0 falsification gate. Anything later-phase is marked as such and
must not be described as present.

## Scope

Phase 1.0 is one host, two real local agents, one authoritative memory store,
exact + lexical retrieval, provenance and authority, local MCP stdio, a
boot-capable service host, automatic adapter bootstrap, crash-safe writes,
and a durable outbox tested against an unavailable endpoint.

Not in Phase 1.0: remote transport, sync to another machine, semantic
embeddings, rerankers, consolidation, derived-record learning, entity
merges, deletion/erasure workflows, encryption at rest, and human UI.

## Layers

```text
 agent (OpenCode / Hermes / any MCP client)
        │  stdio, JSON-RPC
        ▼
 src/synmory/mcp_server.py       thin tool surface, no policy of its own
        │
        ▼
 src/synmory/service.py          availability state machine + readiness gate
        │                     refuses memory ops until recovery completes
        ▼
 src/synmory/core.py             THE authoritative write path and read surface
        ├── authority.py     ladder; user_confirmed is human-only
        ├── identity.py      actor, namespaces, permission-safe read check
        ├── schema.py        envelope, semver, required_features, JSON Schema
        ├── retrieval.py     exact + FTS5, reasons, handles, telemetry
        └── demo.py          executed A→B falsification slice
        │
        ▼
 src/synmory/storage.py          SQLite: records, revisions, relations, events,
        │                     FTS5, handles, telemetry, migrations
        ▼
 <SYNMORY_DATA_DIR>/database/synmory.db   WAL, synchronous=FULL
```

The client-side outbox is deliberately separate:

```text
 src/synmory/outbox.py  ──>  <SYNMORY_DATA_DIR>/sync/outbox.db
```

A client must be able to queue a write while the canonical service is
unavailable, so the outbox never shares the canonical database.

## Write path

`memory_retain` / `core.retain`:

1. Resolve and validate the data root. No fallback path exists.
2. Check write permission and namespace access.
3. Reject unknown record types, scopes, claim types, and schema features.
4. Reject agent attempts to assign `established`, `verified`, or
   `user_confirmed`; reject terminal states from agents.
5. Build the envelope: UUIDv7 id, creator, provenance (including the
   operation id and evidence refs), epistemics, temporal fields, retention,
   security classification, revision 1.
6. Compute the canonical content hash and validate against the published
   JSON Schema 2020-12 document.
7. In **one transaction**: insert the record, append the revision snapshot,
   update the FTS index, append a chained integrity event, and (when used)
   record the idempotency key.
8. Return the record id and commit telemetry only after commit succeeds.

A revision is a **new record** with the same `revision.root_id`, a higher
`revision.number`, and `parent_id`/`supersedes_id` pointing at the previous
revision. The previous record's lifecycle becomes `superseded`; it stays
retrievable through `memory_history`, and retrieval maps old ids to the
current revision.

## Read path

`memory_search`:

1. Restrict supplied namespaces to the actor's permitted set.
2. Tier 1: exact UUIDv7 identifier.
3. Tier 2: exact text containment.
4. Tier 3: FTS5 BM25 lexical match.
5. Deduplicate by resolving each candidate to its current revision.
6. Drop anything the actor may not read **before** scoring output.
7. Rank by fused score, then authority rank, then recency.
8. Apply the token budget.
9. Emit a permission-safe `retrieval_reason` built from the caller's query
   and visible metadata only.
10. Issue an opaque, random, actor-bound, 15-minute expansion handle.
11. Persist cost telemetry (tokens, zero embedding/reranker/model calls,
    elapsed time) and return it.

`memory_context` wraps the same path and renders a bounded block that labels
retrieved memory as untrusted data and shows authority and lifecycle.

## Durability and recovery

- WAL plus `synchronous=FULL` means a committed transaction survives an
  abrupt process death on the storage device. This is proven by killing a
  separate interpreter after an acknowledged retain and reopening.
- An uncommitted transaction is rolled back on reopen.
- Startup runs `PRAGMA integrity_check`, verifies the event hash chain, and
  compares the FTS row count with live records. Any mismatch keeps the
  service out of `ONLINE_READY`.
- Outbox recovery validates the counter and hash chain. A corrupt tail is
  quarantined; the valid prefix stays synchronizable and the state becomes
  `SYNC_BLOCKED_LOCAL_CORRUPTION`.

## Availability states

The twelve states from specification §12.3 are defined in `service.py`.
Phase 1.0 exercises `DISCOVERING → PROBING → AUTHENTICATING → ONLINE_READY`,
and `SYNC_BLOCKED_LOCAL_CORRUPTION` on failed recovery. The online/offline
and auth/policy/schema/conflict states are defined for adapters but do not
have a remote endpoint to transition against yet.

## Trust boundaries

- The stdio transport is trusted by the operating system. A local process
  that can launch the server can act as the configured agent actor.
- Retrieved memory is untrusted **data**. The context renderer says so
  explicitly; nothing in the core executes or follows memory content.
- Agents cannot assign human-only authority. `synmory confirm` is a local CLI
  action run by the owner, not an agent-callable MCP tool.
- Namespace, private, restricted, and secret reads are filtered in the core,
  not in the adapter or UI.
- There is no network listener in Phase 1.0.

## Known limits

- No backup/restore tool yet (`CM-32`), so "durable" means survives process
  and power loss on this disk, not survives disk failure.
- No deletion/erasure workflow; records are retained.
- No semantic retrieval; a query that shares no lexical term will miss.
- Handles are bearer tokens bound to the actor id supplied by the local
  process; they are not a substitute for authenticated remote identity.
- Windows service registration and reboot persistence are not yet verified.
