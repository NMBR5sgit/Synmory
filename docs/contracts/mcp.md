# MCP Tool Contract — Phase 1.0

Server: `synmory` · Transport: stdio · SDK: `mcp 2.3.0` · MCP revision
`2026-07-28`.

The logical surface is the canonical tool list (`EXPECTED_TOOLS` in
`synmory.adapter.lifecycle`): thirteen `memory_*` tools plus
`synmory_shutdown`. All are implemented.

All tools return a JSON object. Success includes `"ok": true`. Failures
include `"ok": false` and `"error": {"code", "message", "detail"}`. Error
codes are stable and safe to branch on.

## Readiness

The server refuses every memory operation with
`service_not_ready` until startup recovery has completed. `memory_status`
remains callable because it is read-only diagnostics and creates no memory.

## Identity

stdio identity comes from the launching environment:

| Variable | Meaning | Default |
|---|---|---|
| `SYNMORY_AGENT_ID` | logical agent identity | `local-agent` |
| `SYNMORY_RUNTIME_ID` | runtime instance | null |
| `SYNMORY_AGENT_FRAMEWORK` | framework name | null |
| `SYNMORY_AGENT_MODEL` | model id/version | null |
| `SYNMORY_NAMESPACES` | comma-separated scopes | `shared` |
| `SYNMORY_DATA_DIR` | required data root | none; no fallback |

The transport is trusted locally. Agents cannot assume a human identity and
cannot assign human-only authority.

## Tools

### `memory_retain`

Store one record.

| Param | Type | Required | Notes |
|---|---|---|---|
| `record_type` | string | yes | see data model |
| `payload` | object | yes | type-specific content |
| `subtype` | string? | no | |
| `namespace_id` | string | no | default `shared` |
| `authority` | string? | no | agent max `agent_observed` |
| `confidence` | number | no | default 0.5, range 0–1 |
| `importance` | number? | no | 0–1, stored in payload |
| `evidence_refs` | string[]? | no | |
| `idempotency_key` | string? | no | duplicate returns original |
| `session_id` | string? | no | |

Returns `status: stored`, `id`, full `record`, `event_id`, and telemetry
(`bytes_written`, `elapsed_ms`, `embedding_calls: 0`, `model_calls: 0`,
`model_work_scheduled: []`).

### `memory_get`

`id_or_handle` (string, required). Fetches by record id or by an opaque
expansion handle. Returns `record`, `current_id`, `relations`,
`history_length`, and a fresh `handle`. A handle issued to one actor cannot
be used by another.

### `memory_search`

`query` (string, required), `limit` (default 10), `budget_tokens` (default
1500), `namespaces` (optional list).

Returns `status` (`ok` or `degraded_timeout`), ordered `results` with
`record`, fused `score`, `retrieval_reason`, and `handle`, plus `telemetry`.
`retrieval_reason` contains only the caller's query terms and visible
metadata; it never explains a match using a record the caller cannot read.

### `memory_context`

`query`, `budget_tokens`, `namespaces`. Returns a text `context` block that
labels retrieved memory as untrusted data, an `items` list with authority,
confidence, lifecycle, reason, and handle, plus telemetry including
`context_tokens`.

### `memory_revise`

`id` (required), one of `payload` or `patch`, `expected_revision` (optimistic
concurrency), `reason`. Creates a new immutable revision. A stale expected
revision returns `conflict`.

### `memory_relate`

`from_id`, `to_id`, `rel_type` (all required), `confidence` (default 0.5).
Both endpoints must be visible and in the same namespace in Phase 1.0.

### `memory_traverse`

`id`, optional `rel_types`. One-hop only. Hidden targets are omitted.

### `memory_history`

`id`. Returns every retained revision visible to the caller, `current_id`,
and `count`.

### `memory_status`

No arguments. Read-only. Returns `service` (state, ready, recovery, outbox,
data dir), `core` (schema version, stats, integrity) and the caller
`identity`. Never creates memory or schedules model work.

### `synmory_shutdown`

Optional `reason`. Graceful shutdown of the memory service: writes
`stop.sentinel` in the runtime directory, flushes pending memory writes
(outbox + WAL checkpoint), and exits cleanly. The dual mutual watchdogs see
the sentinel and power down instead of respawning, so nothing races. Bring
the stack back up with `synmory start`. Returns `{"ok": true, "sentinel":
<path>}` before the process exits.

## Stable error codes

`config_error`, `data_dir_error`, `schema_error`,
`unsupported_schema_version`, `unsupported_required_feature`,
`authority_error`, `not_found`, `authorization_denied`, `conflict`,
`invalid_query`, `invalid_handle`, `outbox_error`, `outbox_corruption`,
`storage_error`, `service_not_ready`, `internal_error`.

`not_found` is returned instead of `authorization_denied` for records the
caller may not read, so existence is not disclosed.

## Not implemented in Phase 1.0

- `memory_feedback` — retrieval usefulness feedback.
- `memory_propose` — explicit proposal workflow (agents can already retain
  at `proposed`).
- `memory_delete_request` — deletion/erasure is a later-phase privacy
  workflow with tombstones, derived invalidation, and backup replay.
- `memory_export` — portable export is later-phase.

Do not call these names; the server does not advertise them.
