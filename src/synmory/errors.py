"""Typed errors for the Synmory core.

Every error is a distinct class so callers (MCP, CLI, sync) can map it to a
stable machine-readable code without inspecting messages.
"""

from __future__ import annotations


class SynmoryError(Exception):
    """Base class. `code` is stable and safe to expose to clients."""

    code = "synmory_error"
    http_status = 400

    def __init__(self, message: str, **detail: object) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail

    def to_dict(self) -> dict[str, object]:
        return {"error": {"code": self.code, "message": self.message, "detail": self.detail}}


class ConfigError(SynmoryError):
    code = "config_error"


class DataDirError(ConfigError):
    code = "data_dir_error"


class SchemaError(SynmoryError):
    code = "schema_error"


class UnsupportedSchemaVersion(SchemaError):
    code = "unsupported_schema_version"


class UnsupportedRequiredFeature(SchemaError):
    code = "unsupported_required_feature"


class AuthorityError(SynmoryError):
    code = "authority_error"
    http_status = 403


class NotFound(SynmoryError):
    code = "not_found"
    http_status = 404


class AuthorizationError(SynmoryError):
    code = "authorization_denied"
    http_status = 403


class ConflictError(SynmoryError):
    code = "conflict"
    http_status = 409


class InvalidQuery(SynmoryError):
    code = "invalid_query"
    http_status = 400


class NotReady(SynmoryError):
    code = "service_not_ready"
    http_status = 503


class InvalidHandle(SynmoryError):
    code = "invalid_handle"
    http_status = 400


class OutboxError(SynmoryError):
    code = "outbox_error"
    http_status = 500


class SyncError(SynmoryError):
    code = "sync_error"
    http_status = 400


class SyncChainError(SyncError):
    code = "sync_chain_error"


class OutboxCorruption(OutboxError):
    code = "outbox_corruption"


class StorageError(SynmoryError):
    code = "storage_error"
    http_status = 500
