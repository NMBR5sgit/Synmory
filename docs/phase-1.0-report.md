# Phase 1.0 Report — Falsification Slice

Date: 2026-12-01 · Spec: v1.5 · Status: **engineering slice passes;
boot-start acceptance pending owner.**

## Question the slice had to answer

Can one host, with two real local agents, share a useful procedure
end-to-end with provenance, authority, crash-safe writes, a boot-capable
service, automatic adapter initialization, and a durable outbox — without
remote infrastructure and without hidden state?

Answer: **yes for the memory, retrieval, durability, MCP, and outbox parts;
not yet proven for boot-start and real client restart**, which require an
owner-present machine.

## What was executed

| Evidence | Command | Result |
|---|---|---|
| Full suite | `python -m pytest` | **89 passed in 6.15 s** |
| Multi-process writes | `tests/test_multiprocess.py` | 3 processes, 30 records, one WAL store, chain + FTS consistent |
| A→B procedure (scratch) | `python -m uami demo --data-dir <tmp>` | `"passed": true`, 19/19 checks |
| A→B procedure (real root) | `python -m uami demo --data-dir H:\UAMI\data` | `"passed": true`, 19/19 checks, `ONLINE_READY` |
| MCP stdio | `tests/test_mcp.py` | real subprocess: initialize, list 9 tools, retain, search, expand handle, status |
| Crash: acknowledged write | `tests/test_crash.py` | record survives `os._exit` after return |
| Crash: uncommitted write | `tests/test_crash.py` | rolled back, integrity ok |
| Outbox concurrency | `tests/test_outbox.py` | 80 concurrent enqueues, sequences 1–80, chain valid |
| Corrupt outbox tail | `tests/test_outbox.py`, `test_service.py` | quarantined from bad seq; prefix preserved; readiness blocked |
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
(descriptor only), CM-31 admin (status/doctor only).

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

These were real failures; none were waived.

## What is not proven

1. **Windows boot-start with no login.** Scripts are built; registration and
   reboot are not performed. `docs/standards.md` and ADR-0002 keep this row
   open.
2. **Real client restart auto-start** for OpenCode/Hermes. A descriptor is
   generated; no client was restarted.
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

1. Register the service, reboot, confirm it starts without login.
2. Confirm MCP readiness is false until recovery finishes.
3. Restart OpenCode and Hermes and confirm the server auto-starts.
4. Record results here and in `PROGRESS.md`.

If those pass, Phase 1.0 can be signed and Phase 1.1 planning may begin.
