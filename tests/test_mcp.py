"""MCP stdio conformance: a real client process talks to the real server."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"


def _params(data_dir: Path) -> StdioServerParameters:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["SYNMORY_AGENT_ID"] = "agent:mcp-test"
    env["SYNMORY_AGENT_FRAMEWORK"] = "pytest"
    env["SYNMORY_NAMESPACES"] = "shared"
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "synmory", "serve", "--data-dir", str(data_dir)],
        env=env,
        cwd=str(REPO),
    )


async def _exercise(data_dir: Path) -> dict:
    async with stdio_client(_params(data_dir)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = sorted(tool.name for tool in tools.tools)
            retained = json.loads(
                (
                    await session.call_tool(
                        "memory_retain",
                        {
                            "record_type": "procedure",
                            "subtype": "skill",
                            "payload": {
                                "title": "MCP procedure",
                                "steps": [{"action": "do the thing"}],
                                "tags": ["mcp", "procedure"],
                            },
                        },
                    )
                )
                .content[0]
                .text
            )
            found = json.loads(
                (
                    await session.call_tool(
                        "memory_search", {"query": "MCP procedure thing"}
                    )
                )
                .content[0]
                .text
            )
            handle = found["results"][0]["handle"]
            expanded = json.loads(
                (await session.call_tool("memory_get", {"id_or_handle": handle}))
                .content[0]
                .text
            )
            context = json.loads(
                (await session.call_tool("memory_context", {"query": "MCP procedure"}))
                .content[0]
                .text
            )
            feedback = json.loads(
                (
                    await session.call_tool(
                        "memory_feedback",
                        {"id": retained["id"], "signal": "relevant"},
                    )
                )
                .content[0]
                .text
            )
            ent_a = json.loads(
                (
                    await session.call_tool(
                        "memory_retain",
                        {
                            "record_type": "entity",
                            "payload": {"name": "MCP Entity"},
                        },
                    )
                )
                .content[0]
                .text
            )
            ent_b = json.loads(
                (
                    await session.call_tool(
                        "memory_retain",
                        {
                            "record_type": "entity",
                            "payload": {"name": "mcp entity"},
                        },
                    )
                )
                .content[0]
                .text
            )
            resolved = json.loads(
                (
                    await session.call_tool(
                        "memory_resolve_entities",
                        {"entity_a": ent_a["id"], "entity_b": ent_b["id"]},
                    )
                )
                .content[0]
                .text
            )
            status = json.loads(
                (await session.call_tool("memory_status", {})).content[0].text
            )
            return {
                "tools": names,
                "retained": retained,
                "found": found,
                "expanded": expanded,
                "context": context,
                "feedback": feedback,
                "resolved": resolved,
                "status": status,
            }


def test_mcp_stdio_round_trip(tmp_path: Path) -> None:
    result = asyncio.run(_exercise(tmp_path / "data"))
    assert result["tools"] == [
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
    ]
    assert result["retained"]["ok"] is True
    assert result["retained"]["status"] == "stored"
    assert result["found"]["ok"] is True
    assert result["found"]["results"]
    assert result["expanded"]["record"]["id"] == result["retained"]["id"]
    assert result["context"]["ok"] is True
    assert result["context"]["items"], result["context"]
    assert result["feedback"]["ok"] is True
    assert result["feedback"]["status"] == "recorded"
    assert result["resolved"]["ok"] is True
    assert result["resolved"]["status"] == "merged"
    assert result["resolved"]["relation"]["rel_type"] == "same_as"
    assert result["status"]["service"]["state"] == "ONLINE_READY"
    assert result["status"]["service"]["ready"] is True
    assert result["status"]["identity"]["actor_id"] == "agent:mcp-test"


def test_mcp_reports_structured_errors(tmp_path: Path) -> None:
    async def run() -> dict:
        async with stdio_client(_params(tmp_path / "data")) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                response = await session.call_tool(
                    "memory_retain", {"record_type": "not_a_type", "payload": {}}
                )
                return json.loads(response.content[0].text)

    result = asyncio.run(run())
    assert result["ok"] is False
    assert result["error"]["code"] == "schema_error"
