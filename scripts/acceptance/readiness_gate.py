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

from uami.outbox import Outbox
from uami.service import open_service

REPO = Path(__file__).resolve().parents[2]
SCRATCH = Path(tempfile.gettempdir()) / "uami-readiness-gate"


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
        args=["-m", "uami", "serve", "--data-dir", str(root)],
        env={
            "UAMI_DATA_DIR": str(root),
            "UAMI_AGENT_ID": "agent:readiness-gate",
            "UAMI_AGENT_FRAMEWORK": "readiness-gate",
            "UAMI_NAMESPACES": "shared",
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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    out_path = Path(argv[0]) if argv else None
    root = corrupt_scratch_root()
    result = asyncio.run(exercise(root))

    service = result["status"]["service"]
    retain_error = result["retain"].get("error", {})
    checks = {
        "server_exposes_nine_tools": len(result["tools"]) == 9,
        "retain_refused": result["retain"].get("ok") is False,
        "retain_error_code": retain_error.get("code") == "service_not_ready",
        "status_visible": result["status"].get("ok") is True,
        "service_not_ready": service.get("ready") is False,
        "state_is_corruption": service.get("state")
        == "SYNC_BLOCKED_LOCAL_CORRUPTION",
        "outbox_validation_failed": service.get("outbox_validation", {}).get("ok")
        is False,
    }
    transcript = {
        "schema": "uami.readiness-gate.v1",
        "scratch_root": str(root),
        "checks": checks,
        "all_passed": all(checks.values()),
        "observed": {
            "retain": result["retain"],
            "state": service.get("state"),
            "ready": service.get("ready"),
            "outbox_validation": service.get("outbox_validation"),
            "tool_count": len(result["tools"]),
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
