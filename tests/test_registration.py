"""Machine-level engine registration and agent plugin discovery (install tiers).

The autouse fixture in conftest.py redirects SYNMORY_REGISTRATION_DIR into a
per-test tmp_path, so these tests never touch a real machine registration.
"""

from __future__ import annotations

import json
from pathlib import Path

from synmory import cli
from synmory.registration import (
    REGISTRATION_SCHEMA,
    discover,
    read_registration,
    register,
    registration_path,
    unregister,
)


def test_register_discover_roundtrip(tmp_path: Path):
    data_dir = tmp_path / "data"
    path = register(data_dir, installation_id="inst-1")
    assert path == registration_path()
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["schema"] == REGISTRATION_SCHEMA
    assert doc["data_dir"] == str(data_dir)
    assert doc["installation_id"] == "inst-1"
    assert discover() == data_dir
    assert unregister() is True
    assert discover() is None


def test_discover_absent_returns_none():
    assert discover() is None


def test_unregister_absent_returns_false():
    assert unregister() is False


def test_register_refresh_preserves_installation_id(tmp_path: Path):
    data_dir = tmp_path / "data"
    register(data_dir, installation_id="inst-1")
    register(data_dir)
    assert read_registration()["installation_id"] == "inst-1"


def test_install_engine_registers(tmp_path: Path):
    data_dir = tmp_path / "data"
    rc = cli.main(["install-engine", "--data-dir", str(data_dir)])
    assert rc == 0
    assert discover() == data_dir
    reg = json.loads(registration_path().read_text(encoding="utf-8"))
    assert reg["data_dir"] == str(data_dir)
    assert (data_dir / "config" / "synmory.json").exists()


def test_init_registers(tmp_path: Path):
    data_dir = tmp_path / "data"
    rc = cli.main(["init", "--data-dir", str(data_dir)])
    assert rc == 0
    assert discover() == data_dir


def test_status_resolves_via_registration(tmp_path: Path):
    data_dir = tmp_path / "data"
    assert cli.main(["install-engine", "--data-dir", str(data_dir)]) == 0
    assert cli.main(["status"]) == 0


def test_install_agent_discovers_engine(tmp_path: Path):
    data_dir = tmp_path / "data"
    assert cli.main(["install-engine", "--data-dir", str(data_dir)]) == 0
    out_path = tmp_path / "desc.json"
    rc = cli.main(
        ["install-agent", "--framework", "opencode", "--write", str(out_path)]
    )
    assert rc == 0
    doc = json.loads(out_path.read_text(encoding="utf-8"))
    assert doc["server"]["environment"]["SYNMORY_DATA_DIR"] == str(data_dir)
    assert doc["engine"]["discovered"] is True
    assert doc["engine"]["data_dir"] == str(data_dir)
    assert doc["engine"]["registration_file"] == str(registration_path())


def test_install_agent_without_engine_fails(tmp_path: Path):
    rc = cli.main(["install-agent", "--framework", "generic"])
    assert rc == 2


def test_install_agent_registered_but_store_missing_fails(tmp_path: Path):
    register(tmp_path / "gone", installation_id="inst-x")
    rc = cli.main(["install-agent", "--framework", "generic"])
    assert rc == 2


def test_unregister_command(tmp_path: Path):
    data_dir = tmp_path / "data"
    assert cli.main(["install-engine", "--data-dir", str(data_dir)]) == 0
    assert cli.main(["unregister"]) == 0
    assert discover() is None
