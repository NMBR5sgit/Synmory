"""Durability and crash-reopen behavior.

These tests kill a separate interpreter abruptly. They prove that a record
whose retain call returned survives process death, and that an uncommitted
write is rolled back rather than partially applied.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

from synmory.core import MemoryCore
from synmory.identity import agent_actor

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"


def _run(script: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def test_acknowledged_write_survives_process_kill(tmp_path: Path) -> None:
    data = tmp_path / "data"
    script = f"""
        from synmory.core import MemoryCore
        from synmory.identity import agent_actor
        core = MemoryCore.open(r"{data}")
        result = core.retain(
            agent_actor("agent:crash"),
            "semantic",
            {{"statement": "durable across power loss"}},
        )
        print(result["id"], flush=True)
        import os
        os._exit(0)
    """
    completed = _run(script)
    assert completed.returncode == 0, completed.stderr
    record_id = completed.stdout.strip().splitlines()[-1]

    core = MemoryCore.open(data, create=False)
    try:
        record = core.get(agent_actor("agent:crash"), record_id)
        assert record["record"]["payload"]["statement"] == "durable across power loss"
        report = core.status()
        assert report["ready"] is True
        assert report["recovery"]["event_chain"]["ok"] is True
    finally:
        core.close()


def test_uncommitted_write_is_rolled_back(tmp_path: Path) -> None:
    data = tmp_path / "data"
    script = f"""
        from synmory.core import MemoryCore
        core = MemoryCore.open(r"{data}")
        conn = core.store.conn
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO meta(key, value) VALUES ('torn', '1')")
        import os
        os._exit(0)
    """
    completed = _run(script)
    assert completed.returncode == 0, completed.stderr

    core = MemoryCore.open(data, create=False)
    try:
        assert core.store.get_meta("torn") is None
        report = core.status()
        assert report["ready"] is True
        assert report["stats"]["records"] == 0
    finally:
        core.close()


def test_reopen_preserves_history_and_relations(tmp_path: Path) -> None:
    data = tmp_path / "data"
    core = MemoryCore.open(data)
    actor = agent_actor("agent:persist")
    first = core.retain(actor, "procedure", {"title": "persisted", "steps": []})
    second = core.revise(actor, first["id"], patch={"expected_result": "ok"})
    other = core.retain(actor, "evidence", {"title": "proof"})
    core.relate(actor, second["id"], other["id"], "validated_by")
    core.close()

    reopened = MemoryCore.open(data, create=False)
    try:
        history = reopened.history(actor, first["id"])
        assert history["count"] == 2
        assert history["current_id"] == second["id"]
        assert reopened.get(actor, second["id"])["relations"][0]["rel_type"] == "validated_by"
        assert reopened.status()["recovery"]["ok"] is True
    finally:
        reopened.close()
