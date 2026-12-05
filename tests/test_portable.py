"""Phase 7 (P7-2): portable export/import tests.

Covers: export/verify/import round trip, manifest and file tamper
detection, import safety (non-empty target, nested paths), blob
shipping + post-import re-hash, deletion-ledger replay on import
(records deleted after the snapshot are never resurrected), usability of
an imported store, and the CLI round trip.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.core import MemoryCore
from synmory.errors import DataDirError, StorageError
from synmory.multimodal import register_artifact
from synmory.portable import export_portable, import_portable, verify_bundle

from conftest import procedure_payload


def _retain(core, actor, note: str):
    return core.retain(
        actor,
        "procedure",
        procedure_payload(title=f"procedure {note}"),
        namespace_id="shared",
        importance=0.8,
    )


def _ensure_config(root: Path) -> Path:
    """Mirror `synmory init` by writing a config file into the scratch root."""
    config = root / "config" / "synmory.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    if not config.exists():
        config.write_text(
            json.dumps({"data_dir": str(root), "installation_id": "test-install"}),
            encoding="utf-8",
        )
    return config


def _resign_after_ledger(bundle_dir: Path, core) -> None:
    """Re-sign the manifest after overwriting deletion-ledger.json.

    Simulates a TOCTOU export where the ledger read happened after the DB
    snapshot; import replay must reconcile the gap.
    """
    import hashlib

    def sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    from synmory.canonical import content_hash

    manifest_path = bundle_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ledger_path = bundle_dir / "deletion-ledger.json"
    for entry in manifest["files"]:
        if entry["path"] == "deletion-ledger.json":
            entry["bytes"] = ledger_path.stat().st_size
            entry["sha256"] = sha256_file(ledger_path)
    rows = core.store.deletion_rows()
    manifest["deletion_ledger"] = {
        "rows": len(rows),
        "latest_ts": max((str(r["ts"]) for r in rows), default=None),
    }
    body = {k: v for k, v in manifest.items() if k != "content_hash"}
    manifest["content_hash"] = content_hash(body)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def test_export_verify_import_roundtrip(tmp_path: Path, core, agent_a):
    rid = _retain(core, agent_a, "one")["id"]
    result = export_portable(core.root, tmp_path / "bundle")
    assert result["verified"] is True
    assert result["counts"]["records"] == 1

    verification = verify_bundle(Path(result["bundle_dir"]))
    assert verification["ok"] is True
    assert verification["checks"]["manifest_content_hash"] is True
    assert verification["checks"]["event_chain_ok"] is True
    assert verification["checks"]["integrity_check"] == "ok"

    target = tmp_path / "imported"
    imported = import_portable(Path(result["bundle_dir"]), target)
    assert imported["verified"] is True
    assert imported["counts"]["records"] == 1
    assert imported["deletions_replayed"] == 0

    # The imported store serves the original record and its event history.
    with MemoryCore.open(target, create=False) as reopened:
        record = reopened.get(agent_a, rid)
        assert record["record"]["id"] == rid
        assert record["record"]["payload"]["title"] == "procedure one"
        history = reopened.history(agent_a, rid)
        assert history["count"] >= 1

    # A post-import receipt is written into the target root.
    receipt = json.loads(
        (target / "diagnostics" / "import-receipt.json").read_text(encoding="utf-8")
    )
    assert receipt["verified"] is True
    assert receipt["blobs"]["rehashed"] is True
    assert receipt["blobs"]["match"] is True


def test_export_counts_match_live_store(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "a")
    _retain(core, agent_a, "b")
    _retain(core, agent_a, "c")
    result = export_portable(core.root, tmp_path / "bundle")
    assert result["counts"] == {
        "records": 3,
        "events": 3,
        "relations": 0,
        "fts_rows": 3,
    }
    manifest = json.loads(
        (Path(result["bundle_dir"]) / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["counts"]["records"] == 3
    assert manifest["schema"] == "synmory.portable-bundle.v1"


def test_export_with_blobs_and_import_rehash(tmp_path: Path, core, agent_a):
    rec_a = register_artifact(
        core, agent_a, b"alpha blob content", source_name="a.txt"
    )
    rec_b = register_artifact(
        core, agent_a, b"beta blob content", source_name="b.txt"
    )
    result = export_portable(core.root, tmp_path / "bundle")
    assert result["blobs"]["count"] == 2

    verification = verify_bundle(Path(result["bundle_dir"]))
    assert verification["ok"] is True
    assert verification["checks"]["blob_count"] == 2

    target = tmp_path / "imported"
    imported = import_portable(Path(result["bundle_dir"]), target)
    assert imported["verified"] is True
    assert imported["blobs"] == {"count": 2, "rehashed": True, "match": True}

    # Blob files are present and content-addressed in the imported root.
    for rec in (rec_a, rec_b):
        sha = rec["blob"]["sha256"]
        blob_path = target / "blobs" / sha
        assert blob_path.is_file()
        data = blob_path.read_bytes()
        assert rec["blob"]["size_bytes"] == len(data)

    with MemoryCore.open(target, create=False) as reopened:
        record = reopened.get(agent_a, rec_a["record_id"])
        assert record["record"]["payload"]["ref"] == f"blob:sha256:{rec_a['blob']['sha256']}"


def test_verify_detects_manifest_tamper(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = export_portable(core.root, tmp_path / "bundle")
    manifest_path = Path(result["bundle_dir"]) / "manifest.json"
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc["counts"]["records"] = 999
    manifest_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    verification = verify_bundle(Path(result["bundle_dir"]))
    assert verification["ok"] is False
    assert verification["checks"]["manifest_content_hash"] is False


def test_verify_detects_file_tamper(tmp_path: Path, core, agent_a):
    rec = register_artifact(core, agent_a, b"tamper me", source_name="t.txt")
    result = export_portable(core.root, tmp_path / "bundle")
    sha = rec["blob"]["sha256"]
    blob = Path(result["bundle_dir"]) / "blobs" / sha
    blob.write_bytes(b"tampered")
    verification = verify_bundle(Path(result["bundle_dir"]))
    assert verification["ok"] is False
    assert f"blobs/{sha}" in verification["checks"]["files_mismatched"]
    # A tampered bundle is never imported.
    with pytest.raises(StorageError, match="verification failed"):
        import_portable(Path(result["bundle_dir"]), tmp_path / "imported")


def test_verify_detects_missing_and_extra_files(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    _ensure_config(core.root)
    result = export_portable(core.root, tmp_path / "bundle")
    bundle_dir = Path(result["bundle_dir"])
    (bundle_dir / "config" / "synmory.json").unlink()
    (bundle_dir / "diagnostics" / "rogue.txt").write_text("x", encoding="ascii")
    verification = verify_bundle(bundle_dir)
    assert verification["ok"] is False
    assert "config/synmory.json" in verification["checks"]["files_missing"]
    assert "diagnostics/rogue.txt" in verification["checks"]["files_unexpected"]


def test_import_refuses_non_empty_target(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = export_portable(core.root, tmp_path / "bundle")
    target = tmp_path / "busy"
    target.mkdir(parents=True)
    (target / "something.txt").write_text("x", encoding="ascii")
    with pytest.raises(StorageError, match="not empty"):
        import_portable(Path(result["bundle_dir"]), target)
    # explicit overwrite is the only escape hatch
    imported = import_portable(Path(result["bundle_dir"]), target, overwrite=True)
    assert imported["verified"] is True


def test_import_refuses_unverified_bundle(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = export_portable(core.root, tmp_path / "bundle")
    db = Path(result["bundle_dir"]) / "database" / "synmory.db"
    db.write_bytes(b"corrupted")
    with pytest.raises(StorageError, match="verification failed"):
        import_portable(Path(result["bundle_dir"]), tmp_path / "imported")


def test_export_inside_data_root_is_refused(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    with pytest.raises(DataDirError, match="must not be inside"):
        export_portable(core.root, core.root / "bundle")


def test_import_inside_bundle_dir_is_refused(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = export_portable(core.root, tmp_path / "bundle")
    bundle_dir = Path(result["bundle_dir"])
    with pytest.raises(DataDirError, match="bundle directory"):
        import_portable(bundle_dir, bundle_dir / "nested")


def test_export_refuses_existing_bundle_dir(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "one")
    result = export_portable(core.root, tmp_path / "bundle")
    with pytest.raises(StorageError, match="already exists"):
        export_portable(core.root, Path(result["bundle_dir"]))


def test_deleted_record_not_resurrected_on_import(tmp_path: Path, core, agent_a, owner):
    """A deletion landing between the DB snapshot and the ledger read (TOCTOU)
    must still be replayed on import: the record never reappears."""
    rid = _retain(core, agent_a, "victim")["id"]
    result = export_portable(core.root, tmp_path / "bundle")
    # deletion happens AFTER the snapshot
    core.delete_request(owner, rid, reason="cleanup", erasure_level=1)
    bundle_dir = Path(result["bundle_dir"])
    # ship the ledger as it now stands and re-sign the manifest
    rows = core.store.deletion_rows()
    assert len(rows) == 1
    (bundle_dir / "deletion-ledger.json").write_text(
        json.dumps({"rows": rows, "latest_ts": rows[-1]["ts"]}, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    _resign_after_ledger(bundle_dir, core)

    verification = verify_bundle(bundle_dir)
    assert verification["ok"] is True
    assert verification["checks"]["counts_match"] is True

    imported = import_portable(bundle_dir, tmp_path / "imported")
    assert imported["deletions_replayed"] == 1
    assert imported["rows_replayed"] == 1
    assert imported["verified"] is True

    with MemoryCore.open(tmp_path / "imported", create=False) as reopened:
        assert reopened.status()["stats"]["records"] == 0


def test_deletion_before_export_is_skipped_on_replay(
    tmp_path: Path, core, agent_a, owner
):
    """A deletion already tombstoned in the snapshot is skipped by replay."""
    rid = _retain(core, agent_a, "pre-deleted")["id"]
    core.delete_request(owner, rid, reason="cleanup", erasure_level=1)
    result = export_portable(core.root, tmp_path / "bundle")
    assert result["counts"]["records"] == 0
    assert result["deletion_ledger"]["rows"] == 1

    imported = import_portable(Path(result["bundle_dir"]), tmp_path / "imported")
    assert imported["verified"] is True
    assert imported["deletions_replayed"] == 0
    assert imported["rows_replayed"] == 0

    with MemoryCore.open(tmp_path / "imported", create=False) as reopened:
        assert reopened.status()["stats"]["records"] == 0


def test_imported_store_is_usable(tmp_path: Path, core, agent_a, agent_b):
    rid = _retain(core, agent_a, "usable")["id"]
    result = export_portable(core.root, tmp_path / "bundle")
    import_portable(Path(result["bundle_dir"]), tmp_path / "imported")
    with MemoryCore.open(tmp_path / "imported", create=False) as reopened:
        _retain(reopened, agent_b, "after-import")
        found = reopened.search(agent_b, "Safely restart", namespaces=["shared"])
        ids = [item["record"]["id"] for item in found["results"]]
        assert rid in ids
        assert reopened.status()["stats"]["records"] == 2


def test_cli_roundtrip(tmp_path: Path, core, agent_a):
    from synmory import cli

    rid = _retain(core, agent_a, "cli")["id"]
    bundle = tmp_path / "bundle"
    rc = cli.main(
        ["portable", "export", "--data-dir", str(core.root), "--bundle", str(bundle)]
    )
    assert rc == 0

    rc = cli.main(["portable", "verify", "--bundle", str(bundle)])
    assert rc == 0

    target = tmp_path / "imported"
    rc = cli.main(
        [
            "portable",
            "import",
            "--bundle",
            str(bundle),
            "--target",
            str(target),
        ]
    )
    assert rc == 0

    with MemoryCore.open(target, create=False) as reopened:
        assert reopened.get(agent_a, rid)["record"]["payload"]["title"] == "procedure cli"

    # tamper the bundle: verify must now report failure (rc 1)
    manifest_path = bundle / "manifest.json"
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc["counts"]["records"] = 42
    manifest_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    rc = cli.main(["portable", "verify", "--bundle", str(bundle)])
    assert rc == 1


# --- Phase 7 (P7-6): enterprise/multi-tenant hardening -----------------------


def test_export_manifest_records_environment(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "env")
    # default: no explicit environment_id in the config -> "local"
    _ensure_config(core.root)
    result = export_portable(core.root, tmp_path / "bundle-default")
    manifest = json.loads(
        (Path(result["bundle_dir"]) / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["environment_id"] == "local"
    assert verify_bundle(Path(result["bundle_dir"]))["environment_id"] == "local"

    # explicit environment_id is carried into the manifest
    cfg_path = core.root / "config" / "synmory.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["environment_id"] = "prod-acme"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    result2 = export_portable(core.root, tmp_path / "bundle-acme")
    manifest2 = json.loads(
        (Path(result2["bundle_dir"]) / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest2["environment_id"] == "prod-acme"
    assert verify_bundle(Path(result2["bundle_dir"]))["environment_id"] == "prod-acme"
    # and the import receipt reports it
    imported = import_portable(Path(result2["bundle_dir"]), tmp_path / "imported")
    assert imported["environment_id"] == "prod-acme"


def test_import_refuses_environment_rebind(tmp_path: Path, core, agent_a):
    _retain(core, agent_a, "rebind")
    cfg_path = core.root / "config" / "synmory.json"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(
        json.dumps(
            {"data_dir": str(core.root), "environment_id": "prod-acme"}
        ),
        encoding="utf-8",
    )
    result = export_portable(core.root, tmp_path / "bundle")
    bundle_dir = Path(result["bundle_dir"])

    # an existing root explicitly bound to a DIFFERENT environment must not
    # be silently rebound
    blocked = tmp_path / "other-env"
    blocked_cfg = blocked / "config" / "synmory.json"
    blocked_cfg.parent.mkdir(parents=True, exist_ok=True)
    blocked_cfg.write_text(
        json.dumps({"data_dir": str(blocked), "environment_id": "prod-other"}),
        encoding="utf-8",
    )
    with pytest.raises(StorageError, match="rebind environment_id"):
        import_portable(bundle_dir, blocked, overwrite=True)
    # the target is untouched
    assert (blocked / "config" / "synmory.json").is_file()

    # same environment -> allowed
    same = tmp_path / "same-env"
    same_cfg = same / "config" / "synmory.json"
    same_cfg.parent.mkdir(parents=True, exist_ok=True)
    same_cfg.write_text(
        json.dumps({"data_dir": str(same), "environment_id": "prod-acme"}),
        encoding="utf-8",
    )
    imported = import_portable(bundle_dir, same, overwrite=True)
    assert imported["verified"] is True
    assert imported["environment_id"] == "prod-acme"

    # a root without an explicit environment_id has the default binding and
    # may be rebound
    plain = tmp_path / "plain-env"
    plain_cfg = plain / "config" / "synmory.json"
    plain_cfg.parent.mkdir(parents=True, exist_ok=True)
    plain_cfg.write_text(
        json.dumps({"data_dir": str(plain)}), encoding="utf-8"
    )
    imported2 = import_portable(bundle_dir, plain, overwrite=True)
    assert imported2["verified"] is True
    assert imported2["environment_id"] == "prod-acme"
