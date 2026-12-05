"""Remote client fault-injection tests (spec §12.3/§12.8, P2-4).

Drives a real ``RemoteClient`` against a real uvicorn remote service and
asserts the availability state machine transitions for every documented
fault class:

* endpoint down            -> OFFLINE_QUEUING, then ONLINE_READY on recovery;
* bad token                -> SYNC_BLOCKED_AUTH;
* revoked client           -> SYNC_BLOCKED_AUTH (refresh cannot recover);
* schema mismatch          -> SYNC_BLOCKED_SCHEMA;
* concurrent revise        -> SYNC_BLOCKED_CONFLICT (never last-write-wins);
* agent-binding violation  -> SYNC_BLOCKED_POLICY (op retained locally);
* cursor watermark         -> persisted and idempotent across re-syncs;
* refresh rotation         -> expired access tokens are refreshed in place.

The authorization step is loopback-only in Phase 2, so the client issuing
the authorization request is the owner approval (same trust model as the
server's loopback authorization; LAN exposure is owner-gated and deferred).
"""

from __future__ import annotations

import socket
import tempfile
import threading
import time
import types
from pathlib import Path

import httpx2
import pytest
import uvicorn

from synmory.core import open_core
from synmory.outbox import Outbox
from synmory.remote.client import (
    RemoteClient,
    classify_summary,
)
from synmory.remote.app import build_remote_app
from synmory.service import (
    MemoryService,
    OFFLINE_QUEUING,
    ONLINE_DEGRADED,
    ONLINE_READY,
    SYNC_BLOCKED_AUTH,
    SYNC_BLOCKED_CONFLICT,
    SYNC_BLOCKED_LOCAL_CORRUPTION,
    SYNC_BLOCKED_POLICY,
    SYNC_BLOCKED_SCHEMA,
)

ENV = "local"


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture(scope="module")
def server():
    root = Path(tempfile.mkdtemp(prefix="synmory-remote-client-test-"))
    port = _free_port()
    app, state = build_remote_app(root, host="127.0.0.1", port=port)
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, lifespan="on", log_level="error"
    )
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 30
    while not srv.started:
        if time.time() > deadline:
            raise RuntimeError("uvicorn did not start within 30s")
        time.sleep(0.02)
    base = f"http://127.0.0.1:{port}"
    try:
        yield types.SimpleNamespace(base=base, state=state, root=root, port=port)
    finally:
        srv.should_exit = True
        thread.join(timeout=10)
        state.close()


def _make_service(
    tmp: Path, agent_id: str, base: str, *, schema_version: str | None = None
) -> MemoryService:
    root = tmp / f"client-{agent_id}"
    root.mkdir(parents=True, exist_ok=True)
    client = RemoteClient(
        root,
        agent_id=agent_id,
        endpoint=base,
        environment_id=ENV,
        schema_version=schema_version,
    )
    core = open_core(root / "data")
    outbox = Outbox(root / "sync" / "outbox.db", agent_id)
    service = MemoryService(core, outbox, remote=client)
    service.start()
    return service


def _enqueue_retain(service: MemoryService, agent_id: str, payload: dict, **kw):
    return service.queue_write(
        "memory_retain",
        payload={"record_type": "semantic", "payload": payload},
        agent_id=agent_id,
        environment_id=ENV,
        **kw,
    )


# --- fault 1: endpoint down -> OFFLINE_QUEUING -> ONLINE_READY ---------------


def test_endpoint_down_then_online(tmp_path: Path, server) -> None:
    base = f"http://127.0.0.1:1"  # nothing listens here
    service = _make_service(tmp_path, "agent-offline", base)
    assert service.state == OFFLINE_QUEUING
    assert service.ready is False
    history_states = [h["state"] for h in service.history]
    assert history_states[-1] == OFFLINE_QUEUING

    # Writes persist locally while offline.
    _enqueue_retain(service, "agent-offline", {"text": "offline-1"})
    _enqueue_retain(service, "agent-offline", {"text": "offline-2"})
    stats = service.outbox.stats()
    assert stats["pending_count"] == 2

    # Now point the same service at the live endpoint and recover.
    service.remote.endpoint = server.base
    result = service.sync_remote()
    assert result["ok"] is True
    assert service.state == ONLINE_READY
    assert result["acked"] == 2

    # The outbox drained and the server durably applied both records.
    assert service.outbox.stats()["pending_count"] == 0
    stream = server.state.engine.changes_since(limit=100)
    texts = [
        e.get("record_summary", {}).get("payload_hash")
        for e in stream["events"]
        if e.get("record_id")
    ]
    assert stream["count"] >= 2

    # Delta fetch persisted the watermark: a second sync fetches nothing new.
    sync_state = service.remote._load_json("sync_state.json")
    assert sync_state.get("cursor")
    assert sync_state.get("server_checkpoint", {}).get("seq", 0) >= 1
    again = service.sync_remote()
    assert again["state"] == ONLINE_READY
    assert again["fetched_events"] == 0
    assert again["acked"] == 0


# --- fault 2: bad token -> SYNC_BLOCKED_AUTH ---------------------------------


def test_bad_token_sync_blocked_auth(tmp_path: Path, server) -> None:
    service = _make_service(tmp_path, "agent-badtok", server.base)
    # start() already authenticated (fresh client, full flow). Force a bad
    # token: wipe the stored token and re-seed a fake one that the server
    # cannot verify, so the next cycle authenticates with garbage.
    client = service.remote
    client._save_json(
        "tokens.json",
        {
            "access_token": "forged-token",
            "refresh_token": "forged-refresh",
            "expires_at": time.time() + 3600,
            "token_type": "Bearer",
            "scope": client.scope,
        },
    )
    result = service.sync_remote()
    assert result["ok"] is False
    assert service.state == SYNC_BLOCKED_AUTH

    # Recovery: clearing the forged tokens lets the client re-run the full
    # authorization-code flow (loopback owner approval) and return online.
    client._save_json("tokens.json", {})
    result2 = service.sync_remote()
    assert result2["ok"] is True
    assert service.state == ONLINE_READY


# --- fault 3: revoked client -> SYNC_BLOCKED_AUTH -----------------------------


def test_revoked_client_sync_blocked_auth(tmp_path: Path, server) -> None:
    service = _make_service(tmp_path, "agent-revoked", server.base)
    assert service.state == ONLINE_READY
    client = service.remote
    reg = client._load_json("registration.json")
    # Owner revokes the client server-side.
    revoked = server.state.registry.disable_client(reg["client_id"])
    assert revoked is True
    # Force the access token to be expired so the next cycle must refresh.
    tokens = client._load_json("tokens.json")
    tokens["expires_at"] = time.time() - 10
    client._save_json("tokens.json", tokens)
    result = service.sync_remote()
    assert result["ok"] is False
    assert service.state == SYNC_BLOCKED_AUTH
    assert "token" in result["error"].lower() or "grant" in result["error"].lower()


# --- fault 4: schema mismatch -> SYNC_BLOCKED_SCHEMA --------------------------


def test_schema_mismatch_sync_blocked_schema(tmp_path: Path, server) -> None:
    service = _make_service(
        tmp_path, "agent-badschema", server.base, schema_version="0.0.0-wrong"
    )
    assert service.state == SYNC_BLOCKED_SCHEMA
    detail = service.history[-1]["detail"]
    assert "schema_version mismatch" in detail


# --- fault 5: concurrent revise -> SYNC_BLOCKED_CONFLICT ----------------------


def test_conflict_sync_blocked_conflict(tmp_path: Path, server) -> None:
    agent_a, agent_b = "agent-conf-a", "agent-conf-b"
    svc_a = _make_service(tmp_path / "a", agent_a, server.base)
    svc_b = _make_service(tmp_path / "b", agent_b, server.base)
    assert svc_a.state == ONLINE_READY
    assert svc_b.state == ONLINE_READY

    # A retains a record.
    _enqueue_retain(svc_a, agent_a, {"text": "v"})
    result = svc_a.sync_remote()
    record_id = result["results"][0]["record_id"]
    assert record_id

    # Both clients queue a revise from the same base revision.
    for svc, agent in ((svc_a, agent_a), (svc_b, agent_b)):
        svc.queue_write(
            "memory_revise",
            target_record_id=record_id,
            base_revision=1,
            payload={"patch": {"value": agent}, "reason": "concurrent edit"},
            agent_id=agent,
            environment_id=ENV,
        )

    # A goes first and wins; B's push hits a conflict record.
    win = svc_a.sync_remote()
    assert win["state"] == ONLINE_READY
    assert win["acked"] == 1

    lose = svc_b.sync_remote()
    assert lose["state"] == SYNC_BLOCKED_CONFLICT
    assert lose["acked"] == 1  # the conflict record IS durably acked
    assert lose["conflicts"] and lose["conflicts"][0]["status"] == "conflict"

    # Never last-write-wins: the record keeps A's value at revision 2.
    current = server.state.engine.core.store.get_record(
        server.state.engine.core.store.current_id(record_id) or record_id
    )
    assert current["payload"]["value"] == agent_a
    assert current["revision"]["number"] == 2

    # B's outbox is empty (acked) — the op was preserved as a conflict
    # record for reconciliation, not discarded.
    assert svc_b.outbox.stats()["pending_count"] == 0


# --- fault 6: agent-binding violation -> SYNC_BLOCKED_POLICY -------------------


def test_agent_binding_violation_sync_blocked_policy(tmp_path: Path, server) -> None:
    service = _make_service(tmp_path, "agent-policy", server.base)
    assert service.state == ONLINE_READY
    # Queue an op claiming a different agent identity than the registered
    # client_name — the server binding must reject it with 403.
    service.queue_write(
        "memory_retain",
        payload={"record_type": "semantic", "payload": {"text": "intrusion"}},
        agent_id="agent-intruder",
        environment_id=ENV,
    )
    result = service.sync_remote()
    assert result["ok"] is False
    assert service.state == SYNC_BLOCKED_POLICY
    # The rejected op is retained locally, never discarded silently.
    assert service.outbox.stats()["pending_count"] == 1


# --- refresh rotation ------------------------------------------------------------


def test_refresh_rotation_on_expiry(tmp_path: Path, server) -> None:
    service = _make_service(tmp_path, "agent-rotate", server.base)
    assert service.state == ONLINE_READY
    client = service.remote
    first_token = client._load_json("tokens.json")["access_token"]
    # Expire the access token in place; the next cycle must rotate via the
    # refresh grant and keep the session working.
    tokens = client._load_json("tokens.json")
    tokens["expires_at"] = time.time() - 10
    client._save_json("tokens.json", tokens)
    _enqueue_retain(service, "agent-rotate", {"text": "post-rotation"})
    result = service.sync_remote()
    assert result["ok"] is True
    assert result["acked"] == 1
    new_tokens = client._load_json("tokens.json")
    assert new_tokens["access_token"] != first_token
    assert new_tokens["refresh_token"] != tokens.get("refresh_token")


# --- classify_summary -------------------------------------------------------------


def test_classify_summary_states() -> None:
    state, _ = classify_summary(
        {"acked": 2, "conflicts": [], "errors": [], "fetched_events": 1}
    )
    assert state == ONLINE_READY

    state, _ = classify_summary(
        {"acked": 0, "conflicts": [{"op_id": "x", "status": "conflict"}], "errors": []}
    )
    assert state == SYNC_BLOCKED_CONFLICT

    state, _ = classify_summary(
        {"acked": 0, "conflicts": [], "errors": [{"code": "authorization_denied"}]}
    )
    assert state == SYNC_BLOCKED_POLICY

    state, _ = classify_summary(
        {"acked": 0, "conflicts": [], "errors": [{"code": "schema_error"}]}
    )
    assert state == SYNC_BLOCKED_SCHEMA

    state, _ = classify_summary(
        {"acked": 0, "conflicts": [], "errors": [{"code": "sync_chain_error"}]}
    )
    assert state == SYNC_BLOCKED_LOCAL_CORRUPTION

    state, _ = classify_summary(
        {"acked": 0, "conflicts": [], "errors": [{"code": "not_found"}]}
    )
    assert state == ONLINE_DEGRADED
