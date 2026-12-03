from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse

from media_harvester.core.api.schemas import (
    ConnectionTestResponse,
    FieldValidationErrorResponse,
    PluginDescriptorResponse,
    PluginDraftTestRequest,
    PluginHealthStateResponse,
    PluginInstanceCreateRequest,
    PluginInstanceResponse,
    PluginInstanceUpdateRequest,
    PluginSchemaResponse,
)
from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import get_current_principal
from media_harvester.core.config import MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.plugins.contracts import PluginCategory
from media_harvester.core.plugins.guard import PluginExecutionGuard
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.service import (
    ManagedResourceConflictError,
    PluginConfigValidationError,
    PluginInstanceDTO,
    PluginInstanceService,
    PluginNotFoundError,
)

router = APIRouter(prefix="/plugins", tags=["plugins"])


def _instance_to_response(dto: PluginInstanceDTO) -> PluginInstanceResponse:
    return PluginInstanceResponse(
        instance_id=dto.instance_id,
        plugin_id=dto.plugin_id,
        category=dto.category,
        display_name=dto.display_name,
        enabled=dto.enabled,
        priority=dto.priority,
        media_types=dto.media_types,
        tags=dto.tags,
        settings=dto.settings,
        secret_fields_set=dto.secret_fields_set,
        execution_policy=dto.execution_policy,
        status=dto.status,
        health=PluginHealthStateResponse(**dto.health.model_dump()),
        managed_by=dto.managed_by,
        sync_id=dto.sync_id,
        locked_fields=list(dto.locked_fields),
        created_at=dto.created_at,
        updated_at=dto.updated_at,
    )


def _validation_error_response(exc: PluginConfigValidationError) -> JSONResponse:
    body = FieldValidationErrorResponse(
        detail=str(exc),
        code="PLUGIN_VALIDATION_ERROR",
        field_errors=exc.field_errors,
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=body.model_dump(mode="json"),
    )


@router.get("", response_model=list[PluginDescriptorResponse])
async def list_plugins(
    request: Request,
    category: PluginCategory | None = Query(default=None),
    include_failed: bool = Query(default=True),
    _principal: Principal = Depends(get_current_principal),
) -> list[PluginDescriptorResponse]:
    registry: PluginRegistry = request.app.state.plugin_registry
    descriptors = registry.list_descriptors(category=category, include_failed=include_failed)
    return [PluginDescriptorResponse(**d.model_dump()) for d in descriptors]


@router.get("/instances", response_model=list[PluginInstanceResponse])
async def list_plugin_instances(
    request: Request,
    category: PluginCategory | None = Query(default=None),
    media_type: MediaType | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
) -> list[PluginInstanceResponse]:
    db: DatabaseManager = request.app.state.db
    service: PluginInstanceService = request.app.state.plugin_service
    async with db.session() as session:
        items = await service.list_instances(
            session,
            category=category,
            media_type=media_type,
            principal=principal,
        )
    return [_instance_to_response(item) for item in items]


@router.post(
    "/instances",
    response_model=PluginInstanceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_plugin_instance(
    body: PluginInstanceCreateRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> Response:
    db: DatabaseManager = request.app.state.db
    service: PluginInstanceService = request.app.state.plugin_service

    if not service.rbac.can_mutate_instance(principal, body.media_types):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to create a plugin instance with this media scope",
        )

    async with db.session() as session:
        try:
            created = await service.create_instance(
                session,
                plugin_id=body.plugin_id,
                display_name=body.display_name,
                settings=body.settings,
                enabled=body.enabled,
                priority=body.priority,
                media_types=body.media_types,
                tags=body.tags,
                execution_policy=body.execution_policy,
            )
        except ManagedResourceConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"message": str(exc), "locked_fields": exc.locked_fields},
            ) from exc
        except PluginNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except PluginConfigValidationError as exc:
            return _validation_error_response(exc)

    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content=_instance_to_response(created).model_dump(mode="json"),
    )


@router.get("/instances/{instance_id}", response_model=PluginInstanceResponse)
async def get_plugin_instance(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> PluginInstanceResponse:
    db: DatabaseManager = request.app.state.db
    service: PluginInstanceService = request.app.state.plugin_service
    async with db.session() as session:
        item = await service.get_instance(session, instance_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Plugin instance not found"
        )
    if not service.rbac.can_view_instance(principal, item.media_types):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return _instance_to_response(item)


@router.put("/instances/{instance_id}", response_model=PluginInstanceResponse)
async def update_plugin_instance(
    instance_id: str,
    body: PluginInstanceUpdateRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> Response:
    db: DatabaseManager = request.app.state.db
    service: PluginInstanceService = request.app.state.plugin_service

    async with db.session() as session:
        existing = await service.get_instance(session, instance_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Plugin instance not found"
            )
        if not service.rbac.can_mutate_instance(principal, existing.media_types):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions to modify this plugin instance",
            )
        if body.media_types is not None and not service.rbac.can_mutate_instance(
            principal, body.media_types
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions to assign requested media scope",
            )

        update_policy = "execution_policy" in body.model_fields_set
        try:
            updated = await service.update_instance(
                session,
                instance_id,
                display_name=body.display_name,
                enabled=body.enabled,
                priority=body.priority,
                media_types=body.media_types,
                tags=body.tags,
                settings=body.settings,
                execution_policy=body.execution_policy,
                update_execution_policy=update_policy,
            )
        except ManagedResourceConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"message": str(exc), "locked_fields": exc.locked_fields},
            ) from exc
        except PluginNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except PluginConfigValidationError as exc:
            return _validation_error_response(exc)

    assert updated is not None
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=_instance_to_response(updated).model_dump(mode="json"),
    )


@router.delete("/instances/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_plugin_instance(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> Response:
    db: DatabaseManager = request.app.state.db
    service: PluginInstanceService = request.app.state.plugin_service
    async with db.session() as session:
        existing = await service.get_instance(session, instance_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Plugin instance not found"
            )
        if not service.rbac.can_mutate_instance(principal, existing.media_types):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions to delete this plugin instance",
            )
        try:
            await service.delete_instance(session, instance_id)
        except ManagedResourceConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/instances/{instance_id}/test", response_model=ConnectionTestResponse)
async def test_saved_plugin_instance(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> ConnectionTestResponse:
    db: DatabaseManager = request.app.state.db
    service: PluginInstanceService = request.app.state.plugin_service
    transport = getattr(request.app.state, "plugin_http_transport", None)

    async with db.session() as session:
        existing = await service.get_instance(session, instance_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Plugin instance not found"
            )
        if not service.rbac.can_mutate_instance(principal, existing.media_types):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions to test this plugin instance",
            )
        try:
            result = await service.test_saved_instance(session, instance_id, transport=transport)
        except PluginNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ConnectionTestResponse(**result.model_dump())


@router.post(
    "/instances/{instance_id}/reset-circuit",
    response_model=PluginHealthStateResponse,
)
async def reset_plugin_circuit(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> PluginHealthStateResponse:
    db: DatabaseManager = request.app.state.db
    service: PluginInstanceService = request.app.state.plugin_service
    guard: PluginExecutionGuard = request.app.state.plugin_guard

    async with db.session() as session:
        existing = await service.get_instance(session, instance_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Plugin instance not found"
        )
    if not service.rbac.can_mutate_instance(principal, existing.media_types):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to reset this plugin circuit breaker",
        )
    media_type = existing.media_types[0] if len(existing.media_types) == 1 else "core"
    health = await guard.reset_circuit(instance_id, media_type=media_type)
    return PluginHealthStateResponse(**health.model_dump())


@router.get("/{plugin_id}/schema", response_model=PluginSchemaResponse)
async def get_plugin_schema(
    plugin_id: str,
    request: Request,
    _principal: Principal = Depends(get_current_principal),
) -> PluginSchemaResponse:
    registry: PluginRegistry = request.app.state.plugin_registry
    schema = registry.get_schema(plugin_id)
    if schema is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin '{plugin_id}' not found or not available",
        )
    return PluginSchemaResponse(**schema.model_dump())


@router.post("/{plugin_id}/test", response_model=ConnectionTestResponse)
async def test_plugin_draft(
    plugin_id: str,
    body: PluginDraftTestRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> Response:
    db: DatabaseManager = request.app.state.db
    service: PluginInstanceService = request.app.state.plugin_service
    transport = getattr(request.app.state, "plugin_http_transport", None)

    async with db.session() as session:
        existing_media_types: list[MediaType] | None = None
        if body.instance_id is not None:
            existing = await service.get_instance(session, body.instance_id)
            if existing is None or existing.plugin_id != plugin_id:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Referenced plugin instance not found",
                )
            existing_media_types = existing.media_types

        if not service.rbac.can_test_draft(
            principal,
            draft_media_types=body.media_types,
            existing_media_types=existing_media_types,
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions to test plugin configuration in this scope",
            )

        try:
            result = await service.test_draft(
                session,
                plugin_id=plugin_id,
                settings=body.settings,
                existing_instance_id=body.instance_id,
                execution_policy=body.execution_policy,
                transport=transport,
            )
        except ManagedResourceConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"message": str(exc), "locked_fields": exc.locked_fields},
            ) from exc
        except PluginNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except PluginConfigValidationError as exc:
            return _validation_error_response(exc)

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=ConnectionTestResponse(**result.model_dump()).model_dump(mode="json"),
    )
