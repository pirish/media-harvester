"""Versioned /api/v1/download-clients & /api/v1/remote-path-mappings endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from media_harvester.core.api.schemas import (
    DownloadClientSummaryResponse,
    DownloadClientTestResponse,
    RemotePathMappingCreateRequest,
    RemotePathMappingResponse,
)
from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import get_current_principal, require_admin
from media_harvester.core.config import MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.guard import PluginExecutionError
from media_harvester.core.plugins.service import (
    ManagedResourceConflictError,
    PluginInstanceService,
    PluginNotFoundError,
)

clients_router = APIRouter(prefix="/download-clients", tags=["download-clients"])
mappings_router = APIRouter(prefix="/remote-path-mappings", tags=["remote-path-mappings"])


@clients_router.get("", response_model=list[DownloadClientSummaryResponse])
async def list_download_clients(
    request: Request,
    media_type: MediaType | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
) -> list[DownloadClientSummaryResponse]:
    db: DatabaseManager = request.app.state.db
    service: DownloadOrchestrationService = request.app.state.download_service
    async with db.session() as session:
        items = await service.list_clients(session, media_type=media_type, principal=principal)
    return [DownloadClientSummaryResponse.model_validate(i.model_dump()) for i in items]


@clients_router.get("/{instance_id}", response_model=DownloadClientSummaryResponse)
async def get_download_client(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> DownloadClientSummaryResponse:
    db: DatabaseManager = request.app.state.db
    plugin_service: PluginInstanceService = request.app.state.plugin_service
    service: DownloadOrchestrationService = request.app.state.download_service
    async with db.session() as session:
        summary = await service.get_client_summary(session, instance_id)
    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Download client not found"
        )
    if not plugin_service.rbac.can_view_instance(principal, summary.media_types):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return DownloadClientSummaryResponse.model_validate(summary.model_dump())


@clients_router.post("/{instance_id}/test", response_model=DownloadClientTestResponse)
async def test_download_client(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> DownloadClientTestResponse:
    db: DatabaseManager = request.app.state.db
    plugin_service: PluginInstanceService = request.app.state.plugin_service
    service: DownloadOrchestrationService = request.app.state.download_service
    transport = getattr(request.app.state, "plugin_http_transport", None)

    async with db.session() as session:
        summary = await service.get_client_summary(session, instance_id)
    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Download client not found"
        )
    if not plugin_service.rbac.can_mutate_instance(principal, summary.media_types):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to test this download client",
        )

    try:
        result, categories = await service.test_client(instance_id, transport=transport)
    except PluginNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return DownloadClientTestResponse(
        ok=result.ok,
        message=result.message,
        details=result.details,
        latency_ms=result.latency_ms,
        categories=categories,
    )


@clients_router.get("/{instance_id}/categories", response_model=list[str])
async def get_download_client_categories(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> list[str]:
    db: DatabaseManager = request.app.state.db
    plugin_service: PluginInstanceService = request.app.state.plugin_service
    service: DownloadOrchestrationService = request.app.state.download_service
    transport = getattr(request.app.state, "plugin_http_transport", None)

    async with db.session() as session:
        summary = await service.get_client_summary(session, instance_id)
    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Download client not found"
        )
    if not plugin_service.rbac.can_view_instance(principal, summary.media_types):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    try:
        return await service.get_client_categories(instance_id, transport=transport)
    except PluginNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PluginExecutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=redact_string(str(exc))
        ) from exc


@mappings_router.get("", response_model=list[RemotePathMappingResponse])
async def list_remote_path_mappings(
    request: Request,
    _principal: Principal = Depends(get_current_principal),
) -> list[RemotePathMappingResponse]:
    db: DatabaseManager = request.app.state.db
    service: DownloadOrchestrationService = request.app.state.download_service
    async with db.session() as session:
        items = await service.list_remote_path_mappings(session)
    return [RemotePathMappingResponse.model_validate(i.model_dump()) for i in items]


@mappings_router.post(
    "",
    response_model=RemotePathMappingResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_remote_path_mapping(
    body: RemotePathMappingCreateRequest,
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> RemotePathMappingResponse:
    db: DatabaseManager = request.app.state.db
    service: DownloadOrchestrationService = request.app.state.download_service
    async with db.session() as session:
        created = await service.create_remote_path_mapping(
            session,
            host=body.host,
            remote_path=body.remote_path,
            local_path=body.local_path,
        )
    return RemotePathMappingResponse.model_validate(created.model_dump())


@mappings_router.delete("/{mapping_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_remote_path_mapping(
    mapping_id: str,
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> Response:
    db: DatabaseManager = request.app.state.db
    service: DownloadOrchestrationService = request.app.state.download_service
    async with db.session() as session:
        try:
            deleted = await service.delete_remote_path_mapping(session, mapping_id)
        except ManagedResourceConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Remote path mapping not found"
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
