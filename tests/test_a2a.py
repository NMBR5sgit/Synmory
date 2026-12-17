"""Phase 5 (P5-3, §13.3): optional A2A Agent Card + SendMessage integration.

Covers: Agent Card shape (A2A v1.0.0 required fields), the skill→MCP tool
mapping invariant (all 13 tools covered exactly once), the disabled-by-
default policy (SYNMORY_A2A), loopback-only binding, SendMessage→reflect
routing with structured provenance, JSON-RPC error handling, and a real
HTTP round trip through the Starlette app.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from synmory.a2a import (
    AGENT_CARD_PATH,
    A2A_PATH,
    A2A_PROTOCOL_VERSION,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    build_agent_card,
    create_a2a_app,
    handle_jsonrpc,
    is_a2a_enabled,
    send_message,
)
from synmory.adapter import EXPECTED_TOOLS
from synmory.errors import SynmoryError

CARD_REQUIRED = (
    "name",
    "description",
    "supportedInterfaces",
    "version",
    "capabilities",
    "defaultInputModes",
    "defaultOutputModes",
    "skills",
)
SKILL_REQUIRED = ("id", "name", "description", "tags")


def test_agent_card_required_fields() -> None:
    card = build_agent_card(base_url="http://127.0.0.1:8123")
    for field in CARD_REQUIRED:
        assert field in card, field
    iface = card["supportedInterfaces"][0]
    assert iface["url"] == "http://127.0.0.1:8123/a2a"
    assert iface["protocolBinding"] == "JSONRPC"
    assert iface["protocolVersion"] == A2A_PROTOCOL_VERSION
    assert card["capabilities"]["streaming"] is False
    assert card["capabilities"]["pushNotifications"] is False
    assert card["defaultInputModes"] == ["text/plain"]
    for skill in card["skills"]:
        for field in SKILL_REQUIRED:
            assert field in skill, field
        assert skill["tags"]


def test_agent_card_skills_cover_every_mcp_tool_exactly_once() -> None:
    """The A2A surface mirrors the MCP surface: every canonical tool in
    EXPECTED_TOOLS is covered by exactly one skill (capability discovery,
    §13.3). The tool list stays on the SKILLS source (not the card) —
    AgentSkill has no "tools" field in the A2A v1.0.0 spec."""
    from synmory.a2a import SKILLS

    tools = [tool for skill in SKILLS for tool in skill["tools"]]
    assert sorted(set(tools)) == sorted(EXPECTED_TOOLS)
    assert len(tools) == len(set(tools)) == len(EXPECTED_TOOLS)
    # the card carries the same four skills with the required fields only
    card = build_agent_card(base_url="http://127.0.0.1:8123")
    assert [s["id"] for s in card["skills"]] == [s["id"] for s in SKILLS]


def test_a2a_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYNMORY_A2A", raising=False)
    assert is_a2a_enabled() is False
    monkeypatch.setenv("SYNMORY_A2A", "1")
    assert is_a2a_enabled() is True
    monkeypatch.setenv("SYNMORY_A2A", "0")
    assert is_a2a_enabled() is False


def test_cli_a2a_rejects_when_disabled(
    tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from synmory import cli

    monkeypatch.delenv("SYNMORY_A2A", raising=False)
    rc = cli.main(
        ["a2a", "serve", "--data-dir", str(tmp_path / "data")]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "SYNMORY_A2A" in err


def test_cli_a2a_rejects_non_loopback(
    tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from synmory import cli

    monkeypatch.setenv("SYNMORY_A2A", "1")
    rc = cli.main(
        [
            "a2a",
            "serve",
            "--data-dir",
            str(tmp_path / "data"),
            "--host",
            "0.0.0.0",
        ]
    )
    assert rc == 2
    assert "owner-gated" in capsys.readouterr().err


def test_send_message_reflects_verbatim_answer(core, agent_a) -> None:
    core.retain(
        agent_a,
        "semantic",
        {"text": "the gateway runs on port 8080"},
        confidence=0.7,
    )
    params = {
        "message": {
            "messageId": "m-1",
            "role": "ROLE_USER",
            "parts": [{"text": "gateway port", "mediaType": "text/plain"}],
        }
    }
    result = send_message(core, agent_a, params)
    message = result["message"]
    assert message["role"] == "ROLE_AGENT"
    assert message["messageId"]
    assert message["parts"][0]["text"] == "the gateway runs on port 8080"
    structured = message["parts"][1]["data"]
    assert structured["supporting_memory_ids"]
    assert 0.0 <= structured["confidence"] <= 1.0
    assert structured["unresolved_conflicts"] == []


def test_send_message_no_support(core, agent_a) -> None:
    params = {
        "message": {
            "messageId": "m-2",
            "role": "ROLE_USER",
            "parts": [{"text": "quantum flux capacitor alignment"}],
        }
    }
    result = send_message(core, agent_a, params)
    text = result["message"]["parts"][0]["text"]
    assert "no authorized memories" in text
    assert result["message"]["parts"][1]["data"]["supporting_memory_ids"] == []


@pytest.mark.parametrize(
    "params, expected_code",
    [
        ({}, INVALID_PARAMS),
        ({"message": {}}, INVALID_PARAMS),
        (
            {
                "message": {
                    "role": "ROLE_AGENT",
                    "parts": [{"text": "hello"}],
                }
            },
            INVALID_PARAMS,
        ),
        (
            {
                "message": {
                    "role": "ROLE_USER",
                    "parts": [{"data": {"x": 1}}],
                }
            },
            INVALID_PARAMS,
        ),
    ],
)
def test_send_message_invalid_params(core, agent_a, params, expected_code) -> None:
    with pytest.raises(Exception) as exc:
        send_message(core, agent_a, params)
    from synmory.a2a import A2ARequestError

    assert isinstance(exc.value, A2ARequestError)
    assert exc.value.code == expected_code


def test_handle_jsonrpc_dispatch_and_errors(core, agent_a) -> None:
    core.retain(agent_a, "semantic", {"text": "the queue drains nightly"})
    good = handle_jsonrpc(
        core,
        agent_a,
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "SendMessage",
            "params": {
                "message": {
                    "role": "ROLE_USER",
                    "parts": [{"text": "queue drains"}],
                }
            },
        },
    )
    assert good["id"] == 7
    assert good["result"]["message"]["role"] == "ROLE_AGENT"

    unknown = handle_jsonrpc(
        core, agent_a, {"jsonrpc": "2.0", "id": 8, "method": "GetTask"}
    )
    assert unknown["error"]["code"] == METHOD_NOT_FOUND

    invalid = handle_jsonrpc(core, agent_a, {"method": "SendMessage"})
    assert invalid["error"]["code"] == INVALID_REQUEST

    bad_params = handle_jsonrpc(
        core,
        agent_a,
        {"jsonrpc": "2.0", "id": 9, "method": "SendMessage", "params": {}},
    )
    assert bad_params["error"]["code"] == INVALID_PARAMS


def test_a2a_http_end_to_end(core, agent_a) -> None:
    """A real uvicorn server on loopback: card discovery + SendMessage."""
    import uvicorn

    core.retain(
        agent_a, "semantic", {"text": "the gateway runs on port 8080"}
    )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    app = create_a2a_app(
        core, agent_a, base_url=f"http://127.0.0.1:{port}"
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        # wait for the server to accept connections
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                urllib.request.urlopen(
                    f"http://127.0.0.1:{port}{AGENT_CARD_PATH}", timeout=1
                )
                break
            except Exception:
                if server.should_exit:
                    break
                time.sleep(0.1)
        card = json.loads(
            urllib.request.urlopen(
                f"http://127.0.0.1:{port}{AGENT_CARD_PATH}", timeout=5
            )
            .read()
        )
        assert card["supportedInterfaces"][0]["url"] == (
            f"http://127.0.0.1:{port}/a2a"
        )
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": "m-e2e",
                    "role": "ROLE_USER",
                    "parts": [{"text": "gateway port 8080"}],
                }
            },
        }
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{A2A_PATH}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        body = json.loads(
            urllib.request.urlopen(request, timeout=10).read()
        )
        message = body["result"]["message"]
        assert message["role"] == "ROLE_AGENT"
        assert message["parts"][0]["text"] == "the gateway runs on port 8080"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
