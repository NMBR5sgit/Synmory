"""Phase 5 (P5-3, §13.3): optional A2A agent interoperability (v1.0.0).

A2A is disabled unless configured (``SYNMORY_A2A=1``) and never required:
memory sharing works through the MCP surface regardless. When enabled, this
module publishes an Agent Card (A2A v1.0.0, JSONRPC protocol binding) at
``/.well-known/agent-card.json`` and implements the minimal ``SendMessage``
method, which routes to the §10.5 reflect synthesis operation. A2A is not
the canonical store, not a synchronization protocol, and not a substitute
for the memory API (§13.3).

Agent Card shape follows the A2A v1.0.0 spec (a2aproject/A2A, section 4.4):
name, description, supportedInterfaces, version, capabilities,
defaultInputModes, defaultOutputModes, skills are required.
"""

from __future__ import annotations

import os
from typing import Any

from . import __version__
from .errors import SynmoryError
from .identity import Actor
from .ids import uuid7_str

A2A_PROTOCOL_VERSION = "1.0"
A2A_BINDING = "JSONRPC"
AGENT_CARD_PATH = "/.well-known/agent-card.json"
A2A_PATH = "/a2a"

# JSON-RPC 2.0 standard error codes (A2A v1.0.0 section 9.5)
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

AGENT_NAME = "Synmory Memory Agent"
AGENT_DESCRIPTION = (
    "A shared canonical memory service for coding agents: retain, retrieve, "
    "and synthesize memories over one authoritative store, with entity "
    "resolution and read-only diagnostics. Every answer carries supporting "
    "memory ids, authority, and confidence."
)

# A2A skills derived from the MCP tool groups (§13.2): each skill names the
# canonical tools it covers so a discovering agent can map to the MCP surface.
SKILLS: tuple[dict[str, Any], ...] = (
    {
        "id": "memory.retain",
        "name": "Retain and revise memories",
        "description": (
            "Store new memories, revise or relate existing ones, and request "
            "deletion. Authority is never self-promoted by an agent."
        ),
        "tags": ["memory", "retain", "write", "revision", "provenance"],
        "examples": [
            "Remember that the build pipeline needs Python 3.12.",
            "Revise the record about the gateway port to 9090.",
        ],
        "tools": (
            "memory_retain",
            "memory_revise",
            "memory_relate",
            "memory_delete_request",
        ),
    },
    {
        "id": "memory.retrieve",
        "name": "Retrieve and synthesize memories",
        "description": (
            "Search authorized memories with provenance-safe reasons and "
            "synthesize a verbatim, authority-weighted answer (reflect) with "
            "supporting memory ids, confidence, and unresolved conflicts."
        ),
        "tags": ["retrieval", "search", "synthesis", "reflect", "context"],
        "examples": [
            "What do we know about the gateway's TLS setup?",
            "Summarize what we learned about the sync protocol.",
        ],
        "tools": (
            "memory_get",
            "memory_search",
            "memory_context",
            "memory_history",
            "memory_traverse",
            "memory_feedback",
        ),
    },
    {
        "id": "memory.entities",
        "name": "Entity resolution and merge proposals",
        "description": (
            "Resolve candidate entities and handle merge proposals; cross-"
            "boundary merges are never applied automatically."
        ),
        "tags": ["entities", "resolution", "merge", "identity"],
        "examples": [
            "Are 'gateway-1' and 'gateway one' the same entity?",
        ],
        "tools": ("memory_resolve_entities", "memory_resolve_merge_proposal"),
    },
    {
        "id": "memory.diagnostics",
        "name": "Read-only diagnostics",
        "description": (
            "Report service and identity status without creating memory or "
            "scheduling work."
        ),
        "tags": ["diagnostics", "status", "health", "shutdown"],
        "examples": ["Is the memory service healthy?"],
        "tools": ("memory_status", "synmory_shutdown"),
    },
)

ALL_A2A_TOOLS: tuple[str, ...] = tuple(
    tool for skill in SKILLS for tool in skill["tools"]
)


def is_a2a_enabled() -> bool:
    """§13.3: A2A stays disabled unless explicitly configured."""
    return os.environ.get("SYNMORY_A2A", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def build_agent_card(*, base_url: str, version: str | None = None) -> dict[str, Any]:
    """Build the A2A v1.0.0 Agent Card for the Synmory memory agent.

    ``base_url`` is scheme+host+port (no trailing path); the JSONRPC
    interface is advertised at ``base_url + /a2a``. ``version`` defaults to
    the installed synmory version.
    """
    skills = []
    for skill in SKILLS:
        skills.append(
            {
                "id": skill["id"],
                "name": skill["name"],
                "description": skill["description"],
                "tags": list(skill["tags"]),
                "examples": list(skill["examples"]),
            }
        )
    return {
        "name": AGENT_NAME,
        "description": AGENT_DESCRIPTION,
        "supportedInterfaces": [
            {
                "url": base_url.rstrip("/") + A2A_PATH,
                "protocolBinding": A2A_BINDING,
                "protocolVersion": A2A_PROTOCOL_VERSION,
            }
        ],
        "provider": {
            "organization": "Synmory",
            "url": "https://schemas.synmory.dev",
        },
        "version": version or __version__,
        "documentationUrl": "https://schemas.synmory.dev/docs/a2a",
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "extendedAgentCard": False,
        },
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain", "application/json"],
        "skills": skills,
    }


class A2ARequestError(Exception):
    """A structured A2A/JSON-RPC error with a numeric code."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _error_response(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def send_message(
    core: Any, actor: Actor, params: dict[str, Any]
) -> dict[str, Any]:
    """A2A v1.0.0 SendMessage → the §10.5 reflect synthesis operation.

    Returns the JSON-RPC ``result`` object. The answer part is the verbatim
    reflect statement; a second structured part carries confidence,
    supporting memory ids, and unresolved conflicts (provenance visible,
    §6.2). Never creates a derived record and never mutates canonical
    beliefs.
    """
    message = params.get("message") if isinstance(params, dict) else None
    if not isinstance(message, dict):
        raise A2ARequestError(
            INVALID_PARAMS, "params.message is required (SendMessageRequest)"
        )
    if message.get("role") != "ROLE_USER":
        raise A2ARequestError(
            INVALID_PARAMS, "message.role must be ROLE_USER"
        )
    parts = message.get("parts")
    if not isinstance(parts, list) or not parts:
        raise A2ARequestError(
            INVALID_PARAMS, "message.parts must be a non-empty array"
        )
    texts = [
        p.get("text")
        for p in parts
        if isinstance(p, dict) and isinstance(p.get("text"), str)
    ]
    query = " ".join(t.strip() for t in texts if t and t.strip())
    if not query:
        raise A2ARequestError(
            INVALID_PARAMS, "at least one non-empty text part is required"
        )
    context_id = message.get("contextId") or uuid7_str()
    try:
        result = core.reflect(actor, query, limit=5)
    except SynmoryError as exc:
        raise A2ARequestError(INTERNAL_ERROR, str(exc)) from exc
    if result["supporting_memory_ids"]:
        answer_text = result["answer"] or (
            "I found supporting memories but could not extract a verbatim "
            "statement."
        )
    else:
        answer_text = (
            "I have no authorized memories supporting this query. Retain "
            "memories with the memory_retain tool and ask again."
        )
    return {
        "message": {
            "messageId": uuid7_str(),
            "role": "ROLE_AGENT",
            "contextId": context_id,
            "parts": [
                {"text": answer_text, "mediaType": "text/plain"},
                {
                    "data": {
                        "confidence": result["confidence"],
                        "supporting_memory_ids": result["supporting_memory_ids"],
                        "unresolved_conflicts": result["unresolved_conflicts"],
                    },
                    "mediaType": "application/json",
                },
            ],
        }
    }


def handle_jsonrpc(core: Any, actor: Actor, request: Any) -> dict[str, Any]:
    """Dispatch one JSON-RPC 2.0 request and return the response object.

    Never raises: malformed requests map to the standard JSON-RPC error
    codes (A2A v1.0.0 section 9.5).
    """
    if (
        not isinstance(request, dict)
        or request.get("jsonrpc") != "2.0"
        or not isinstance(request.get("method"), str)
    ):
        req_id = request.get("id") if isinstance(request, dict) else None
        return _error_response(
            req_id, INVALID_REQUEST, "Request payload validation error"
        )
    req_id = request.get("id")
    params = request.get("params")
    if request["method"] == "SendMessage":
        try:
            result = send_message(core, actor, params if isinstance(params, dict) else {})
        except A2ARequestError as exc:
            return _error_response(req_id, exc.code, exc.message)
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    return _error_response(req_id, METHOD_NOT_FOUND, "Method not found")


def create_a2a_app(core: Any, actor: Actor, *, base_url: str):
    """Build the Starlette app: Agent Card discovery + JSONRPC endpoint."""
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    card = build_agent_card(base_url=base_url)

    async def get_card(request) -> JSONResponse:
        return JSONResponse(card)

    async def rpc(request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(
                _error_response(None, PARSE_ERROR, "Invalid JSON payload")
            )
        return JSONResponse(handle_jsonrpc(core, actor, body))

    return Starlette(
        routes=[
            Route(AGENT_CARD_PATH, get_card, methods=["GET"]),
            Route(A2A_PATH, rpc, methods=["POST"]),
        ]
    )


def run_a2a_service(root, *, host: str = "127.0.0.1", port: int = 8123) -> int:
    """Run the A2A service under uvicorn until shutdown (§13.3, loopback)."""
    import uvicorn

    from .core import MemoryCore
    from .mcp_server import actor_from_env

    core = MemoryCore.open(root)
    actor = actor_from_env()
    base_url = f"http://{host}:{port}"
    app = create_a2a_app(core, actor, base_url=base_url)
    config = uvicorn.Config(app, host=host, port=port, lifespan="on")
    server = uvicorn.Server(config)
    server.run()
    return 0
