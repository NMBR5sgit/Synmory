# Standards Research Register

The specification requires re-checking official sources before coding.
**Every row below is currently unverified.** At Phase 0 the agent must
open the primary source, record the exact version and date, and note why
it matters.

| # | Topic | Primary source | Version at spec date | Verified version | Verified on | Notes |
|---|---|---|---|---|---|---|
| 1 | Model Context Protocol spec | https://modelcontextprotocol.io/specification/ | 2026-07-28 (claimed) | — | — | architecture, JSON-RPC, versioning, tools/resources/prompts |
| 2 | MCP Streamable HTTP | https://modelcontextprotocol.io/specification/2026-07-28/basic/transports | — | — | — | do not assume HTTP+SSE session behavior |
| 3 | MCP authorization | https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization | — | — | — | OAuth 2.1, protected-resource discovery |
| 4 | MCP Python SDK | verify official SDK repo | — | — | — | pin version before coding |
| 5 | A2A Protocol | https://a2a-protocol.org/v1.0.0/specification/ | v1.0.0 (claimed) | — | — | optional; not the memory transport |
| 6 | OpenAPI | https://spec.openapis.org/oas/latest.html | 3.2.1 (claimed) | — | — | confirm tooling support before adoption |
| 7 | JSON Schema | https://json-schema.org/specification | 2020-12 | — | — | record types, requests, events |
| 8 | W3C PROV-O | https://www.w3.org/TR/prov-o/ | — | — | — | provenance export mapping |
| 9 | SQLite WAL | https://www.sqlite.org/wal.html | — | — | — | same-host requirement; checkpointing |
| 10 | SQLite corruption | https://www.sqlite.org/howtocorrupt.html | — | — | — | filesystem locking assumptions |
| 11 | SQLite backup API | https://www.sqlite.org/backup.html | — | — | — | consistent online backup |
| 12 | Hindsight architecture | https://docs.hindsight-dev.com/enterprise/how-hindsight-works/ | — | — | — | competitor reference only |
| 13 | Hindsight repository | https://github.com/vectorize-io/hindsight | — | — | — | capability comparison, not a template |
| 14 | LongMemEval | https://github.com/xiaowu0162/LongMemEval | — | — | — | benchmark license + protocol |
| 15 | LoCoMo | https://github.com/snap-research/locomo | — | — | — | benchmark license + protocol |
| 16 | Agent Memory Benchmark | verify official suite | — | — | — | confirm current dataset and license |
| 17 | Windows service model | Microsoft Learn: service control manager / WinSW / sc.exe | — | — | — | boot-start, recovery, no-login |
| 18 | Agent framework hooks | official docs for Hermes, Codex, Claude Code, OpenCode, Kiro | — | — | — | startup hooks vs. prompt instructions |

## Rules

- Prefer official specs, primary docs, maintained repos, peer-reviewed
  papers, and reproducible benchmarks.
- Record exact version, date, and URL.
- Never copy a competitor implementation; use it to find gaps.
- Never repeat marketing benchmark numbers without reproducing the setup.
