"""Two real agent processes writing to one canonical store.

The end-to-end demo runs two actors inside one process. This test proves the
stronger Phase 1.0 claim: separate OS processes, each with its own SQLite
connection, can commit to the same WAL database without losing writes or
breaking the event hash chain.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

from synmory.core import MemoryCore

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"

WORKER = textwrap.dedent(
    """
    import sys

    from synmory.core import MemoryCore
    from synmory.identity import agent_actor

    data_dir, actor_id, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
    core = MemoryCore.open(data_dir, create=False)
    try:
        actor = agent_actor(actor_id)
        for index in range(count):
            core.retain(
                actor,
                "semantic",
                {"statement": f"{actor_id} concurrent fact {index}"},
            )
    finally:
        core.close()
    """
)


def test_separate_processes_commit_to_one_store(tmp_path: Path) -> None:
    data = tmp_path / "data"
    MemoryCore.open(data).close()  # initialize once, before the workers race

    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    processes = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                WORKER,
                str(data),
                f"agent:proc-{index}",
                "10",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for index in range(3)
    ]
    for process in processes:
        _out, err = process.communicate(timeout=180)
        assert process.returncode == 0, err

    core = MemoryCore.open(data, create=False)
    try:
        status = core.status()
        assert status["ready"] is True
        assert status["stats"]["records"] == 30
        assert status["recovery"]["event_chain"]["ok"] is True
        assert status["recovery"]["fts_rows"] == 30
    finally:
        core.close()
