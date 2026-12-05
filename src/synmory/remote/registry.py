"""Remote client registry and token store (spec §13.7).

SQLite-backed registry at ``root/sync/remote.db`` (WAL + synchronous=FULL).
Stores:

* registered OAuth clients (RFC 7591 dynamic registration) bound to a
  logical agent identity — a remote client may only act as the agent it
  registered as;
* authorization codes (PKCE, S256 only, short-lived);
* short-lived opaque access tokens with RFC 8707 audience binding;
* rotated refresh tokens with per-family reuse detection (RFC 6749 §10.4:
  presenting an already-rotated refresh token revokes the whole family).

Credential storage: client secrets are stored as plaintext rows (the MCP
SDK's client authenticator compares them directly) *plus* a SHA-256 hash
row that detects tampering of the plaintext. All tokens are opaque random
strings with at least 128 bits of entropy.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
from typing import Any

from pydantic import AnyUrl

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    OAuthClientInformationFull,
    RefreshToken,
    RegistrationError,
)

DEFAULT_GRANT_TYPES = ["authorization_code", "refresh_token"]

# Token lifetimes (spec §13.7: short-lived scoped tokens).
ACCESS_TOKEN_TTL_SECONDS = 300
AUTHORIZATION_CODE_TTL_SECONDS = 300
REFRESH_TOKEN_TTL_SECONDS = 7 * 24 * 3600

_REGISTRY_SQL = (
    """
    CREATE TABLE IF NOT EXISTS clients (
        client_id TEXT PRIMARY KEY,
        agent_id TEXT NOT NULL,
        client_name TEXT NOT NULL,
        client_secret TEXT NOT NULL,
        client_secret_hash TEXT NOT NULL,
        redirect_uris TEXT NOT NULL,
        grant_types TEXT NOT NULL,
        scope TEXT,
        token_endpoint_auth_method TEXT NOT NULL,
        application_type TEXT,
        environment_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        disabled INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS authorization_codes (
        code TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        scopes TEXT NOT NULL,
        code_challenge TEXT NOT NULL,
        redirect_uri TEXT NOT NULL,
        redirect_uri_provided_explicitly INTEGER NOT NULL,
        resource TEXT,
        subject TEXT,
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL,
        used INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS access_tokens (
        token TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        scopes TEXT NOT NULL,
        resource TEXT,
        subject TEXT,
        family_id TEXT,
        created_at INTEGER NOT NULL,
        expires_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS refresh_tokens (
        token TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        scopes TEXT NOT NULL,
        resource TEXT,
        subject TEXT,
        family_id TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        expires_at INTEGER NOT NULL,
        revoked_at INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS refresh_families (
        family_id TEXT PRIMARY KEY,
        client_id TEXT NOT NULL,
        active_token TEXT,
        revoked INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS access_tokens_client ON access_tokens(client_id)",
    "CREATE INDEX IF NOT EXISTS refresh_tokens_family ON refresh_tokens(family_id)",
)

SECRET_HASH_ALGORITHM = "sha256"


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


class RemoteRegistry:
    """Durable registry of clients, codes, and tokens."""

    def __init__(self, path) -> None:
        from pathlib import Path

        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.path), timeout=10.0, isolation_level=None, check_same_thread=False
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA busy_timeout=10000")
        for statement in _REGISTRY_SQL:
            self._conn.execute(statement)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- clients ------------------------------------------------------------

    def register_client(self, client: OAuthClientInformationFull) -> None:
        """Persist a registered client (RFC 7591).

        ``client_name`` is required and becomes the bound agent identity;
        the owner approves each registration by running the service locally.
        """
        if not client.client_name or not str(client.client_name).strip():
            raise RegistrationError(
                "invalid_client_metadata",
                "client_name is required: it is the logical agent identity "
                "this client is authorized to act as",
            )
        agent_id = str(client.client_name).strip()
        secret = str(client.client_secret or "")
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    "INSERT INTO clients(client_id, agent_id, client_name, "
                    "client_secret, client_secret_hash, redirect_uris, "
                    "grant_types, scope, token_endpoint_auth_method, "
                    "application_type, environment_id, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        client.client_id,
                        agent_id,
                        agent_id,
                        secret,
                        hash_secret(secret),
                        json.dumps([str(u) for u in (client.redirect_uris or [])]),
                        json.dumps(list(client.grant_types or DEFAULT_GRANT_TYPES)),
                        client.scope,
                        str(
                            client.token_endpoint_auth_method
                            or "client_secret_post"
                        ),
                        client.application_type,
                        "local",
                        _now(),
                    ),
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def _client_row(self, client_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM clients WHERE client_id = ?", (client_id,)
        ).fetchone()

    def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        with self._lock:
            row = self._client_row(client_id)
        if row is None or row["disabled"]:
            return None
        # Tamper check: the stored plaintext secret must match its hash.
        if hash_secret(str(row["client_secret"])) != row["client_secret_hash"]:
            return None
        redirect_uris = [AnyUrl(u) for u in json.loads(row["redirect_uris"])]
        return OAuthClientInformationFull(
            client_id=row["client_id"],
            client_name=row["client_name"],
            client_secret=row["client_secret"],
            redirect_uris=redirect_uris,
            grant_types=json.loads(row["grant_types"]),
            scope=row["scope"],
            token_endpoint_auth_method=row["token_endpoint_auth_method"],
            application_type=row["application_type"],
        )

    def agent_for_client(self, client_id: str) -> str | None:
        """The logical agent identity bound to this client (None if unknown)."""
        with self._lock:
            row = self._client_row(client_id)
        if row is None or row["disabled"]:
            return None
        return str(row["agent_id"])

    def disable_client(self, client_id: str) -> bool:
        """Revoke a client: disable it and revoke all its token families."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self._conn.execute(
                    "UPDATE clients SET disabled = 1 WHERE client_id = ?",
                    (client_id,),
                )
                families = self._conn.execute(
                    "SELECT family_id FROM refresh_families WHERE client_id = ?",
                    (client_id,),
                ).fetchall()
                for family in families:
                    self._revoke_family_locked(str(family["family_id"]))
                self._conn.execute(
                    "DELETE FROM access_tokens WHERE client_id = ?", (client_id,)
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
        return cur.rowcount > 0

    def list_clients(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT client_id, agent_id, scope, created_at, disabled "
                "FROM clients ORDER BY created_at ASC"
            ).fetchall()
        return [
            {
                "client_id": r["client_id"],
                "agent_id": r["agent_id"],
                "scope": r["scope"],
                "created_at": r["created_at"],
                "disabled": bool(r["disabled"]),
            }
            for r in rows
        ]

    # --- authorization codes --------------------------------------------------

    def create_authorization_code(
        self,
        *,
        client_id: str,
        scopes: list[str],
        code_challenge: str,
        redirect_uri: AnyUrl | str,
        redirect_uri_provided_explicitly: bool,
        resource: str | None,
        subject: str | None,
        ttl_seconds: float = AUTHORIZATION_CODE_TTL_SECONDS,
    ) -> str:
        code = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    "INSERT INTO authorization_codes(code, client_id, scopes, "
                    "code_challenge, redirect_uri, "
                    "redirect_uri_provided_explicitly, resource, subject, "
                    "created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        code,
                        client_id,
                        json.dumps(scopes),
                        code_challenge,
                        str(redirect_uri),
                        1 if redirect_uri_provided_explicitly else 0,
                        resource,
                        subject,
                        now,
                        now + ttl_seconds,
                    ),
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
        return code

    def load_authorization_code(
        self, client_id: str, code: str
    ) -> AuthorizationCode | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM authorization_codes WHERE code = ?", (code,)
            ).fetchone()
        if row is None or row["used"] or row["client_id"] != client_id:
            return None
        if row["expires_at"] < time.time():
            return None
        return AuthorizationCode(
            code=code,
            scopes=json.loads(row["scopes"]),
            expires_at=float(row["expires_at"]),
            client_id=row["client_id"],
            code_challenge=row["code_challenge"],
            redirect_uri=AnyUrl(row["redirect_uri"]),
            redirect_uri_provided_explicitly=bool(row["redirect_uri_provided_explicitly"]),
            resource=row["resource"],
            subject=row["subject"],
        )

    def mark_authorization_code_used(self, code: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE authorization_codes SET used = 1 WHERE code = ?", (code,)
            )

    # --- tokens ----------------------------------------------------------------

    def issue_tokens(
        self,
        *,
        client_id: str,
        scopes: list[str],
        resource: str | None = None,
        subject: str | None = None,
        family_id: str | None = None,
        access_ttl_seconds: int = ACCESS_TOKEN_TTL_SECONDS,
        refresh_ttl_seconds: int = REFRESH_TOKEN_TTL_SECONDS,
    ) -> tuple[str, str]:
        """Issue a rotated access + refresh token pair.

        Returns ``(access_token, refresh_token)``. When ``family_id`` is given
        the new refresh token continues that family (rotation); otherwise a
        new family is created.
        """
        now = int(time.time())
        access_token = secrets.token_urlsafe(32)
        refresh_token = secrets.token_urlsafe(32)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                if family_id is None:
                    family_id = secrets.token_urlsafe(24)
                    self._conn.execute(
                        "INSERT INTO refresh_families(family_id, client_id, "
                        "active_token, created_at) VALUES (?,?,?,?)",
                        (family_id, client_id, refresh_token, now),
                    )
                else:
                    self._conn.execute(
                        "UPDATE refresh_families SET active_token = ? "
                        "WHERE family_id = ? AND revoked = 0",
                        (refresh_token, family_id),
                    )
                self._conn.execute(
                    "INSERT INTO access_tokens(token, client_id, scopes, "
                    "resource, subject, family_id, created_at, expires_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (
                        access_token,
                        client_id,
                        json.dumps(scopes),
                        resource,
                        subject,
                        family_id,
                        now,
                        now + access_ttl_seconds,
                    ),
                )
                self._conn.execute(
                    "INSERT INTO refresh_tokens(token, client_id, scopes, "
                    "resource, subject, family_id, created_at, expires_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (
                        refresh_token,
                        client_id,
                        json.dumps(scopes),
                        resource,
                        subject,
                        family_id,
                        now,
                        now + refresh_ttl_seconds,
                    ),
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
        return access_token, refresh_token

    def load_access_token(self, token: str) -> AccessToken | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM access_tokens WHERE token = ?", (token,)
            ).fetchone()
        if row is None or row["expires_at"] < int(time.time()):
            return None
        return AccessToken(
            token=token,
            client_id=row["client_id"],
            scopes=json.loads(row["scopes"]),
            expires_at=int(row["expires_at"]),
            resource=row["resource"],
            subject=row["subject"],
            claims={"family_id": row["family_id"]},
        )

    def load_refresh_token(
        self, client_id: str, token: str
    ) -> RefreshToken | None:
        """Load a refresh token; reuse of a rotated token revokes the family."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT * FROM refresh_tokens WHERE token = ?", (token,)
                ).fetchone()
                if row is None or row["client_id"] != client_id:
                    return None
                if row["revoked_at"] is not None:
                    # Reuse of an already-rotated token: revoke the whole
                    # family (RFC 6749 §10.4).
                    self._revoke_family_locked(row["family_id"])
                    return None
                if row["expires_at"] < int(time.time()):
                    return None
                return RefreshToken(
                    token=token,
                    client_id=row["client_id"],
                    scopes=json.loads(row["scopes"]),
                    expires_at=int(row["expires_at"]),
                    resource=row["resource"],
                    subject=row["subject"],
                )
            finally:
                self._conn.execute("COMMIT")

    def rotate_refresh_token(
        self,
        *,
        client_id: str,
        old_token: str,
        scopes: list[str],
        resource: str | None = None,
        subject: str | None = None,
        access_ttl_seconds: int = ACCESS_TOKEN_TTL_SECONDS,
        refresh_ttl_seconds: int = REFRESH_TOKEN_TTL_SECONDS,
    ) -> tuple[str, str] | None:
        """Rotate a refresh token; returns the new pair or None on reuse."""
        now = int(time.time())
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT * FROM refresh_tokens WHERE token = ?", (old_token,)
                ).fetchone()
                if (
                    row is None
                    or row["client_id"] != client_id
                    or row["revoked_at"] is not None
                ):
                    if row is not None and row["revoked_at"] is not None:
                        self._revoke_family_locked(row["family_id"])
                    return None
                if row["expires_at"] < now:
                    return None
                family_id = row["family_id"]
                access_token, refresh_token = self._issue_locked(
                    client_id=client_id,
                    scopes=scopes,
                    resource=resource or row["resource"],
                    subject=subject or row["subject"],
                    family_id=family_id,
                    access_ttl_seconds=access_ttl_seconds,
                    refresh_ttl_seconds=refresh_ttl_seconds,
                )
                self._conn.execute(
                    "UPDATE refresh_tokens SET revoked_at = ? WHERE token = ?",
                    (now, old_token),
                )
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
        return access_token, refresh_token

    def _issue_locked(
        self,
        *,
        client_id: str,
        scopes: list[str],
        resource: str | None,
        subject: str | None,
        family_id: str,
        access_ttl_seconds: int,
        refresh_ttl_seconds: int,
    ) -> tuple[str, str]:
        """Issue inside an open transaction (caller owns BEGIN/COMMIT)."""
        now = int(time.time())
        access_token = secrets.token_urlsafe(32)
        refresh_token = secrets.token_urlsafe(32)
        self._conn.execute(
            "UPDATE refresh_families SET active_token = ? WHERE family_id = ?",
            (refresh_token, family_id),
        )
        self._conn.execute(
            "INSERT INTO access_tokens(token, client_id, scopes, resource, "
            "subject, family_id, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                access_token,
                client_id,
                json.dumps(scopes),
                resource,
                subject,
                family_id,
                now,
                now + access_ttl_seconds,
            ),
        )
        self._conn.execute(
            "INSERT INTO refresh_tokens(token, client_id, scopes, resource, "
            "subject, family_id, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                refresh_token,
                client_id,
                json.dumps(scopes),
                resource,
                subject,
                family_id,
                now,
                now + refresh_ttl_seconds,
            ),
        )
        return access_token, refresh_token

    # --- revocation -------------------------------------------------------------

    def _revoke_family_locked(self, family_id: str) -> None:
        """Revoke a token family inside an open transaction."""
        self._conn.execute(
            "UPDATE refresh_families SET revoked = 1 WHERE family_id = ?",
            (family_id,),
        )
        self._conn.execute(
            "UPDATE refresh_tokens SET revoked_at = ? WHERE family_id = ? "
            "AND revoked_at IS NULL",
            (int(time.time()), family_id),
        )
        self._conn.execute(
            "DELETE FROM access_tokens WHERE family_id = ?", (family_id,)
        )

    def revoke_access_token(self, token: AccessToken) -> None:
        """Revoke an access token and its refresh-token family (SDK contract)."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                family_id = token.claims.get("family_id") if token.claims else None
                self._conn.execute(
                    "DELETE FROM access_tokens WHERE token = ?", (token.token,)
                )
                if family_id is not None:
                    self._revoke_family_locked(family_id)
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def revoke_refresh_token(self, token: RefreshToken) -> None:
        """Revoke a refresh token and its whole family."""
        family_id: str | None = None
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT family_id FROM refresh_tokens WHERE token = ?",
                    (token.token,),
                ).fetchone()
                family_id = row["family_id"] if row is not None else None
                self._conn.execute(
                    "DELETE FROM refresh_tokens WHERE token = ?", (token.token,)
                )
                self._conn.execute(
                    "DELETE FROM access_tokens WHERE token = ?", (token.token,)
                )
                if family_id is not None:
                    self._revoke_family_locked(family_id)
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    # --- stats -------------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        with self._lock:
            def count(table: str) -> int:
                return int(
                    self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                )  # noqa: S608 - table names are internal constants
            return {
                "clients": count("clients"),
                "authorization_codes": count("authorization_codes"),
                "access_tokens": count("access_tokens"),
                "refresh_tokens": count("refresh_tokens"),
                "refresh_families": count("refresh_families"),
            }


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )
