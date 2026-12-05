"""Remote service integration tests (spec §13.7, §12.4–12.7; CM-29, CM-37).

Drives the full remote app under a real uvicorn server on an ephemeral
loopback port and exercises, over actual HTTP:

* the public readiness probe and OAuth metadata endpoints;
* OAuth 2.1 dynamic registration + authorization-code/PKCE + token exchange;
* the protected Streamable HTTP MCP endpoint (401/403 without a valid
  ``memory.read`` token);
* per-token least-privilege actors (a read-only token cannot retain);
* the ``/api/sync/*`` outbox upload + change-stream surface (``sync.write`` /
  ``sync.read``) including the client->agent binding enforcement;
* the ``/api/admin/*`` owner surface (``memory.admin``) including revocation.

The OAuth authorization step is loopback-only in Phase 2, so the test's
``/authorize`` call *is* the owner approval (same trust model as the real
deployment; LAN exposure is owner-gated and out of scope).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import socket
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
import uvicorn

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from synmory.remote.app import ENVIRONMENT_ID, build_remote_app
from synmory.remote.oauth import DEFAULT_SCOPES
from test_sync import build_ops, retain_spec

REDIRECT = "http://127.0.0.1:18642/callback"
DEFAULT_SCOPE_STR = " ".join(DEFAULT_SCOPES)

MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


# --- fixtures ---------------------------------------------------------------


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

    def token_for(self, http: httpx2.Client, name: str, scope: str) -> dict:
        """Register a client and run the full authorization-code flow."""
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
                "resource": self.resource,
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
                "resource": self.resource,
            },
        )
        assert token.status_code == 200, token.text
        return {**token.json(), "client_id": client["client_id"]}


@pytest.fixture(scope="module")
def remote():
    root = Path(tempfile.mkdtemp(prefix="synmory-remote-test-"))
    port = _free_port()
    host = "127.0.0.1"
    app, state = build_remote_app(root, host=host, port=port)
    config = uvicorn.Config(
        app, host=host, port=port, lifespan="on", log_level="error"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 30
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("uvicorn did not start within 30s")
        time.sleep(0.02)
    base = f"http://{host}:{port}"
    try:
        yield _Remote(base=base, state=state, root=root, port=port)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        state.close()


@pytest.fixture(scope="module")
def http():
    client = httpx2.Client(timeout=30.0)
    try:
        yield client
    finally:
        client.close()


# --- helpers ----------------------------------------------------------------


def _mcp_init_body() -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "0.0.0"},
        },
    }


def _tool_payload(result) -> dict:
    """Extract the JSON payload from a MCP call_tool result."""
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    for item in result.content:
        if getattr(item, "type", None) == "text":
            return json.loads(item.text)
    raise AssertionError(f"no content in tool result: {result!r}")


@asynccontextmanager
async def _mcp_session(base: str, token: str):
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}
    ) as client:
        async with streamable_http_client(
            f"{base}/mcp", http_client=client
        ) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


# --- public surface ---------------------------------------------------------


def test_health_is_public(http: httpx2.Client, remote: _Remote) -> None:
    resp = http.get(f"{remote.base}/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["ready"] is True
    assert body["health"]["service"] == "synmory"


def test_authorization_server_metadata(http: httpx2.Client, remote: _Remote) -> None:
    resp = http.get(f"{remote.base}/.well-known/oauth-authorization-server")
    assert resp.status_code == 200
    body = resp.json()
    # SDK serializes the issuer with a trailing slash (RFC 8414 form).
    assert body["issuer"].rstrip("/") == remote.base
    assert body["token_endpoint"].endswith("/token")
    assert body["registration_endpoint"].endswith("/register")
    assert "memory.read" in body["scopes_supported"]
    assert "memory.admin" in body["scopes_supported"]


def test_protected_resource_metadata(http: httpx2.Client, remote: _Remote) -> None:
    resp = http.get(f"{remote.base}/.well-known/oauth-protected-resource")
    assert resp.status_code == 200
    body = resp.json()
    assert body["resource"].rstrip("/") == remote.base
    assert body["authorization_servers"][0].rstrip("/") == remote.base


# --- /mcp protection --------------------------------------------------------


def test_mcp_rejects_missing_token(http: httpx2.Client, remote: _Remote) -> None:
    resp = http.post(
        f"{remote.base}/mcp", json=_mcp_init_body(), headers=MCP_HEADERS
    )
    assert resp.status_code == 401


def test_mcp_rejects_bad_token(http: httpx2.Client, remote: _Remote) -> None:
    resp = http.post(
        f"{remote.base}/mcp",
        json=_mcp_init_body(),
        headers={**MCP_HEADERS, "Authorization": "Bearer not-a-real-token"},
    )
    assert resp.status_code == 401


def test_mcp_rejects_sync_only_token(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-sync", "sync.write")
    resp = http.post(
        f"{remote.base}/mcp",
        json=_mcp_init_body(),
        headers={
            **MCP_HEADERS,
            "Authorization": f"Bearer {tokens['access_token']}",
        },
    )
    assert resp.status_code == 403


# --- authenticated MCP ------------------------------------------------------


def test_mcp_authenticated_flow(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-mcp", DEFAULT_SCOPE_STR)
    token = tokens["access_token"]

    async def _run() -> dict:
        async with _mcp_session(remote.base, token) as session:
            retained = await session.call_tool(
                "memory_retain",
                {
                    "record_type": "semantic",
                    "payload": {"text": "remote flow note"},
                    "namespace_id": "shared",
                },
            )
            record_id = _tool_payload(retained)["id"]
            fetched = await session.call_tool(
                "memory_get", {"id_or_handle": record_id}
            )
            status = await session.call_tool("memory_status", {})
            return {
                "retained": _tool_payload(retained),
                "fetched": _tool_payload(fetched),
                "status": _tool_payload(status),
            }

    out = asyncio.run(_run())
    assert out["retained"]["ok"] is True
    assert out["fetched"]["ok"] is True
    # The actor identity is the agent bound at registration (token subject).
    ident = out["status"]["identity"]
    assert ident["actor_id"] == "agent-mcp"
    assert ident["kind"] == "agent"
    assert "agent-mcp" in ident["namespaces"]


def test_read_only_token_cannot_retain(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-readonly", "memory.read")
    token = tokens["access_token"]

    async def _run() -> dict:
        async with _mcp_session(remote.base, token) as session:
            result = await session.call_tool(
                "memory_retain",
                {
                    "record_type": "semantic",
                    "payload": {"text": "should fail"},
                    "namespace_id": "shared",
                },
            )
            return _tool_payload(result)

    payload = asyncio.run(_run())
    assert payload["ok"] is False
    assert payload["error"]["code"] == "authorization_denied"


# --- /api/sync --------------------------------------------------------------


def test_sync_push_requires_auth(http: httpx2.Client, remote: _Remote) -> None:
    resp = http.post(f"{remote.base}/api/sync/push", json={"ops": []})
    assert resp.status_code == 401


def test_sync_push_requires_scope(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-read", "memory.read")
    resp = http.post(
        f"{remote.base}/api/sync/push",
        json={"ops": []},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 403
    assert resp.json()["error"] == "insufficient_scope"


def test_sync_push_flow(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-push", "sync.write sync.read")
    client_id = tokens["client_id"]
    ops = build_ops(
        client_id,
        [retain_spec({"text": "sync push"}, agent_id="agent-push")],
        env_id=ENVIRONMENT_ID,
    )
    resp = http.post(
        f"{remote.base}/api/sync/push",
        json={"ops": ops},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["results"][0]["status"] == "applied"
    record_id = body["results"][0]["record_id"]
    assert record_id

    # Idempotent replay returns the same record (status "duplicate").
    resp2 = http.post(
        f"{remote.base}/api/sync/push",
        json={"ops": ops},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["results"][0]["status"] == "duplicate"
    assert body2["results"][0]["original_status"] == "applied"
    assert body2["results"][0]["record_id"] == record_id

    # The record is visible in the change stream.
    resp3 = http.get(
        f"{remote.base}/api/sync/changes",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp3.status_code == 200
    stream = resp3.json()
    assert stream["count"] >= 1
    summaries = [
        e.get("record_summary")
        for e in stream["events"]
        if e.get("record_id") == record_id
    ]
    assert any(s and s["id"] == record_id for s in summaries)


def test_sync_push_enforces_agent_binding(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-bound", "sync.write")
    # An op whose agent_id differs from the registered agent is rejected.
    bad_ops = build_ops(
        tokens["client_id"],
        [retain_spec({"text": "impersonation"})],
        env_id=ENVIRONMENT_ID,
    )
    for op in bad_ops:
        op["agent_id"] = "agent-elsewhere"
    resp = http.post(
        f"{remote.base}/api/sync/push",
        json={"ops": bad_ops},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 403
    assert "agent_id" in resp.json()["error"]


def test_sync_push_enforces_client_id_allowlist(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-chain", "sync.write")
    # An op whose client_id is neither the OAuth client id nor the bound
    # agent identity would poison another installation's sequence chain.
    bad_ops = build_ops(
        "someone-else-installation",
        [retain_spec({"text": "chain poisoning"}, agent_id="agent-chain")],
        env_id=ENVIRONMENT_ID,
    )
    resp = http.post(
        f"{remote.base}/api/sync/push",
        json={"ops": bad_ops},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 403
    assert "client_id" in resp.json()["error"]

    # The agent-identity client_id is the accepted alternative key.
    good_ops = build_ops(
        "agent-chain",
        [retain_spec({"text": "chain ok"}, agent_id="agent-chain")],
        env_id=ENVIRONMENT_ID,
    )
    resp2 = http.post(
        f"{remote.base}/api/sync/push",
        json={"ops": good_ops},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp2.status_code == 200, resp2.text
    assert resp2.json()["results"][0]["status"] == "applied"


def test_sync_changes_and_status(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-stream", "sync.read")
    resp = http.get(
        f"{remote.base}/api/sync/status",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 200
    status = resp.json()
    assert status["environment_id"] == ENVIRONMENT_ID
    assert "ledger" in status

    resp2 = http.get(
        f"{remote.base}/api/sync/changes",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp2.status_code == 200
    stream = resp2.json()
    assert "cursor" in stream
    assert "batch_checksum" in stream
    assert stream["count"] >= 1


# --- /api/admin -------------------------------------------------------------


def test_admin_requires_scope(http: httpx2.Client, remote: _Remote) -> None:
    tokens = remote.token_for(http, "agent-nonadmin", "memory.read")
    for path in ("/api/admin/clients", "/api/admin/diagnostics"):
        resp = http.get(
            f"{remote.base}{path}",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        assert resp.status_code == 403, path
        assert resp.json()["error"] == "insufficient_scope"


def test_admin_unauthenticated(http: httpx2.Client, remote: _Remote) -> None:
    resp = http.get(f"{remote.base}/api/admin/clients")
    assert resp.status_code == 401


def test_admin_lists_and_revokes_client(
    http: httpx2.Client, remote: _Remote
) -> None:
    admin = remote.token_for(http, "agent-admin", "memory.admin")
    headers = {"Authorization": f"Bearer {admin['access_token']}"}

    resp = http.get(f"{remote.base}/api/admin/clients", headers=headers)
    assert resp.status_code == 200
    clients = resp.json()["clients"]
    assert clients, "expected at least the admin client"
    admin_row = next(
        c for c in clients if c["client_id"] == admin["client_id"]
    )
    assert admin_row["agent_id"] == "agent-admin"

    diagnostics = http.get(f"{remote.base}/api/admin/diagnostics", headers=headers)
    assert diagnostics.status_code == 200
    assert "registry" in diagnostics.json()

    # Revoke the admin client; its identity disappears from the registry.
    revoke = http.post(
        f"{remote.base}/api/admin/clients/{admin['client_id']}/revoke",
        headers=headers,
    )
    assert revoke.status_code == 200
    assert revoke.json()["revoked"] is True

    # Revoking a client deletes its access tokens, so the admin's own token
    # is immediately invalid (revocation kills credentials, not just families).
    still = http.get(
        f"{remote.base}/api/admin/clients",
        headers=headers,
    )
    assert still.status_code == 401, "revoked client's token must be dead"
