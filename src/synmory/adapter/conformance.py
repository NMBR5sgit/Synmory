"""Phase 5 (P5-2, §20): the adapter conformance suite.

Runs against a descriptor (the same document an installer would apply) and
proves the six adapter properties required by the spec (line 2029):
startup, identity persistence across restart, offline mode, retry/
idempotency, schema compatibility — plus the tool surface. Two real server
processes are started from the descriptor's exact command and environment;
everything is reported, never raised.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from ..ids import uuid7_str
from ..schema import SCHEMA_URI
from .contract import validate_descriptor
from .lifecycle import EXPECTED_TOOLS

PROBE_TEXT = "adapter conformance probe record"


def _report(checks: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": len(checks) == 6 and all(c.get("ok") for c in checks.values()),
        "checks": checks,
    }


async def _call(session: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await session.call_tool(name, args)
    return json.loads(result.content[0].text)


async def _suite(descriptor: dict[str, Any]) -> dict[str, Any]:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = descriptor["server"]
    env = server["environment"]
    params = StdioServerParameters(
        command=server["command"][0],
        args=server["command"][1:],
        env=env,
        cwd=server.get("cwd"),
    )
    checks: dict[str, dict[str, Any]] = {}
    probe_id = None
    # A per-run tag keeps the suite re-runnable against a root that already
    # carries conformance probes (fixed keys would replay as duplicates).
    run_tag = uuid7_str()

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            # 1. startup: the initialize handshake completes
            try:
                info = await session.initialize()
            except Exception as exc:  # noqa: BLE001 - report, don't raise
                checks["startup"] = {
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
                return _report(checks)
            checks["startup"] = {
                "ok": True,
                "server_name": getattr(getattr(info, "serverInfo", None), "name", None),
                "server_version": getattr(
                    getattr(info, "serverInfo", None), "version", None
                ),
                "protocol_version": getattr(info, "protocolVersion", None),
            }

            # 2. tool surface: exactly the 13 canonical tools
            tools = sorted(t.name for t in (await session.list_tools()).tools)
            missing = sorted(set(EXPECTED_TOOLS) - set(tools))
            unexpected = sorted(set(tools) - set(EXPECTED_TOOLS))
            checks["tool_surface"] = {
                "ok": not missing and not unexpected,
                "tools": tools,
                "missing": missing,
                "unexpected": unexpected,
            }

            # 3. offline mode: a full local round trip with zero network
            #    configuration — the stdio adapter works without connectivity
            retain1 = await _call(
                session,
                "memory_retain",
                {
                    "record_type": "observation",
                    "payload": {"text": PROBE_TEXT},
                    "namespace_id": "shared",
                    "idempotency_key": f"conformance-probe-{run_tag}",
                },
            )
            probe_id = retain1.get("id") if retain1.get("ok") else None
            search = await _call(
                session, "memory_search", {"query": PROBE_TEXT, "limit": 5}
            )
            found_ids = [h["record"]["id"] for h in search.get("results", [])]
            get_res = (
                await _call(session, "memory_get", {"id_or_handle": probe_id})
                if probe_id
                else {"ok": False}
            )
            status = await _call(session, "memory_status", {})
            checks["offline_mode"] = {
                "ok": bool(
                    retain1.get("ok") is True
                    and search.get("ok") is True
                    and probe_id in found_ids
                    and get_res.get("ok") is True
                    and status.get("ok") is True
                ),
                "retain_ok": retain1.get("ok") is True,
                "search_found_probe": probe_id in found_ids,
                "get_ok": get_res.get("ok") is True,
                "status_ok": status.get("ok") is True,
                "network_required": False,
            }

            # 4. retry/idempotency: the same idempotency key returns the same
            #    record as a duplicate — a retry never double-writes
            r1 = await _call(
                session,
                "memory_retain",
                {
                    "record_type": "observation",
                    "payload": {"text": "adapter conformance idempotency probe"},
                    "namespace_id": "shared",
                    "idempotency_key": f"conformance-idem-{run_tag}",
                },
            )
            r2 = await _call(
                session,
                "memory_retain",
                {
                    "record_type": "observation",
                    "payload": {"text": "adapter conformance idempotency probe"},
                    "namespace_id": "shared",
                    "idempotency_key": f"conformance-idem-{run_tag}",
                },
            )
            get_idem = (
                await _call(session, "memory_get", {"id_or_handle": r1.get("id") or ""})
                if r1.get("id")
                else {"ok": False}
            )
            checks["retry_idempotency"] = {
                "ok": bool(
                    r1.get("ok") is True
                    and r1.get("status") == "stored"
                    and r2.get("ok") is True
                    and r2.get("status") == "duplicate"
                    and r2.get("id") == r1.get("id")
                    and get_idem.get("ok") is True
                ),
                "first_status": r1.get("status"),
                "retry_status": r2.get("status"),
                "same_id": r2.get("id") == r1.get("id"),
                "retry_no_duplicate_record": get_idem.get("ok") is True,
            }

            # 5. schema compatibility: the current envelope version is served,
            #    and bad inputs produce structured schema errors, not crashes
            good = await _call(
                session,
                "memory_retain",
                {
                    "record_type": "observation",
                    "payload": {"text": "adapter conformance schema probe"},
                    "namespace_id": "shared",
                },
            )
            bad_type = await _call(
                session,
                "memory_retain",
                {"record_type": "not_a_type", "payload": {"text": "x"}},
            )
            bad_payload = await _call(
                session,
                "memory_retain",
                {"record_type": "observation", "payload": {"wrong_field": 1}},
            )
            record = good.get("record") or {}
            checks["schema_compatibility"] = {
                "ok": bool(
                    good.get("ok") is True
                    and record.get("schema_uri") == SCHEMA_URI
                    and bad_type.get("ok") is False
                    and (bad_type.get("error") or {}).get("code") == "schema_error"
                    and bad_payload.get("ok") is False
                    and (bad_payload.get("error") or {}).get("code") == "schema_error"
                ),
                "schema_uri": record.get("schema_uri"),
                "bad_type_code": (bad_type.get("error") or {}).get("code"),
                "bad_payload_code": (bad_payload.get("error") or {}).get("code"),
            }

    # 6. identity persistence across restart: a second server process with
    #    the same descriptor re-establishes the same identity and can read
    #    what the first session wrote
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            status2 = await _call(session, "memory_status", {})
            search2 = await _call(
                session, "memory_search", {"query": PROBE_TEXT, "limit": 5}
            )
            ids2 = [h["record"]["id"] for h in search2.get("results", [])]
            identity = status2.get("identity") or {}
            checks["identity_persistence"] = {
                "ok": bool(
                    status2.get("ok") is True
                    and identity.get("actor_id") == env["SYNMORY_AGENT_ID"]
                    and identity.get("framework") == env["SYNMORY_AGENT_FRAMEWORK"]
                    and identity.get("namespaces")
                    == sorted(ns.strip() for ns in env["SYNMORY_NAMESPACES"].split(",") if ns.strip())
                    and probe_id in ids2
                ),
                "identity": identity,
                "probe_found_after_restart": probe_id in ids2,
            }

    return _report(checks)


def run_conformance(
    descriptor: dict[str, Any], *, timeout: float = 120.0
) -> dict[str, Any]:
    """Run the full conformance suite against a descriptor.

    Never raises for a bad descriptor or a failing server: it returns a
    report with ``ok``, the six ``checks``, and any ``problems``/``error``.
    """
    problems = validate_descriptor(descriptor)
    if problems:
        return {
            "ok": False,
            "error": "descriptor validation failed",
            "problems": problems,
            "checks": {},
        }
    try:
        return asyncio.run(
            asyncio.wait_for(_suite(descriptor), timeout=timeout)
        )
    except Exception as exc:  # noqa: BLE001 - report, don't raise
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "checks": {}}
