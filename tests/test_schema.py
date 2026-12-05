from __future__ import annotations

import json
from pathlib import Path

import pytest

from synmory.canonical import content_hash
from synmory.errors import SchemaError, UnsupportedRequiredFeature, UnsupportedSchemaVersion
from synmory.ids import uuid7_str
from synmory.schema import (
    RECORD_SCHEMA,
    SCHEMA_VERSION,
    MemoryRecord,
    assert_schema_compatible,
    parse_semver,
    validate_record,
)

REPO = Path(__file__).resolve().parents[1]


def sample() -> MemoryRecord:
    return MemoryRecord(
        id=uuid7_str(),
        record_type="procedure",
        subtype="skill",
        namespace_id="shared",
        payload={"title": "sample", "steps": [{"action": "do it"}]},
        owner_id="agent:alpha",
        creator={"actor_id": "agent:alpha", "kind": "agent"},
        provenance={"actor_id": "agent:alpha", "operation_id": uuid7_str()},
        epistemics={
            "claim_type": "procedural",
            "confidence": 0.6,
            "authority": "agent_observed",
            "validation_state": "unvalidated",
        },
    )


def test_valid_record_round_trip() -> None:
    doc = sample().to_dict()
    validate_record(doc)
    restored = MemoryRecord.from_dict(doc)
    assert restored.to_dict() == doc


def test_tampering_breaks_content_hash() -> None:
    doc = sample().to_dict()
    doc["payload"]["title"] = "changed after commit"
    with pytest.raises(SchemaError, match="content hash"):
        validate_record(doc)


def test_unknown_major_is_rejected() -> None:
    with pytest.raises(UnsupportedSchemaVersion):
        assert_schema_compatible("2.0.0")


def test_newer_minor_is_additive_and_accepted() -> None:
    assert_schema_compatible("1.7.3")


def test_unknown_required_feature_is_rejected() -> None:
    with pytest.raises(UnsupportedRequiredFeature) as excinfo:
        assert_schema_compatible("1.0.0", ["quantum.entanglement.v9"])
    assert "quantum.entanglement.v9" in excinfo.value.detail["unsupported_features"]


def test_unknown_optional_fields_are_preserved() -> None:
    first = MemoryRecord.from_dict(sample().to_dict())
    first.extensions["future_optional_block"] = {"kept": True, "n": 3}
    doc = first.to_dict()
    validate_record(doc)
    second = MemoryRecord.from_dict(doc)
    assert second.extensions["future_optional_block"] == {"kept": True, "n": 3}
    assert "future_optional_block" in second.to_dict()


def test_semver_parser() -> None:
    assert parse_semver("1.2.3") == (1, 2, 3)
    with pytest.raises(SchemaError):
        parse_semver("1.2")
    with pytest.raises(SchemaError):
        parse_semver("01.2.3")


def test_unknown_relationship_type_is_preserved() -> None:
    record = sample()
    record.relationships = [{"rel_type": "future_typed_edge", "target_id": uuid7_str()}]
    doc = record.to_dict()
    validate_record(doc)
    assert doc["relationships"][0]["rel_type"] == "future_typed_edge"


def test_published_json_schema_matches_runtime() -> None:
    published = REPO / "schemas" / f"record-envelope-{SCHEMA_VERSION}.json"
    assert published.exists(), "published JSON Schema is missing; run 'synmory schema export'"
    assert json.loads(published.read_text(encoding="utf-8")) == RECORD_SCHEMA
    assert RECORD_SCHEMA["$schema"].endswith("2020-12/schema")


def test_content_hash_is_canonical() -> None:
    left = {"b": 1, "a": [1, 2]}
    right = {"a": [1, 2], "b": 1}
    assert content_hash(left) == content_hash(right)
