# ADR-0003 — Data root selection and installation prompt

- Status: **Accepted** (owner decision, 2026-12-01)
- Phase: 0
- Supersedes: none

## Context

Specification §4.1 requires a user-selected persistent data directory,
strict separation of application binaries and data, and one canonical key
`UAMI_DATA_DIR`. The owner must choose the location for this machine, and
every future installation must ask its user rather than assume a default.

## Decision

1. **This machine's data root:** `H:\UAMI\data`.
   - Local fixed NTFS volume, outside the repository.
   - App binaries live in the repo/install location; data lives here.
2. **Installer/plugin behavior:** every new installation MUST prompt the
   user to choose the persistent data directory. There is no silent default
   and no fallback directory.
3. **Validation at setup and startup:** the path must exist or be safely
   creatable, be writable, have adequate free space, and be a supported
   local filesystem. Network shares, mapped drives, and cloud-synced
   folders are rejected for a live SQLite WAL store.
4. **No silent fallback:** if the path is missing, read-only, or invalid,
   the service reports the exact failure and preserves data rather than
   creating an empty store elsewhere.

## Alternatives considered

- Fixed default under the user profile — rejected: violates the explicit
  user-selection requirement and risks hidden per-user stores.
- Data inside the repo — rejected: mixes binaries and data, risks deletion
  on upgrade, breaks backup boundaries.
- Network/NAS location — rejected for Phase 1: SQLite WAL is unsupported
  there.

## Consequences

- The path is configuration, never hard-coded in code.
- Install and upgrade must be idempotent and preserve an existing root.
- Diagnostics must display the active data root and backend.
- Changing the root later requires the verified copy/migrate/switch process.
