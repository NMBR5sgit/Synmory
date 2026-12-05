"""Remote client: endpoint discovery, OAuth, outbox upload, delta fetch.

Specification §12.3 (availability state machine) and §12.8 (reconnection),
Phase 2 section P2-4 (CM-28).

The client owns the remote half of the availability state machine:

* ``probe`` — bounded health/readiness check that never creates records;
* ``authenticate`` — dynamic registration, authorization-code + PKCE, and
  refresh-token rotation. Phase 2 runs loopback-only, so issuing the
  authorization request is the owner approval (the same trust model the
  server's loopback authorization uses; LAN exposure with a human
  confirmation step is owner-gated and deferred);
* ``verify_environment`` — schema version and environment identity
  (spec §12.8 step 1);
* ``sync`` — upload pending outbox batches with per-op acknowledgements
  (§12.4/§12.5 idempotent replay) then fetch the change stream after the
  persisted cursor with watermark persistence (§12.6).

All durable client state lives under ``root/sync/remote-client/``:
registration, tokens, and the change-stream cursor + server checkpoint
watermark survive restarts, crashes, and power loss.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

import httpx2

from ..canonical import canonical_json, now_iso
from ..errors import SynmoryError
from ..schema import SCHEMA_VERSION

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..outbox import Outbox

DEFAULT_REDIRECT_URI = "http://127.0.0.1:18642/callback"

# Scopes a pure sync client needs. MCP tool access additionally requires
# memory.read (see synmory.remote.oauth.DEFAULT_SCOPES).
DEFAULT_SYNC_SCOPES = ("sync.read", "sync.write")

SCHEMA_ERROR_CODES = frozenset(
    {"schema_error", "unsupported_schema_version", "unsupported_required_feature"}
)
POLICY_ERROR_CODES = frozenset({"authorization_denied", "authority_error"})
LOCAL_CORRUPTION_CODES = frozenset({"sync_chain_error"})


# --- errors -----------------------------------------------------------------


class RemoteError(SynmoryError):
    code = "remote_error"


class RemoteUnreachable(RemoteError):
    """Endpoint refused the connection or dropped the request."""

    code = "remote_unreachable"


class RemoteNotReady(RemoteError):
    """Endpoint responds but reports it is not ready for writes."""

    code = "remote_not_ready"


class RemoteAuthError(RemoteError):
    """Credentials are invalid, expired, revoked, or unrefreshable."""

    code = "remote_auth_error"


class RemoteSchemaError(RemoteError):
    """Client and server cannot safely interpret schema or features."""

    code = "remote_schema_error"


class RemotePolicyError(RemoteError):
    """The server rejected an operation under current authorization policy."""

    code = "remote_policy_error"


class RemoteSyncError(RemoteError):
    """The server rejected a sync batch with a machine-readable code."""

    code = "remote_sync_error"

    def __init__(self, message: str, *, server_code: str | None = None) -> None:
        super().__init__(message)
        self.server_code = server_code


# --- availability classification ---------------------------------------------


def classify_summary(summary: dict[str, Any]) -> tuple[str, str]:
    """Map a ``sync()`` summary to (availability state, reason).

    Uses §12.3 semantics: conflict records require reconciliation
    (SYNC_BLOCKED_CONFLICT); server rejections are classified by error code;
    a clean upload + fetch means ONLINE_READY.
    """
    from ..service import (  # lazy: avoids a service<->client import cycle
        ONLINE_DEGRADED,
        ONLINE_READY,
        SYNC_BLOCKED_CONFLICT,
        SYNC_BLOCKED_LOCAL_CORRUPTION,
        SYNC_BLOCKED_POLICY,
        SYNC_BLOCKED_SCHEMA,
    )

    conflicts = summary.get("conflicts") or []
    errors = summary.get("errors") or []
    if conflicts:
        return (
            SYNC_BLOCKED_CONFLICT,
            f"{len(conflicts)} operation(s) produced conflict/review records; "
            "reconciliation required",
        )
    if errors:
        codes = {e.get("code") for e in errors if e.get("code")}
        if codes & SCHEMA_ERROR_CODES:
            return SYNC_BLOCKED_SCHEMA, "server rejected operation(s) with a schema error"
        if codes & POLICY_ERROR_CODES:
            return (
                SYNC_BLOCKED_POLICY,
                "server rejected operation(s) under current authorization or policy",
            )
        if codes & LOCAL_CORRUPTION_CODES:
            return (
                SYNC_BLOCKED_LOCAL_CORRUPTION,
                "server rejected the outbox chain; local sequence state diverged",
            )
        return (
            ONLINE_DEGRADED,
            f"{len(errors)} operation(s) rejected by the server and retained locally",
        )
    return (
        ONLINE_READY,
        f"{summary.get('acked', 0)} operation(s) uploaded, "
        f"{summary.get('fetched_events', 0)} change(s) fetched",
    )


# --- client -------------------------------------------------------------------


class RemoteClient:
    """Client-side sync driver bound to one endpoint and one agent identity.

    The client registers with ``client_name = agent_id`` so the server can
    enforce the client→agent binding (§13.7); every enqueued op must carry
    that same ``agent_id``.
    """

    def __init__(
        self,
        root: str | Path,
        *,
        agent_id: str,
        endpoint: str,
        environment_id: str = "local",
        redirect_uri: str = DEFAULT_REDIRECT_URI,
        scope: str | tuple[str, ...] | list[str] = DEFAULT_SYNC_SCOPES,
        schema_version: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        if not agent_id:
            raise RemoteError("agent_id is required")
        if not endpoint:
            raise RemoteError("endpoint is required")
        self.root = Path(root)
        self.agent_id = str(agent_id)
        self.endpoint = str(endpoint).rstrip("/")
        self.environment_id = environment_id
        self.redirect_uri = redirect_uri
        if isinstance(scope, (list, tuple)):
            self.scope = " ".join(scope)
        else:
            self.scope = scope
        self.schema_version = schema_version or SCHEMA_VERSION
        self.state_dir = self.root / "sync" / "remote-client"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._http = httpx2.Client(timeout=timeout)
        self._lock = threading.RLock()
        # §12.3: retry/backoff state, exposed through diagnostics.
        self.attempts = 0
        self.last_error: str | None = None
        self.last_success_at: str | None = None

    def close(self) -> None:
        self._http.close()

    # --- durable client state ------------------------------------------------

    def _state_file(self, name: str) -> Path:
        return self.state_dir / name

    def _load_json(self, name: str) -> dict[str, Any] | None:
        path = self._state_file(name)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def _save_json(self, name: str, payload: dict[str, Any]) -> None:
        path = self._state_file(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(canonical_json(payload), encoding="utf-8")
        os.replace(tmp, path)

    # --- discovery ------------------------------------------------------------

    def discover(self) -> dict[str, Any]:
        """Fetch and verify the authorization server metadata."""
        try:
            resp = self._http.get(
                f"{self.endpoint}/.well-known/oauth-authorization-server"
            )
        except httpx2.HTTPError as exc:
            raise RemoteUnreachable(
                f"endpoint {self.endpoint} unreachable: {exc}"
            ) from exc
        if resp.status_code != 200:
            raise RemoteUnreachable(
                f"authorization server metadata returned HTTP {resp.status_code}"
            )
        meta = resp.json()
        issuer = str(meta.get("issuer", "")).rstrip("/")
        if issuer and issuer != self.endpoint:
            raise RemoteSchemaError(
                f"issuer {issuer!r} does not match configured endpoint "
                f"{self.endpoint!r}"
            )
        return meta

    # --- registration + authorization ------------------------------------------

    def register(self) -> dict[str, Any]:
        """RFC 7591 dynamic registration; binds client_name to agent_id."""
        meta = self.discover()
        reg_url = meta.get("registration_endpoint") or f"{self.endpoint}/register"
        try:
            resp = self._http.post(
                reg_url,
                json={
                    "client_name": self.agent_id,
                    "redirect_uris": [self.redirect_uri],
                    "grant_types": ["authorization_code", "refresh_token"],
                    "token_endpoint_auth_method": "client_secret_post",
                    "scope": self.scope,
                },
            )
        except httpx2.HTTPError as exc:
            raise RemoteUnreachable(f"registration request failed: {exc}") from exc
        if resp.status_code not in (200, 201):
            raise RemoteError(
                f"registration failed: HTTP {resp.status_code} {resp.text}"
            )
        reg = resp.json()
        self._save_json(
            "registration.json",
            {
                "client_id": reg["client_id"],
                "client_secret": reg["client_secret"],
                "client_name": self.agent_id,
            },
        )
        return reg

    def ensure_registered(self) -> dict[str, Any]:
        existing = self._load_json("registration.json")
        if existing and existing.get("client_id"):
            return existing
        return self.register()

    def authorization_code(self, client_id: str) -> tuple[str, str]:
        """Run the authorization-code step with mandatory PKCE (S256).

        Phase 2 is loopback-only, so this request *is* the owner approval.
        """
        verifier = secrets.token_urlsafe(32)
        digest = hashlib.sha256(verifier.encode("utf-8")).digest()
        challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        try:
            resp = self._http.get(
                f"{self.endpoint}/authorize",
                params={
                    "client_id": client_id,
                    "redirect_uri": self.redirect_uri,
                    "response_type": "code",
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "scope": self.scope,
                    "resource": self.endpoint + "/",
                },
                follow_redirects=False,
            )
        except httpx2.HTTPError as exc:
            raise RemoteUnreachable(
                f"authorization request failed: {exc}"
            ) from exc
        if resp.status_code != 302:
            raise RemoteAuthError(
                f"authorization denied: HTTP {resp.status_code}"
            )
        parsed = parse_qs(urlparse(resp.headers.get("location", "")).query)
        code = (parsed.get("code") or [None])[0]
        if not code:
            raise RemoteAuthError("authorization response contains no code")
        return code, verifier

    # --- tokens -----------------------------------------------------------------

    def _token_request(self, form: dict[str, str]) -> dict[str, Any]:
        try:
            resp = self._http.post(f"{self.endpoint}/token", data=form)
        except httpx2.HTTPError as exc:
            raise RemoteUnreachable(f"token request failed: {exc}") from exc
        if resp.status_code != 200:
            try:
                body = resp.json()
            except ValueError:
                body = {}
            detail = body.get("error") or resp.text
            raise RemoteAuthError(f"token endpoint rejected the grant: {detail}")
        return resp.json()

    def _store_tokens(self, token: dict[str, Any]) -> None:
        expires_in = token.get("expires_in")
        expires_at = time.time() + float(expires_in) if expires_in else None
        self._save_json(
            "tokens.json",
            {
                "access_token": token.get("access_token"),
                "refresh_token": token.get("refresh_token"),
                "expires_at": expires_at,
                "token_type": token.get("token_type", "Bearer"),
                "scope": token.get("scope", self.scope),
            },
        )

    def exchange(self, code: str, verifier: str) -> dict[str, Any]:
        reg = self.ensure_registered()
        token = self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "code_verifier": verifier,
                "client_id": reg["client_id"],
                "client_secret": reg["client_secret"],
                "resource": self.endpoint + "/",
            }
        )
        self._store_tokens(token)
        return token

    def refresh(self) -> dict[str, Any]:
        """Refresh-grant rotation; the new token replaces the old family."""
        reg = self._load_json("registration.json")
        tokens = self._load_json("tokens.json") or {}
        if not reg or not tokens.get("refresh_token"):
            raise RemoteAuthError("no refresh token available")
        token = self._token_request(
            {
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                "client_id": reg["client_id"],
                "client_secret": reg["client_secret"],
            }
        )
        self._store_tokens(token)
        return token

    def _is_expired(self, tokens: dict[str, Any], skew: float = 30.0) -> bool:
        expires_at = tokens.get("expires_at")
        if not expires_at:
            return True
        try:
            return time.time() >= float(expires_at) - skew
        except (TypeError, ValueError):
            return True

    def authenticate(self) -> str:
        """Return a valid access token, running the full flow if needed."""
        with self._lock:
            tokens = self._load_json("tokens.json") or {}
            if tokens.get("access_token"):
                if not self._is_expired(tokens):
                    return str(tokens["access_token"])
                self.refresh()
            else:
                reg = self.ensure_registered()
                code, verifier = self.authorization_code(reg["client_id"])
                self.exchange(code, verifier)
            return str(self._load_json("tokens.json")["access_token"])

    # --- probe + environment identity --------------------------------------------

    def probe(self) -> dict[str, Any]:
        """Bounded health/readiness check; never creates memory records."""
        try:
            resp = self._http.get(f"{self.endpoint}/api/health")
        except httpx2.HTTPError as exc:
            raise RemoteUnreachable(
                f"endpoint {self.endpoint} unreachable: {exc}"
            ) from exc
        if resp.status_code != 200:
            raise RemoteUnreachable(
                f"health probe returned HTTP {resp.status_code}"
            )
        body = resp.json()
        if not body.get("ready"):
            raise RemoteNotReady("remote endpoint is up but not ready")
        return body

    def verify_environment(self, token: str) -> dict[str, Any]:
        """§12.8 step 1: verify environment identity and schema compatibility."""
        body = self._sync_request("GET", "/api/sync/status", token=token)
        if body.get("schema_version") != self.schema_version:
            raise RemoteSchemaError(
                f"schema_version mismatch: client {self.schema_version!r} vs "
                f"server {body.get('schema_version')!r}"
            )
        if body.get("environment_id") != self.environment_id:
            raise RemoteSchemaError(
                f"environment identity mismatch: client {self.environment_id!r} "
                f"vs server {body.get('environment_id')!r}"
            )
        return body

    # --- sync API ------------------------------------------------------------------

    def _sync_request(
        self,
        method: str,
        path: str,
        *,
        token: str,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {token}"}
        url = f"{self.endpoint}{path}"
        try:
            resp = self._http.request(
                method, url, headers=headers, json=json_body, params=params
            )
        except httpx2.HTTPError as exc:
            raise RemoteUnreachable(f"request to {path} failed: {exc}") from exc
        if resp.status_code == 401:
            raise RemoteAuthError(f"token rejected by {path}")
        if resp.status_code == 403:
            raise RemotePolicyError(
                f"insufficient authorization for {path}: {resp.text}"
            )
        if resp.status_code >= 400:
            code: str | None = None
            try:
                body = resp.json()
                error = body.get("error")
                if isinstance(error, dict):
                    code = error.get("code")
            except ValueError:
                pass
            raise RemoteSyncError(
                f"{path} returned HTTP {resp.status_code}", server_code=code
            )
        return resp.json()

    def push(self, token: str, ops: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            return self._sync_request(
                "POST", "/api/sync/push", token=token, json_body={"ops": ops}
            )
        except RemoteAuthError:
            # The token was invalidated mid-flight (revoked, or expired beyond
            # skew): force one refresh + retry; otherwise surface the auth
            # error and let the caller classify it as SYNC_BLOCKED_AUTH.
            self.refresh()
            tokens = self._load_json("tokens.json")
            return self._sync_request(
                "POST",
                "/api/sync/push",
                token=str(tokens["access_token"]),
                json_body={"ops": ops},
            )

    def fetch_delta(
        self, token: str, *, limit: int = 200, max_pages: int = 50
    ) -> dict[str, Any]:
        """Fetch changes after the persisted cursor; persist the watermark."""
        state = self._load_json("sync_state.json") or {}
        cursor = state.get("cursor")
        fetched = 0
        batch: dict[str, Any] = {}
        for _ in range(max(1, int(max_pages))):
            params: dict[str, Any] = {"limit": int(limit)}
            if cursor:
                params["cursor"] = cursor
            batch = self._sync_request(
                "GET", "/api/sync/changes", token=token, params=params
            )
            fetched += int(batch.get("count", 0))
            cursor = batch.get("next_cursor")
            if not batch.get("has_more"):
                break
        self._save_json(
            "sync_state.json",
            {
                "cursor": cursor,
                "server_checkpoint": batch.get("server_checkpoint"),
                "last_sync_at": now_iso(),
            },
        )
        return {
            "fetched_events": fetched,
            "cursor": cursor,
            "server_checkpoint": batch.get("server_checkpoint"),
        }

    def sync(
        self, token: str, outbox: "Outbox", *, limit: int = 200
    ) -> dict[str, Any]:
        """Upload pending outbox batches, ack results, fetch the change stream."""
        ops = outbox.pending(limit)
        results: list[dict[str, Any]] = []
        acked = 0
        conflicts: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        if ops:
            body = self.push(token, ops)
            results = body.get("results", [])
            for result in results:
                op_id = result.get("op_id")
                status = result.get("status")
                if status in ("applied", "duplicate"):
                    outbox.mark_acked(op_id, result)
                    acked += 1
                elif status == "conflict":
                    # The server durably recorded a conflict/review record
                    # (§12.7); ack to avoid re-pushing, report for
                    # reconciliation. The op is never discarded silently.
                    outbox.mark_acked(op_id, result)
                    acked += 1
                    conflicts.append(result)
                else:
                    # Retain locally; a retryable precondition or a policy
                    # rejection both keep the op in the outbox (§12.3).
                    errors.append(result)
        delta = self.fetch_delta(token, limit=limit)
        return {
            "uploaded": len(ops),
            "acked": acked,
            "conflicts": conflicts,
            "errors": errors,
            "results": results,
            "fetched_events": delta.get("fetched_events", 0),
            "cursor": delta.get("cursor"),
            "server_checkpoint": delta.get("server_checkpoint"),
        }

    # --- orchestration ---------------------------------------------------------

    def sync_once(self, outbox: "Outbox", *, limit: int = 200) -> dict[str, Any]:
        """Run the §12.8 reconnection procedure end to end.

        Returns the sync summary plus the recommended availability state and
        reason; ``MemoryService`` uses the same steps with live transitions.
        """
        from ..service import ONLINE_READY  # avoid import cycle

        self.attempts += 1
        self.probe()
        token = self.authenticate()
        self.verify_environment(token)
        summary = self.sync(token, outbox, limit=limit)
        state, reason = classify_summary(summary)
        if state == ONLINE_READY:
            self.last_error = None
            self.last_success_at = now_iso()
        else:
            self.last_error = reason
        summary["state"] = state
        summary["reason"] = reason
        return summary

    # --- diagnostics -------------------------------------------------------------

    def diagnostics(self, outbox: "Outbox | None" = None) -> dict[str, Any]:
        """§12.3 observability: state, cursors, backoff, blocked reason."""
        reg = self._load_json("registration.json") or {}
        tokens = self._load_json("tokens.json") or {}
        sync_state = self._load_json("sync_state.json") or {}
        info: dict[str, Any] = {
            "endpoint": self.endpoint,
            "environment_id": self.environment_id,
            "agent_id": self.agent_id,
            "schema_version": self.schema_version,
            "registered": bool(reg.get("client_id")),
            "client_id": reg.get("client_id"),
            "token_present": bool(tokens.get("access_token")),
            "token_expired": (
                self._is_expired(tokens) if tokens.get("access_token") else None
            ),
            "cursor": sync_state.get("cursor"),
            "server_checkpoint": sync_state.get("server_checkpoint"),
            "last_sync_at": sync_state.get("last_sync_at"),
            "attempts": self.attempts,
            "last_error": self.last_error,
            "last_success_at": self.last_success_at,
        }
        if outbox is not None:
            info["outbox"] = outbox.stats()
        return info
