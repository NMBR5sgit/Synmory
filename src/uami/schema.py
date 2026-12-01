"""Shared record envelope, schema versioning, and compatibility checks.

Specification §7.1. Every persistent memory object uses one versioned
envelope. Rules enforced here:

* UUIDv7 identifiers.
* Semantic-versioned schema URI, with a published JSON Schema 2020-12
  document that mirrors these rules.
* Unknown optional fields and unknown extension data are preserved, never
  dropped, so a newer producer's data survives an older consumer.
* Records list non-optional capabilities in ``required_features``. A
  consumer that lacks one rejects the record with a structured error rather
  than misinterpreting it.
* Unknown major versions are rejected safely.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .canonical import content_hash, now_iso
from .errors import SchemaError, UnsupportedRequiredFeature, UnsupportedSchemaVersion
from .ids import is_uuid7

SCHEMA_MAJOR = 1
SCHEMA_MINOR = 0
SCHEMA_PATCH = 0
SCHEMA_VERSION = f"{SCHEMA_MAJOR}.{SCHEMA_MINOR}.{SCHEMA_PATCH}"
SCHEMA_URI = f"https://schemas.uami.dev/uami/record-envelope/{SCHEMA_VERSION}.json"

RECORD_TYPES = frozenset(
    {
        "episodic",
        "semantic",
        "entity",
        "relationship",
        "procedure",
        "task_state",
        "observation",
        "hypothesis",
        "causal_explanation",
        "goal",
        "decision",
        "review",
        "evidence",
        "mental_model",
        "artifact",
        "feedback",
    }
)

SUBTYPES = frozenset(
    {
        "event",
        "experience",
        "claim",
        "fact",
        "skill",
        "checkpoint",
        "belief",
        "prediction",
        "explanation",
        "commitment",
        "preference",
        "principle",
        "finding",
        "source",
        "synthesis",
        "reference",
        "evaluation",
        "merge_proposal",
        None,
    }
)

LIFECYCLE_STATES = (
    "active",
    "stale",
    "disputed",
    "superseded",
    "archived",
    "pending_deletion",
)

ACCESS_SCOPES = ("private", "agent", "namespace", "shared", "restricted", "exported")

CLAIM_TYPES = (
    "observation",
    "experiential",
    "factual",
    "procedural",
    "causal",
    "predictive",
    "normative",
    "evaluative",
    "hypothetical",
)

# Features this build can interpret. A record that declares anything outside
# this set cannot be consumed safely.
SUPPORTED_FEATURES = frozenset(
    {
        "uami.provenance.evidence_refs",
        "uami.temporal.bitemporal",
        "uami.relations.typed",
        "uami.procedure.steps",
        "uami.derived.dag",
        "uami.entity.merge_proposal",
    }
)

_SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


# --- published JSON Schema (2020-12) ---------------------------------------
#
# Kept as a Python literal so the runtime validator and the exported document
# can never disagree. `uami schema export` writes the same object to disk.

RECORD_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": SCHEMA_URI,
    "title": "UAMI record envelope",
    "type": "object",
    "additionalProperties": True,
    "required": [
        "id",
        "record_type",
        "schema_uri",
        "schema_version",
        "required_features",
        "namespace_id",
        "access_scope",
        "owner_id",
        "creator",
        "created_at",
        "updated_at",
        "payload",
        "provenance",
        "epistemics",
        "relationships",
        "revision",
        "lifecycle",
        "integrity",
        "retention",
        "security",
    ],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "record_type": {"type": "string", "enum": sorted(RECORD_TYPES)},
        "subtype": {"type": ["string", "null"]},
        "schema_uri": {"type": "string", "minLength": 1},
        "schema_version": {
            "type": "string",
            "pattern": r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$",
        },
        "required_features": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "uniqueItems": True,
        },
        "namespace_id": {"type": "string", "minLength": 1},
        "access_scope": {"type": "string", "enum": list(ACCESS_SCOPES)},
        "owner_id": {"type": "string", "minLength": 1},
        "creator": {
            "type": "object",
            "required": ["actor_id", "kind"],
            "properties": {
                "actor_id": {"type": "string", "minLength": 1},
                "kind": {"type": "string", "enum": ["human", "agent", "system"]},
                "agent_id": {"type": ["string", "null"]},
                "framework": {"type": ["string", "null"]},
                "instance_id": {"type": ["string", "null"]},
                "model": {"type": ["string", "null"]},
            },
            "additionalProperties": True,
        },
        "created_at": {"type": "string", "format": "date-time"},
        "updated_at": {"type": "string", "format": "date-time"},
        "event_time": {"type": ["string", "null"], "format": "date-time"},
        "observed_at": {"type": ["string", "null"], "format": "date-time"},
        "valid_from": {"type": ["string", "null"], "format": "date-time"},
        "valid_until": {"type": ["string", "null"], "format": "date-time"},
        "payload": {"type": "object"},
        "provenance": {
            "type": "object",
            "required": ["actor_id", "operation_id"],
            "properties": {
                "source": {"type": ["string", "null"]},
                "actor_id": {"type": "string", "minLength": 1},
                "agent_id": {"type": ["string", "null"]},
                "instance_id": {"type": ["string", "null"]},
                "session_id": {"type": ["string", "null"]},
                "operation_id": {"type": "string", "minLength": 1},
                "evidence_refs": {"type": "array", "items": {"type": "string"}},
                "method": {"type": ["string", "null"]},
            },
            "additionalProperties": True,
        },
        "epistemics": {
            "type": "object",
            "required": ["claim_type", "confidence", "authority", "validation_state"],
            "properties": {
                "claim_type": {"type": "string", "enum": list(CLAIM_TYPES)},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "authority": {
                    "type": "string",
                    "enum": [
                        "user_confirmed",
                        "verified",
                        "established",
                        "agent_observed",
                        "proposed",
                        "hypothesis",
                        "rejected",
                        "superseded",
                    ],
                },
                "validation_state": {
                    "type": "string",
                    "enum": ["unvalidated", "in_review", "validated", "refuted", "expired"],
                },
                "uncertainty": {"type": ["string", "null"]},
                "validation_events": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
            "additionalProperties": True,
        },
        "relationships": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["rel_type", "target_id"],
                "properties": {
                    "rel_type": {"type": "string", "minLength": 1},
                    "target_id": {"type": "string", "minLength": 1},
                    "direction": {"type": "string", "enum": ["out", "in"]},
                },
                "additionalProperties": True,
            },
        },
        "revision": {
            "type": "object",
            "required": ["number", "root_id"],
            "properties": {
                "number": {"type": "integer", "minimum": 1},
                "root_id": {"type": "string"},
                "parent_id": {"type": ["string", "null"]},
                "supersedes_id": {"type": ["string", "null"]},
            },
            "additionalProperties": True,
        },
        "lifecycle": {"type": "string", "enum": list(LIFECYCLE_STATES)},
        "integrity": {
            "type": "object",
            "required": ["content_hash"],
            "properties": {
                "content_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "previous_hash": {"type": ["string", "null"]},
                "event_ids": {"type": "array", "items": {"type": "string"}},
            },
            "additionalProperties": True,
        },
        "retention": {
            "type": "object",
            "required": ["retention_class"],
            "properties": {
                "retention_class": {
                    "type": "string",
                    "enum": ["ephemeral", "standard", "long", "permanent", "legal_hold"],
                },
                "expires_at": {"type": ["string", "null"], "format": "date-time"},
            },
            "additionalProperties": True,
        },
        "security": {
            "type": "object",
            "required": ["classification"],
            "properties": {
                "classification": {
                    "type": "string",
                    "enum": ["public", "internal", "private", "restricted", "secret"],
                },
                "policy_ref": {"type": ["string", "null"]},
            },
            "additionalProperties": True,
        },
    },
}


def parse_semver(version: str) -> tuple[int, int, int]:
    match = _SEMVER_RE.match(version or "")
    if not match:
        raise SchemaError(f"invalid semantic version: {version!r}")
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def assert_schema_compatible(
    version: str,
    required_features: list[str] | tuple[str, ...] = (),
) -> None:
    """Reject records this build cannot safely interpret.

    Minor versions are additive by contract, so a newer minor is accepted as
    long as no unsupported required feature is declared. A different major is
    always rejected.
    """
    major, _minor, _patch = parse_semver(version)
    if major != SCHEMA_MAJOR:
        raise UnsupportedSchemaVersion(
            f"unsupported schema major version {major}; this build supports "
            f"{SCHEMA_MAJOR}.x",
            schema_version=version,
            supported_major=SCHEMA_MAJOR,
        )
    unsupported = sorted(set(required_features) - SUPPORTED_FEATURES)
    if unsupported:
        raise UnsupportedRequiredFeature(
            "record requires capabilities this build does not support: "
            + ", ".join(unsupported),
            unsupported_features=unsupported,
            schema_version=version,
        )


@dataclass
class MemoryRecord:
    """In-memory form of the shared envelope."""

    id: str
    record_type: str
    namespace_id: str
    payload: dict[str, Any]
    owner_id: str
    creator: dict[str, Any]
    provenance: dict[str, Any]
    epistemics: dict[str, Any]
    subtype: str | None = None
    schema_version: str = SCHEMA_VERSION
    schema_uri: str = SCHEMA_URI
    required_features: list[str] = field(default_factory=list)
    access_scope: str = "namespace"
    created_at: str = ""
    updated_at: str = ""
    event_time: str | None = None
    observed_at: str | None = None
    valid_from: str | None = None
    valid_until: str | None = None
    relationships: list[dict[str, Any]] = field(default_factory=list)
    revision: dict[str, Any] = field(
        default_factory=lambda: {"number": 1, "root_id": "", "parent_id": None, "supersedes_id": None}
    )
    lifecycle: str = "active"
    retention: dict[str, Any] = field(default_factory=lambda: {"retention_class": "standard"})
    security: dict[str, Any] = field(
        default_factory=lambda: {"classification": "internal"}
    )
    integrity: dict[str, Any] = field(default_factory=dict)
    extensions: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = now_iso()
        if not self.updated_at:
            self.updated_at = self.created_at
        if not self.revision.get("root_id"):
            self.revision["root_id"] = self.id

    def body(self) -> dict[str, Any]:
        """Envelope without the integrity block (the hash input)."""
        doc: dict[str, Any] = {
            "id": self.id,
            "record_type": self.record_type,
            "subtype": self.subtype,
            "schema_uri": self.schema_uri,
            "schema_version": self.schema_version,
            "required_features": list(self.required_features),
            "namespace_id": self.namespace_id,
            "access_scope": self.access_scope,
            "owner_id": self.owner_id,
            "creator": self.creator,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "event_time": self.event_time,
            "observed_at": self.observed_at,
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
            "payload": self.payload,
            "provenance": self.provenance,
            "epistemics": self.epistemics,
            "relationships": self.relationships,
            "revision": self.revision,
            "lifecycle": self.lifecycle,
            "retention": self.retention,
            "security": self.security,
        }
        # Unknown optional fields from a newer producer are preserved.
        for key, value in self.extensions.items():
            doc.setdefault(key, value)
        return doc

    def to_dict(self) -> dict[str, Any]:
        doc = self.body()
        digest = content_hash(doc)
        integrity = dict(self.integrity)
        integrity["content_hash"] = digest
        integrity.setdefault("previous_hash", None)
        integrity.setdefault("event_ids", [])
        doc["integrity"] = integrity
        return doc

    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> "MemoryRecord":
        known = {
            "id",
            "record_type",
            "subtype",
            "schema_uri",
            "schema_version",
            "required_features",
            "namespace_id",
            "access_scope",
            "owner_id",
            "creator",
            "created_at",
            "updated_at",
            "event_time",
            "observed_at",
            "valid_from",
            "valid_until",
            "payload",
            "provenance",
            "epistemics",
            "relationships",
            "revision",
            "lifecycle",
            "integrity",
            "retention",
            "security",
        }
        data = {key: value for key, value in doc.items() if key in known}
        extras = {key: value for key, value in doc.items() if key not in known}
        record = cls(**data)
        record.extensions = extras
        return record


def validate_record(doc: dict[str, Any], *, check_compat: bool = True) -> dict[str, Any]:
    """Validate a serialized envelope. Returns the document for chaining."""
    from jsonschema import Draft202012Validator

    errors = sorted(
        Draft202012Validator(RECORD_SCHEMA).iter_errors(doc),
        key=lambda err: list(err.absolute_path),
    )
    if errors:
        first = errors[0]
        location = ".".join(str(part) for part in first.absolute_path) or "<root>"
        raise SchemaError(
            f"record envelope invalid at {location}: {first.message}",
            path=location,
            validator=first.validator,
        )

    if not is_uuid7(doc["id"]):
        raise SchemaError(f"record id must be a UUIDv7, got {doc['id']!r}")
    if check_compat:
        assert_schema_compatible(
            doc["schema_version"], doc.get("required_features", [])
        )
    expected = content_hash(
        {key: value for key, value in doc.items() if key != "integrity"}
    )
    actual = doc["integrity"]["content_hash"]
    if expected != actual:
        raise SchemaError(
            "content hash mismatch: record was modified after hashing",
            expected=expected,
            actual=actual,
        )
    return doc
