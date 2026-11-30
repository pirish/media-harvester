from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from fastapi import Request
from pydantic import BaseModel

from media_harvester.core.config import AuthMode, MediaType, Role
from media_harvester.core.health.contracts import HealthCheckOutcome

AuthSource = Literal["local", "oidc", "external", "api_key", "anonymous"]


class UnauthorizedError(PermissionError):
    """Authentication required or credentials invalid (HTTP 401)."""


class ForbiddenError(PermissionError):
    """Authenticated principal lacks required role or media scope (HTTP 403)."""


class Principal(BaseModel):
    authenticated: bool
    user_id: str | None = None
    username: str | None = None
    auth_source: AuthSource | None = None
    role: Role | None = None
    allowed_media_types: tuple[MediaType, ...] = ()

    @property
    def is_admin(self) -> bool:
        return self.authenticated and self.role == "admin"


@runtime_checkable
class AuthProvider(Protocol):
    mode: AuthMode

    async def authenticate_request(self, request: Request) -> Principal | None: ...

    async def health_check(self) -> HealthCheckOutcome | None: ...


class AuthorizationService:
    """Centralized RBAC policy matrix for admin, curator, and readonly roles."""

    def __init__(
        self,
        *,
        enabled_media_types: tuple[MediaType, ...],
        rbac_enabled: bool,
    ) -> None:
        self._enabled = set(enabled_media_types)
        self._rbac_enabled = rbac_enabled

    def effective_media_types(self, principal: Principal) -> tuple[MediaType, ...]:
        if not principal.authenticated:
            return ()
        if not self._rbac_enabled or principal.role == "admin":
            return tuple(m for m in self._enabled)
        return tuple(m for m in principal.allowed_media_types if m in self._enabled)

    def can_access_admin(self, principal: Principal) -> bool:
        if not principal.authenticated:
            return False
        if not self._rbac_enabled:
            return True
        return principal.role == "admin"

    def can_access_media(
        self,
        principal: Principal,
        media_type: str,
        *,
        write: bool = False,
    ) -> bool:
        if not principal.authenticated or media_type not in self._enabled:
            return False
        if not self._rbac_enabled or principal.role == "admin":
            return True
        if media_type not in principal.allowed_media_types:
            return False
        if write:
            return principal.role == "curator"
        return principal.role in {"curator", "readonly"}

    def can_access_settings(
        self,
        principal: Principal,
        scope: str,
        *,
        write: bool = False,
    ) -> bool:
        if not principal.authenticated:
            return False
        if scope == "core":
            return self.can_access_admin(principal)
        if scope.startswith("media:"):
            media_type = scope[len("media:") :]
            return self.can_access_media(principal, media_type, write=write)
        return False

    def can_view_event(self, principal: Principal, event_media_type: str) -> bool:
        if not principal.authenticated:
            return False
        if not self._rbac_enabled or principal.role == "admin":
            return True
        if event_media_type == "core":
            return True
        return (
            event_media_type in principal.allowed_media_types and event_media_type in self._enabled
        )

    def require_admin(self, principal: Principal) -> None:
        if not principal.authenticated:
            raise UnauthorizedError("Authentication required")
        if not self.can_access_admin(principal):
            raise ForbiddenError("Administrator privileges required")

    def require_media(self, principal: Principal, media_type: str, *, write: bool = False) -> None:
        if not principal.authenticated:
            raise UnauthorizedError("Authentication required")
        if not self.can_access_media(principal, media_type, write=write):
            action = "write" if write else "read"
            raise ForbiddenError(f"Insufficient permissions to {action} '{media_type}'")

    def require_settings(self, principal: Principal, scope: str, *, write: bool = False) -> None:
        if not principal.authenticated:
            raise UnauthorizedError("Authentication required")
        if not self.can_access_settings(principal, scope, write=write):
            action = "modify" if write else "read"
            raise ForbiddenError(f"Insufficient permissions to {action} settings scope '{scope}'")
