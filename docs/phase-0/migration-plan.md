# Migration and Compatibility Plan

Applies to the published record envelope, the SQLite schema, the MCP tool
contract, and the data root. Phase 1.0 is single-host, so compatibility
pressure is low today but the rules are fixed now to avoid silent breakage
later.

## Schema version rules

- Semantic versioning: `MAJOR.MINOR.PATCH`.
- **Minor** is additive only: no removed or renamed fields, no type or
  meaning change, no new mandatory field on an existing contract.
- **Major** may break, and requires a migration plan, dual-read or
  compatibility window where practical, an explicit cutover, and rollback.
- Consumers preserve unknown optional fields and unknown relationship type
  strings.
- Records declare non-optional capabilities in `required_features`.
  Unsupported features and unknown majors are rejected with a structured
  compatibility error — never silently reinterpreted.

Implementation: `src/uami/schema.py` (`assert_schema_compatible`,
`validate_record`), tested in `tests/test_schema.py`.

## SQLite migrations

- Migrations live in `storage.MIGRATIONS`, numbered and applied in order.
- Applied versions are recorded in `schema_migrations` with a timestamp.
- A migration runs inside one transaction; failure rolls back and the
  process stops rather than serving a half-migrated store.
- Migrations must be idempotent and restartable.
- Phase 1.0 ships migration 1 only. Any future migration must be tested
  against a populated copy of a real store.

## Data root move / copy procedure

1. Stop MCP clients and the service.
2. Copy the entire data root, including `database/uami.db`, `-wal`, and
   `-shm`, to the new local fixed disk.
3. Verify: start against the copy with `uami status`; `ready` must be true
   and record counts must match.
4. Point `UAMI_DATA_DIR` at the new root and start.
5. Keep the old copy read-only until a full working day passes.
6. Only then retire the old copy, with explicit owner confirmation.

Never move a live WAL database by cutting and pasting only the `.db` file.

## MCP contract changes

- Tools are additive within a minor version.
- Removing or renaming a tool, changing a parameter's meaning, or changing
  an error code is a major change.
- Error codes are part of the contract; see `docs/contracts/mcp.md`.
- `docs/standards.md` must be updated before any protocol-related upgrade.

## Rollback

- Code rollback: install the previous version; the store must remain
  readable. A migration that cannot be read by the previous version is a
  breaking change and needs the copy-switch procedure instead.
- Data rollback: stop, restore the verified copy, start, run `uami status`.
- Never delete the only copy to "start clean".

## Phase 1.0 status

- Envelope version: `1.0.0`, published and equality-tested.
- Database migration: `1`.
- No mixed-version client exists yet; the outbox already carries
  `schema_version` and the server applies the same compatibility rules.
- Remote rollout testing is out of scope until an authorized remote phase.
