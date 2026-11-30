from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from media_harvester.core.api.schemas import (
    ApiKeyCreatedResponse,
    ApiKeyCreateRequest,
    ApiKeySummaryResponse,
    LoginRequest,
    PrincipalSummaryResponse,
    SetupRequest,
    UserCreateRequest,
    UserSummaryResponse,
)
from media_harvester.core.auth.contracts import AuthorizationService, Principal
from media_harvester.core.auth.dependencies import get_current_principal, require_admin
from media_harvester.core.auth.providers import (
    SESSION_COOKIE_NAME,
    OIDCAuthProvider,
    map_groups_to_role,
)
from media_harvester.core.auth.service import (
    AuthService,
    SetupAlreadyCompletedError,
    UserAlreadyExistsError,
)
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookie(response: Response, config: InstanceConfig, raw_token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=config.auth_cookie_secure,
        max_age=config.auth_session_ttl_hours * 3600,
        path="/",
    )


def _to_principal_response(
    principal: Principal,
    authz: AuthorizationService,
) -> PrincipalSummaryResponse:
    return PrincipalSummaryResponse(
        authenticated=principal.authenticated,
        user_id=principal.user_id,
        username=principal.username,
        auth_source=principal.auth_source,
        role=principal.role,
        allowed_media_types=list(authz.effective_media_types(principal)),
    )


@router.post(
    "/setup",
    response_model=PrincipalSummaryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def complete_first_run_setup(
    body: SetupRequest,
    request: Request,
    response: Response,
) -> PrincipalSummaryResponse:
    config: InstanceConfig = request.app.state.config
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    authz: AuthorizationService = request.app.state.authz

    async with db.session() as session:
        try:
            user = await auth_service.complete_first_run_setup(
                session,
                username=body.username,
                password=body.password,
            )
        except SetupAlreadyCompletedError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except UserAlreadyExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        token = await auth_service.create_session(session, user.user_id)
        principal = await auth_service.build_principal_for_user(session, user)

    _set_session_cookie(response, config, token)
    return _to_principal_response(principal, authz)


@router.post("/login", response_model=PrincipalSummaryResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
) -> PrincipalSummaryResponse:
    config: InstanceConfig = request.app.state.config
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    authz: AuthorizationService = request.app.state.authz

    if config.auth_mode == "oidc" and not config.auth_oidc_allow_local_admin_fallback:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Local password login is disabled while OIDC authentication is active.",
        )

    async with db.session() as session:
        principal = await auth_service.authenticate_local(
            session,
            username=body.username,
            password=body.password,
        )
        if principal is None or principal.user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password",
            )
        # In OIDC mode, break-glass local login is restricted strictly to local admins
        if config.auth_mode == "oidc" and principal.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Break-glass local login is restricted to administrator accounts.",
            )
        token = await auth_service.create_session(session, principal.user_id)

    _set_session_cookie(response, config, token)
    return _to_principal_response(principal, authz)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response) -> Response:
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        async with db.session() as session:
            await auth_service.revoke_session_token(session, token)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=PrincipalSummaryResponse)
async def get_me(
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> PrincipalSummaryResponse:
    authz: AuthorizationService = request.app.state.authz
    return _to_principal_response(principal, authz)


@router.get("/oidc/login")
async def oidc_login(request: Request) -> RedirectResponse:
    provider = request.app.state.auth_provider
    if not isinstance(provider, OIDCAuthProvider):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="OIDC authentication is not enabled on this instance",
        )
    callback_url = str(request.url_for("oidc_callback"))
    try:
        auth_url, _state = await provider.build_authorization_url(callback_url)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to contact OIDC provider: {exc}",
        ) from exc
    return RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)


@router.get("/oidc/callback", name="oidc_callback")
async def oidc_callback(
    request: Request,
    code: str = Query(...),
    state: str = Query(...),
) -> RedirectResponse:
    config: InstanceConfig = request.app.state.config
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    provider = request.app.state.auth_provider

    if not isinstance(provider, OIDCAuthProvider):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="OIDC authentication is not enabled on this instance",
        )

    try:
        claims = await provider.exchange_code(code=code, state=state)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"OIDC callback exchange failed: {exc}",
        ) from exc

    sub = str(claims.get("sub") or "")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OIDC provider response missing required 'sub' claim",
        )

    issuer = (config.auth_oidc_issuer_url or "").rstrip("/")
    external_subject = f"{issuer}|{sub}"
    username = str(claims.get("preferred_username") or claims.get("email") or sub)
    raw_groups = claims.get(config.auth_oidc_group_claim, [])
    groups = [str(g) for g in raw_groups] if isinstance(raw_groups, list) else [str(raw_groups)]

    role, allowed = map_groups_to_role(config, groups)
    async with db.session() as session:
        user = await auth_service.upsert_oidc_user(
            session,
            external_subject=external_subject,
            username=username,
            role=role,
            allowed_media_types=None if role == "admin" else list(allowed),
        )
        token = await auth_service.create_session(session, user.user_id)

    redirect_target = f"{config.base_url}/" if config.base_url else "/"
    redirect = RedirectResponse(url=redirect_target, status_code=status.HTTP_302_FOUND)
    _set_session_cookie(redirect, config, token)
    return redirect


@router.get("/users", response_model=list[UserSummaryResponse])
async def list_users(
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> list[UserSummaryResponse]:
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    async with db.session() as session:
        items = await auth_service.list_users_with_roles(session)
    return [
        UserSummaryResponse(
            user_id=user.user_id,
            username=user.username,
            auth_source=user.auth_source,
            is_active=user.is_active,
            role=role,
            allowed_media_types=list(allowed),
            created_at=user.created_at,
        )
        for user, role, allowed in items
    ]


@router.post(
    "/users",
    response_model=UserSummaryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_user(
    body: UserCreateRequest,
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> UserSummaryResponse:
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    async with db.session() as session:
        try:
            user = await auth_service.create_user(
                session,
                username=body.username,
                password=body.password,
                role=body.role,
                allowed_media_types=body.allowed_media_types,
            )
        except UserAlreadyExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        principal = await auth_service.build_principal_for_user(session, user)
    return UserSummaryResponse(
        user_id=user.user_id,
        username=user.username,
        auth_source=user.auth_source,
        is_active=user.is_active,
        role=body.role,
        allowed_media_types=list(principal.allowed_media_types),
        created_at=user.created_at,
    )


@router.get("/api-keys", response_model=list[ApiKeySummaryResponse])
async def list_api_keys(
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> list[ApiKeySummaryResponse]:
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    async with db.session() as session:
        items = await auth_service.list_api_keys_with_roles(session)
    return [
        ApiKeySummaryResponse(
            key_id=k.key_id,
            label=k.label,
            key_prefix=k.key_prefix,
            is_revoked=k.is_revoked,
            role=role,
            allowed_media_types=list(allowed),
            created_at=k.created_at,
            last_used_at=k.last_used_at,
            revoked_at=k.revoked_at,
        )
        for k, role, allowed in items
    ]


@router.post(
    "/api-keys",
    response_model=ApiKeyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_api_key(
    body: ApiKeyCreateRequest,
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> ApiKeyCreatedResponse:
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    async with db.session() as session:
        key, raw_key = await auth_service.create_api_key(
            session,
            label=body.label,
            role=body.role,
            allowed_media_types=body.allowed_media_types,
        )
    return ApiKeyCreatedResponse(
        key_id=key.key_id,
        label=key.label,
        key_prefix=key.key_prefix,
        raw_key=raw_key,
        created_at=key.created_at,
    )


@router.post("/api-keys/{key_id}/rotate", response_model=ApiKeyCreatedResponse)
async def rotate_api_key(
    key_id: str,
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> ApiKeyCreatedResponse:
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    async with db.session() as session:
        rotated = await auth_service.rotate_api_key(session, key_id)
    if rotated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="API key not found or already revoked",
        )
    key, raw_key = rotated
    return ApiKeyCreatedResponse(
        key_id=key.key_id,
        label=key.label,
        key_prefix=key.key_prefix,
        raw_key=raw_key,
        created_at=key.created_at,
    )


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    key_id: str,
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> Response:
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    async with db.session() as session:
        revoked = await auth_service.revoke_api_key(session, key_id)
    if not revoked:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
