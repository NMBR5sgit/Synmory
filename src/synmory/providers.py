"""Phase 5 (P5-4, §20): model/provider portability (principle 12).

Principle 12: the engine must not be locked to one model provider; slots for
the model-backed stages (embedding, reranker, llm) are explicit so an
operator can see what runs where and swap providers without losing data.

The registry is deliberately small today: the deterministic engine has no
external models yet, so the only known provider per slot is ``none`` (the
engine's built-in behavior — lexical + vector-free fusion, the documented
deterministic reranker weights, and verbatim reflect synthesis). Selecting a
provider is configuration, not code: a providers document lives in the root
config (``config/synmory.json``) and is validated against the registry before
it is ever trusted.

Portability proof (principle 12): the providers document is attached to the
data root, never to an agent identity. Records retained by one framework/
model are retrieved by another with the same provider selection.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from .errors import SynmoryError

PROVIDERS_SCHEMA_VERSION = "synmory.providers.v1"

# The three model-backed slots a deployment could delegate to.
PROVIDER_SLOTS: tuple[str, ...] = ("embedding", "reranker", "llm")

# "none" = no external model; the engine's built-in deterministic behavior.
NONE_PROVIDER = "none"

# The registry: every slot the engine knows, every provider per slot, and
# the version each provider implements. Unknown slots, providers, or
# versions fail validation visibly (no silent fallback).
BUILTIN_PROVIDERS: dict[str, dict[str, str]] = {
    "embedding": {"none": "1"},
    "reranker": {"none": "1"},
    "llm": {"none": "1"},
}

CONFIG_FILE = "config/synmory.json"
PROVIDERS_KEY = "providers"

__all__ = [
    "BUILTIN_PROVIDERS",
    "NONE_PROVIDER",
    "PROVIDERS_SCHEMA_VERSION",
    "PROVIDER_SLOTS",
    "default_providers_document",
    "load_providers",
    "save_providers",
    "validate_providers",
]


def default_providers_document() -> dict[str, Any]:
    """The registry's built-in document: every slot on the deterministic
    engine's ``none`` provider, version 1."""
    return {
        "schema": PROVIDERS_SCHEMA_VERSION,
        "slots": {
            slot: {"provider": NONE_PROVIDER, "version": "1"}
            for slot in PROVIDER_SLOTS
        },
    }


def validate_providers(doc: Any) -> list[str]:
    """Validate a providers document against the registry.

    Returns a list of human-readable problems (empty = valid). Unknown slots,
    unknown providers, and wrong versions all fail visibly — principle 12
    requires that a deployment can see exactly what will run.
    """
    if not isinstance(doc, dict):
        return ["providers document must be an object"]
    problems: list[str] = []
    if doc.get("schema") != PROVIDERS_SCHEMA_VERSION:
        problems.append(
            f"schema must be {PROVIDERS_SCHEMA_VERSION!r}, "
            f"got {doc.get('schema')!r}"
        )
    slots = doc.get("slots")
    if not isinstance(slots, dict):
        problems.append("slots must be an object")
        return problems
    for slot in PROVIDER_SLOTS:
        if slot not in slots:
            problems.append(f"slot {slot!r} is missing")
            continue
        entry = slots[slot]
        if not isinstance(entry, dict):
            problems.append(f"slot {slot!r} must be an object")
            continue
        provider = entry.get("provider")
        version = entry.get("version")
        if not isinstance(provider, str) or not provider:
            problems.append(f"slot {slot!r}: provider must be a non-empty string")
            continue
        known = BUILTIN_PROVIDERS[slot]
        if provider not in known:
            problems.append(
                f"slot {slot!r}: unknown provider {provider!r} "
                f"(known: {sorted(known)})"
            )
            continue
        expected = known[provider]
        if not isinstance(version, str) or version != expected:
            problems.append(
                f"slot {slot!r}: provider {provider!r} requires version "
                f"{expected!r}, got {version!r}"
            )
    for slot in slots:
        if slot not in PROVIDER_SLOTS:
            problems.append(f"unknown slot {slot!r}")
    return problems


def _read_config_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_providers(root: Path) -> tuple[dict[str, Any], list[str]]:
    """Load the providers document from ``root/config/synmory.json``.

    A root without a config file (or without a ``providers`` section) gets
    the registry defaults, which are valid by construction. A stored
    document is never silently repaired: problems are reported so the
    operator can see it.
    """
    config = _read_config_file(Path(root) / CONFIG_FILE)
    doc = config.get(PROVIDERS_KEY)
    if doc is None:
        return default_providers_document(), []
    return doc, validate_providers(doc)


def save_providers(root: Path, doc: dict[str, Any]) -> dict[str, Any]:
    """Validate, then persist the providers document under the config's
    ``providers`` key.

    Fails visibly (``SynmoryError``) when validation reports problems —
    the file is never written with a document the registry does not
    recognize. Existing config keys are preserved.
    """
    problems = validate_providers(doc)
    if problems:
        raise SynmoryError(
            "providers document failed validation: " + "; ".join(problems)
        )
    stored = deepcopy(doc)
    path = Path(root) / CONFIG_FILE
    existing = _read_config_file(path)
    existing[PROVIDERS_KEY] = stored
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(existing, indent=2, sort_keys=True, ensure_ascii=False),
        encoding="utf-8",
    )
    return stored
