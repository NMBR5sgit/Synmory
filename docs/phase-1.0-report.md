# Phase 1.0 Report — Falsification Slice

Date: 2026-12-01 · Spec: v1.5 · Status: **engineering slice passes;
SYSTEM boot-start task registered; reboot proof and real client restarts
pending owner.**

## Question the slice had to answer

Can one host, with two real local agents, share a useful procedure
end-to-end with provenance, authority, crash-safe writes, a boot-capable
service, automatic adapter initialization, and a durable outbox — without
remote infrastructure and without hidden state?

Answer: **yes for the memory, retrieval, durability, MCP, outbox, readiness,
and startup-task parts; not yet proven for cold boot and real client
restart**, which require owner-present machine restarts.

## What was executed

| Evidence | Command | Result |
|---|---|---|
| Full suite | `python -m pytest` | **99 passed in 10.64 s** |
| Multi-process writes | `tests/test_multiprocess.py` | 3 processes, 30 records, one WAL store, chain + FTS consistent |
| A→B procedure (scratch) | `python -m uami demo --data-dir <tmp>` | `"passed": true`, 19/19 checks |
| A→B procedure (real root) | `python -m uami demo --data-dir H:\UAMI\data` | `"passed": true`, 19/19 checks, `ONLINE_READY` |
| MCP stdio | `tests/test_mcp.py` | real subprocess: initialize, list 9 tools, retain, search, expand handle, status |
| Crash: acknowledged write | `tests/test_crash.py` | record survives `os._exit` after return |
| Crash: uncommitted write | `tests/test_crash.py` | rolled back, integrity ok |
| Outbox concurrency | `tests/test_outbox.py` | 80 concurrent enqueues, sequences 1–80, chain valid |
| Corrupt outbox tail | `tests/test_outbox.py`, `test_service.py` | quarantined from bad seq; prefix preserved; readiness blocked |
| Readiness gate (real MCP) | `scripts/acceptance/readiness_gate.py` | 7/7: retain refused `service_not_ready`; `ready: false`; `SYNC_BLOCKED_LOCAL_CORRUPTION` |
| Adapter descriptors | `tests/test_adapter_cli.py` | 6 framework labels; JSON/TOML fragments parse; commands correct |
| Performance | `python -m uami bench --iterations 100` | retain p95 5.054 ms; context p95 24.976 ms |

## A→B transcript summary

1. Agent A retained `procedure/skill` "Safely restart the UAMI MCP server"
   with four steps, evidence ref, session, authority `agent_observed`.
2. Agent B searched "restart uami mcp safely", found it through the lexical
   tier, and received a reason with basis `lexical_match`.
3. Agent B expanded the opaque handle and saw provenance `agent:demo-a`;
   ownership did not transfer.
4. Agent B recorded an episodic application record citing the procedure.
5. A `validated_by` relation and one-hop traversal succeeded.
6. Agent A revised the procedure; revision 2 became current while revision 1
   remained in history as `superseded`.
7. An actor outside the namespace saw zero results.
8. The outbox queued, validated, acknowledged, and returned an idempotent
   duplicate acknowledgement.

## Requirements covered this slice

Implemented and test-evidenced: CM-01…CM-16, CM-25 (readiness semantics),
CM-27, CM-33, CM-34, CM-36, CM-38, CM-39, CM-40 (test definitions).
Partially covered: CM-17 capture (manual only), CM-18 identity (local
actors, no remote auth), CM-24 deletion (not implemented), CM-26 adapters
(configured for five clients; restart verification pending), CM-31 admin
(status/doctor only).

## Defects found and fixed during the run

1. FTS5 queries with a table alias failed (`no such column: f`). Fixed by
   addressing `records_fts` directly; BM25 ordering now works.
2. Retrieval concatenated `subtype=None` into a string. Fixed with an
   explicit empty fallback; found by the MCP smoke path, not by unit tests.
3. The benchmark actor lacked the `bench` namespace and was correctly
   refused. Fixed the actor's scope rather than weakening authorization.
4. Namespace write authorization relied on a set-membership shortcut that
   could admit an actor into `shared` implicitly. Now every write must pass
   `actor.may_access(namespace_id)`; regression test added.
5. Expansion handles were only removed by expiry check, so a long-lived
   process could grow the table. Expired handles are now purged every 64
   issuances, and a purge failure never fails the issued handle.
6. `uami` was never installed into the venv; every earlier run masked the
   missing package by setting `PYTHONPATH=src`. The startup task and generated
   MCP descriptors would have failed. Fixed with `pip install -e .` and
   verified with an empty `PYTHONPATH`.

These were real failures; none were waived.

## Clients and startup task (2026-12-01)

- OpenCode, Hermes, Claude Code, Codex, and Kiro are pointed at this
  installation; every client config was backed up first.
- OpenCode hot-loaded the server in the running session: 9 tools live, and
  `memory_status` returned `agent:opencode`, `ONLINE_READY`, the real root,
  and `integrity_check: ok`.
- Claude Code reports `Connected`; Hermes saved 9/9 tools; Codex config
  parses with the server enabled; Kiro config validates.
- The `UAMI Memory Host` task is registered as SYSTEM, ServiceAccount,
  Highest, AtStartup. A manual start produced a fresh `ONLINE_READY`
  `diagnostics/host.json` (pid 22684) and task result `267009` (running).
- **No client restart and no reboot have been performed.** Config acceptance
  is not restart evidence.

## What is not proven

1. **Windows cold boot with no login.** The SYSTEM AtStartup task is
   registered and a manual start is proven; the machine has not been
   rebooted. `docs/standards.md` and ADR-0002 keep this row open.
2. **Real client restart auto-start** for OpenCode, Hermes, Claude Code,
   Codex, and Kiro. Configs are written; no client was restarted. OpenCode's
   live hot-load and Claude's connection check are not restart proofs.
3. **Cold boot / power loss at the machine level.** Process-kill durability
   is proven; physical power loss is not.
4. **Backup restore drill** (Phase 1.1, CM-32).
5. **Large-corpus and 24 h soak** (Phase 1.1, CM-41).
6. **Adversarial memory benchmark** (release gate, Phase 1.1+).

## Scope discipline

No LAN, VPN, tunnel, public listener, or A2A integration exists. No agent
can assign human-only authority. No derived records or merges were built.
No deletion workflow was added. Nothing was copied from AgentWiki.

## Gate recommendation

Do not declare Phase 1.0 complete yet. Run the owner-present acceptance:

1. Reboot; confirm the `UAMI Memory Host` task starts with no login and
   writes a fresh `ONLINE_READY` `diagnostics/host.json`. Run
   `scripts/acceptance/post_reboot_check.py` immediately after reboot; it
   records `docs/evidence/post-reboot.json`.
2. Confirm MCP readiness is false until recovery finishes (already
   demonstrated against a corrupted scratch outbox: 7/7 checks).
3. Restart OpenCode, Hermes, Claude Code, Codex, and Kiro; confirm each
   connects and `memory_status` returns its own `agent:<client>` identity.
4. Record results here and in `PROGRESS.md`.

If those pass, Phase 1.0 can be signed and Phase 1.1 planning may begin.
