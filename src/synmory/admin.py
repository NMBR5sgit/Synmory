"""Phase 7 (P7-5, §16/§20): administration improvements.

``admin_report`` aggregates the §16 administration checklist into one
document, using only what is observable from disk:

  * service health/readiness and uptime,
  * active data directory and backend,
  * database/storage health,
  * registered agents/clients and last-seen time,
  * current connections and transport,
  * permission/scope overview,
  * sync lag, pending outbox, failed operations,
  * background worker health, queue depth, leases, retries, dead letters,
  * indexing status and stale indexes,
  * consolidation status,
  * storage usage by category,
  * WAL/checkpoint state,
  * backup/restore status,
  * open conflicts and pending validation reviews,
  * audit/security events,
  * migration/schema versions,
  * tenant attribution: the installation's ``environment_id`` (the tenant
    boundary sync binds to, P7-6) plus each registered client's
    ``environment_id``,
  * diagnostic bundle export with sensitive data redacted.

A worker that silently stopped must not be reported healthy: service
readiness is derived from the watchdog heartbeat + liveness probe, never
assumed. ``export_diagnostics`` writes a redacted diagnostic bundle (admin
report + redacted config + manifest with SHA-256 digests); record content
and client secrets never enter the bundle.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from .backup import open_wal_database
from .canonical import now_iso

ADMIN_REPORT_SCHEMA = "synmory.admin-report.v1"
DIAGNOSTIC_BUNDLE_SCHEMA = "synmory.diagnostics-bundle.v1"

REDACTED = "****redacted****"

# Substrings that mark a config key as sensitive for redaction.
_SENSITIVE_KEY_PARTS = (
    "key",
    "token",
    "secret",
    "password",
    "passwd",
    "passphrase",
    "authorization",
    "credential",
    "apikey",
)

# Event-chain ops with privacy/security impact (§16 "audit/security events").
SECURITY_OPS = frozenset(
    {
        "memory_delete_request",
        "memory_delete_erase",
        "memory_lifecycle_transition",
        "memory_retention_expiry",
        "memory_revalidated",
    }
)

__all__ = [
    "ADMIN_REPORT_SCHEMA",
    "DIAGNOSTIC_BUNDLE_SCHEMA",
    "REDACTED",
    "SECURITY_OPS",
    "admin_report",
    "export_diagnostics",
]


# --- redaction ---------------------------------------------------------------


def _redact(node: Any) -> Any:
    """Recursively mask every value whose key name looks sensitive."""
    if isinstance(node, dict):
        redacted: dict[str, Any] = {}
        for key, value in node.items():
            lowered = str(key).lower()
            if any(part in lowered for part in _SENSITIVE_KEY_PARTS):
                redacted[key] = REDACTED
            else:
                redacted[key] = _redact(value)
        return redacted
    if isinstance(node, list):
        return [_redact(item) for item in node]
    return node


# --- storage-usage -----------------------------------------------------------


def _category_usage(root: Path) -> dict[str, dict[str, int]]:
    """Bytes and file counts per top-level category under the data root."""
    usage: dict[str, dict[str, int]] = {}
    if not root.is_dir():
        return usage
    for entry in sorted(root.iterdir()):
        if entry.name.startswith("."):
            continue
        category = entry.name
        bytes_used = 0
        files = 0
        if entry.is_file():
            bytes_used = entry.stat().st_size
            files = 1
        else:
            for sub in entry.rglob("*"):
                if sub.is_file():
                    try:
                        bytes_used += sub.stat().st_size
                    except OSError:
                        pass
                    files += 1
        usage[category] = {"bytes": int(bytes_used), "files": int(files)}
    return usage


# --- remote registry (read-only, secrets never selected) ---------------------


def _remote_registry_summary(registry_path: Path) -> dict[str, Any] | None:
    """Client/scope summary from ``sync/remote.db``.

    Client secrets are stored plaintext in that registry (the MCP SDK
    compares them directly); this summary NEVER selects the secret column.
    The registry is a WAL-mode store, so it is opened with recovery
    (``open_wal_database``): a read-only URI open of a WAL store whose
    wal-index is stale after an abrupt shutdown can report a phantom empty
    database instead of the committed rows (2026-12-03 soak evidence).
    """
    if not registry_path.is_file():
        return None
    try:
        conn = open_wal_database(registry_path)
    except sqlite3.Error:
        return None
    try:
        conn.row_factory = sqlite3.Row
        clients = conn.execute(
            "SELECT client_id, agent_id, client_name, scope, disabled, "
            "created_at, environment_id FROM clients ORDER BY created_at"
        ).fetchall()
        tokens = conn.execute(
            "SELECT COUNT(*) AS n FROM access_tokens"
        ).fetchone()[0]
        return {
            "clients": [
                {
                    "client_id": r["client_id"],
                    "agent_id": r["agent_id"],
                    "client_name": r["client_name"],
                    "scope": r["scope"],
                    "disabled": bool(r["disabled"]),
                    "created_at": r["created_at"],
                    "environment_id": r["environment_id"],
                }
                for r in clients
            ],
            "active_access_tokens": int(tokens),
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


# --- outbox client identity (read-only) --------------------------------------


def _outbox_clients(outbox_path: Path) -> list[str]:
    """Distinct client ids with durable outbox state.

    Opened with recovery (``open_wal_database``) because the outbox is a
    WAL-mode store; see ``_remote_registry_summary`` for why read-only
    URI opens are unsafe here.
    """
    if not outbox_path.is_file():
        return []
    try:
        conn = open_wal_database(outbox_path)
    except sqlite3.Error:
        return []
    try:
        rows = conn.execute(
            "SELECT DISTINCT client_id FROM client_state ORDER BY client_id"
        ).fetchall()
        return [str(r[0]) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


# --- heartbeat-derived service state -----------------------------------------


def _service_state(root: Path, *, stale_after_seconds: float = 90.0) -> dict:
    from .watchdog import check_heartbeat

    hb = check_heartbeat(root, stale_after_seconds=stale_after_seconds)
    ready = bool(hb["ok"])
    uptime_seconds: int | None = None
    if ready and isinstance(hb.get("age_seconds"), (int, float)):
        uptime_seconds = int(hb["age_seconds"])
    return {
        "ready": ready,
        "state": hb["state"],
        "heartbeat_at": hb["heartbeat_at"],
        "age_seconds": hb["age_seconds"],
        "uptime_seconds": uptime_seconds,
        "pid": hb["pid"],
        "pid_alive": hb["pid_alive"],
        "detail": hb["detail"],
    }


def _host_payload(root: Path) -> dict[str, Any]:
    """Raw host heartbeat payload (transport, readiness, identity snapshot)."""
    path = root / "diagnostics" / "host.json"
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


# --- config (read once, shared) ----------------------------------------------


def _read_config(root: Path, problems: list[str]) -> dict[str, Any]:
    path = root / "config" / "synmory.json"
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        problems.append(f"config unreadable: {err}")
        return {}
    return doc if isinstance(doc, dict) else {}


# --- report ------------------------------------------------------------------


def admin_report(
    root: Path | str,
    *,
    client_id: str = "local-agent",
    stale_after_seconds: float = 90.0,
) -> dict[str, Any]:
    """Build the §16 administration report for one data root.

    Never raises for a missing/corrupt root: the report degrades with
    explicit ``problems`` entries, because an administration surface that
    crashes is worse than one that reports what is wrong.
    """
    root = Path(root).expanduser().resolve()
    problems: list[str] = []
    report: dict[str, Any] = {
        "schema": ADMIN_REPORT_SCHEMA,
        "generated_at": now_iso(),
        "python": sys.version.split()[0],
        "data_dir": str(root),
        "data_dir_present": root.exists(),
        "problems": problems,
    }

    # 1. service health / readiness / uptime
    report["service"] = _service_state(
        root, stale_after_seconds=stale_after_seconds
    )

    # 2. backend identity
    from .schema import SCHEMA_VERSION

    report["backend"] = {
        "kind": "sqlite",
        "sqlite_version": sqlite3.sqlite_version,
        "schema_version": SCHEMA_VERSION,
    }

    # open the core (absent db => degraded report, never a crash)
    core = None
    try:
        from .core import MemoryCore

        core = MemoryCore.open(root, create=False)
    except Exception as err:  # noqa: BLE001 - the report must survive
        problems.append(f"core open failed: {err}")

    sync_section: dict[str, Any] = {}
    if core is not None:
        store = core.store
        recovery = store.recovery_report()
        stats = store.stats()

        # 3. database/storage health
        report["database"] = {
            "recovery": recovery,
            "stats": stats,
            "record_counts_by_type": store.record_counts_by_type(),
        }

        # 4. WAL/checkpoint state
        report["wal"] = store.wal_checkpoint_state()

        # 5. sync lag / pending outbox / failed operations
        outbox_path = root / "sync" / "outbox.db"
        if outbox_path.is_file():
            try:
                from .outbox import Outbox

                with Outbox(outbox_path, client_id) as outbox:
                    ostats = outbox.stats()
                lag = max(
                    0, int(ostats["last_seq"]) - int(ostats["last_acked_seq"])
                )
                sync_section["outbox"] = {
                    **ostats,
                    "sync_lag": lag,
                    "failed_operations": bool(ostats["quarantined"]),
                }
            except Exception as err:  # noqa: BLE001
                problems.append(f"outbox stats failed: {err}")
        sync_section["registry"] = _remote_registry_summary(
            root / "sync" / "remote.db"
        )
        report["sync"] = sync_section

        # 6. background worker / consolidation queue
        report["workers"] = {
            "consolidation": core.consolidation_queue_status(),
            "watchdog": report["service"]["state"],
        }

        # 7. indexing status and stale indexes
        fts_ok = int(recovery["fts_rows"]) == int(recovery["records"])
        report["indexes"] = {
            "fts": {
                "rows": int(recovery["fts_rows"]),
                "expected": int(recovery["records"]),
                "consistent": bool(fts_ok),
                "self_healed": bool(recovery["fts_self_healed"]),
            },
            "lexical": (root / "indexes" / "lexical").is_dir(),
            "vector": (root / "indexes" / "vector").is_dir(),
            "graph": (root / "indexes" / "graph").is_dir(),
        }

        # 8. consolidation status (open work + idle window)
        report["consolidation"] = core.consolidation_queue_status()["queue"]

        # 9. open conflicts and pending validation reviews
        report["conflicts_reviews"] = store.pending_reviews()

        # 10. audit/security events
        by_op = store.event_counts_by_op()
        report["audit_events"] = {
            "total": sum(by_op.values()),
            "by_op": by_op,
            "security_ops": {
                op: n for op, n in sorted(by_op.items()) if op in SECURITY_OPS
            },
            "latest": store.latest_events(5),
        }

        # 11. backup/restore status
        report["backups_restore"] = {
            "known_backups": store.known_backups(),
            "deletion_ledger_rows": len(store.deletion_rows()),
            "pending_erasures": core.pending_erasures(),
        }

        core.close()

    # 12. agents/clients + last seen (heartbeat + on-disk state)
    host = _host_payload(root)
    sync = report.get("sync", sync_section)
    report["agents_clients"] = {
        "local_host": {
            "ready": host.get("ready"),
            "state": host.get("state"),
            "boot_id": host.get("boot_id"),
            "started_at": host.get("started_at"),
            "last_seen_at": host.get("heartbeat_at"),
            "pid": host.get("pid"),
            "beat": host.get("beat"),
        },
        "outbox_clients": _outbox_clients(root / "sync" / "outbox.db"),
        "remote": (sync or {}).get("registry"),
    }

    # 13. current connections and transport
    report["connections"] = {
        "host_transport": host.get("transport", "stdio-per-client"),
        "host_mode": host.get("host_mode", "supervisor"),
        "note": (
            "Live MCP connections are per-client stdio processes; only the "
            "host supervisor heartbeat is observable from disk."
        ),
    }

    # 14. permission/scope overview + tenant attribution
    # (P7-6: enterprise/multi-tenant hardening — the installation's
    # environment_id is what sync binds to; operators must be able to
    # verify which tenant environment they are looking at.)
    config_doc = _read_config(root, problems)
    environment_id = str(config_doc.get("environment_id", "local"))
    report["environment_id"] = environment_id
    report["permissions_scopes"] = {
        "installation_id": config_doc.get("installation_id"),
        "configured_client_id": client_id,
        "remote_client_scopes": [
            {
                "client_id": c["client_id"],
                "scope": c["scope"],
                "environment_id": c["environment_id"],
            }
            for c in ((sync or {}).get("registry") or {}).get("clients", [])
        ],
    }

    # 15. storage usage by category
    report["storage_usage"] = _category_usage(root)

    # 16. migration/schema versions
    migrations_dir = root / "migrations"
    report["schema_migrations"] = {
        "schema_version": report["backend"]["schema_version"],
        "migrations_dir_present": migrations_dir.is_dir(),
        "migrations": sorted(
            p.name for p in migrations_dir.iterdir() if p.is_file()
        )
        if migrations_dir.is_dir()
        else [],
    }

    # 17. provider selection (non-sensitive by design)
    report["providers"] = config_doc.get("providers", {})

    return report


# --- diagnostic bundle --------------------------------------------------------


def export_diagnostics(
    root: Path | str,
    out_dir: Path | str,
    *,
    client_id: str = "local-agent",
) -> dict[str, Any]:
    """Write a redacted diagnostic bundle and return its receipt.

    The bundle carries the admin report, the redacted root config, and a
    manifest with SHA-256 digests of every file — enough to diagnose an
    installation without exposing record content or secrets. The receipt
    carries the manifest's own digest (a file cannot hash itself).
    """
    root = Path(root).expanduser().resolve()
    out_dir = Path(out_dir).expanduser().resolve()
    if out_dir.is_relative_to(root) or root.is_relative_to(out_dir):
        from .errors import DataDirError

        raise DataDirError(
            "diagnostic bundle must not be inside the data root (or vice versa)"
        )
    if out_dir.exists() and any(out_dir.iterdir()):
        from .errors import StorageError

        raise StorageError(
            f"diagnostic bundle dir {out_dir} exists and is not empty; "
            "refusing to mix artifacts"
        )
    out_dir.mkdir(parents=True)

    report = admin_report(root, client_id=client_id)

    config_path = root / "config" / "synmory.json"
    config_doc: Any = {}
    if config_path.is_file():
        try:
            config_doc = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            report["problems"].append(f"config unreadable: {err}")

    (out_dir / "admin-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )
    (out_dir / "config.redacted.json").write_text(
        json.dumps(_redact(config_doc), indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    files: dict[str, dict[str, Any]] = {}
    for name in ("admin-report.json", "config.redacted.json"):
        data = (out_dir / name).read_bytes()
        files[name] = {
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    manifest = {
        "schema": DIAGNOSTIC_BUNDLE_SCHEMA,
        "generated_at": now_iso(),
        "data_dir": str(root),
        "client_id": client_id,
        "files": files,
        "redaction": {
            "policy": (
                "values whose key names contain "
                + ", ".join(_SENSITIVE_KEY_PARTS)
                + f" are replaced with {REDACTED!r}"
            ),
            "record_content": "never included",
        },
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    manifest_bytes = (out_dir / "manifest.json").read_bytes()
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    receipt = {
        "schema": DIAGNOSTIC_BUNDLE_SCHEMA,
        "ok": True,
        "out_dir": str(out_dir),
        "files": files,
        "manifest": {
            "bytes": len(manifest_bytes),
            "sha256": manifest_sha,
        },
        "report_problems": report["problems"],
    }
    (out_dir / "receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True), encoding="utf-8"
    )
    return receipt
