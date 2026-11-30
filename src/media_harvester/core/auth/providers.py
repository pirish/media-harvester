from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Any, cast

import httpx
from fastapi import Request

from media_harvester.core.auth.contracts import AuthProvider, Principal
from media_harvester.core.auth.service import AuthService
from media_harvester.core.config import AuthMode, InstanceConfig, MediaType, Role
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.health.contracts import HealthCheckOutcome

SESSION_COOKIE_NAME = "mh_session"


class NoneAuthProvider:
    mode: AuthMode = "none"

    def __init__(self, config: InstanceConfig) -> None:
        self._config = config

    async def authenticate_request(self, _request: Request) -> Principal | None:
        return Principal(
            authenticated=True,
            user_id=None,
            username="anonymous",
            auth_source="anonymous",
            role="admin",
            allowed_media_types=self._config.enabled_media_types_tuple,
        )

    async def health_check(self) -> HealthCheckOutcome | None:
        return HealthCheckOutcome(
            check_key="core.auth_security_notice",
            source="core.auth",
            media_type="core",
            severity="warning",
            code="AUTH_NONE_ENABLED",
            message="Authentication mode is set to 'none'. All requests receive admin access.",
            remediation=(
                "Restrict network access to a trusted LAN/reverse proxy or switch "
                "HARVESTER_AUTH_MODE to 'forms' or 'oidc'."
            ),
        )


class FormsAuthProvider:
    mode: AuthMode = "forms"

    def __init__(self, db: DatabaseManager, auth_service: AuthService) -> None:
        self._db = db
        self._auth = auth_service

    async def authenticate_request(self, request: Request) -> Principal | None:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if not token:
            return None
        async with self._db.session() as session:
            return await self._auth.authenticate_session_token(session, token)

    async def health_check(self) -> HealthCheckOutcome | None:
        return None


class BasicAuthProvider:
    mode: AuthMode = "basic"

    def __init__(self, db: DatabaseManager, auth_service: AuthService) -> None:
        self._db = db
        self._auth = auth_service

    async def authenticate_request(self, request: Request) -> Principal | None:
        # Also honor session cookie if user logged in via UI
        cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
        if cookie_token:
            async with self._db.session() as session:
                principal = await self._auth.authenticate_session_token(session, cookie_token)
                if principal is not None:
                    return principal

        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Basic "):
            return None
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            username, password = decoded.split(":", 1)
        except Exception:
            return None

        async with self._db.session() as session:
            return await self._auth.authenticate_local(
                session, username=username, password=password
            )

    async def health_check(self) -> HealthCheckOutcome | None:
        return None


class ExternalHeaderAuthProvider:
    mode: AuthMode = "external"

    def __init__(self, config: InstanceConfig) -> None:
        self._config = config

    async def authenticate_request(self, request: Request) -> Principal | None:
        username = request.headers.get(self._config.auth_external_header, "").strip()
        if not username:
            return None

        role: Role = "admin"
        allowed: tuple[MediaType, ...] = self._config.enabled_media_types_tuple
        if self._config.auth_rbac_enabled and self._config.auth_external_groups_header:
            raw_groups = request.headers.get(self._config.auth_external_groups_header, "")
            groups = [g.strip() for g in raw_groups.split(",") if g.strip()]
            role, allowed = map_groups_to_role(self._config, groups)

        return Principal(
            authenticated=True,
            user_id=None,
            username=username,
            auth_source="external",
            role=role,
            allowed_media_types=allowed,
        )

    async def health_check(self) -> HealthCheckOutcome | None:
        return HealthCheckOutcome(
            check_key="core.auth_security_notice",
            source="core.auth",
            media_type="core",
            severity="warning",
            code="AUTH_EXTERNAL_PROXY_TRUST",
            message=(
                "Authentication trusts reverse-proxy header "
                f"'{self._config.auth_external_header}'."
            ),
            remediation=(
                "Ensure direct network access to the Media Harvester port is blocked "
                "so clients cannot spoof proxy headers."
            ),
        )


def map_groups_to_role(
    config: InstanceConfig,
    groups: list[str],
) -> tuple[Role, tuple[MediaType, ...]]:
    """Map external/OIDC group names to effective (role, allowed_media_types)."""
    if not config.auth_oidc_role_mappings:
        return "readonly", ()

    priority = {"admin": 3, "curator": 2, "readonly": 1}
    matched_role: Role | None = None
    allowed: list[MediaType] = []
    full_access = False

    for group in groups:
        rule = config.auth_oidc_role_mappings.get(group)
        if rule is None:
            continue
        if matched_role is None or priority[rule.role] > priority[matched_role]:
            matched_role = rule.role
        if rule.role == "admin" and rule.allowed_media_types is None:
            full_access = True
        elif rule.allowed_media_types:
            for mt in rule.allowed_media_types:
                if mt in config.enabled_media_types_tuple and mt not in allowed:
                    allowed.append(mt)

    if matched_role is None:
        return "readonly", ()
    if full_access or matched_role == "admin":
        return matched_role, config.enabled_media_types_tuple
    return matched_role, tuple(allowed)


class OIDCAuthProvider:
    """OIDC/OAuth2 PKCE provider with session cookies and break-glass local admin support."""

    mode: AuthMode = "oidc"

    def __init__(
        self,
        config: InstanceConfig,
        db: DatabaseManager,
        auth_service: AuthService,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._auth = auth_service
        self._http_client = http_client
        # In-memory state -> (code_verifier, redirect_uri) store for PKCE flow
        self._pkce_states: dict[str, tuple[str, str]] = {}

    async def authenticate_request(self, request: Request) -> Principal | None:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if not token:
            return None
        async with self._db.session() as session:
            return await self._auth.authenticate_session_token(session, token)

    async def discover(self) -> dict[str, Any]:
        issuer = (self._config.auth_oidc_issuer_url or "").rstrip("/")
        well_known = f"{issuer}/.well-known/openid-configuration"
        if self._http_client is not None:
            resp = await self._http_client.get(well_known, timeout=5.0)
            resp.raise_for_status()
            return cast(dict[str, Any], resp.json())
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(well_known)
            resp.raise_for_status()
            return cast(dict[str, Any], resp.json())

    async def build_authorization_url(self, redirect_uri: str) -> tuple[str, str]:
        meta = await self.discover()
        auth_endpoint = str(meta["authorization_endpoint"])
        state = secrets.token_urlsafe(24)
        code_verifier = secrets.token_urlsafe(48)
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
        code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        self._pkce_states[state] = (code_verifier, redirect_uri)

        params = httpx.QueryParams(
            {
                "response_type": "code",
                "client_id": self._config.auth_oidc_client_id or "",
                "redirect_uri": redirect_uri,
                "scope": "openid profile email groups",
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{auth_endpoint}?{params}", state

    async def exchange_code(self, *, code: str, state: str) -> dict[str, Any]:
        entry = self._pkce_states.pop(state, None)
        if entry is None:
            raise ValueError("Invalid or expired OIDC state parameter")
        code_verifier, redirect_uri = entry
        meta = await self.discover()
        token_endpoint = str(meta["token_endpoint"])
        userinfo_endpoint = meta.get("userinfo_endpoint")

        form_data: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": self._config.auth_oidc_client_id or "",
            "code_verifier": code_verifier,
        }
        if self._config.auth_oidc_client_secret is not None:
            form_data["client_secret"] = self._config.auth_oidc_client_secret.get_secret_value()

        async def _do_exchange(client: httpx.AsyncClient) -> dict[str, Any]:
            tok_resp = await client.post(token_endpoint, data=form_data)
            tok_resp.raise_for_status()
            tokens = cast(dict[str, Any], tok_resp.json())
            access_token = tokens.get("access_token")
            if userinfo_endpoint and access_token:
                ui_resp = await client.get(
                    str(userinfo_endpoint),
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                ui_resp.raise_for_status()
                return cast(dict[str, Any], ui_resp.json())
            # Fall back to claims returned directly in token response (useful for tests/custom IdPs)
            claims = tokens.get("claims")
            if isinstance(claims, dict):
                return cast(dict[str, Any], claims)
            raise ValueError("OIDC provider returned neither userinfo endpoint nor claims")

        if self._http_client is not None:
            return await _do_exchange(self._http_client)
        async with httpx.AsyncClient(timeout=10.0) as client:
            return await _do_exchange(client)

    async def health_check(self) -> HealthCheckOutcome | None:
        try:
            await self.discover()
        except Exception as exc:
            return HealthCheckOutcome(
                check_key="core.oidc_connectivity",
                source="core.auth.oidc",
                media_type="core",
                severity="warning",
                code="OIDC_UNREACHABLE",
                message=f"OIDC identity provider unreachable: {exc}",
                remediation=(
                    "Verify HARVESTER_AUTH_OIDC_ISSUER_URL connectivity. Rotatable API keys and "
                    "local break-glass admin login remain available for recovery."
                ),
            )
        return HealthCheckOutcome(
            check_key="core.oidc_connectivity",
            source="core.auth.oidc",
            media_type="core",
            severity="ok",
            code="OIDC_OK",
            message="OIDC discovery endpoint is reachable.",
            remediation="",
        )


def build_auth_provider(
    config: InstanceConfig,
    db: DatabaseManager,
    auth_service: AuthService,
) -> AuthProvider:
    if config.auth_mode == "none":
        return NoneAuthProvider(config)
    if config.auth_mode == "basic":
        return BasicAuthProvider(db, auth_service)
    if config.auth_mode == "external":
        return ExternalHeaderAuthProvider(config)
    if config.auth_mode == "oidc":
        return OIDCAuthProvider(config, db, auth_service)
    return FormsAuthProvider(db, auth_service)
