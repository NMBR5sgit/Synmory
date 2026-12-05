"""OpenAPI contract tests (spec §13.4, CM-37; P2-5).

Verifies that the published contract is structurally sound, that it never
drifts from the canonical module contract, that every published path and
operation exists on the live app, that the app's API surface is fully
covered by the contract, and that the app actually serves the contract at
``/api/openapi``.
"""

from __future__ import annotations

import json
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from synmory.remote.app import build_remote_app
from synmory.remote.openapi import OPENAPI

CONTRACT_PATH = Path(__file__).resolve().parents[1] / "docs" / "contracts" / "openapi.json"

# The full API surface that the contract must cover (MCP + OAuth endpoints
# are documented elsewhere: /mcp is JSON-RPC, OAuth metadata is RFC 8414).
EXPECTED_API_PATHS = frozenset(
    {
        "/api/health",
        "/api/openapi",
        "/register",
        "/api/sync/push",
        "/api/sync/changes",
        "/api/sync/status",
        "/api/admin/clients",
        "/api/admin/clients/{client_id}/revoke",
        "/api/admin/diagnostics",
    }
)


def _contract() -> dict:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def _app_routes(app) -> dict[str, set[str]]:
    routes: dict[str, set[str]] = {}
    for route in app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None)
        if path and methods:
            routes.setdefault(path, set()).update(m.upper() for m in methods)
    return routes


# --- structural checks -------------------------------------------------------


def test_contract_file_is_valid_json_and_matches_module() -> None:
    ondisk = _contract()
    assert ondisk == OPENAPI, "docs/contracts/openapi.json drifted from the module"


def test_contract_top_level_fields() -> None:
    doc = _contract()
    assert doc["openapi"].startswith("3.2")
    assert doc["info"]["title"]
    assert doc["info"]["version"]
    assert doc["servers"]
    assert doc["components"]["securitySchemes"]["bearerAuth"]["scheme"] == "bearer"
    for path, item in doc["paths"].items():
        assert path.startswith("/"), path
        for method, op in item.items():
            assert method in ("get", "post"), f"{path} {method}"
            assert "operationId" in op, f"{path} {method}"
            assert op.get("responses"), f"{path} {method} has no responses"


def test_contract_operations_declare_scopes_or_public() -> None:
    doc = _contract()
    for path, item in doc["paths"].items():
        for method, op in item.items():
            if method not in ("get", "post"):
                continue
            public = op.get("security") == []
            scoped = "x-synmory-scope" in op
            assert public or scoped, f"{path} {method} is neither public nor scoped"


# --- app coverage -------------------------------------------------------------


def test_every_contract_path_exists_on_app() -> None:
    app, state = build_remote_app(
        Path(tempfile.mkdtemp(prefix="synmory-contract-app-")),
        host="127.0.0.1",
        port=8765,
    )
    try:
        routes = _app_routes(app)
        doc = _contract()
        for path, item in doc["paths"].items():
            for method in item:
                if method not in ("get", "post"):
                    continue
                assert path in routes, f"contract path {path} missing from app"
                assert method.upper() in routes[path], (
                    f"contract method {method.upper()} on {path} missing from app"
                )
    finally:
        state.close()


def test_app_api_surface_fully_covered_by_contract() -> None:
    app, state = build_remote_app(
        Path(tempfile.mkdtemp(prefix="synmory-contract-app-")),
        host="127.0.0.1",
        port=8765,
    )
    try:
        routes = _app_routes(app)
        api_paths = {p for p in routes if p.startswith("/api/") or p == "/register"}
        assert api_paths == EXPECTED_API_PATHS, (
            f"app API surface changed: extra={api_paths - EXPECTED_API_PATHS} "
            f"missing={EXPECTED_API_PATHS - api_paths}"
        )
        contract_paths = set(_contract()["paths"].keys())
        assert contract_paths == EXPECTED_API_PATHS
    finally:
        state.close()


# --- live publication ----------------------------------------------------------


def test_api_openapi_serves_the_contract() -> None:
    root = Path(tempfile.mkdtemp(prefix="synmory-contract-live-"))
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
    try:
        import httpx2

        base = f"http://127.0.0.1:{port}"
        resp = httpx2.get(f"{base}/api/openapi")
        assert resp.status_code == 200
        assert resp.json() == _contract()
        # Public, unauthenticated.
        assert httpx2.get(f"{base}/api/openapi").status_code == 200
    finally:
        srv.should_exit = True
        thread.join(timeout=10)
        state.close()


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port
