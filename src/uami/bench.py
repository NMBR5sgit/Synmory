"""Reproducible micro-benchmark for the provisional Phase 1 budgets.

Measures only what it actually runs: the durable local retain path and the
warm exact/lexical context path. No numbers are inferred or copied.
"""

from __future__ import annotations

import math
import platform
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from .core import MemoryCore
from .identity import Actor


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def _summary(values: list[float]) -> dict[str, float]:
    return {
        "p50_ms": round(percentile(values, 0.50), 3),
        "p95_ms": round(percentile(values, 0.95), 3),
        "p99_ms": round(percentile(values, 0.99), 3),
        "max_ms": round(max(values), 3) if values else 0.0,
        "count": len(values),
    }


def run_bench(core: MemoryCore, actor: Actor, *, iterations: int = 50) -> dict[str, Any]:
    retain_ms: list[float] = []
    context_ms: list[float] = []
    for index in range(iterations):
        payload = {
            "title": f"Benchmark procedure {index}",
            "steps": [
                {"action": "check readiness"},
                {"action": "restart the local memory service"},
            ],
            "tags": ["benchmark", "restart", "service"],
        }
        started = time.perf_counter()
        core.retain(
            actor, "procedure", payload, namespace_id="bench", access_scope="namespace"
        )
        retain_ms.append((time.perf_counter() - started) * 1000)

    for _ in range(iterations):
        started = time.perf_counter()
        core.context(actor, "restart the local memory service", namespaces=["bench"])
        context_ms.append((time.perf_counter() - started) * 1000)

    sqlite_version = sqlite3.sqlite_version
    return {
        "measured": True,
        "iterations": iterations,
        "profile": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "sqlite": sqlite_version,
            "data_dir": str(core.root) if core.root else None,
            "journal_mode": core.store.journal_mode(),
        },
        "retain": _summary(retain_ms),
        "context": _summary(context_ms),
        "targets": {"retain_p95_ms": 50.0, "context_p95_ms": 300.0},
        "within_targets": (
            percentile(retain_ms, 0.95) < 50.0
            and percentile(context_ms, 0.95) < 300.0
        ),
    }
