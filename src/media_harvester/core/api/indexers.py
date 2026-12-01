"""Versioned /api/v1/indexers management, testing & capability-refresh endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from media_harvester.core.api.schemas import (
    IndexerCapabilitiesResponse,
    IndexerSummaryResponse,
    IndexerTestResponse,
)
from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import get_current_principal
from media_harvester.core.config import MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.guard import PluginExecutionError
from media_harvester.core.plugins.http import PluginRateLimitError
from media_harvester.core.plugins.service import PluginInstanceService, PluginNotFoundError

router = APIRouter(prefix="/indexers", tags=["indexers"])


@router.get("", response_model=list[IndexerSummaryResponse])
async def list_indexers(
    request: Request,
    media_type: MediaType | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
) -> list[IndexerSummaryResponse]:
    db: DatabaseManager = request.app.state.db
    indexer_service: IndexerOrchestrationService = request.app.state.indexer_service
    async with db.session() as session:
        items = await indexer_service.list_indexer_summaries(
            session,
            media_type=media_type,
            principal=principal,
        )
    return [IndexerSummaryResponse.model_validate(item.model_dump()) for item in items]


@router.get("/{instance_id}", response_model=IndexerSummaryResponse)
async def get_indexer(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> IndexerSummaryResponse:
    db: DatabaseManager = request.app.state.db
    plugin_service: PluginInstanceService = request.app.state.plugin_service
    indexer_service: IndexerOrchestrationService = request.app.state.indexer_service
    async with db.session() as session:
        summary = await indexer_service.get_indexer_summary(session, instance_id)
    if summary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Indexer not found")
    if not plugin_service.rbac.can_view_instance(principal, summary.media_types):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return IndexerSummaryResponse.model_validate(summary.model_dump())


@router.post("/{instance_id}/test", response_model=IndexerTestResponse)
async def test_indexer(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> IndexerTestResponse:
    db: DatabaseManager = request.app.state.db
    plugin_service: PluginInstanceService = request.app.state.plugin_service
    indexer_service: IndexerOrchestrationService = request.app.state.indexer_service
    transport = getattr(request.app.state, "plugin_http_transport", None)

    async with db.session() as session:
        summary = await indexer_service.get_indexer_summary(session, instance_id)
    if summary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Indexer not found")
    if not plugin_service.rbac.can_mutate_instance(principal, summary.media_types):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to test this indexer",
        )

    try:
        result, caps = await indexer_service.test_and_refresh_capabilities(
            instance_id, transport=transport
        )
    except PluginNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return IndexerTestResponse(
        ok=result.ok,
        message=result.message,
        details=result.details,
        latency_ms=result.latency_ms,
        capabilities=(
            IndexerCapabilitiesResponse.model_validate(caps.model_dump())
            if caps is not None
            else None
        ),
    )


@router.post("/{instance_id}/refresh-capabilities", response_model=IndexerCapabilitiesResponse)
async def refresh_indexer_capabilities(
    instance_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> IndexerCapabilitiesResponse:
    db: DatabaseManager = request.app.state.db
    plugin_service: PluginInstanceService = request.app.state.plugin_service
    indexer_service: IndexerOrchestrationService = request.app.state.indexer_service
    transport = getattr(request.app.state, "plugin_http_transport", None)

    async with db.session() as session:
        summary = await indexer_service.get_indexer_summary(session, instance_id)
    if summary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Indexer not found")
    if not plugin_service.rbac.can_mutate_instance(principal, summary.media_types):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to refresh capabilities for this indexer",
        )

    try:
        caps = await indexer_service.refresh_capabilities(instance_id, transport=transport)
    except PluginNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (PluginExecutionError, PluginRateLimitError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=redact_string(str(exc)),
        ) from exc

    return IndexerCapabilitiesResponse.model_validate(caps.model_dump())
