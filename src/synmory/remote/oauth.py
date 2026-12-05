"""OAuth 2.1 authorization server for the remote service (spec §13.7).

Implements the MCP SDK v2 ``OAuthAuthorizationServerProvider`` protocol on top
of :class:`~synmory.remote.registry.RemoteRegistry`:

* RFC 7591 dynamic client registration — ``client_name`` is the required
  logical agent identity the client may act as;
* authorization-code flow with mandatory PKCE (S256);
* client authentication at the token endpoint via registered secret;
* short-lived opaque access tokens with RFC 8707 audience (resource)
  binding;
* rotated refresh tokens with per-family reuse detection (RFC 6749 §10.4);
* RFC 7009 token revocation (revoking either token revokes the family).

Authorization at ``/authorize`` is the owner's action: the remote service
runs loopback-only in Phase 2, so the owner initiating the authorization
request is the approval. LAN/VPN exposure (which would add a human
confirmation step) is owner-gated and deferred.
"""

from __future__ import annotations

import time
from urllib.parse import urlencode

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthClientInformationFull,
    OAuthToken,
    RefreshToken,
    TokenError,
)

from .registry import (
    ACCESS_TOKEN_TTL_SECONDS,
    AUTHORIZATION_CODE_TTL_SECONDS,
    REFRESH_TOKEN_TTL_SECONDS,
    RemoteRegistry,
)

DEFAULT_SCOPES = ("memory.read", "memory.write", "sync.read", "sync.write")

# The MCP resource identifier tokens are bound to (RFC 8707). The remote
# client sends this as the ``resource`` parameter; the bearer auth backend
# rejects tokens bound to any other resource.
RESOURCE_IDENTIFIER = "urn:synmory:memory"


class SynmoryOAuthProvider:
    """OAuth 2.1 provider for Synmory remote clients."""

    def __init__(
        self,
        registry: RemoteRegistry,
        *,
        access_token_ttl_seconds: int = ACCESS_TOKEN_TTL_SECONDS,
        authorization_code_ttl_seconds: int = AUTHORIZATION_CODE_TTL_SECONDS,
        refresh_token_ttl_seconds: int = REFRESH_TOKEN_TTL_SECONDS,
        resource_identifier: str = RESOURCE_IDENTIFIER,
    ) -> None:
        self.registry = registry
        self.access_token_ttl_seconds = access_token_ttl_seconds
        self.authorization_code_ttl_seconds = authorization_code_ttl_seconds
        self.refresh_token_ttl_seconds = refresh_token_ttl_seconds
        # RFC 8707 resource indicator. The MCP spec uses the MCP server's own
        # URL, so the remote app passes its base URL here; the SDK's
        # BearerAuthBackend enforces token.resource == resource_server_url.
        self.resource_identifier = resource_identifier

    # --- client registration (RFC 7591) -------------------------------------

    async def get_client(
        self, client_id: str
    ) -> OAuthClientInformationFull | None:
        return self.registry.get_client(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        self.registry.register_client(client_info)

    # --- authorization -------------------------------------------------------

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        scopes = list(params.scopes or [])
        if not scopes and client.scope:
            scopes = client.scope.split()
        if not scopes:
            scopes = list(DEFAULT_SCOPES)
        redirect_uri = client.validate_redirect_uri(params.redirect_uri)
        code = self.registry.create_authorization_code(
            client_id=client.client_id,
            scopes=scopes,
            code_challenge=params.code_challenge,
            redirect_uri=redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=str(params.resource) if params.resource else self.resource_identifier,
            subject=client.client_name,
            ttl_seconds=self.authorization_code_ttl_seconds,
        )
        query = {"code": code}
        if params.state:
            query["state"] = params.state
        separator = "&" if "?" in str(redirect_uri) else "?"
        return f"{redirect_uri}{separator}{urlencode(query)}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        return self.registry.load_authorization_code(
            client.client_id, authorization_code
        )

    async def exchange_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: AuthorizationCode,
    ) -> OAuthToken:
        self.registry.mark_authorization_code_used(authorization_code.code)
        resource = authorization_code.resource or self.resource_identifier
        access_token, refresh_token = self.registry.issue_tokens(
            client_id=client.client_id,
            scopes=list(authorization_code.scopes),
            resource=resource,
            subject=authorization_code.subject,
            access_ttl_seconds=self.access_token_ttl_seconds,
            refresh_ttl_seconds=self.refresh_token_ttl_seconds,
        )
        return OAuthToken(
            access_token=access_token,
            expires_in=self.access_token_ttl_seconds,
            scope=" ".join(authorization_code.scopes),
            refresh_token=refresh_token,
        )

    # --- refresh rotation ------------------------------------------------------

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        return self.registry.load_refresh_token(client.client_id, refresh_token)

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        resource = refresh_token.resource or self.resource_identifier
        rotated = self.registry.rotate_refresh_token(
            client_id=client.client_id,
            old_token=refresh_token.token,
            scopes=list(scopes or refresh_token.scopes),
            resource=resource,
            subject=refresh_token.subject,
            access_ttl_seconds=self.access_token_ttl_seconds,
            refresh_ttl_seconds=self.refresh_token_ttl_seconds,
        )
        if rotated is None:
            raise TokenError(
                error="invalid_grant",
                error_description=(
                    "refresh token reuse detected or token expired; "
                    "the token family has been revoked"
                ),
            )
        access_token, new_refresh_token = rotated
        granted = list(scopes or refresh_token.scopes)
        return OAuthToken(
            access_token=access_token,
            expires_in=self.access_token_ttl_seconds,
            scope=" ".join(granted),
            refresh_token=new_refresh_token,
        )

    # --- verification (bearer auth backend) ------------------------------------

    async def load_access_token(self, token: str) -> AccessToken | None:
        return self.registry.load_access_token(token)

    # --- revocation (RFC 7009) ---------------------------------------------------

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        if isinstance(token, AccessToken):
            self.registry.revoke_access_token(token)
        else:
            self.registry.revoke_refresh_token(token)


class SynmoryTokenVerifier:
    """``TokenVerifier`` adapter for the SDK bearer-auth backend."""

    def __init__(self, provider: SynmoryOAuthProvider) -> None:
        self._provider = provider

    async def verify_token(self, token: str) -> AccessToken | None:
        return await self._provider.load_access_token(token)
