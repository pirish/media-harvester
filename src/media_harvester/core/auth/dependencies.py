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


async def _authenticate_calendar_principal(request: Request, media_type: str) -> Principal:
    """Authenticate read-only .ics calendar feed (header, session, OR ?apikey= query param)."""
    db, auth_service, auth_provider, authz = _get_auth_components(request)
    principal: Principal | None = None

    raw_key = request.headers.get("X-Api-Key") or request.query_params.get("apikey")
    if raw_key is not None and raw_key.strip():
        async with db.session() as session:
            principal = await auth_service.authenticate_api_key(session, raw_key.strip())
        if principal is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked API key",
            )
    else:
        principal = await auth_provider.authenticate_request(request)

    if principal is None or not principal.authenticated:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    try:
        authz.require_media(principal, media_type, write=False)
    except UnauthorizedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return principal


def require_calendar_access(media_type: str) -> Callable[..., Any]:
    """Dependency factory for read-only `.ics` calendar feeds scoped to `media_type`."""

    async def _dep(request: Request) -> Principal:
        return await _authenticate_calendar_principal(request, media_type)

    return _dep


async def get_calendar_principal(request: Request) -> Principal:
    """Backward-compatible Movies `.ics` calendar principal dependency."""
    return await _authenticate_calendar_principal(request, "movies")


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
