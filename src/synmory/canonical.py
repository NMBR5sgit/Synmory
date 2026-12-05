"""Canonical serialization helpers.

Content hashes and integrity chains must be reproducible across processes,
platforms, and Python versions, so every hash input is canonical JSON with
sorted keys, no insignificant whitespace, and ASCII-safe encoding.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any


def canonical_json(value: Any) -> str:
    """Return canonical JSON text for hashing and equality checks."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_hash(value: Any) -> str:
    return sha256_hex(canonical_json(value))


def chain_hash(prev_hash: str, value: Any) -> str:
    return sha256_hex(prev_hash + canonical_json(value))


def payload_hash(record_type: str, payload: Any, namespace_id: str) -> str:
    """Stable content identity of a capture, for dedupe (CM-17).

    Covers record type, payload, and namespace only, so the same observation
    captured again hashes equal regardless of record id, timestamps,
    provenance, epistemics, or which actor captured it.
    """
    return content_hash(
        {
            "record_type": record_type,
            "payload": payload,
            "namespace_id": namespace_id,
        }
    )


GENESIS_HASH = "0" * 64


def now_iso() -> str:
    """UTC RFC 3339 timestamp with millisecond precision."""
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def parse_iso(value: str) -> datetime:
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp is not timezone-aware: {value!r}")
    return parsed


def iso_after(seconds: float) -> str:
    from datetime import timedelta

    return (
        (datetime.now(timezone.utc) + timedelta(seconds=seconds))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
