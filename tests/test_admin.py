"""Phase 7 (P7-5, §16): the administration surface.

Covers:
- every §16 section of ``admin_report`` and that the report degrades with
  explicit problems (never crashes) on a missing/corrupt root;
- a silently stopped or stale worker is never reported healthy;
- outbox lag / pending / quarantine and the read-only remote registry
  summary (client secrets are never selected);
- open conflicts and pending validation reviews;
- audit/security event aggregation without event payloads;
- WAL/checkpoint state;
- diagnostic bundle redaction, manifest hashes, and out-dir safety;
- the CLI ``admin report|diagnose``.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from synmory.admin import (
    ADMIN_REPORT_SCHEMA,
    REDACTED,
    _redact,
    admin_report,
    export_diagnostics,
)
from synmory.canonical import now_iso
from synmory.core import MemoryCore
from synmory.errors import DataDirError, StorageError
from synmory.identity import agent_actor, human_actor
from synmory.outbox import Outbox

# --- helpers -----------------------------------------------------------------


def _write_heartbeat(
    root: Path, *, age_seconds: float = 0.0, ready: bool = True
) -> None:
    ts = (
        (datetime.now(timezone.utc) - timedelta(seconds=age_seconds)).isoformat()
    ).replace("+00:00", "Z")
    payload = {
        "service": "synmory",
        "state": "ONLINE_READY",
        "ready": ready,
        "boot_id": "boot:test",
        "started_at": now_iso(),
        "last_health_at": now_iso(),
        "heartbeat_at": ts,
        "pid": os.getpid(),
        "beat": 1,
        "transport": "stdio-per-client",
        "host_mode": "supervisor",
    }
    path = root / "diagnostics" / "host.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )


def _write_config(root: Path) -> None:
    cfg = {
        "data_dir": str(root),
        "installation_id": "inst:test",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "api_key": "sk-super-secret",
        "client_secret": "cs-topsecret",
        "providers": {"embedding": {"provider": "none", "version": 1}},
    }
    path = root / "config" / "synmory.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def _prepare(root: Path) -> dict[str, str]:
    """A realistic scratch store: records, a review, a deletion, outbox."""
    core = MemoryCore.open(root)
    human = human_actor("human:owner")
    agent = agent_actor("agent:test")
    r1 = core.retain(agent, "semantic", {"statement": "the store keeps records"})
    r2 = core.retain(
        agent,
        "review",
        {"text": "conflict review", "verdict": "revise"},
        validation_state="in_review",
    )
    r3 = core.retain(agent, "semantic", {"statement": "to be deleted"})
    core.delete_request(human, r3["id"], reason="test deletion")
    core.close()
    with Outbox(root / "sync" / "outbox.db", "local-agent") as outbox:
        outbox.enqueue(
            "memory_retain", payload={"note": "pending"}, agent_id="agent:test"
        )
        outbox.enqueue(
            "memory_retain", payload={"note": "pending2"}, agent_id="agent:test"
        )
    _write_heartbeat(root)
    _write_config(root)
    return {"r1": r1["id"], "r2": r2["id"], "r3": r3["id"]}


# --- admin_report ------------------------------------------------------------


def test_report_sections_present(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _prepare(root)
    report = admin_report(root)
    for section in (
        "schema",
        "generated_at",
        "data_dir",
        "problems",
        "service",
        "backend",
        "database",
        "wal",
        "sync",
        "workers",
        "indexes",
        "consolidation",
        "conflicts_reviews",
        "audit_events",
        "backups_restore",
        "agents_clients",
        "connections",
        "permissions_scopes",
        "storage_usage",
        "schema_migrations",
        "providers",
    ):
        assert section in report, section
    assert report["schema"] == ADMIN_REPORT_SCHEMA
    assert report["problems"] == []
    assert report["service"]["ready"] is True
    assert report["service"]["state"] == "healthy"
    assert report["database"]["recovery"]["ok"] is True
    assert report["database"]["record_counts_by_type"].get("semantic") == 1
    assert report["database"]["record_counts_by_type"].get("review") == 1
    assert report["conflicts_reviews"] == {"review_records": 1, "in_review": 1}
    assert report["sync"]["outbox"]["pending_count"] == 2
    assert report["sync"]["outbox"]["sync_lag"] == 2
    assert report["sync"]["outbox"]["failed_operations"] is False
    assert report["audit_events"]["by_op"]["memory_retain"] >= 3
    assert report["audit_events"]["security_ops"].get("memory_delete_request") == 1
    assert "payload" not in report["audit_events"]["latest"][0]
    assert report["wal"]["page_count"] > 0
    assert report["providers"]["embedding"]["provider"] == "none"
    assert report["permissions_scopes"]["installation_id"] == "inst:test"
    assert report["agents_clients"]["outbox_clients"] == ["local-agent"]
    assert report["agents_clients"]["local_host"]["boot_id"] == "boot:test"
    # P7-6: tenant attribution defaults to "local" when the config sets none
    assert report["environment_id"] == "local"


def test_stale_worker_not_healthy(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _prepare(root)
    _write_heartbeat(root, age_seconds=120.0)
    report = admin_report(root, stale_after_seconds=90.0)
    assert report["service"]["state"] == "stale"
    assert report["service"]["ready"] is False
    assert report["service"]["uptime_seconds"] is None
    assert report["workers"]["watchdog"] == "stale"


def test_missing_heartbeat_not_healthy(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _prepare(root)
    (root / "diagnostics" / "host.json").unlink()
    report = admin_report(root)
    assert report["service"]["state"] == "missing"
    assert report["service"]["ready"] is False


def test_nonexistent_root_degrades(tmp_path: Path) -> None:
    report = admin_report(tmp_path / "nope")
    assert report["data_dir_present"] is False
    assert report["service"]["state"] == "missing"
    assert report["problems"]  # core open failure is reported, not raised
    assert report["agents_clients"]["local_host"]["ready"] is None


def test_registry_secrets_never_selected(tmp_path: Path) -> None:
    root = tmp_path / "data"
    core = MemoryCore.open(root)
    core.close()
    reg = root / "sync" / "remote.db"
    reg.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(reg)
    conn.executescript(
        """
        CREATE TABLE clients (
            client_id TEXT PRIMARY KEY, agent_id TEXT NOT NULL,
            client_name TEXT NOT NULL, client_secret TEXT NOT NULL,
            client_secret_hash TEXT NOT NULL, redirect_uris TEXT NOT NULL,
            grant_types TEXT NOT NULL, scope TEXT,
            token_endpoint_auth_method TEXT NOT NULL, application_type TEXT,
            environment_id TEXT NOT NULL, created_at TEXT NOT NULL,
            disabled INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE access_tokens (
            token TEXT PRIMARY KEY, client_id TEXT NOT NULL,
            scopes TEXT NOT NULL, resource TEXT, subject TEXT,
            family_id TEXT, created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL);
        """
    )
    conn.execute(
        "INSERT INTO clients VALUES ('c1','agent:c1','Test','topsecret','h',"
        "'[]','[]','memory.read','client_secret_basic','native','env1',"
        "'2026-12-02T00:00:00Z',0)"
    )
    conn.commit()
    conn.close()
    report = admin_report(root)
    text = json.dumps(report)
    assert "topsecret" not in text
    assert "client_secret" not in text
    reg_sum = report["sync"]["registry"]
    assert reg_sum["clients"][0]["client_id"] == "c1"
    assert reg_sum["clients"][0]["scope"] == "memory.read"
    # P7-6: registry clients carry their tenant environment
    assert reg_sum["clients"][0]["environment_id"] == "env1"
    assert report["permissions_scopes"]["remote_client_scopes"] == [
        {"client_id": "c1", "scope": "memory.read", "environment_id": "env1"}
    ]


def test_environment_id_from_config(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _prepare(root)
    cfg_path = root / "config" / "synmory.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["environment_id"] = "prod-acme"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    report = admin_report(root)
    assert report["environment_id"] == "prod-acme"

    # and the diagnostic bundle carries it too
    out = tmp_path / "bundle-env"
    export_diagnostics(root, out)
    rep = json.loads((out / "admin-report.json").read_text(encoding="utf-8"))
    assert rep["environment_id"] == "prod-acme"


def test_redaction_policy() -> None:
    doc = {
        "api_key": "abc",
        "nested": {"refresh_token": "x", "plain": 1, "list": [{"name": 2}]},
        "safe": {"deep": {"client_secret": "y"}},
        "passphrase": "z",
    }
    out = _redact(doc)
    assert out["api_key"] == REDACTED
    assert out["nested"]["refresh_token"] == REDACTED
    assert out["nested"]["plain"] == 1
    assert out["safe"]["deep"]["client_secret"] == REDACTED
    assert out["passphrase"] == REDACTED


# --- diagnostic bundle -------------------------------------------------------


def test_export_bundle_and_manifest(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _prepare(root)
    out = tmp_path / "bundle"
    receipt = export_diagnostics(root, out, client_id="local-agent")
    assert receipt["ok"] is True
    for name in (
        "admin-report.json",
        "config.redacted.json",
        "manifest.json",
        "receipt.json",
    ):
        assert (out / name).is_file()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    for name, meta in manifest["files"].items():
        data = (out / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == meta["sha256"]
    manifest_bytes = (out / "manifest.json").read_bytes()
    assert receipt["manifest"]["sha256"] == hashlib.sha256(
        manifest_bytes
    ).hexdigest()
    red = json.loads((out / "config.redacted.json").read_text(encoding="utf-8"))
    assert red["api_key"] == REDACTED
    assert red["client_secret"] == REDACTED
    assert red["installation_id"] == "inst:test"
    assert red["providers"]["embedding"]["provider"] == "none"
    rep = json.loads((out / "admin-report.json").read_text(encoding="utf-8"))
    assert rep["schema"] == ADMIN_REPORT_SCHEMA
    assert rep["problems"] == []


def test_export_refuses_nested_out_dir(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _prepare(root)
    with pytest.raises(DataDirError):
        export_diagnostics(root, root / "exports" / "bundle")
    # root is inside tmp_path, so exporting to the root's parent is refused too
    with pytest.raises(DataDirError):
        export_diagnostics(root, tmp_path)


def test_export_refuses_nonempty_out_dir(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _prepare(root)
    out = tmp_path / "bundle"
    out.mkdir()
    (out / "existing.txt").write_text("x", encoding="utf-8")
    with pytest.raises(StorageError):
        export_diagnostics(root, out)


# --- CLI ---------------------------------------------------------------------


def test_cli_admin_report_and_diagnose(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    root = tmp_path / "data"
    _prepare(root)
    from synmory.cli import main

    rc = main(["admin", "--data-dir", str(root), "report"])
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["service"]["ready"] is True

    bundle = tmp_path / "bundle-cli"
    rc = main(
        ["admin", "--data-dir", str(root), "diagnose", "--out", str(bundle)]
    )
    assert rc == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["ok"] is True
    assert (bundle / "receipt.json").is_file()

    # diagnose without --out is a usage error
    rc = main(["admin", "--data-dir", str(root), "diagnose"])
    assert rc == 2
