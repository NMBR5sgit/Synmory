# Phase 1.0 Report — Falsification Slice

Date: 2026-12-01 · Spec: v1.5 · Status: **Phase 1.0 ACCEPTED and Phase 0
APPROVED (owner, 2026-12-01); cold boot and Kiro are proven; Codex recorded as
config-verified only (R-36).**

## Question the slice had to answer

Can one host, with two real local agents, share a useful procedure
end-to-end with provenance, authority, crash-safe writes, a boot-capable
service, automatic adapter initialization, and a durable outbox — without
remote infrastructure and without hidden state?

Answer: **yes for the memory, retrieval, durability, MCP, outbox, readiness,
cold boot, and OpenCode/Hermes/Claude/Kiro reconnection parts; Codex
interactive proof is blocked by account credits, and machine-level power loss
remains open.**

## What was executed

| Evidence | Command | Result |
|---|---|---|
| Full suite | `python -m pytest` | **99 passed in 10.64 s** |
| Multi-process writes | `tests/test_multiprocess.py` | 3 processes, 30 records, one WAL store, chain + FTS consistent |
| A→B procedure (scratch) | `python -m uami demo --data-dir <tmp>` | `"passed": true`, 19/19 checks |
| A→B procedure (real root) | `python -m uami demo --data-dir <data-root>` | `"passed": true`, 19/19 checks, `ONLINE_READY` |
| MCP stdio | `tests/test_mcp.py` | real subprocess: initialize, list 9 tools, retain, search, expand handle, status |
| Crash: acknowledged write | `tests/test_crash.py` | record survives `os._exit` after return |
| Crash: uncommitted write | `tests/test_crash.py` | rolled back, integrity ok |
| Outbox concurrency | `tests/test_outbox.py` | 80 concurrent enqueues, sequences 1–80, chain valid |
| Corrupt outbox tail | `tests/test_outbox.py`, `test_service.py` | quarantined from bad seq; prefix preserved; readiness blocked |
| Readiness gate (real MCP) | `scripts/acceptance/readiness_gate.py` | 7/7: retain refused `service_not_ready`; `ready: false`; `SYNC_BLOCKED_LOCAL_CORRUPTION` |
| Cold boot | `scripts/acceptance/post_reboot_check.py` | 13/13 checks; SYSTEM task ran at boot; fresh `ONLINE_READY` host |
| Post-reboot clients | OpenCode, Hermes, Claude, Kiro | OpenCode `memory_status` new boot id; Hermes 9 tools in 1452 ms; Claude Connected; Kiro `memory_status` `agent:kiro` |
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
- OpenCode hot-loaded the server: 9 tools live, and `memory_status` returned
  `agent:opencode`, `ONLINE_READY`, the real root, and `integrity_check: ok`.
- The `UAMI Memory Host` task is registered as SYSTEM, ServiceAccount,
  Highest, AtStartup.
- **Cold boot proven:** the machine rebooted with no interactive login. The
  task last ran at `13:23:17` local (boot `13:22:49`); host process pid 12792
  is owned by `NT AUTHORITY\SYSTEM`, started `19:23:31Z`, and reported
  `ONLINE_READY`, `ready: true`, 3 records, integrity ok.
- **Post-reboot clients:** OpenCode `memory_status` returned `agent:opencode`
  on new boot id `01a23328-84c6-7000-a455-7d77e2c26cad`; `hermes mcp test
  uami` connected in 1452 ms with 9 tools; `claude mcp get uami` reports
  `Connected`. Kiro's interactive `memory_status` returned `agent:kiro`,
  `ONLINE_READY`, boot id `01a2332a-4964-7000-a1ef-54a7a013f5bd`, and its MCP
  log shows connect at `19:52:19` plus `mcp.callTool.ok` at `20:09:07`.
  Codex config is enabled, but the owner has no Codex credits, so no
  interactive session could run.
- Evidence: reboot transcript, startup-task capture, and Kiro MCP log
  (kept in the operator's local evidence log; not shipped in this repo).

## What is not proven

1. **Interactive Codex session.** The config parses and is enabled, but the
   owner has no Codex credits, so no agent session has called
   `memory_status`. This is an account limitation, not a UAMI defect.
2. **Machine-level power loss.** Clean cold boot is proven; physical power
   loss is a distinct failure mode and has not been run.
3. **Backup restore drill** (Phase 1.1, CM-32).
4. **Large-corpus and 24 h soak** (Phase 1.1, CM-41).
5. **Adversarial memory benchmark** (release gate, Phase 1.1+).

## Scope discipline

No LAN, VPN, tunnel, public listener, or A2A integration exists. No agent
can assign human-only authority. No derived records or merges were built.
No deletion workflow was added. Nothing was copied from AgentWiki.

## Gate recommendation

Cold boot, readiness, and OpenCode/Hermes/Claude/Kiro are proven. One client
leg is blocked by the owner's account:

1. Codex is configured and enabled, but no interactive `memory_status` could
   run because the owner has no Codex credits. This is not a UAMI defect.
2. Confirm MCP readiness is false until recovery finishes (already
   demonstrated against a corrupted scratch outbox: 7/7 checks).
3. Owner decision required: either wait for Codex credits and run the session
   check, or explicitly accept Codex as config-verified only with that
   limitation recorded, then sign the Phase 0 / Phase 1.0 gates.

No gate is waived automatically. Phase 1.1 stays blocked until the owner
records that decision.

**Resolution (2026-12-01):** the owner chose "Accept config-verified Codex".
Phase 1.0 is ACCEPTED with R-36 recording the Codex limitation, and the owner
approved Phase 0 the same day. No gate was waived.
