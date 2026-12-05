"""Phase 5 adapter SDK (P5-1/P5-2, §20).

Public API:
- ``ADAPTER_SCHEMA_VERSION``, ``ADAPTER_FRAMEWORKS``, ``CLIENT_CONFIG_PATHS``
- ``build_descriptor(framework, root, *, agent_id, namespaces)``
- ``validate_descriptor(doc) -> list[str]``
- ``verify_server(descriptor, *, timeout) -> report``
- ``onboarding_bundle(framework, root, *, agent_id, namespaces) -> doc``
- ``run_conformance(descriptor, *, timeout) -> report``

The descriptor and the bundle are data, not actions: they carry the server
command and client-specific fragments; applying a fragment is the
installer's or the human's job, never this package's.
"""

from __future__ import annotations

from .conformance import run_conformance
from .contract import (
    ADAPTER_FRAMEWORKS,
    ADAPTER_SCHEMA_VERSION,
    CLIENT_CONFIG_PATHS,
    build_descriptor,
    validate_descriptor,
)
from .lifecycle import EXPECTED_TOOLS, verify_server
from .onboarding import onboarding_bundle

__all__ = [
    "ADAPTER_FRAMEWORKS",
    "ADAPTER_SCHEMA_VERSION",
    "CLIENT_CONFIG_PATHS",
    "EXPECTED_TOOLS",
    "build_descriptor",
    "onboarding_bundle",
    "run_conformance",
    "validate_descriptor",
    "verify_server",
]
