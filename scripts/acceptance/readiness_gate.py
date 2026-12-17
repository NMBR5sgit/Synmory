"""Readiness-gate evidence: a failed recovery keeps MCP served memory off.

This script never touches the real installation. It builds a scratch data
root, deliberately corrupts the outbox tail, then starts the real MCP server
over stdio and records what a client actually receives when it calls memory
tools before recovery can succeed.

Expected result:
  * ``memory_retain``  -> ``ok: false``, ``error.code == service_not_ready``
  * ``memory_status``  -> ``service.ready == false``,
                          ``service.state == SYNC_BLOCKED_LOCAL_CORRUPTION``

Run with the project venv:
  .\\.venv\\Scripts\\python.exe scripts\\acceptance\\readiness_gate.py
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from synmory.outbox import Outbox
from synmory.service import open_service

REPO = Path(__file__).resolve().parents[2]
SCRATCH = Path(tempfile.gettempdir()) / "synmory-readiness-gate"


def corrupt_scratch_root() -> Path:
    """Create a valid scratch installation, then corrupt one outbox hash."""
    if SCRATCH.exists():
        shutil.rmtree(SCRATCH)

    service = open_service(SCRATCH, client_id="local-agent")
    service.stop()

    with Outbox(SCRATCH / "sync" / "outbox.db", "local-agent") as outbox:
        outbox.enqueue("memory_retain", payload={"gate": "corrupt-tail"})
        outbox._conn.execute(
            "UPDATE outbox SET hash = ? WHERE seq = 1", ("0" * 64,)
        )
        report = outbox.validate()
    if report["ok"] is not False:
        raise RuntimeError(f"corruption was not detected: {report}")
    return SCRATCH


def _params(root: Path) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "synmory", "serve", "--data-dir", str(root)],
        env={
            "SYNMORY_DATA_DIR": str(root),
            "SYNMORY_AGENT_ID": "agent:readiness-gate",
            "SYNMORY_AGENT_FRAMEWORK": "readiness-gate",
            "SYNMORY_NAMESPACES": "shared",
        },
        cwd=str(REPO),
    )


async def exercise(root: Path) -> dict:
    async with stdio_client(_params(root)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = sorted(tool.name for tool in (await session.list_tools()).tools)
            retain = json.loads(
                (
                    await session.call_tool(
                        "memory_retain",
                        {
                            "record_type": "experience",
                            "payload": {"note": "must not be stored"},
                            "namespace_id": "shared",
                        },
                    )
                ).content[0].text
            )
            status = json.loads(
                (await session.call_tool("memory_status", {})).content[0].text
            )
    return {"tools": tools, "retain": retain, "status": status}


def adversarial_gate() -> dict:
    """Run the CM-35 adversarial suite on a clean scratch root.

    Returns the suite report so the readiness gate can require every probe
    to pass as a release condition.
    """
    from synmory.adversarial import run_adversarial_suite
    from synmory.core import MemoryCore

    adv_root = Path(tempfile.gettempdir()) / "synmory-adversarial-gate"
    if adv_root.exists():
        shutil.rmtree(adv_root)
    core = MemoryCore.open(adv_root)
    try:
        return run_adversarial_suite(core)
    finally:
        core.close()


def _free_port() -> int:
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _oauth_flow(http, base: str, name: str, scope: str, resource: str | None = None):
    """Register a client and run the authorization-code + PKCE flow."""
    import base64
    import hashlib
    import secrets
    from urllib.parse import parse_qs, urlparse

    client = http.post(
        f"{base}/register",
        json={
            "client_name": name,
            "redirect_uris": ["http://127.0.0.1:18642/callback"],
            "grant_types": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_method": "client_secret_post",
            "scope": scope,
        },
    )
    client = client.json()
    verifier = secrets.token_urlsafe(32)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    auth = http.get(
        f"{base}/authorize",
        params={
            "client_id": client["client_id"],
            "redirect_uri": "http://127.0.0.1:18642/callback",
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "scope": scope,
            "resource": resource or f"{base}/",
        },
        follow_redirects=False,
    )
    code = parse_qs(urlparse(auth.headers["location"]).query)["code"][0]
    token = http.post(
        f"{base}/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": "http://127.0.0.1:18642/callback",
            "code_verifier": verifier,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "resource": resource or f"{base}/",
        },
    )
    return token.json(), client


def remote_gate() -> dict:
    """Exercise the remote service path end-to-end on a scratch root.

    Starts a real remote app under uvicorn on loopback, then verifies:
    public health, OpenAPI contract publication (module <-> served match),
    auth enforcement (missing/forged/wrong-audience tokens), agent binding,
    and a full client sync round-trip (push, idempotent replay, delta
    watermark) through the real ``RemoteClient`` + outbox stack.
    """
    import threading
    import time

    import httpx2
    import uvicorn

    from synmory.core import open_core
    from synmory.outbox import Outbox
    from synmory.remote.app import build_remote_app
    from synmory.remote.client import RemoteClient
    from synmory.remote.openapi import OPENAPI

    root = Path(tempfile.gettempdir()) / "synmory-remote-gate"
    if root.exists():
        shutil.rmtree(root)
    port = _free_port()
    app, state = build_remote_app(root, host="127.0.0.1", port=port)
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, lifespan="on", log_level="error"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 30
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("remote gate server did not start within 30s")
        time.sleep(0.02)
    base = f"http://127.0.0.1:{port}"

    checks: dict[str, bool] = {}
    http = httpx2.Client(timeout=30.0)
    try:
        # --- public surface -------------------------------------------------
        health = http.get(f"{base}/api/health")
        hbody = health.json() if health.status_code == 200 else {}
        checks["health_ok"] = (
            health.status_code == 200
            and hbody.get("ok") is True
            and hbody.get("ready") is True
        )

        oa = http.get(f"{base}/api/openapi")
        checks["openapi_served"] = oa.status_code == 200
        checks["openapi_matches_module"] = (
            oa.status_code == 200 and oa.json() == OPENAPI
        )

        # --- auth enforcement ------------------------------------------------
        checks["push_without_token_401"] = (
            http.post(f"{base}/api/sync/push", json={"ops": []}).status_code == 401
        )
        checks["push_forged_token_401"] = (
            http.post(
                f"{base}/api/sync/push",
                json={"ops": []},
                headers={"Authorization": "Bearer forged.token.value"},
            ).status_code
            == 401
        )

        # --- full sync round-trip through the real client stack -------------
        client_root = root / "gate-client"
        agent_id = "agent:remote-gate"
        remote = RemoteClient(
            client_root, agent_id=agent_id, endpoint=base, environment_id="local"
        )
        core = open_core(client_root / "data")
        outbox = Outbox(client_root / "sync" / "outbox.db", agent_id)
        queued = outbox.enqueue(
            "memory_retain",
            payload={
                "record_type": "semantic",
                "payload": {"text": "remote-gate-roundtrip"},
            },
            agent_id=agent_id,
            environment_id="local",
        )
        token = remote.authenticate()
        summary = remote.sync(token, outbox)
        checks["sync_roundtrip_acked"] = (
            summary.get("acked") == 1
            and summary.get("errors") == []
            and summary.get("conflicts") == []
        )
        checks["sync_roundtrip_fetched"] = (
            summary.get("fetched_events", 0) >= 1
        )
        checks["delta_watermark_idempotent"] = (
            remote.fetch_delta(token).get("fetched_events", -1) == 0
        )
        replay = remote.push(token, [queued["op"]])
        rr = (replay.get("results") or [{}])[0]
        checks["sync_replay_duplicate"] = (
            rr.get("status") == "duplicate"
            and rr.get("original_status") == "applied"
        )

        # --- wrong audience (RFC 8707) ---------------------------------------
        wrong_token, _ = _oauth_flow(
            http, base, "agent:wrong-audience", "sync.read",
            resource="http://127.0.0.1:9999/",
        )
        checks["wrong_audience_401"] = (
            http.get(
                f"{base}/api/sync/status",
                headers={"Authorization": f"Bearer {wrong_token['access_token']}"},
            ).status_code
            == 401
        )

        # --- agent binding ----------------------------------------------------
        intrude = outbox.enqueue(
            "memory_retain",
            payload={"record_type": "semantic", "payload": {"text": "intrusion"}},
            agent_id="agent:intruder",
            environment_id="local",
        )
        checks["agent_binding_403"] = (
            http.post(
                f"{base}/api/sync/push",
                json={"ops": [intrude["op"]]},
                headers={"Authorization": f"Bearer {token}"},
            ).status_code
            == 403
        )

        core.close()
        outbox.close()
        remote.close()
    finally:
        http.close()
        server.should_exit = True
        thread.join(timeout=10)
        state.close()

    return {"checks": checks, "all_passed": all(checks.values())}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    out_path = Path(argv[0]) if argv else None
    root = corrupt_scratch_root()
    result = asyncio.run(exercise(root))

    service = result["status"]["service"]
    retain_error = result["retain"].get("error", {})
    adversarial = adversarial_gate()
    remote = remote_gate()
    checks = {
        "server_exposes_thirteen_tools": result["tools"]
        == [
            "memory_context",
            "memory_delete_request",
            "memory_feedback",
            "memory_get",
            "memory_history",
            "memory_relate",
            "memory_resolve_entities",
            "memory_resolve_merge_proposal",
            "memory_retain",
            "memory_revise",
            "memory_search",
            "memory_status",
            "memory_traverse",
            "synmory_shutdown",
        ],
        "retain_refused": result["retain"].get("ok") is False,
        "retain_error_code": retain_error.get("code") == "service_not_ready",
        "status_visible": result["status"].get("ok") is True,
        "service_not_ready": service.get("ready") is False,
        "state_is_corruption": service.get("state")
        == "SYNC_BLOCKED_LOCAL_CORRUPTION",
        "outbox_validation_failed": service.get("outbox_validation", {}).get("ok")
        is False,
        "adversarial_suite_all_passed": adversarial.get("all_passed") is True,
        "adversarial_no_failed_probes": adversarial.get("failed") == 0,
        **{f"remote_{name}": passed for name, passed in remote["checks"].items()},
        "remote_gate_all_passed": remote.get("all_passed") is True,
    }
    transcript = {
        "schema": "synmory.readiness-gate.v2",
        "scratch_root": str(root),
        "checks": checks,
        "all_passed": all(checks.values()),
        "observed": {
            "retain": result["retain"],
            "state": service.get("state"),
            "ready": service.get("ready"),
            "outbox_validation": service.get("outbox_validation"),
            "tool_count": len(result["tools"]),
            "adversarial": {
                "probe_count": adversarial.get("probe_count"),
                "passed": adversarial.get("passed"),
                "failed": adversarial.get("failed"),
                "all_passed": adversarial.get("all_passed"),
                "failed_probes": [
                    p["name"] for p in adversarial.get("probes", [])
                    if not p["passed"]
                ],
            },
            "remote_gate": {
                "checks": remote["checks"],
                "all_passed": remote["all_passed"],
            },
        },
    }
    text = json.dumps(transcript, indent=2, sort_keys=True)
    print(text)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    return 0 if transcript["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
