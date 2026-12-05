# CM-24 Deletion Design — tombstones, erasure, backup replay

- Status: **Design only.** No deletion execution in Phase 1.1; this document
  is the input to the privacy review. The capability matrix defers
  deletion/erasure execution to Phase 3 (implementation-plan.md §"Phase 1.1
  scope", §"Deferred by v1.5").
- Date: 2026-12-02
- Phase: 1.1 (Section 6)
- Supersedes: nothing (the charter rule and R-29/R-30 commitments already
  exist; this document makes them concrete)

## 1. Threats and governing rules

| Source | Commitment |
|---|---|
| Charter §"Deletion reconciles…" | Tombstones + cryptographic erasure where available + derived-record invalidation + deletion replay against restored backups. **Never claim complete erasure while recoverable copies remain.** |
| IR-010 (accepted) | Deletion must reconcile all four of the above. |
| R-29 (open) | "Deletion claims erasure while backups retain copies." Mitigation: deletion ledger + backup expiry disclosure + restore replay. |
| R-30 (open) | "Derived records survive deletion of only evidence." Mitigation: tombstone or invalidate dependents. |
| data-model.md | `lifecycle` already includes `pending deletion`. |
| contracts/mcp.md | `memory_delete_request` is reserved for this workflow; nothing is exposed today. |

Two structural facts about the store shape this design:

1. **The `records.deleted` column already exists** and every read path
   filters on `deleted = 0`: `get_record_row`, `exact_search`, `fts_search`,
   `history`, `find_duplicate`, `stats`, `rebuild_fts` (storage.py). A
   tombstone is therefore a one-flag flip that removes a record from every
   retrieval surface immediately.
2. **Expansion handles die with the tombstone**: `resolve_handle` re-checks
   `_visible`, which goes through the same `deleted = 0` filter, so issued
   handles for a deleted record resolve to `InvalidHandle` automatically.

## 2. Deletion lifecycle

```
                  human memory_delete_request (memory.admin only)
  active ──────────────────────────────────────────────► pending deletion
  active ──────────────────────────────────────────────► tombstoned
  active ──────────────────────────────────────────────► erased (L1/L2)
```

A deletion request moves through the states below. The workflow is
human-only end to end; an agent can never request or perform deletion.

1. **Request** — `memory_delete_request(record_id, reason, erasure_level)`.
   Requires `memory.admin` (human-only today). The request is appended to
   the event chain as `memory_delete_request` *before* any state change, so
   the chain proves intent, actor, and reason even if the store crashes
   mid-deletion.
2. **Tombstone** — `records.deleted = 1`, `deleted_at`, `deleted_by`,
   `lifecycle = "pending deletion"`. All retrieval surfaces drop the record
   immediately (fact #1). Revision snapshots remain on disk (append-only
   history is a Phase 1 invariant; erasure of them is L2).
3. **Dependent invalidation (R-30)** — every record linked by a `relations`
   row to or from the deleted record gets `lifecycle = "disputed"` plus a
   `memory_deletion_dependent_invalidated` event naming the deletion id.
   Authority is never changed by this step; the validation workflow
   (CM-19) then lets a reviewer re-validate, refute, or re-review each
   dependent. Phase 4's DAG staleness engine will replace this two-hop
   approximation with full graph propagation.
4. **Erasure (L1/L2)** — see §3. Runs only if the request asked for it and
   the store is open; otherwise the tombstone is enough.
5. **Ledger entry** — one row in `deletions` per request, appended in the
   same transaction as the tombstone (below).
6. **Receipt** — the API returns a receipt containing the deletion id, the
   erasure level achieved, and the **backup expiry disclosure** (§6). The
   receipt never says "erased" unless L1 was actually applied and no
   backup copy predates the request.

## 3. Erasure levels

| Level | What happens | Claim allowed |
|---|---|---|
| L0 tombstone | `deleted=1`, flag + metadata; content still on disk (doc, revisions, FTS) | "hidden from all reads" only |
| L1 content erasure | `records.doc` → `{"erased": true, "erased_at": <ts>, "erased_by": <actor>}` (kept schema-valid via the extensions path), `payload = {}`, `search_text = ''`, FTS row deleted, `records_fts` entry removed; revision docs in `record_revisions` are **not** touched | "content erased from the live store; recoverable from pre-existing backups until they expire" |
| L2 history erasure | L1 + `record_revisions.doc` for the root replaced by the same erasure envelope | "content erased including revision history; recoverable from pre-existing backups until they expire" |

Design rules:

- **L1/L2 re-encrypt nothing and rotate nothing** — SQLite has no
  per-row encryption. "Cryptographic erasure where available" (charter)
  is satisfied in Phase 3 by encrypting the canonical store with a key
  that deletion can discard; until then, erasure is physical overwrite of
  the doc cells, and the receipt must say so.
- **Never claim complete erasure while recoverable copies remain**
  (charter). The receipt's `erasure_claim` field is computed from: level
  applied, ledger age, and the expiry of every backup that contains the
  root id (§6). `complete_erasure` is only true when that set is empty.
- The `records.content_hash` of an erased doc is recomputed so the doc
  remains `validate_record`-valid; the hash no longer corresponds to the
  original content (which is the point), and the ledger entry preserves
  the pre-erasure `content_hash` for audit.

## 4. Deletion ledger

Append-only, written in the same transaction as the tombstone:

```sql
CREATE TABLE IF NOT EXISTS deletions (
    deletion_id  TEXT PRIMARY KEY,          -- uuid7
    ts           TEXT NOT NULL,             -- UTC RFC 3339
    actor_id     TEXT NOT NULL,             -- the human reviewer
    record_id    TEXT NOT NULL,             -- the tombstoned id
    root_id      TEXT NOT NULL,             -- history root
    namespace_id TEXT NOT NULL,
    erasure_level INTEGER NOT NULL,         -- 0, 1, 2
    reason       TEXT,                      -- owner-supplied; stored as data
    prior_content_hash TEXT,                 -- pre-erasure hash for audit
    event_id     TEXT NOT NULL               -- the memory_delete_request event
)
```

Properties:

- The ledger row is **never deleted** and is excluded from no erasure
  level — it is the audit trail. It stores ids, hashes, and the reason
  string only; it never stores payload content, so it cannot itself
  become a leak.
- The ledger is part of the backup manifest (`backup.py`) so a restored
  store can replay it (§5).
- Ledger retention beyond backup expiry is a privacy-review question
  (§8), but the default is: keep forever, disclose size, offer a
  human-only `synmory ledger purge --deletion-id … --confirm <id>` that
  removes only the row (not any event-chain history).

## 5. Backup replay

`synmory backup restore` must not resurrect deleted records.

1. The backup manifest gains `deletion_ledger: {rows: n, latest_ts: …}`
   and the backup dir gains `deletion-ledger.json` (a copy of the ledger
   rows).
2. On restore, `restore_backup` applies the ledger **after** copying the
   database: for each ledger row, set `deleted=1` on the matching live
   row and re-apply the erasure level recorded at request time (L1/L2 doc
   overwrite). This is the "deletion replay" the charter requires.
3. Replay is reported in the restore receipt as
   `deletions_replayed: n` and verified by a post-restore
   `SELECT COUNT(*) FROM records WHERE deleted = 0` matching
   `source_counts − replayed`.
4. If the backup predates the ledger feature (no `deletion-ledger.json`),
   restore proceeds without replay and the receipt discloses
   `deletions_replayed: null (pre-ledger backup)`.

## 6. Backup expiry disclosure (R-29)

A deletion receipt always carries:

```json
{
  "deletion_id": "…",
  "erasure_level": 1,
  "erasure_claim": "content_erased_live",
  "complete_erasure": false,
  "recoverable_until": [
    {"backup": "H:\\UAMI\\backups\\data-20261202-073935",
     "taken": "2026-12-02T07:39:35Z",
     "expires": null,
     "note": "no expiry policy configured; delete or re-backup after erasure"}
  ],
  "disclosure": "Complete erasure cannot be claimed while any listed backup predates this deletion. Delete or rotate those backups to complete erasure; this store will not do so automatically."
}
```

Rules:

- `expires` is currently always `null`: the backup subsystem (CM-32) has no
  expiry policy. Adding one is a privacy-review decision (§8). Until then
  the disclosure is explicit and the receipt refuses `complete_erasure`.
- The store never deletes backups on its own. Backup lifecycle stays a
  human operation (R-19 preserve-by-default).
- `synmory status` gains a `pending_erasures` count (ledger rows whose
  recoverable backups have not all expired) so the owner always sees the
  gap between "deleted" and "erased".

## 7. Authorization

- `memory_delete_request` requires `memory.admin` — human-only in the
  current permission sets (identity.py). Agents cannot request, execute,
  or self-delete.
- The request must carry a `reason` (stored as data; never interpreted).
- The event chain records `memory_delete_request` (with deletion id) and,
  for erasure, `memory_delete_erase` — both with the actor id, so the
  chain is a tamper-evident record of who deleted what and why.
- A user-confirmed record may only be deleted by the same human role that
  could have revised it: `assert_can_modify` rules apply to deletion as
  they do to revise, plus the `memory.admin` requirement.

## 8. Open questions for the privacy review

1. Default erasure level for a plain request: L0 (privacy-minimal,
   content stays on disk) vs L1 (content overwritten, audit hash kept).
   Recommendation pending review: **L1 by default, L0 on explicit request**.
2. Ledger retention beyond backup expiry: keep forever (audit) vs purge
   after N months (privacy). Recommendation: keep forever; purge is an
   explicit human act.
3. Backup expiry policy: does CM-32 gain `--retention-days`, and does the
   restore tool enforce `deletions_replayed` even for retained backups?
4. Should L2 (revision-history erasure) exist at all, given the Phase 1
   append-only invariant — or must history erasure wait for Phase 4 DAG
   re-derivation?
5. Derived-record invalidation policy: `lifecycle = "disputed"` (this
   design) vs automatic `refuted` vs notification-only.

## 9. Explicitly out of scope for Phase 1.1

- No MCP/CLI tool, no schema migration (the `deletions` table and
  `records.deleted_at`/`deleted_by`/`erasure_level` columns are *proposed*,
  to land with the Phase 3 execution), no backup-manifest change yet.
- Nothing in this document executes deletion. `records.deleted = 0` for
  every row in the live and test stores, and the ledger does not exist.
- The charter's "cryptographic erasure where available" is deferred with
  store-level encryption to Phase 3+; until then §3's physical overwrite
  is the ceiling of what the receipt may claim.
