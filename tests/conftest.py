"""Shared fixtures.

Every test gets its own data root under pytest's tmp_path. No test touches
the real installation data directory.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from synmory.core import MemoryCore  # noqa: E402
from synmory.identity import Actor, agent_actor, human_actor  # noqa: E402


@pytest.fixture(autouse=True)
def _hermetic_engine_registration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolate every test from a real machine-level engine registration record."""
    monkeypatch.setenv("SYNMORY_REGISTRATION_DIR", str(tmp_path / "engine-reg"))
    # install-agent --framework opencode applies to $XDG_CONFIG_HOME/opencode;
    # keep every test away from the real client config.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    # The installer copies the OpenCode plugin under $XDG_DATA_HOME and the
    # Hermes hook into the Hermes config; keep both away from the real ones.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-appdata"))
    yield


@pytest.fixture()
def core(tmp_path: Path) -> MemoryCore:
    instance = MemoryCore.open(tmp_path / "data")
    try:
        yield instance
    finally:
        instance.close()


@pytest.fixture()
def agent_a() -> Actor:
    return agent_actor("agent:alpha", framework="pytest", model="deterministic")


@pytest.fixture()
def agent_b() -> Actor:
    return agent_actor("agent:beta", framework="pytest", model="deterministic")


@pytest.fixture()
def owner() -> Actor:
    return human_actor("human:owner", display_name="Owner")


def procedure_payload(title: str = "Safely restart the Synmory MCP server") -> dict:
    return {
        "title": title,
        "steps": [
            {"action": "stop the client session"},
            {"action": "verify readiness"},
            {"action": "start the server"},
        ],
        "expected_result": "state is ONLINE_READY",
        "tags": ["restart", "mcp", "operations"],
    }
