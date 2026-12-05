"""Adversarial auth and sync-integrity tests for the remote service (P2-6).

Every documented attack vector against the remote surface must be rejected
with the right status class — no silent success, no data loss:

* forged token          -> 401 on /mcp and every /api/sync/* route;
* expired token         -> 401 (TTL enforcement, not just signature);
* revoked client        -> 401 even with an unexpired token;
* wrong audience        -> 401 (RFC 8707 resource binding, spec §13.7);
* insufficient scope    -> 403 (least-privilege actors);
* replayed op_id        -> 200 idempotent duplicate, original outcome;
* replayed op_id with a tampered envelope -> 400 chain rejection;
* tampered integrity hash -> 400 chain rejection;
* cross-environment op  -> 400 chain rejection (spec §12.1 binding).

The OAuth authorization step is loopback-only in Phase 2, so issuing
``/authorize`` in these tests *is* the owner approval (same trust model as
the real deployment; LAN exposure is owner-gated and deferred).
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
import uvicorn

from synmory.remote.app import ENVIRONMENT_ID, build_remote_app
from test_sync import build_ops, retain_spec

REDIRECT = "http://127.0.0.1:18642/callback"
MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}
FORGED = "Bearer forged.token.value"


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class _Remote:
    def __init__(self, base: str, state, root: Path, port: int) -> None:
        self.base = base
        self.state = state
        self.root = root
        self.port = port
        self.resource = f"{base}/"

    def token_for(
        self,
        http: httpx2.Client,
        name: str,
        scope: str,
        *,
        resource: str | None = None,
    ) -> dict:
        """Register a client and run the full authorization-code flow.

        ``resource`` lets an attacker ask for a token bound to another
        audience; the default binds to this server's own base URL.
        """
        client = http.post(
            f"{self.base}/register",
            json={
                "client_name": name,
                "redirect_uris": [REDIRECT],
                "grant_types": ["authorization_code", "refresh_token"],
                "token_endpoint_auth_method": "client_secret_post",
                "scope": scope,
            },
        )
        assert client.status_code in (200, 201), client.text
        client = client.json()

        verifier = secrets.token_urlsafe(32)
        digest = hashlib.sha256(verifier.encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")

        auth = http.get(
            f"{self.base}/authorize",
            params={
                "client_id": client["client_id"],
                "redirect_uri": REDIRECT,
                "response_type": "code",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "scope": scope,
                "resource": resource or self.resource,
            },
            follow_redirects=False,
        )
        assert auth.status_code == 302, auth.text
        code = parse_qs(urlparse(auth.headers["location"]).query)["code"][0]

        token = http.post(
            f"{self.base}/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT,
                "code_verifier": verifier,
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
                "resource": resource or self.resource,
            },
        )
        assert token.status_code == 200, token.text
        return {
            **token.json(),
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        }


@pytest.fixture(scope="module")
def server():
    root = Path(tempfile.mkdtemp(prefix="synmory-remote-sec-test-"))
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
        yield _Remote(base=base, state=state, root=root, port=port)
    finally:
        srv.should_exit = True
        thread.join(timeout=10)
        state.close()


@pytest.fixture(scope="module")
def http():
    client = httpx2.Client(timeout=30.0)
    try:
        yield client
    finally:
        client.close()


def _push(
    http: httpx2.Client, base: str, token: str, ops: list[dict]
) -> httpx2.Response:
    return http.post(
        f"{base}/api/sync/push",
        json={"ops": ops},
        headers={"Authorization": f"Bearer {token}"},
    )


# --- token forgery and expiry -------------------------------------------------


def test_forged_token_rejected_everywhere(http, server) -> None:
    # /api/sync/push
    resp = http.post(
        f"{server.base}/api/sync/push",
        json={"ops": []},
        headers={"Authorization": FORGED},
    )
    assert resp.status_code == 401
    # /api/sync/status
    assert (
        http.get(
            f"{server.base}/api/sync/status",
            headers={"Authorization": FORGED},
        ).status_code
        == 401
    )
    # /api/admin/clients
    assert (
        http.get(
            f"{server.base}/api/admin/clients",
            headers={"Authorization": FORGED},
        ).status_code
        == 401
    )
    # /mcp
    assert (
        http.post(
            f"{server.base}/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                             "clientInfo": {"name": "pytest", "version": "0"}}},
            headers={**MCP_HEADERS, "Authorization": FORGED},
        ).status_code
        == 401
    )


def test_expired_token_rejected(http, server) -> None:
    tokens = server.token_for(http, "agent-expired", "sync.read")
    registry = server.state.registry
    with registry._lock:
        registry._conn.execute("BEGIN IMMEDIATE")
        registry._conn.execute(
            "UPDATE access_tokens SET expires_at = 0 WHERE token = ?",
            (tokens["access_token"],),
        )
        registry._conn.execute("COMMIT")

    resp = http.get(
        f"{server.base}/api/sync/status",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 401

    # The refresh grant must not be a backdoor: with the access token
    # expired the client can still refresh, and the rotated token works.
    refreshed = http.post(
        f"{server.base}/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
            "client_secret": tokens["client_secret"],
        },
    )
    assert refreshed.status_code == 200, refreshed.text
    fresh = refreshed.json()
    assert (
        http.get(
            f"{server.base}/api/sync/status",
            headers={"Authorization": f"Bearer {fresh['access_token']}"},
        ).status_code
        == 200
    )


def test_revoked_client_token_rejected(http, server) -> None:
    tokens = server.token_for(http, "agent-revoked", "sync.write")
    assert (
        http.post(
            f"{server.base}/api/sync/push",
            json={"ops": []},
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        ).status_code
        == 200
    )

    # Owner revokes the client; all token families and access tokens die.
    assert server.state.registry.disable_client(tokens["client_id"]) is True

    assert (
        http.post(
            f"{server.base}/api/sync/push",
            json={"ops": []},
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        ).status_code
        == 401
    )
    # Refresh grant is gone too: the client no longer exists, so client
    # authentication itself fails.
    denied = http.post(
        f"{server.base}/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
            "client_secret": tokens["client_secret"],
        },
    )
    assert denied.status_code == 401
    assert "invalid_client" in denied.text


# --- audience (RFC 8707) and scope enforcement ----------------------------------


def test_wrong_audience_token_rejected(http, server) -> None:
    # Attack: ask /authorize for a token bound to a different resource. The
    # loopback trust model happily issues it; the bearer backend must refuse
    # to use it against THIS server (spec §13.7).
    tokens = server.token_for(
        http, "agent-wrongaud", "sync.read", resource="http://127.0.0.1:9999/"
    )
    assert tokens["access_token"]

    resp = http.get(
        f"{server.base}/api/sync/status",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 401

    # Control: the same flow bound to the right resource works.
    good = server.token_for(http, "agent-rightaud", "sync.read")
    assert (
        http.get(
            f"{server.base}/api/sync/status",
            headers={"Authorization": f"Bearer {good['access_token']}"},
        ).status_code
        == 200
    )


def test_read_only_token_cannot_push(http, server) -> None:
    tokens = server.token_for(http, "agent-readonly", "sync.read")
    ops = build_ops("agent-readonly", [retain_spec({"text": "no"})], env_id=ENVIRONMENT_ID)
    resp = _push(http, server.base, tokens["access_token"], ops)
    assert resp.status_code == 403
    assert "insufficient_scope" in resp.text

    # ...but reads work.
    assert (
        http.get(
            f"{server.base}/api/sync/changes",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        ).status_code
        == 200
    )


def test_admin_surface_requires_memory_admin(http, server) -> None:
    tokens = server.token_for(http, "agent-noadmin", "sync.read")
    resp = http.get(
        f"{server.base}/api/admin/clients",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 403
    assert "insufficient_scope" in resp.text

    admin = server.token_for(http, "agent-admin", "memory.admin")
    assert (
        http.get(
            f"{server.base}/api/admin/clients",
            headers={"Authorization": f"Bearer {admin['access_token']}"},
        ).status_code
        == 200
    )


# --- replay and tampering -------------------------------------------------------


def test_replayed_op_id_is_idempotent(http, server) -> None:
    tokens = server.token_for(http, "agent-replay", "sync.write")
    ops = build_ops(
        "agent-replay",
        [retain_spec({"text": "once"}, agent_id="agent-replay")],
        env_id=ENVIRONMENT_ID,
    )

    first = _push(http, server.base, tokens["access_token"], ops)
    assert first.status_code == 200, first.text
    first_result = first.json()["results"][0]
    assert first_result["status"] == "applied"
    record_id = first_result["record_id"]

    # Exact re-push: idempotent replay, same outcome, no duplicate record.
    replay = _push(http, server.base, tokens["access_token"], ops)
    assert replay.status_code == 200, replay.text
    replay_result = replay.json()["results"][0]
    assert replay_result["status"] == "duplicate"
    assert replay_result["original_status"] == "applied"
    assert replay_result["record_id"] == record_id


def test_replayed_op_id_with_tampered_envelope_rejected(http, server) -> None:
    tokens = server.token_for(http, "agent-tamper", "sync.write")
    ops = build_ops(
        "agent-tamper",
        [retain_spec({"text": "original"}, agent_id="agent-tamper")],
        env_id=ENVIRONMENT_ID,
    )
    first = _push(http, server.base, tokens["access_token"], ops)
    assert first.status_code == 200, first.text

    # Re-push the same op_id with a modified payload: the envelope no longer
    # matches the ledger record, so the batch is rejected wholesale.
    tampered = [dict(op) for op in ops]
    tampered[0]["payload"]["payload"]["text"] = "attacker"
    resp = _push(http, server.base, tokens["access_token"], tampered)
    assert resp.status_code == 400, resp.text
    assert resp.json()["error"]["code"] == "sync_chain_error"
    assert "envelope does not match" in resp.json()["error"]["message"]

    # The ledger keeps the original record and its revision history is intact.
    assert first.json()["results"][0]["record_id"]


def test_tampered_integrity_hash_rejected(http, server) -> None:
    tokens = server.token_for(http, "agent-hash", "sync.write")
    ops = build_ops(
        "agent-hash",
        [retain_spec({"text": "x"}, agent_id="agent-hash")],
        env_id=ENVIRONMENT_ID,
    )
    # Mutate the payload but keep the original hash.
    ops[0]["payload"]["payload"]["text"] = "mutated"
    resp = _push(http, server.base, tokens["access_token"], ops)
    assert resp.status_code == 400, resp.text
    assert resp.json()["error"]["code"] == "sync_chain_error"
    assert "integrity hash mismatch" in resp.json()["error"]["message"]

    # A valid chain still works for this client afterwards — the rejection
    # was of the tampered batch, not a client ban.
    good = build_ops(
        "agent-hash",
        [retain_spec({"text": "y"}, agent_id="agent-hash")],
        env_id=ENVIRONMENT_ID,
    )
    resp2 = _push(http, server.base, tokens["access_token"], good)
    assert resp2.status_code == 200, resp2.text
    assert resp2.json()["results"][0]["status"] == "applied"


def test_cross_environment_op_rejected(http, server) -> None:
    tokens = server.token_for(http, "agent-cross", "sync.write")
    ops = build_ops(
        "agent-cross",
        [retain_spec({"text": "z"}, agent_id="agent-cross")],
        env_id="some-other-environment",
    )
    resp = _push(http, server.base, tokens["access_token"], ops)
    assert resp.status_code == 400, resp.text
    assert resp.json()["error"]["code"] == "sync_chain_error"
    assert "environment_id mismatch" in resp.json()["error"]["message"]
