"""Reproducible micro-benchmark for the provisional Phase 1 budgets.

Measures only what it actually runs: the durable local retain path and the
warm exact/lexical context path. No numbers are inferred or copied.
"""

from __future__ import annotations

import math
import platform
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from .core import MemoryCore
from .errors import StorageError
from .identity import Actor, may_read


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


def _summary_with_throughput(values: list[float]) -> dict[str, Any]:
    summary = _summary(values)
    total_ms = sum(values)
    summary["throughput_ops_per_s"] = (
        round(len(values) * 1000.0 / total_ms, 3) if total_ms > 0 else 0.0
    )
    return summary


def run_full_bench(
    core: MemoryCore,
    actor: Actor,
    *,
    corpus_size: int = 300,
    iterations: int = 40,
) -> dict[str, Any]:
    """Phase 7 (P7-1): full operation-matrix benchmark.

    Builds a deterministic corpus (``corpus_size`` records across three
    record types), then measures a matrix of core operations at steady
    state: retain, search, context, get, history, relate, and revise.
    Every number is measured on this store; nothing is inferred.

    Operations run in per-operation batches (not interleaved) so each
    percentile is not mixed with another operation's cost profile.

    With ``corpus_size=None`` the bench runs in **loaded mode**: it
    measures the same operation matrix against an already-populated store
    (identical-data comparisons across storage devices). Read operations
    target existing live records; write operations land on fresh records in
    the ``bench`` namespace, so pre-existing data is never mutated.
    """
    if corpus_size is None:
        return _run_loaded_bench(core, actor, iterations=iterations)

    # --- corpus build (also the "retain on a growing store" measurement) ---
    build_ms: list[float] = []
    record_ids: list[str] = []
    type_counts: dict[str, int] = {}
    for index in range(corpus_size):
        if index % 3 == 0:
            payload = {
                "text": (
                    f"Benchmark fact {index}: the memory service commit path "
                    "uses a durable journal with wal mode and full sync."
                ),
            }
            rtype = "semantic"
        elif index % 3 == 1:
            payload = {
                "title": f"Benchmark procedure {index}",
                "steps": [
                    {"action": f"step one for corpus record {index}"},
                    {"action": "verify the result and record the outcome"},
                ],
                "tags": ["benchmark", "corpus"],
            }
            rtype = "procedure"
        else:
            payload = {
                "text": (
                    f"Benchmark episode {index}: an agent observed a sync stall "
                    "during the nightly drain window and recorded it."
                ),
            }
            rtype = "episodic"
        type_counts[rtype] = type_counts.get(rtype, 0) + 1
        started = time.perf_counter()
        rec = core.retain(
            actor, rtype, payload, namespace_id="bench", access_scope="namespace"
        )
        build_ms.append((time.perf_counter() - started) * 1000)
        record_ids.append(rec["id"])

    # Stable read targets: spread across the corpus so every operation
    # touches different records without a random generator (reproducible).
    stride = max(1, corpus_size // iterations)
    targets = [record_ids[i * stride] for i in range(iterations)]

    query = "nightly drain window sync stall memory service"

    # Warm-up: prime query plans / index scans outside the measurements.
    for _ in range(2):
        core.search(actor, query, namespaces=["bench"])
        core.context(actor, query, namespaces=["bench"])

    ops: dict[str, list[float]] = {
        "retain": [],
        "search": [],
        "context": [],
        "get": [],
        "history": [],
        "relate": [],
        "revise": [],
    }

    for i in range(iterations):
        started = time.perf_counter()
        core.retain(
            actor,
            "semantic",
            {"text": f"Benchmark late arrival {i}: recorded after corpus build."},
            namespace_id="bench",
            access_scope="namespace",
        )
        ops["retain"].append((time.perf_counter() - started) * 1000)

    for i, rid in enumerate(targets):
        started = time.perf_counter()
        core.search(
            actor, f"benchmark record {i % 3} corpus", namespaces=["bench"]
        )
        ops["search"].append((time.perf_counter() - started) * 1000)

    for i in range(iterations):
        started = time.perf_counter()
        core.context(
            actor, f"benchmark record {i % 3} corpus drain window", namespaces=["bench"]
        )
        ops["context"].append((time.perf_counter() - started) * 1000)

    for i, rid in enumerate(targets):
        started = time.perf_counter()
        core.get(actor, rid)
        ops["get"].append((time.perf_counter() - started) * 1000)

    for i, rid in enumerate(targets):
        started = time.perf_counter()
        core.history(actor, rid)
        ops["history"].append((time.perf_counter() - started) * 1000)

    for i in range(iterations):
        a = targets[i % len(targets)]
        b = targets[(i + 1) % len(targets)]
        started = time.perf_counter()
        core.relate(actor, a, b, "supports")
        ops["relate"].append((time.perf_counter() - started) * 1000)

    for i, rid in enumerate(targets):
        started = time.perf_counter()
        core.revise(
            actor,
            rid,
            patch={"text": f"Benchmark revised content for iteration {i}."},
            reason="full benchmark revise operation",
        )
        ops["revise"].append((time.perf_counter() - started) * 1000)

    live_docs = core.store.iter_live_docs()
    relations = core.store.iter_relation_rows()
    sqlite_version = sqlite3.sqlite_version
    return {
        "measured": True,
        "bench": "full",
        "iterations": iterations,
        "corpus": {
            "size": corpus_size,
            "record_types": type_counts,
            "build_retain": _summary_with_throughput(build_ms),
            "live_records_after": len(live_docs),
            "relation_rows_after": len(relations),
        },
        "operations": {
            name: _summary_with_throughput(values)
            for name, values in ops.items()
        },
        "profile": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "sqlite": sqlite_version,
            "data_dir": str(core.root) if core.root else None,
            "journal_mode": core.store.journal_mode(),
        },
        "notes": (
            "All values measured on this store during this run. Per-operation "
            "batches are sequential; no interleaving. Targets are advisory on "
            "this volume per ADR-0004 (internal SATA spinning drive; ADR-0004 "
            "amendment 2026-12-02)."
        ),
    }


def _loaded_query(live_docs: list[dict[str, Any]]) -> str:
    """Deterministic search query derived from the store's own content.

    Takes the first significant words of the earliest live records so the
    exact same query is produced on every device for identical stores. Falls
    back to a fixed phrase when no payload text is found.
    """
    tokens: list[str] = []
    for doc in live_docs[:10]:
        payload = doc.get("payload") or {}
        for key in ("text", "title", "question", "summary", "statement"):
            value = payload.get(key)
            if not isinstance(value, str):
                continue
            for word in re.findall(r"[a-z0-9]{4,}", value.casefold()):
                if word not in tokens:
                    tokens.append(word)
        if len(tokens) >= 4:
            break
    return " ".join(tokens[:4]) if tokens else "memory service benchmark"


def _run_loaded_bench(
    core: MemoryCore,
    actor: Actor,
    *,
    iterations: int,
) -> dict[str, Any]:
    """Loaded-mode operation matrix: benchmark an already-populated store.

    Read operations target the store's existing live records (permission-
    safe, via ``may_read``); write operations land on fresh records in the
    ``bench`` namespace so pre-existing data is never mutated. This makes
    identical-data comparisons across storage devices possible: the same
    operation mix is exercised against the same starting store.
    """
    live_docs = core.store.iter_live_docs()
    readable = [doc for doc in live_docs if may_read(actor, doc)]
    if not readable:
        raise StorageError(
            "loaded bench requires at least one live record readable by the "
            f"actor {actor.id!r} (store has {len(live_docs)} live records)"
        )

    stride = max(1, len(readable) // iterations)
    targets = [
        readable[min(i * stride, len(readable) - 1)]["id"] for i in range(iterations)
    ]
    query = _loaded_query(readable)

    # Warm-up: prime query plans / index scans outside the measurements.
    for _ in range(2):
        core.search(actor, query)
        core.context(actor, query)

    # Write targets: fresh records so pre-existing data is never mutated.
    setup_ids: list[str] = []
    for i in range(iterations * 2):
        rec = core.retain(
            actor,
            "semantic",
            {"text": f"Loaded-bench setup record {i} for the operation matrix."},
            namespace_id="bench",
            access_scope="namespace",
        )
        setup_ids.append(rec["id"])
    pair_a = setup_ids[0::2]
    pair_b = setup_ids[1::2]

    ops: dict[str, list[float]] = {
        "retain": [],
        "search": [],
        "context": [],
        "get": [],
        "history": [],
        "relate": [],
        "revise": [],
    }

    for i in range(iterations):
        started = time.perf_counter()
        core.retain(
            actor,
            "semantic",
            {"text": f"Loaded-bench late arrival {i}: recorded on a populated store."},
            namespace_id="bench",
            access_scope="namespace",
        )
        ops["retain"].append((time.perf_counter() - started) * 1000)

    for i in range(iterations):
        started = time.perf_counter()
        core.search(actor, query)
        ops["search"].append((time.perf_counter() - started) * 1000)

    for i in range(iterations):
        started = time.perf_counter()
        core.context(actor, query)
        ops["context"].append((time.perf_counter() - started) * 1000)

    for i, rid in enumerate(targets):
        started = time.perf_counter()
        core.get(actor, rid)
        ops["get"].append((time.perf_counter() - started) * 1000)

    for i, rid in enumerate(targets):
        started = time.perf_counter()
        core.history(actor, rid)
        ops["history"].append((time.perf_counter() - started) * 1000)

    for i in range(iterations):
        started = time.perf_counter()
        core.relate(actor, pair_a[i], pair_b[i], "supports")
        ops["relate"].append((time.perf_counter() - started) * 1000)

    for i, rid in enumerate(pair_b):
        started = time.perf_counter()
        core.revise(
            actor,
            rid,
            patch={"text": f"Loaded-bench revised content for iteration {i}."},
            reason="loaded benchmark revise operation",
        )
        ops["revise"].append((time.perf_counter() - started) * 1000)

    live_after = core.store.iter_live_docs()
    relations = core.store.iter_relation_rows()
    sqlite_version = sqlite3.sqlite_version
    return {
        "measured": True,
        "bench": "full-loaded",
        "iterations": iterations,
        "store": {
            "live_records_before": len(live_docs),
            "readable_records": len(readable),
            "search_query": query,
            "live_records_after": len(live_after),
            "relation_rows_after": len(relations),
        },
        "operations": {
            name: _summary_with_throughput(values)
            for name, values in ops.items()
        },
        "profile": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "sqlite": sqlite_version,
            "data_dir": str(core.root) if core.root else None,
            "journal_mode": core.store.journal_mode(),
        },
        "notes": (
            "All values measured on this pre-populated store during this run. "
            "Read operations target existing live records; write operations "
            "(retain/relate/revise) land on fresh records in the bench "
            "namespace so pre-existing data is never mutated. Identical-data "
            "comparisons across storage devices use this mode."
        ),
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
