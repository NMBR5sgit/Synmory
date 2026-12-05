"""Remote service app: Streamable HTTP MCP + sync/admin HTTP API (CM-29, CM-37).

Wires the Phase 2 remote surface onto the canonical core using the MCP SDK's
native OAuth 2.1 authorization:

* ``/mcp``            -- Streamable HTTP MCP endpoint, protected by the SDK's
                         ``RequireAuthMiddleware`` (requires ``memory.read``);
* ``/api/sync/*``     -- outbox upload and change-stream endpoints for remote
                         agent clients (``sync.write`` / ``sync.read``);
* ``/api/admin/*``    -- owner surface for client and service administration
                         (``memory.admin``);
* ``/api/health``     -- public readiness probe.

OAuth authorization-code + PKCE flows are served by the SDK's auth routes
backed by :class:`~synmory.remote.oauth.SynmoryOAuthProvider`. A client's
logical agent identity is bound at RFC 7591 registration (``client_name``)
and enforced on every sync push. Least-privilege actors are derived from
token scopes (see :mod:`synmory.remote.scopes`).

The service binds loopback by default. LAN/VPN exposure is owner-gated
(OWNER_AUTHORIZATION.md item 4) and out of scope for Phase 2.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.settings import (
    AuthSettings,
    ClientRegistrationOptions,
    RevocationOptions,
)

from ..core import MemoryCore
from ..errors import SynmoryError
from ..mcp_server import build_server
from ..service import MemoryService
from ..sync import SyncEngine, SyncLedger
from .oauth import DEFAULT_SCOPES, SynmoryOAuthProvider
from .openapi import OPENAPI
from .registry import RemoteRegistry
from .scopes import REMOTE_SCOPES

MCP_SCOPE = "memory.read"
SYNC_WRITE_SCOPE = "sync.write"
SYNC_READ_SCOPE = "sync.read"
ADMIN_SCOPE = "memory.admin"

ENVIRONMENT_ID = "local"


@dataclass
class RemoteServiceState:
    """Resources opened by ``build_remote_app``, closed in LIFO order."""

    service: MemoryService
    registry: RemoteRegistry
    engine: SyncEngine
    base_url: str
    _closed: bool = field(default=False)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.engine.close()
        self.registry.close()
        self.service.stop()


def _auth_error(status: int, error: str, description: str) -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description}, status_code=status
    )


def _authorize(request: Request, scope: str) -> tuple[Any, JSONResponse | None]:
    """Enforce authentication + a single scope on an ``/api/*`` route.

    Returns ``(access_token, None)`` when authorized, else ``(None, error)``.
    ``RequireAuthMiddleware`` only wraps ``/mcp``; custom routes carry their
    own scope checks because ``AuthenticationMiddleware`` already resolved
    ``scope["user"]`` for every request.
    """
    user = request.scope.get("user")
    if not isinstance(user, AuthenticatedUser):
        return None, _auth_error(401, "invalid_token", "Authentication required")
    token = user.access_token
    if scope not in (token.scopes or ()):
        return None, _auth_error(
            403, "insufficient_scope", f"Required scope: {scope}"
        )
    return token, None


def _error_response(exc: SynmoryError, *, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, **exc.to_dict()}, status_code=status)


def build_remote_app(
    root: str | Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> tuple[Any, RemoteServiceState]:
    """Assemble the remote Starlette app and its resource state.

    ``root`` is the persistent data directory (opened, never relocated). The
    returned ``state.close()`` releases the sync engine, registry, and core
    in LIFO order.
    """
    root = Path(root)
    base_url = f"http://{host}:{port}/"

    core = MemoryCore.open(root, create=True)
    service = MemoryService(core)
    service.start()

    registry = RemoteRegistry(root / "sync" / "remote.db")
    provider = SynmoryOAuthProvider(registry, resource_identifier=base_url)
    engine = SyncEngine(
        core,
        SyncLedger(root / "sync" / "ledger.db"),
        environment_id=ENVIRONMENT_ID,
    )

    auth = AuthSettings(
        issuer_url=base_url,
        resource_server_url=base_url,
        required_scopes=[MCP_SCOPE],
        client_registration_options=ClientRegistrationOptions(
            enabled=True,
            valid_scopes=list(REMOTE_SCOPES),
            default_scopes=list(DEFAULT_SCOPES),
        ),
        revocation_options=RevocationOptions(enabled=True),
        validate_token_resource=True,
    )

    srv = build_server(
        service,
        auth=auth,
        auth_server_provider=provider,
    )

    # --- public surface ------------------------------------------------------

    @srv.custom_route("/api/health", ["GET"])
    async def api_health(request: Request) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(
            {"ok": True, "ready": service.ready, "health": service.health()}
        )

    @srv.custom_route("/api/openapi", ["GET"])
    async def api_openapi(request: Request) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(OPENAPI)

    # --- sync surface (agent clients) ----------------------------------------

    @srv.custom_route("/api/sync/push", ["POST"])
    async def api_sync_push(request: Request) -> JSONResponse:
        token, error = _authorize(request, SYNC_WRITE_SCOPE)
        if error is not None:
            return error
        scopes = tuple(token.scopes or ())
        client_id = str(token.client_id)
        # Client->agent binding: the client may only act as the agent identity
        # it registered with (spec §13.7).
        expected_agent = registry.agent_for_client(client_id)
        if expected_agent is None:
            return JSONResponse(
                {"ok": False, "error": "client is not bound to an agent"},
                status_code=403,
            )
        try:
            body = await request.json()
        except Exception:
            return _auth_error(400, "invalid_request", "body must be valid JSON")
        if not isinstance(body, dict):
            return _auth_error(400, "invalid_request", "body must be a JSON object")
        ops = body.get("ops")
        if not isinstance(ops, list):
            return _auth_error(400, "invalid_request", "'ops' must be a list")
        # The per-client sequence (§12.4) is keyed by the envelope's
        # client/installation id, which the client allocates locally so it
        # can queue writes offline. Only the OAuth client id or the bound
        # agent identity are accepted as that key — anything else would
        # poison another installation's chain.
        allowed_client_ids = {client_id, expected_agent}
        for op in ops:
            if not isinstance(op, dict):
                return _auth_error(400, "invalid_request", "each op must be an object")
            op_agent = op.get("agent_id")
            if op_agent is not None and op_agent != expected_agent:
                return JSONResponse(
                    {
                        "ok": False,
                        "error": (
                            f"op agent_id must equal the registered agent "
                            f"identity {expected_agent!r}"
                        ),
                    },
                    status_code=403,
                )
            op_client = op.get("client_id")
            if (
                op_client is not None
                and (not isinstance(op_client, str) or op_client not in allowed_client_ids)
            ):
                return JSONResponse(
                    {
                        "ok": False,
                        "error": (
                            "op client_id must equal the OAuth client id or "
                            "the bound agent identity"
                        ),
                    },
                    status_code=403,
                )
        sync_client_id = str(ops[0].get("client_id") or client_id) if ops else client_id
        try:
            result = engine.push(sync_client_id, ops, scopes=scopes)
        except SynmoryError as exc:
            return _error_response(exc)
        return JSONResponse(result)

    @srv.custom_route("/api/sync/changes", ["GET"])
    async def api_sync_changes(request: Request) -> JSONResponse:  # noqa: ARG001
        token, error = _authorize(request, SYNC_READ_SCOPE)  # noqa: F841
        if error is not None:
            return error
        cursor = request.query_params.get("cursor")
        raw_limit = request.query_params.get("limit", "100")
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            return _auth_error(400, "invalid_request", "limit must be an integer")
        result = engine.changes_since(cursor=cursor, limit=limit)
        return JSONResponse(result)

    @srv.custom_route("/api/sync/status", ["GET"])
    async def api_sync_status(request: Request) -> JSONResponse:  # noqa: ARG001
        token, error = _authorize(request, SYNC_READ_SCOPE)  # noqa: F841
        if error is not None:
            return error
        return JSONResponse(engine.status())

    # --- admin surface (owner) -------------------------------------------------

    @srv.custom_route("/api/admin/clients", ["GET"])
    async def api_admin_clients(request: Request) -> JSONResponse:  # noqa: ARG001
        token, error = _authorize(request, ADMIN_SCOPE)  # noqa: F841
        if error is not None:
            return error
        return JSONResponse({"clients": registry.list_clients()})

    @srv.custom_route("/api/admin/clients/{client_id}/revoke", ["POST"])
    async def api_admin_revoke(request: Request) -> JSONResponse:  # noqa: ARG001
        token, error = _authorize(request, ADMIN_SCOPE)  # noqa: F841
        if error is not None:
            return error
        client_id = request.path_params["client_id"]
        revoked = registry.disable_client(client_id)
        return JSONResponse(
            {"ok": True, "client_id": client_id, "revoked": revoked}
        )

    @srv.custom_route("/api/admin/diagnostics", ["GET"])
    async def api_admin_diagnostics(request: Request) -> JSONResponse:  # noqa: ARG001
        token, error = _authorize(request, ADMIN_SCOPE)  # noqa: F841
        if error is not None:
            return error
        return JSONResponse(
            {
                "service": service.health(),
                "registry": registry.stats(),
                "sync": engine.status(),
            }
        )

    app = srv.streamable_http_app(streamable_http_path="/mcp", host=host)
    state = RemoteServiceState(
        service=service,
        registry=registry,
        engine=engine,
        base_url=base_url,
    )
    return app, state


def run_remote_service(
    root: str | Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> int:
    """Run the remote service under uvicorn until shutdown, then close state."""
    import uvicorn

    app, state = build_remote_app(root, host=host, port=port)
    config = uvicorn.Config(app, host=host, port=port, lifespan="on")
    server = uvicorn.Server(config)
    try:
        server.run()
    finally:
        state.close()
    return 0
