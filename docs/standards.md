# Standards Register (canonical)

Required by specification §13.2. This is the single authoritative record of
the MCP revision, SDK version, transport behavior, and verification date.
Re-verify at every phase gate and before any protocol-related upgrade.

Last verified: **2026-12-01**.

## MCP

| Field | Value | Source |
|---|---|---|
| Specification revision | **`2026-07-28`** | https://modelcontextprotocol.io/specification/ |
| Verification date | 2026-12-01 | live fetch |
| Python SDK package | **`mcp`** | PyPI |
| Python SDK version | **`2.3.0`** | installed and exercised |
| Server class | **`mcp.server.mcpserver.MCPServer`** | `FastMCP` was renamed in 2.x; `mcp.server.fastmcp` raises a migration error |
| Transport (Phase 1) | stdio | implemented and tested with `mcp.client.stdio` |
| Transport (Phase 2) | Streamable HTTP | deferred; not implemented |
| Authorization (Phase 2) | OAuth 2.1 per current MCP requirements | deferred |
| Client session API | `mcp.ClientSession` | exercised in `tests/test_mcp.py` |
| Result field | `CallToolResult.is_error` (snake_case in 2.x) | exercised |

Note: the revision string `2026-07-28` comes from the published specification
index. What this build verified is narrower: `mcp 2.3.0` installed, its
`MCPServer` initialized successfully over stdio, and the client/server
handshake completed in `tests/test_mcp.py`. The local test did **not** record
which protocol revision was negotiated, so this build makes no negotiation
claim. Do not downgrade the pin without an ADR, and do not assume older
HTTP+SSE session behavior.

## Other contracts

| Contract | Value | Status |
|---|---|---|
| JSON Schema | **2020-12** | implemented; validated with `jsonschema 4.26.0` |
| Published schema | `schemas/record-envelope-1.0.0.json` | exported from the runtime constant, equality-tested |
| SQLite | **3.50.4** (bundled with Python 3.13.15) | WAL + `synchronous=FULL` exercised |
| FTS5 | available in the target build | exercised (BM25 ordering) |
| OpenAPI | 3.2.1 (claimed) | **unverified**; Phase 2 |
| A2A | v1.0.0 (claimed) | **deferred**; requires documented use case |
| W3C PROV-O | current TR | **unverified**; export mapping only |
| Windows service host | Managed service or supervisor | startup task registered as SYSTEM; manual start proven; **cold boot not yet validated** |

## Re-verification policy

- At each phase gate: re-open the official source and update this file.
- Never silently keep a stale pin when a newer stable revision exists.
- Record the compatibility rationale for the selected revision.
- A protocol change without an updated row here is a release blocker.
