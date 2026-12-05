"""Published OpenAPI contract for the Synmory remote service (spec §13.4).

The contract covers administration, health, registration, sync, diagnostics,
and non-MCP client integration. OpenAPI 3.2.1 was verified current and
stable on 2026-12-01 per §13.4 research.

This module is the canonical source: the app serves it at ``/api/openapi``
and ``docs/contracts/openapi.json`` is generated from it (the contract test
asserts the two never drift). The MCP Streamable HTTP endpoint (``/mcp``)
is deliberately NOT in this document — it is not an OpenAPI-shaped
resource; OAuth server metadata for the authorization endpoints lives at
``/.well-known/oauth-authorization-server`` (RFC 8414).

``x-synmory-scope`` names the OAuth scope an operation requires; public
operations carry an empty scope and ``security: []``.
"""

from __future__ import annotations

from typing import Any

API_VERSION = "0.1.0"

OPENAPI: dict[str, Any] = {
    "openapi": "3.2.1",
    "info": {
        "title": "Synmory Remote Service API",
        "version": API_VERSION,
        "description": (
            "OpenAPI contract for the Synmory remote service (spec §13.4): "
            "administration, health, RFC 7591 registration, sync, "
            "diagnostics, and non-MCP client integration. The MCP Streamable "
            "HTTP endpoint (/mcp) is not described here; OAuth server "
            "metadata for /authorize, /token, and /revoke is published at "
            "/.well-known/oauth-authorization-server (RFC 8414). Scopes: "
            "memory.read, memory.write, sync.read, sync.write, memory.admin."
        ),
    },
    "servers": [
        {
            "url": "http://127.0.0.1:8765",
            "description": "Phase 2 loopback default bind",
        }
    ],
    "security": [{"bearerAuth": []}],
    "paths": {
        "/api/health": {
            "get": {
                "tags": ["health"],
                "summary": "Public readiness probe",
                "description": (
                    "Bounded health/readiness check. Does not create memory "
                    "records and does not schedule model work. No "
                    "authentication required."
                ),
                "operationId": "getHealth",
                "security": [],
                "responses": {
                    "200": {
                        "description": "Service status",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/HealthResponse"}
                            }
                        },
                    }
                },
            }
        },
        "/register": {
            "post": {
                "tags": ["registration"],
                "summary": "RFC 7591 dynamic client registration",
                "description": (
                    "Registers a remote client bound to a logical agent "
                    "identity (client_name). The bound identity is enforced "
                    "on every sync push (spec §13.7). No authentication "
                    "required in the Phase 2 loopback trust model."
                ),
                "operationId": "registerClient",
                "security": [],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "$ref": "#/components/schemas/ClientRegistrationRequest"
                            }
                        }
                    },
                },
                "responses": {
                    "201": {
                        "description": "Client registered",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/ClientRegistrationResponse"
                                }
                            }
                        },
                    },
                    "400": {"$ref": "#/components/responses/BadRequest"},
                },
            }
        },
        "/api/sync/push": {
            "post": {
                "tags": ["sync"],
                "summary": "Upload pending outbox operations",
                "description": (
                    "Applies a hash-chained batch of client outbox operations "
                    "(spec §12.4–12.6). Idempotent by op_id; a duplicate "
                    "batch returns the original results. Every op's agent_id "
                    "must equal the registered agent identity and its "
                    "client_id must equal the OAuth client id or that agent "
                    "identity, else 403."
                ),
                "operationId": "syncPush",
                "x-synmory-scope": "sync.write",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "$ref": "#/components/schemas/SyncPushRequest"
                            }
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "Batch processed (per-op results)",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/SyncPushResponse"
                                }
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                    "403": {"$ref": "#/components/responses/InsufficientScope"},
                    "400": {"$ref": "#/components/responses/BadRequest"},
                },
            }
        },
        "/api/sync/changes": {
            "get": {
                "tags": ["sync"],
                "summary": "Incremental change stream fetch",
                "operationId": "syncChanges",
                "x-synmory-scope": "sync.read",
                "parameters": [
                    {
                        "name": "cursor",
                        "in": "query",
                        "required": False,
                        "schema": {"type": "string"},
                        "description": "Opaque cursor token from a previous response",
                    },
                    {
                        "name": "limit",
                        "in": "query",
                        "required": False,
                        "schema": {"type": "integer", "default": 100, "maximum": 1000},
                    },
                ],
                "responses": {
                    "200": {
                        "description": "Change batch with next cursor and checksum",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/ChangeStreamResponse"
                                }
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                    "403": {"$ref": "#/components/responses/InsufficientScope"},
                },
            }
        },
        "/api/sync/status": {
            "get": {
                "tags": ["sync"],
                "summary": "Sync engine environment and ledger status",
                "operationId": "syncStatus",
                "x-synmory-scope": "sync.read",
                "responses": {
                    "200": {
                        "description": "Sync status",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/SyncStatusResponse"
                                }
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                    "403": {"$ref": "#/components/responses/InsufficientScope"},
                },
            }
        },
        "/api/admin/clients": {
            "get": {
                "tags": ["admin"],
                "summary": "List registered remote clients",
                "operationId": "adminListClients",
                "x-synmory-scope": "memory.admin",
                "responses": {
                    "200": {
                        "description": "Client list",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/ClientListResponse"
                                }
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                    "403": {"$ref": "#/components/responses/InsufficientScope"},
                },
            }
        },
        "/api/admin/clients/{client_id}/revoke": {
            "post": {
                "tags": ["admin"],
                "summary": "Revoke a client (disable + revoke token families)",
                "operationId": "adminRevokeClient",
                "x-synmory-scope": "memory.admin",
                "parameters": [
                    {
                        "name": "client_id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string"},
                    }
                ],
                "responses": {
                    "200": {
                        "description": "Revocation result",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/RevokeResponse"
                                }
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                    "403": {"$ref": "#/components/responses/InsufficientScope"},
                },
            }
        },
        "/api/admin/diagnostics": {
            "get": {
                "tags": ["admin"],
                "summary": "Service, registry, and sync diagnostics",
                "operationId": "adminDiagnostics",
                "x-synmory-scope": "memory.admin",
                "responses": {
                    "200": {
                        "description": "Diagnostics bundle",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/DiagnosticsResponse"
                                }
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                    "403": {"$ref": "#/components/responses/InsufficientScope"},
                },
            }
        },
        "/api/openapi": {
            "get": {
                "tags": ["meta"],
                "summary": "This contract (machine-readable)",
                "operationId": "getOpenApi",
                "security": [],
                "responses": {
                    "200": {
                        "description": "OpenAPI document",
                        "content": {"application/json": {"schema": {"type": "object"}}}
                    }
                },
            }
        },
    },
    "components": {
        "securitySchemes": {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "description": (
                    "Short-lived opaque access token from /token; RFC 8707 "
                    "audience bound to the server base URL."
                ),
            }
        },
        "responses": {
            "Unauthorized": {
                "description": "Missing or invalid access token",
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                    }
                },
            },
            "InsufficientScope": {
                "description": "Authenticated but missing the required scope",
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                    }
                },
            },
            "BadRequest": {
                "description": "Malformed request or rejected operation batch",
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                    }
                },
            },
        },
        "schemas": {
            "HealthResponse": {
                "type": "object",
                "properties": {
                    "ok": {"type": "boolean"},
                    "ready": {"type": "boolean"},
                    "health": {"type": "object"},
                },
            },
            "ClientRegistrationRequest": {
                "type": "object",
                "required": ["client_name", "redirect_uris"],
                "properties": {
                    "client_name": {
                        "type": "string",
                        "description": "Logical agent identity the client may act as",
                    },
                    "redirect_uris": {"type": "array", "items": {"type": "string"}},
                    "grant_types": {"type": "array", "items": {"type": "string"}},
                    "token_endpoint_auth_method": {"type": "string"},
                    "scope": {"type": "string"},
                },
            },
            "ClientRegistrationResponse": {
                "type": "object",
                "properties": {
                    "client_id": {"type": "string"},
                    "client_secret": {"type": "string"},
                    "client_name": {"type": "string"},
                    "redirect_uris": {"type": "array", "items": {"type": "string"}},
                    "grant_types": {"type": "array", "items": {"type": "string"}},
                    "scope": {"type": "string"},
                    "client_id_issued_at": {"type": "integer"},
                    "client_secret_expires_at": {"type": "integer"},
                },
            },
            "SyncOp": {
                "type": "object",
                "description": "One hash-chained outbox operation (spec §12.4)",
                "required": [
                    "op_id",
                    "seq",
                    "environment_id",
                    "client_id",
                    "agent_id",
                    "namespace_id",
                    "op_type",
                    "schema_version",
                    "payload",
                    "idempotency_key",
                    "hash",
                ],
                "properties": {
                    "op_id": {"type": "string", "description": "UUIDv7"},
                    "seq": {"type": "integer", "minimum": 1},
                    "environment_id": {"type": "string"},
                    "client_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "runtime_id": {"type": ["string", "null"]},
                    "namespace_id": {"type": "string"},
                    "op_type": {
                        "type": "string",
                        "enum": ["memory_retain", "memory_revise", "memory_relate"],
                    },
                    "target_record_id": {"type": ["string", "null"]},
                    "base_revision": {"type": ["integer", "null"]},
                    "schema_version": {"type": "string"},
                    "payload": {"type": "object"},
                    "created_at": {"type": "string", "format": "date-time"},
                    "idempotency_key": {"type": "string"},
                    "authorization_context": {"type": "object"},
                    "prev_hash": {"type": "string"},
                    "hash": {"type": "string"},
                },
            },
            "SyncPushRequest": {
                "type": "object",
                "required": ["ops"],
                "properties": {
                    "ops": {"type": "array", "items": {"$ref": "#/components/schemas/SyncOp"}}
                },
            },
            "SyncOpResult": {
                "type": "object",
                "description": "Per-op outcome; partial failures never abort the batch",
                "properties": {
                    "op_id": {"type": "string"},
                    "seq": {"type": "integer"},
                    "status": {
                        "type": "string",
                        "enum": ["applied", "duplicate", "conflict", "error"],
                    },
                    "record_id": {"type": ["string", "null"]},
                    "duplicate": {"type": "boolean"},
                    "original_status": {"type": ["string", "null"]},
                    "conflict_record_id": {"type": ["string", "null"]},
                    "expected_revision": {"type": ["integer", "null"]},
                    "actual_revision": {"type": ["integer", "null"]},
                    "code": {"type": ["string", "null"]},
                    "message": {"type": ["string", "null"]},
                    "retryable": {"type": "boolean"},
                },
            },
            "SyncPushResponse": {
                "type": "object",
                "properties": {
                    "ok": {"type": "boolean"},
                    "environment_id": {"type": "string"},
                    "client_id": {"type": "string"},
                    "results": {"type": "array", "items": {"$ref": "#/components/schemas/SyncOpResult"}},
                    "recovered": {"type": "array"},
                    "checkpoint": {
                        "type": "object",
                        "properties": {
                            "last_seq": {"type": "integer"},
                            "last_hash": {"type": "string"},
                        },
                    },
                },
            },
            "ChangeStreamEvent": {
                "type": "object",
                "properties": {
                    "seq": {"type": "integer"},
                    "hash": {"type": "string"},
                    "record_id": {"type": ["string", "null"]},
                    "record_summary": {"type": ["object", "null"]},
                },
            },
            "ChangeStreamResponse": {
                "type": "object",
                "properties": {
                    "cursor": {"type": ["string", "null"]},
                    "next_cursor": {"type": "string"},
                    "events": {"type": "array", "items": {"$ref": "#/components/schemas/ChangeStreamEvent"}},
                    "count": {"type": "integer"},
                    "has_more": {"type": "boolean"},
                    "batch_checksum": {"type": "string"},
                    "server_checkpoint": {
                        "type": "object",
                        "properties": {
                            "seq": {"type": "integer"},
                            "hash": {"type": "string"},
                        },
                    },
                },
            },
            "SyncStatusResponse": {
                "type": "object",
                "properties": {
                    "environment_id": {"type": "string"},
                    "schema_version": {"type": "string"},
                    "ledger": {"type": "object"},
                },
            },
            "ClientInfo": {
                "type": "object",
                "properties": {
                    "client_id": {"type": "string"},
                    "agent_id": {"type": "string"},
                    "scope": {"type": "string"},
                    "created_at": {"type": "string"},
                    "disabled": {"type": "boolean"},
                },
            },
            "ClientListResponse": {
                "type": "object",
                "properties": {
                    "clients": {"type": "array", "items": {"$ref": "#/components/schemas/ClientInfo"}},
                },
            },
            "RevokeResponse": {
                "type": "object",
                "properties": {
                    "ok": {"type": "boolean"},
                    "client_id": {"type": "string"},
                    "revoked": {"type": "boolean"},
                },
            },
            "DiagnosticsResponse": {
                "type": "object",
                "properties": {
                    "service": {"type": "object"},
                    "registry": {"type": "object"},
                    "sync": {"type": "object"},
                },
            },
            "ErrorResponse": {
                "type": "object",
                "properties": {
                    "ok": {"type": "boolean"},
                    "error": {
                        "oneOf": [
                            {"type": "string"},
                            {
                                "type": "object",
                                "properties": {
                                    "code": {"type": "string"},
                                    "message": {"type": "string"},
                                    "detail": {"type": "object"},
                                },
                            },
                        ]
                    },
                },
            },
        },
    },
}
