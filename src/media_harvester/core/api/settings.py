from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from media_harvester.core.api.schemas import (
    ScopedSettingItemResponse,
    ScopedSettingUpsertRequest,
)
from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import check_settings_access, get_current_principal
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.events import EventBus
from media_harvester.core.settings.service import (
    ScopedSettingService,
    ScopedSettingUpsertDTO,
    ScopeNotFoundError,
)

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/{scope}", response_model=list[ScopedSettingItemResponse])
async def list_scoped_settings(
    scope: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> list[ScopedSettingItemResponse]:
    service: ScopedSettingService = request.app.state.settings_service
    db: DatabaseManager = request.app.state.db

    # Validate scope existence BEFORE RBAC check so disabled domains return 404
    try:
        service.validate_active_scope(scope)
    except ScopeNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    check_settings_access(request, principal, scope, write=False)

    async with db.session() as session:
        items = await service.list_scope(session, scope)
    return [ScopedSettingItemResponse(**item.model_dump()) for item in items]


@router.put("/{scope}", response_model=list[ScopedSettingItemResponse])
async def upsert_scoped_settings(
    scope: str,
    body: list[ScopedSettingUpsertRequest],
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> list[ScopedSettingItemResponse]:
    service: ScopedSettingService = request.app.state.settings_service
    db: DatabaseManager = request.app.state.db
    event_bus: EventBus = request.app.state.event_bus

    try:
        service.validate_active_scope(scope)
    except ScopeNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    check_settings_access(request, principal, scope, write=True)

    updates = [
        ScopedSettingUpsertDTO(key=item.key, value=item.value, is_secret=item.is_secret)
        for item in body
    ]
    async with db.session() as session:
        items = await service.upsert_scope(session, scope, updates)

    media_type = scope[len("media:") :] if scope.startswith("media:") else "core"
    await event_bus.publish(
        "settings.updated",
        {"scope": scope, "keys": [item.key for item in body]},
        media_type=media_type,
    )
    return [ScopedSettingItemResponse(**item.model_dump()) for item in items]
