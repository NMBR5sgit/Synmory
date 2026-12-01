"""Actor identity and permissions.

Identity is separate from model and runtime instance (spec 8.1). An agent
restart creates a new instance but resumes the same logical agent identity.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import AuthorizationError

PERMISSIONS = frozenset(
    {
        "memory.read",
        "memory.search",
        "memory.write.experience",
        "memory.propose",
        "memory.update.own",
        "memory.relate",
        "memory.review",
        "memory.promote",
        "memory.admin",
        "memory.export",
    }
)

_AGENT_PERMISSIONS = frozenset(
    {
        "memory.read",
        "memory.search",
        "memory.write.experience",
        "memory.propose",
        "memory.update.own",
        "memory.relate",
    }
)


@dataclass(frozen=True)
class Actor:
    """A verified caller identity.

    ``namespaces`` is the set of logical scopes the actor may touch. Reads
    outside it are reported as not-found to avoid disclosure.
    """

    id: str
    kind: str  # "human" | "agent" | "system"
    display_name: str = ""
    agent_id: str | None = None
    framework: str | None = None
    instance_id: str | None = None
    model: str | None = None
    namespaces: frozenset[str] = field(default_factory=lambda: frozenset({"shared"}))
    permissions: frozenset[str] = field(default_factory=lambda: _AGENT_PERMISSIONS)

    @property
    def is_human(self) -> bool:
        return self.kind == "human"

    @property
    def is_agent(self) -> bool:
        return self.kind == "agent"

    def can(self, permission: str) -> bool:
        return self.kind in {"human", "system"} and permission in self.permissions or (
            permission in self.permissions
        )

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise AuthorizationError(
                f"actor {self.id!r} lacks permission {permission!r}"
            )

    def may_access(self, namespace_id: str) -> bool:
        return namespace_id in self.namespaces or "*" in self.namespaces


def human_actor(
    actor_id: str,
    *,
    display_name: str = "",
    namespaces: frozenset[str] | None = None,
) -> Actor:
    return Actor(
        id=actor_id,
        kind="human",
        display_name=display_name,
        namespaces=namespaces or frozenset({"shared"}),
        permissions=PERMISSIONS,
    )


def agent_actor(
    agent_id: str,
    *,
    instance_id: str | None = None,
    framework: str | None = None,
    model: str | None = None,
    namespaces: frozenset[str] | None = None,
) -> Actor:
    return Actor(
        id=agent_id,
        kind="agent",
        display_name=agent_id,
        agent_id=agent_id,
        framework=framework,
        instance_id=instance_id,
        model=model,
        namespaces=namespaces or frozenset({"shared"}),
        permissions=_AGENT_PERMISSIONS,
    )


def may_read(actor: Actor, doc: dict) -> bool:
    """Authorization for one stored envelope. Enforced in the core, not UI."""
    if not actor.may_access(doc.get("namespace_id", "")):
        return False
    security = doc.get("security", {})
    scope = doc.get("access_scope", "namespace")
    if security.get("classification") == "secret" and not actor.is_human:
        return False
    if scope == "private" and doc.get("owner_id") != actor.id and not actor.is_human:
        return False
    if scope == "restricted" and doc.get("owner_id") != actor.id:
        return actor.is_human or actor.can("memory.admin")
    if scope == "exported" and not actor.can("memory.export"):
        return actor.is_human
    return True
