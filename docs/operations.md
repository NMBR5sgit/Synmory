# Operations

## Daily checks

```powershell
synmory status --data-dir <root>    # storage, recovery, event chain, counts
synmory doctor --data-dir <root>    # environment + readiness
synmory outbox validate --data-dir <root>
```

`ready: true` requires all of: SQLite `integrity_check` = ok, a valid event
hash chain, and FTS row count equal to live record count. A false value is a
real block, not a warning to ignore.

## Availability states

| State | Meaning | Action |
|---|---|---|
| `DISCOVERING` | loading config and data root | transient |
| `PROBING` | checking storage, chain, indexes | transient |
| `AUTHENTICATING` | local identity verification | transient |
| `ONLINE_READY` | recovery complete, operations allowed | normal |
| `ONLINE_DEGRADED` | reachable but unsafe for some operations | inspect `recovery` |
| `OFFLINE_QUEUING` | canonical service unreachable; writes queue locally | keep queuing |
| `RECONNECTING` | probing with backoff | transient |
| `SYNC_BLOCKED_AUTH` | credentials invalid/revoked | re-authenticate |
| `SYNC_BLOCKED_POLICY` | server rejected an operation under policy | review policy |
| `SYNC_BLOCKED_SCHEMA` | schema or required feature cannot be interpreted | upgrade/quarantine |
| `SYNC_BLOCKED_CONFLICT` | explicit reconciliation required | review conflict |
| `SYNC_BLOCKED_LOCAL_CORRUPTION` | outbox/sequence integrity failure | preserve prefix, inspect |

Phase 1.0 has no remote endpoint, so only the local states are exercised in
practice.

## Outbox

```powershell
synmory outbox pending  --data-dir <root> --client-id local-agent
synmory outbox validate --data-dir <root> --client-id local-agent
synmory outbox enqueue  --data-dir <root> --note "manual check"
```

The outbox database is `<root>/sync/outbox.db`. Each enqueue commits the
sequence counter, operation envelope, and hash chain in one transaction
before returning `queued_locally`. `validate` re-derives every hash.

If validation fails:

1. Do **not** delete the outbox.
2. Record `quarantined_from` and `valid_prefix`.
3. Keep the valid prefix available to synchronization.
4. Report the corrupt tail; it is evidence of a bug or tampering.
5. Only an explicit human decision may discard the quarantined rows.

## Backup (not yet automated)

There is no backup tool in Phase 1.0. The safe manual procedure while the
service is stopped:

1. Stop the MCP clients and the service.
2. Copy the whole data root, including `database/synmory.db`, `-wal`, and
   `-shm`, to a different physical disk.
3. Start the service and run `synmory status`.

A copy that has never been restored is not a verified backup. The restore
drill is a Phase 1.1 gate (`CM-32`).

## Incident: service not ready

1. Read `synmory status`; note `recovery.integrity_check`, `event_chain`,
   `records`, `fts_rows`.
2. Do not create a new data directory and do not delete the database.
3. If `event_chain.ok` is false, preserve the database and report the first
   bad sequence.
4. If FTS rows differ from records, the lexical index is inconsistent; stop
   serving and rebuild it deliberately (rebuild tooling is not implemented
   yet).
5. If WAL is large and growing, check for a long-lived reader and verify the
   disk is not full.

## Performance monitoring

```powershell
synmory bench --data-dir <root> --iterations 100
```

Record the full percentile set, not only the p95. A single max outlier under
the p95 target is not a pass for the max. Update `docs/benchmarks.md` with
the date, profile, and configuration.

## Logs

The stdio server writes diagnostics to stderr; stdout is reserved for the
MCP protocol. Do not add prints to stdout. Telemetry rows are stored in the
`telemetry` table and are summarized by `memory_status`.

## Data safety rules

- Never point `SYNMORY_DATA_DIR` at a network share or synced folder.
- Never run two service instances against one database file.
- Never delete `-wal`/`-shm` files while a process is running.
- Never "fix" a corrupt store by starting an empty one elsewhere.
