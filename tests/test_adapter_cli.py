"""Adapter descriptors for every supported client.

The descriptor is data, so these tests check that each client fragment is
structurally valid for that client's config format.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from synmory.cli import ADAPTER_FRAMEWORKS, adapter_descriptor


def _descriptor(framework: str, root: Path) -> dict:
    return adapter_descriptor(
        framework, root, agent_id=f"agent:{framework}", namespaces="shared"
    )


@pytest.mark.parametrize("framework", ADAPTER_FRAMEWORKS)
def test_common_server_block(framework: str, tmp_path: Path) -> None:
    data = tmp_path / "data"
    doc = _descriptor(framework, data)
    assert doc["schema"] == "synmory.adapter.v1"
    assert doc["server"]["transport"] == "stdio"
    assert doc["server"]["command"][1:4] == ["-m", "synmory", "serve"]
    assert doc["server"]["environment"]["SYNMORY_DATA_DIR"] == str(data)
    assert doc["server"]["environment"]["SYNMORY_AGENT_ID"] == f"agent:{framework}"
    assert doc["client_hint"]["config_path"]


def test_opencode_fragment_is_local_mcp(tmp_path: Path) -> None:
    doc = _descriptor("opencode", tmp_path / "data")
    # OpenCode V2 shape: mcp.servers.<name>; "enabled" is not a V2 field.
    server = doc["client_hint"]["merge"]["mcp"]["servers"]["synmory"]
    assert server["type"] == "local"
    assert isinstance(server["command"], list)
    assert "enabled" not in server
    assert "synmory" not in doc["client_hint"]["merge"]["mcp"]
    assert doc["opencode"]["mcp"]["servers"]["synmory"] == server
    assert doc["client_hint"]["skill_path"].endswith("skills/synmory/SKILL.md")


def test_codex_toml_parses_to_expected_server(tmp_path: Path) -> None:
    data = tmp_path / "data"
    doc = _descriptor("codex", data)
    parsed = tomllib.loads(doc["client_hint"]["toml"])
    server = parsed["mcp_servers"]["synmory"]
    assert server["args"][0] == "-m"
    assert server["args"][-1] == str(data)
    assert server["env"]["SYNMORY_DATA_DIR"] == str(data)
    assert server["startup_timeout_sec"] == 60


def test_kiro_fragment_uses_mcp_servers_key(tmp_path: Path) -> None:
    doc = _descriptor("kiro", tmp_path / "data")
    server = doc["client_hint"]["merge"]["mcpServers"]["synmory"]
    assert server["args"][:3] == ["-m", "synmory", "serve"]
    assert server["disabled"] is False
    assert server["autoApprove"] == []


def test_claude_and_hermes_emit_management_commands(tmp_path: Path) -> None:
    claude = _descriptor("claude", tmp_path / "data")["client_hint"]["command"]
    hermes = _descriptor("hermes", tmp_path / "data")["client_hint"]["command"]
    assert claude.startswith("claude mcp add synmory -s user ")
    assert " -m synmory serve " in claude
    assert hermes.startswith("hermes mcp add synmory --command ")
    assert "--args -m synmory serve " in hermes
