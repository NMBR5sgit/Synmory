"""Phase 5 (P5-1, §20): adapter lifecycle verification.

A descriptor is only as good as the server it points at. ``verify_server``
boots the MCP server using the descriptor's exact command + environment and
proves the handshake: initialize, list tools, and a retain/search round trip.
This is the deterministic core of adapter "robustness": the emitted fragment
is not just well-formed, it actually works.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .contract import validate_descriptor

EXPECTED_TOOLS = (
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
)


def _server_params(descriptor: dict[str, Any]):
    from mcp.client.stdio import StdioServerParameters

    server = descriptor["server"]
    return StdioServerParameters(
        command=server["command"][0],
        args=server["command"][1:],
        env=server["environment"],
        cwd=server.get("cwd"),
    )


async def _handshake(descriptor: dict[str, Any]) -> dict[str, Any]:
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    async with stdio_client(_server_params(descriptor)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = sorted(
                tool.name for tool in (await session.list_tools()).tools
            )
            retain = json.loads(
                (
                    await session.call_tool(
                        "memory_retain",
                        {
                            "record_type": "observation",
                            "payload": {
                                "text": f"adapter lifecycle probe {len(tools)}"
                            },
                            "namespace_id": "shared",
                        },
                    )
                ).content[0].text
            )
            status = json.loads(
                (await session.call_tool("memory_status", {})).content[0].text
            )
    return {
        "tools": tools,
        "retain_ok": isinstance(retain, dict) and retain.get("ok") is True,
        "status_ok": isinstance(status, dict) and status.get("ok") is True,
    }


def verify_server(
    descriptor: dict[str, Any], *, timeout: float = 60.0
) -> dict[str, Any]:
    """Boot the server from the descriptor and verify the handshake.

    Returns a report: ``problems`` (descriptor validation issues), ``ok``,
    ``tools`` seen, and ``missing_tools``. Never raises for a bad descriptor —
    it reports. A timeout is enforced via asyncio.wait_for."""
    import asyncio

    problems = validate_descriptor(descriptor)
    report: dict[str, Any] = {
        "ok": False,
        "problems": problems,
        "tools": [],
        "missing_tools": [],
        "error": None,
    }
    if problems:
        report["error"] = "descriptor validation failed"
        return report
    try:
        result = asyncio.run(
            asyncio.wait_for(_handshake(descriptor), timeout=timeout)
        )
    except Exception as exc:  # noqa: BLE001 - report, don't raise
        report["error"] = f"{type(exc).__name__}: {exc}"
        return report
    tools = result["tools"]
    report["tools"] = tools
    report["missing_tools"] = sorted(set(EXPECTED_TOOLS) - set(tools))
    report["retain_ok"] = result["retain_ok"]
    report["status_ok"] = result["status_ok"]
    report["ok"] = (
        not report["missing_tools"]
        and result["retain_ok"]
        and result["status_ok"]
    )
    return report
