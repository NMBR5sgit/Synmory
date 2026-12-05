"""OAuth scope -> core permission mapping for the remote service (spec §13.7).

Least privilege: a remote client acts with exactly the core permissions its
token scopes imply, never the full agent permission set. An OAuth scope that
does not map to any permission (e.g. ``sync.read``) grants nothing by itself;
it only opens the corresponding API surface.

``sync.write`` implies the write permissions because the outbox upload path is
the agent's own write channel: the client is already bound to exactly one
logical agent identity (``client_name`` at registration), so the sync path
carries the same authority the agent would have locally.
"""

from __future__ import annotations

from typing import Any, Iterable

from ..identity import Actor

SCOPE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "memory.read": ("memory.read", "memory.search"),
    "memory.write": ("memory.write.experience", "memory.propose", "memory.update.own"),
    "sync.write": ("memory.write.experience", "memory.propose", "memory.update.own"),
}

# Scopes a remote client may request. ``memory.admin`` opens /api/admin/*;
# it is deliberately not part of the default registration scope set.
REMOTE_SCOPES: tuple[str, ...] = (
    "memory.read",
    "memory.write",
    "sync.read",
    "sync.write",
    "memory.admin",
)


def scope_permissions(scopes: Iterable[str]) -> frozenset[str]:
    """Core permissions implied by a set of OAuth scopes."""
    permissions: set[str] = set()
    for scope in scopes:
        permissions.update(SCOPE_PERMISSIONS.get(scope, ()))
    return frozenset(permissions)


def actor_with_scopes(
    agent_id: str,
    *,
    instance_id: str | None = None,
    scopes: Iterable[str],
    namespace_id: str = "shared",
) -> Actor:
    """Actor for one authenticated remote session.

    ``namespaces`` grants the agent its own namespace plus ``shared``; records
    in other agents' namespaces are reported not-found (no disclosure).
    """
    return Actor(
        id=agent_id,
        kind="agent",
        display_name=agent_id,
        agent_id=agent_id,
        instance_id=instance_id,
        namespaces=frozenset({agent_id, namespace_id}),
        permissions=scope_permissions(scopes),
    )


def actor_from_access_token(token: Any) -> Actor:
    """Actor for an authenticated MCP session from its access token.

    The token's ``subject`` (the agent identity bound at registration) is the
    logical agent; the ``client_id`` identifies the installation.
    """
    subject = token.subject or token.client_id
    return actor_with_scopes(
        str(subject),
        instance_id=str(token.client_id),
        scopes=tuple(token.scopes or ()),
    )
