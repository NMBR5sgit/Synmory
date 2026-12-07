"""Agent Plugins 1.0.0 package validation (open plugin standard).

The repository ships a conformant Agent Plugins package under ``agent-plugin/``
(manifest + stdio MCP server + one skill). These tests validate it against the
canonical schemas vendored verbatim under ``schemas/agent-plugins-1.0.0/``
(fetched from agent-plugins.org) and pin the Synmory-specific semantics the
package must keep: one stdio server that discovers the registered store (no
data-dir pinning, no PLUGIN_DATA second store) and a valid skill.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

REPO = Path(__file__).resolve().parents[1]
PLUGIN_DIR = REPO / "agent-plugin"
SCHEMA_DIR = REPO / "schemas" / "agent-plugins-1.0.0"

PLUGIN_SCHEMA_URL = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
MCP_SCHEMA_URL = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
PLUGIN_NAME = "synmory"
REPO_URL = "https://github.com/NMBR5sgit/Synmory"


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_schema(name: str) -> dict:
    return _read_json(SCHEMA_DIR / name)


@pytest.fixture(scope="module")
def manifest() -> dict:
    return _read_json(PLUGIN_DIR / "plugin.json")


@pytest.fixture(scope="module")
def mcp_config() -> dict:
    return _read_json(PLUGIN_DIR / "mcp.json")


def test_package_layout() -> None:
    assert (PLUGIN_DIR / "plugin.json").is_file()
    assert (PLUGIN_DIR / "mcp.json").is_file()
    assert (PLUGIN_DIR / "skills").is_dir()
    entries = {path.name for path in PLUGIN_DIR.iterdir()}
    assert entries == {"plugin.json", "mcp.json", "skills", "README.md"}


def test_vendored_schemas_are_canonical() -> None:
    plugin_schema = _load_schema("plugin.schema.json")
    mcp_schema = _load_schema("mcp.schema.json")
    assert plugin_schema["$id"] == PLUGIN_SCHEMA_URL
    assert mcp_schema["$id"] == MCP_SCHEMA_URL
    Draft202012Validator.check_schema(plugin_schema)
    Draft202012Validator.check_schema(mcp_schema)


def test_plugin_manifest_is_valid(manifest: dict) -> None:
    Draft202012Validator(_load_schema("plugin.schema.json")).validate(manifest)


def test_plugin_manifest_identity(manifest: dict) -> None:
    assert manifest["$schema"] == PLUGIN_SCHEMA_URL
    assert manifest["name"] == PLUGIN_NAME
    assert re.match(r"^\d+\.\d+\.\d+", manifest["version"])
    assert manifest["repository"] == REPO_URL
    assert manifest["homepage"] == REPO_URL
    assert manifest["description"].strip()


def test_mcp_config_is_valid(mcp_config: dict) -> None:
    Draft202012Validator(_load_schema("mcp.schema.json")).validate(mcp_config)


def test_single_stdio_server(mcp_config: dict) -> None:
    servers = mcp_config["mcpServers"]
    assert list(servers) == [PLUGIN_NAME]
    server = servers[PLUGIN_NAME]
    assert server["type"] == "stdio"
    # A bare executable resolved by platform search rules, not a bundled
    # binary: the package must never duplicate the memory engine.
    assert server["command"] == PLUGIN_NAME
    assert server["args"] == ["serve"]


def test_no_second_store(mcp_config: dict) -> None:
    server = mcp_config["mcpServers"][PLUGIN_NAME]
    # The data directory comes from the machine registration record
    # (synmory serve discovery), never from the package.
    env = server.get("env", {})
    assert "SYNMORY_DATA_DIR" not in env
    values = [*env.values(), *server.get("args", []), server.get("cwd", "")]
    for value in values:
        assert "${PLUGIN_DATA}" not in value
    assert "--data-dir" not in " ".join(server.get("args", []))


def test_skill_is_present_and_valid() -> None:
    skill_dir = PLUGIN_DIR / "skills" / PLUGIN_NAME
    skill_md = skill_dir / "SKILL.md"
    assert skill_md.is_file()
    text = skill_md.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    end = text.index("\n---", 4)
    frontmatter = text[4:end]
    body = text[end + len("\n---") :].strip()

    fields: dict[str, str] = {}
    for line in frontmatter.splitlines():
        if not line.strip():
            continue
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()

    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", fields["name"])
    assert fields["name"] == skill_dir.name
    assert 0 < len(fields["description"]) <= 1024
    assert len(fields.get("compatibility", "")) <= 500
    assert body
    # The skill must route a missing engine to the guided install, never to a
    # self-created store.
    assert "install-engine" in body
