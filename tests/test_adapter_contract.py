"""Phase 5 (P5-1, §20): the versioned adapter contract.

Every framework fragment is structurally validated, broken descriptors are
rejected with precise problems, and the emitted command is proven to boot the
MCP server (lifecycle verification).
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from synmory.adapter import (
    ADAPTER_FRAMEWORKS,
    ADAPTER_SCHEMA_VERSION,
    build_descriptor,
    validate_descriptor,
    verify_server,
)
from synmory.cli import ADAPTER_FRAMEWORKS as CLI_FRAMEWORKS
from synmory.cli import adapter_descriptor


def _desc(framework: str, root: Path) -> dict:
    return build_descriptor(
        framework, root, agent_id=f"agent:{framework}", namespaces="shared"
    )


@pytest.mark.parametrize("framework", ADAPTER_FRAMEWORKS)
def test_descriptor_is_valid_for_every_framework(framework: str, tmp_path: Path):
    doc = _desc(framework, tmp_path / "data")
    assert doc["schema"] == ADAPTER_SCHEMA_VERSION
    assert validate_descriptor(doc) == []


@pytest.mark.parametrize("framework", ADAPTER_FRAMEWORKS)
def test_server_block_common(framework: str, tmp_path: Path):
    doc = _desc(framework, tmp_path / "data")
    server = doc["server"]
    assert server["transport"] == "stdio"
    assert server["command"][1:4] == ["-m", "synmory", "serve"]
    env = server["environment"]
    assert env["SYNMORY_DATA_DIR"] == str(tmp_path / "data")
    assert env["SYNMORY_AGENT_ID"] == f"agent:{framework}"
    assert env["SYNMORY_AGENT_FRAMEWORK"] == framework
    assert env["SYNMORY_NAMESPACES"] == "shared"


def test_framework_fragment_shapes(tmp_path: Path):
    data = tmp_path / "data"
    opencode = _desc("opencode", data)
    assert opencode["client_hint"]["merge"]["mcp"]["servers"]["synmory"]["type"] == "local"

    codex = _desc("codex", data)
    parsed = tomllib.loads(codex["client_hint"]["toml"])
    assert parsed["mcp_servers"]["synmory"]["startup_timeout_sec"] == 60

    kiro = _desc("kiro", data)
    assert kiro["client_hint"]["merge"]["mcpServers"]["synmory"]["disabled"] is False

    cursor = _desc("cursor", data)
    cursor_frag = cursor["client_hint"]["merge"]["mcpServers"]["synmory"]
    assert cursor_frag["args"][0] == "-m"
    assert cursor_frag["env"]["SYNMORY_AGENT_FRAMEWORK"] == "cursor"

    gemini = _desc("gemini", data)
    gemini_frag = gemini["client_hint"]["merge"]["mcpServers"]["synmory"]
    assert gemini_frag["timeout"] == 60000
    assert Path(gemini_frag["cwd"]).is_absolute()

    windsurf = _desc("windsurf", data)
    assert "mcp_config.json" in windsurf["client_hint"]["config_path"]
    assert windsurf["client_hint"]["merge"]["mcpServers"]["synmory"]["args"][0] == "-m"

    cline = _desc("cline", data)
    cline_frag = cline["client_hint"]["merge"]["mcpServers"]["synmory"]
    assert cline_frag["disabled"] is False
    assert cline_frag["autoApprove"] == []

    zed = _desc("zed", data)
    # Zed uses context_servers, not mcpServers
    assert "synmory" in zed["client_hint"]["merge"]["context_servers"]
    assert "mcpServers" not in zed["client_hint"]["merge"]

    generic = _desc("generic", data)
    assert generic["client_hint"]["stdio"]["args"][0] == "-m"


def test_cli_reexports_stable():
    assert CLI_FRAMEWORKS == ADAPTER_FRAMEWORKS
    assert adapter_descriptor is build_descriptor


def test_validation_rejects_bad_schema(tmp_path: Path):
    doc = _desc("generic", tmp_path / "data")
    doc["schema"] = "synmory.adapter.v9"
    problems = validate_descriptor(doc)
    assert any("schema" in p for p in problems)


def test_validation_rejects_unknown_framework(tmp_path: Path):
    doc = _desc("generic", tmp_path / "data")
    doc["client"] = "mystery-client"
    problems = validate_descriptor(doc)
    assert any("known framework" in p for p in problems)


def test_validation_rejects_missing_env_key(tmp_path: Path):
    doc = _desc("generic", tmp_path / "data")
    del doc["server"]["environment"]["SYNMORY_AGENT_ID"]
    problems = validate_descriptor(doc)
    assert any("SYNMORY_AGENT_ID" in p for p in problems)


def test_validation_rejects_relative_data_dir(tmp_path: Path):
    doc = _desc("generic", tmp_path / "data")
    doc["server"]["environment"]["SYNMORY_DATA_DIR"] = "relative/path"
    problems = validate_descriptor(doc)
    assert any("absolute" in p for p in problems)


def test_validation_rejects_broken_toml(tmp_path: Path):
    doc = _desc("codex", tmp_path / "data")
    doc["client_hint"]["toml"] = "[mcp_servers.synmory\n"
    problems = validate_descriptor(doc)
    assert any("toml" in p.lower() for p in problems)


def test_validation_rejects_wrong_command(tmp_path: Path):
    doc = _desc("generic", tmp_path / "data")
    doc["server"]["command"] = ["python", "-c", "print(1)"]
    problems = validate_descriptor(doc)
    assert any("server.command" in p for p in problems)


def test_build_descriptor_rejects_unknown_framework(tmp_path: Path):
    with pytest.raises(ValueError):
        build_descriptor(
            "nope", tmp_path / "data", agent_id="a", namespaces="shared"
        )


def test_verify_server_proves_handshake(tmp_path: Path):
    """The emitted command actually boots the server and serves all tools."""
    doc = _desc("generic", tmp_path / "data")
    report = verify_server(doc)
    assert report["problems"] == []
    assert report["missing_tools"] == []
    assert report["ok"] is True
    assert "memory_status" in report["tools"]


def test_verify_server_reports_bad_descriptor_without_raising(tmp_path: Path):
    doc = _desc("generic", tmp_path / "data")
    doc["schema"] = "broken"
    report = verify_server(doc)
    assert report["ok"] is False
    assert report["problems"]
    assert "validation failed" in report["error"]
