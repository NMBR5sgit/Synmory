"""OAuth 2.1 tests (spec §13.7, Phase 2 section P2-2).

Covers: RFC 7591 registration with agent binding, authorization-code + PKCE
flow, single-use codes, refresh rotation with reuse detection, scope
restrictions, expiry, RFC 7009 revocation, cross-client isolation, and
credential tamper detection.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlparse

import pytest
from pydantic import AnyHttpUrl
from starlette.applications import Starlette
from starlette.testclient import TestClient

from mcp.server.auth.provider import OAuthClientInformationFull
from mcp.server.auth.routes import create_auth_routes
from mcp.server.auth.settings import (
    ClientRegistrationOptions,
    RevocationOptions,
)

from synmory.remote.oauth import (
    DEFAULT_SCOPES,
    RESOURCE_IDENTIFIER,
    SynmoryOAuthProvider,
)
from synmory.remote.registry import RemoteRegistry

ISSUER = "http://127.0.0.1:9999"
REDIRECT = "http://127.0.0.1:8642/callback"
VALID_SCOPES = list(DEFAULT_SCOPES)


@pytest.fixture()
def registry(tmp_path) -> RemoteRegistry:
    instance = RemoteRegistry(tmp_path / "sync" / "remote.db")
    try:
        yield instance
    finally:
        instance.close()


@pytest.fixture()
def provider(registry: RemoteRegistry) -> SynmoryOAuthProvider:
    return SynmoryOAuthProvider(registry)


@pytest.fixture()
def auth_client(provider: SynmoryOAuthProvider) -> TestClient:
    routes = create_auth_routes(
        provider,
        issuer_url=AnyHttpUrl(ISSUER),
        client_registration_options=ClientRegistrationOptions(
            enabled=True,
            valid_scopes=VALID_SCOPES,
            default_scopes=VALID_SCOPES,
        ),
        revocation_options=RevocationOptions(enabled=True),
    )
    app = Starlette(routes=routes)
    return TestClient(app)


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(32)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def register_client(
    auth_client: TestClient, name: str = "agent-x", **kw
) -> dict:
    body = {
        "client_name": name,
        "redirect_uris": [REDIRECT],
        "grant_types": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_method": "client_secret_post",
        "scope": " ".join(VALID_SCOPES),
        **kw,
    }
    resp = auth_client.post("/register", json=body)
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


def authorize_code(
    auth_client: TestClient,
    client: dict,
    challenge: str,
    state: str | None = None,
    scope: str | None = None,
) -> tuple[str, str | None]:
    params = {
        "client_id": client["client_id"],
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "scope": scope or " ".join(VALID_SCOPES),
        "resource": RESOURCE_IDENTIFIER,
    }
    if state is not None:
        params["state"] = state
    resp = auth_client.get(
        "/authorize", params=params, follow_redirects=False
    )
    assert resp.status_code == 302, resp.text
    parsed = urlparse(resp.headers["location"])
    assert parsed.path == "/callback"
    query = parse_qs(parsed.query)
    return query["code"][0], query.get("state", [None])[0]


def exchange_code(
    auth_client: TestClient, client: dict, code: str, verifier: str
) -> dict:
    resp = auth_client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "resource": RESOURCE_IDENTIFIER,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# --- registration -------------------------------------------------------------

def test_register_requires_client_name(auth_client: TestClient) -> None:
    resp = auth_client.post(
        "/register",
        json={
            "redirect_uris": [REDIRECT],
            "grant_types": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_method": "client_secret_post",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_client_metadata"


def test_register_binds_agent_identity(
    auth_client: TestClient, registry: RemoteRegistry, provider
) -> None:
    client = register_client(auth_client, name="agent-alpha")
    assert client["client_name"] == "agent-alpha"
    assert client["client_secret"]
    assert registry.agent_for_client(client["client_id"]) == "agent-alpha"

    loaded = asyncio.run(provider.get_client(client["client_id"]))
    assert loaded is not None
    assert loaded.client_name == "agent-alpha"
    assert loaded.client_secret == client["client_secret"]

    # Two registrations may share an agent identity (distinct installations).
    other = register_client(auth_client, name="agent-alpha")
    assert other["client_id"] != client["client_id"]
    assert registry.agent_for_client(other["client_id"]) == "agent-alpha"


def test_register_rejects_unknown_scope(auth_client: TestClient) -> None:
    resp = auth_client.post(
        "/register",
        json={
            "client_name": "agent-x",
            "redirect_uris": [REDIRECT],
            "grant_types": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_method": "client_secret_post",
            "scope": "memory.read bogus.scope",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_client_metadata"


def test_tampered_client_secret_is_rejected(
    auth_client: TestClient, registry: RemoteRegistry, provider
) -> None:
    client = register_client(auth_client, name="agent-x")
    registry._conn.execute(
        "UPDATE clients SET client_secret = 'tampered' WHERE client_id = ?",
        (client["client_id"],),
    )
    loaded = asyncio.run(provider.get_client(client["client_id"]))
    assert loaded is None  # plaintext no longer matches its stored hash


# --- authorization code + PKCE --------------------------------------------------

def test_authorization_code_flow_with_pkce(
    auth_client: TestClient, provider
) -> None:
    client = register_client(auth_client)
    verifier, challenge = pkce()
    code, state = authorize_code(auth_client, client, challenge, state="xyz")
    assert state == "xyz"

    tokens = exchange_code(auth_client, client, code, verifier)
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert tokens["token_type"] == "Bearer"
    assert tokens["expires_in"] > 0
    assert tokens["scope"] == " ".join(VALID_SCOPES)

    access = asyncio.run(provider.load_access_token(tokens["access_token"]))
    assert access is not None
    assert access.resource == RESOURCE_IDENTIFIER  # RFC 8707 audience binding
    assert set(access.scopes) == set(VALID_SCOPES)


def test_pkce_wrong_verifier_rejected(auth_client: TestClient) -> None:
    client = register_client(auth_client)
    verifier, challenge = pkce()
    code, _ = authorize_code(auth_client, client, challenge)
    resp = auth_client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": secrets.token_urlsafe(32),  # wrong verifier
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"


def test_authorization_code_is_single_use(auth_client: TestClient) -> None:
    client = register_client(auth_client)
    verifier, challenge = pkce()
    code, _ = authorize_code(auth_client, client, challenge)
    exchange_code(auth_client, client, code, verifier)
    resp = auth_client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"


def test_wrong_client_cannot_exchange_code(auth_client: TestClient) -> None:
    client_a = register_client(auth_client, name="agent-a")
    client_b = register_client(auth_client, name="agent-b")
    verifier, challenge = pkce()
    code, _ = authorize_code(auth_client, client_a, challenge)
    resp = auth_client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "client_id": client_b["client_id"],
            "client_secret": client_b["client_secret"],
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"


# --- refresh rotation and reuse detection --------------------------------------

def test_refresh_rotation_and_reuse_detection(auth_client: TestClient) -> None:
    client = register_client(auth_client)
    verifier, challenge = pkce()
    code, _ = authorize_code(auth_client, client, challenge)
    tokens = exchange_code(auth_client, client, code, verifier)
    old_refresh = tokens["refresh_token"]

    # Rotation: the old refresh token is consumed.
    resp = auth_client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": old_refresh,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        },
    )
    assert resp.status_code == 200, resp.text
    rotated = resp.json()
    assert rotated["refresh_token"] != old_refresh

    # Reusing the old refresh token is detected and revokes the family.
    resp = auth_client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": old_refresh,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"

    # The newest refresh token is revoked too (whole family).
    resp = auth_client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": rotated["refresh_token"],
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"


def test_refresh_cannot_gain_scope(auth_client: TestClient) -> None:
    client = register_client(
        auth_client, name="agent-x", scope="memory.read"
    )
    verifier, challenge = pkce()
    code, _ = authorize_code(auth_client, client, challenge, scope="memory.read")
    tokens = exchange_code(auth_client, client, code, verifier)
    resp = auth_client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "scope": "memory.write",
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_scope"


# --- expiry and revocation -------------------------------------------------------

def test_access_token_expiry(provider: SynmoryOAuthProvider) -> None:
    registry = provider.registry
    client = OAuthClientInformationFull(
        client_id="client-ttl",
        client_name="agent-ttl",
        client_secret="secret",
        redirect_uris=[AnyHttpUrl(REDIRECT)],
        grant_types=["authorization_code", "refresh_token"],
        scope=" ".join(VALID_SCOPES),
        token_endpoint_auth_method="client_secret_post",
    )
    registry.register_client(client)
    access, refresh = registry.issue_tokens(
        client_id="client-ttl",
        scopes=list(VALID_SCOPES),
        resource=RESOURCE_IDENTIFIER,
        access_ttl_seconds=1,
    )
    fresh = asyncio.run(provider.load_access_token(access))
    assert fresh is not None
    # issue_tokens truncates now() to int seconds, so a 1s TTL token can be
    # born up to 1s old; sleep past 2 full seconds to guarantee expiry.
    time.sleep(2.1)
    expired = asyncio.run(provider.load_access_token(access))
    assert expired is None


def test_revocation_revokes_family(auth_client: TestClient, provider) -> None:
    client = register_client(auth_client)
    verifier, challenge = pkce()
    code, _ = authorize_code(auth_client, client, challenge)
    tokens = exchange_code(auth_client, client, code, verifier)

    resp = auth_client.post(
        "/revoke",
        data={
            "token": tokens["refresh_token"],
            "token_type_hint": "refresh_token",
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        },
    )
    assert resp.status_code == 200

    access = asyncio.run(provider.load_access_token(tokens["access_token"]))
    assert access is None  # family revocation removed the access token
    refresh = asyncio.run(
        provider.load_refresh_token(
            OAuthClientInformationFull(
                client_id=client["client_id"],
                client_name="agent-x",
                client_secret=client["client_secret"],
                redirect_uris=[AnyHttpUrl(REDIRECT)],
            ),
            tokens["refresh_token"],
        )
    )
    assert refresh is None


def test_disable_client_revokes_everything(
    auth_client: TestClient, registry: RemoteRegistry, provider
) -> None:
    client = register_client(auth_client)
    verifier, challenge = pkce()
    code, _ = authorize_code(auth_client, client, challenge)
    tokens = exchange_code(auth_client, client, code, verifier)

    assert registry.disable_client(client["client_id"]) is True
    assert asyncio.run(provider.get_client(client["client_id"])) is None
    assert asyncio.run(provider.load_access_token(tokens["access_token"])) is None


# --- metadata ---------------------------------------------------------------------

def test_authorization_server_metadata(auth_client: TestClient) -> None:
    resp = auth_client.get("/.well-known/oauth-authorization-server")
    assert resp.status_code == 200
    body = resp.json()
    # The SDK serializes the issuer with a trailing slash (RFC 8414 form).
    assert body["issuer"].rstrip("/") == ISSUER
    assert body["token_endpoint"].endswith("/token")
    assert body["registration_endpoint"].endswith("/register")
    assert body["revocation_endpoint"].endswith("/revoke")
    assert "authorization_code" in body["grant_types_supported"]
