"""Phase 5 (P5-2, §20): generic MCP onboarding for any agent client.

The onboarding bundle is one self-contained document for an installer or a
human: the adapter descriptor (server command + client config fragment), a
verification checklist that walks from fragment application to a passing
conformance run, and a pending status that only the checklist can clear.
Applying the fragment is never done by this module.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .contract import ADAPTER_SCHEMA_VERSION, build_descriptor

__all__ = ["onboarding_bundle"]


def onboarding_bundle(
    framework: str,
    root: Path,
    *,
    agent_id: str,
    namespaces: str,
) -> dict[str, Any]:
    """Build the complete onboarding document for one MCP client framework.

    ``framework`` selects the client config format (the ten supported
    frameworks, or "generic" for any MCP client); ``root`` is the persistent
    Synmory data directory; ``agent_id``/``namespaces`` carry into the server
    environment. The bundle is data, not an action.
    """
    doc = build_descriptor(
        framework, root, agent_id=agent_id, namespaces=namespaces
    )
    hint = doc["client_hint"]
    config_path = hint.get("config_path", "the client configuration")
    checklist = [
        {
            "step": 1,
            "action": (
                f"Apply the client_hint fragment to {config_path} (or the "
                "equivalent location in the client's configuration)."
            ),
            "done": False,
        },
        {
            "step": 2,
            "action": (
                "Restart the agent client so it spawns the MCP server over "
                "stdio with the emitted command and environment."
            ),
            "done": False,
        },
        {
            "step": 3,
            "action": (
                "In the client, call the memory_status tool and confirm the "
                f"reported identity matches agent_id {agent_id!r} and "
                f"framework {framework!r}."
            ),
            "done": False,
        },
        {
            "step": 4,
            "action": (
                "Run: synmory adapter conform --framework "
                f"{framework} --data-dir <root> --agent-id {agent_id} "
                f"--namespaces {namespaces}  — and confirm ok:true with all "
                "six checks passed."
            ),
            "done": False,
        },
    ]
    return {
        "schema": ADAPTER_SCHEMA_VERSION,
        "framework": framework,
        "descriptor": doc,
        "verification_checklist": checklist,
        "status": "pending",
    }
