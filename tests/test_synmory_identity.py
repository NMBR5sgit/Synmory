"""Identity tests for the permanent UAMI -> Synmory migration.

Guards the migration so it cannot silently regress: package name, CLI
identity, error code, schema identity, env-var resolution, the absence of
any UAMI fallback, and the MCP server's reported identity.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"

from synmory import __version__  # noqa: E402
from synmory.config import resolve_data_dir  # noqa: E402
from synmory.core import MemoryCore  # noqa: E402
from synmory.errors import DataDirError, SynmoryError  # noqa: E402
from synmory.schema import SCHEMA_URI, SCHEMA_VERSION, SUPPORTED_FEATURES  # noqa: E402


def test_package_imports_as_synmory() -> None:
    import synmory
    import synmory.cli
    import synmory.core
    import synmory.mcp_server

    assert synmory.__version__ == __version__


def test_uami_module_is_absent() -> None:
    import importlib.util

    assert importlib.util.find_spec("uami") is None


def test_cli_reports_synmory_version() -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    result = subprocess.run(
        [sys.executable, "-m", "synmory", "--version"],
        capture_output=True,
        text=True,
        cwd=str(REPO),
        env=env,
        timeout=60,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"synmory {__version__}"


def test_synmory_data_dir_env_resolves(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SYNMORY_DATA_DIR", str(tmp_path / "data"))
    assert resolve_data_dir() == tmp_path / "data"


def test_uami_data_dir_is_not_a_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("SYNMORY_DATA_DIR", raising=False)
    monkeypatch.setenv("UAMI_DATA_DIR", str(tmp_path / "legacy"))
    with pytest.raises(DataDirError):
        resolve_data_dir()


def test_existing_root_without_database_never_creates_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("SYNMORY_DATA_DIR", raising=False)
    root = tmp_path / "data"
    root.mkdir()
    with pytest.raises(DataDirError, match="no Synmory database"):
        MemoryCore.open(root, create=False)
    assert not (root / "database" / "synmory.db").exists()
    assert not (root / "database" / "uami.db").exists()


def test_base_error_code_is_synmory() -> None:
    exc = SynmoryError("x")
    assert exc.code == "synmory_error"
    assert "uami" not in exc.code.lower()


def test_schema_identity_is_synmory() -> None:
    assert SCHEMA_URI == (
        f"https://schemas.synmory.dev/synmory/record-envelope/"
        f"{SCHEMA_VERSION}.json"
    )
    for feature in SUPPORTED_FEATURES:
        assert feature.startswith("synmory.")


def test_cmd_init_writes_synmory_config(tmp_path: Path) -> None:
    from synmory.cli import cmd_init

    root = tmp_path / "data"
    rc = cmd_init(argparse.Namespace(data_dir=str(root)))
    assert rc == 0
    config_path = root / "config" / "synmory.json"
    assert config_path.exists()
    assert not (root / "config" / "uami.json").exists()
    doc = json.loads(config_path.read_text(encoding="utf-8"))
    assert doc["data_dir"] == str(root)
    assert doc["schema_version"] == SCHEMA_VERSION


def test_mcp_server_reports_synmory_identity(tmp_path: Path) -> None:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def _run() -> str:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        env["SYNMORY_AGENT_ID"] = "agent:identity-test"
        env["SYNMORY_AGENT_FRAMEWORK"] = "pytest"
        env["SYNMORY_NAMESPACES"] = "shared"
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "synmory", "serve", "--data-dir", str(tmp_path / "data")],
            env=env,
            cwd=str(REPO),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                result = await session.initialize()
                return result.server_info.name

    name = asyncio.run(_run())
    assert name == "synmory"
