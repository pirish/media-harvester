from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from media_harvester.core.auth.contracts import (
    AuthorizationService,
    AuthProvider,
    ForbiddenError,
    Principal,
    UnauthorizedError,
)
from media_harvester.core.auth.service import AuthService
from media_harvester.core.db.engine import DatabaseManager


def _get_auth_components(
    request: Request,
) -> tuple[DatabaseManager, AuthService, AuthProvider, AuthorizationService]:
    state = request.app.state
    return (
        state.db,
        state.auth_service,
        state.auth_provider,
        state.authz,
    )


async def get_optional_principal(request: Request) -> Principal:
    """Resolve Principal without raising 401; used by public bootstrap & auth checks."""
    db, auth_service, auth_provider, _authz = _get_auth_components(request)

    api_key = request.headers.get("X-Api-Key")
    if api_key is not None:
        async with db.session() as session:
            principal = await auth_service.authenticate_api_key(session, api_key.strip())
        if principal is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked API key",
            )
        return principal

    principal = await auth_provider.authenticate_request(request)
    if principal is not None:
        return principal
    return Principal(authenticated=False)


async def get_current_principal(
    request: Request,
    principal: Principal = Depends(get_optional_principal),
) -> Principal:
    if not principal.authenticated:
        headers: dict[str, str] = {}
        if request.app.state.config.auth_mode == "basic":
            headers["WWW-Authenticate"] = 'Basic realm="Media Harvester"'
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers=headers,
        )
    return principal


def require_admin(
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> Principal:
    authz: AuthorizationService = request.app.state.authz
    try:
        authz.require_admin(principal)
    except UnauthorizedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return principal


def require_media_access(media_type: str, *, write: bool = False) -> Callable[..., Any]:
    def _dep(
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> Principal:
        authz: AuthorizationService = request.app.state.authz
        try:
            authz.require_media(principal, media_type, write=write)
        except UnauthorizedError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except ForbiddenError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        return principal

    return _dep


def check_settings_access(
    request: Request,
    principal: Principal,
    scope: str,
    *,
    write: bool = False,
) -> None:
    authz: AuthorizationService = request.app.state.authz
    try:
        authz.require_settings(principal, scope, write=write)
    except UnauthorizedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
