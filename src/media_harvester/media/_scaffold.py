from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from fastapi import APIRouter, Depends, Request

from media_harvester.core.api.schemas import (
    MediaSearchRequest,
    MediaSearchResponse,
    MediaStatusResponse,
)
from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import require_media_access
from media_harvester.core.config import MediaType
from media_harvester.core.health.contracts import HealthCheck
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.modules.contracts import MediaModuleDescriptor
from media_harvester.core.plugins.contracts import SearchQuery
from media_harvester.core.tasks.contracts import ScheduledTaskDefinition


class FoundationalMediaModule:
    """Foundational MediaModule implementation for Feature 001 isolation and routing checks."""

    def __init__(
        self,
        *,
        media_type: MediaType,
        display_name: str,
        icon: str,
        accent_color: str,
        accent_name: str,
    ) -> None:
        self._descriptor = MediaModuleDescriptor(
            media_type=media_type,
            display_name=display_name,
            icon=icon,
            accent_color=accent_color,
            accent_name=accent_name,
            route_prefix=f"/api/v1/{media_type}",
            settings_scope=f"media:{media_type}",
            workspace_path=f"/{media_type}",
        )

    @property
    def descriptor(self) -> MediaModuleDescriptor:
        return self._descriptor

    def build_router(self) -> APIRouter:
        desc = self._descriptor
        router = APIRouter(tags=[f"media:{desc.media_type}"])

        @router.get("/status", response_model=MediaStatusResponse)
        async def get_domain_status(
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> MediaStatusResponse:
            return MediaStatusResponse(
                media_type=desc.media_type,
                display_name=desc.display_name,
                accent_color=desc.accent_color,
                accent_name=desc.accent_name,
                settings_scope=desc.settings_scope,
            )

        @router.post("/ping", response_model=MediaStatusResponse)
        async def write_domain_ping(
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> MediaStatusResponse:
            """Write-scoped domain endpoint used to verify curator vs readonly RBAC enforcement."""
            return MediaStatusResponse(
                media_type=desc.media_type,
                display_name=desc.display_name,
                accent_color=desc.accent_color,
                accent_name=desc.accent_name,
                settings_scope=desc.settings_scope,
            )

        @router.post("/search", response_model=MediaSearchResponse)
        async def search_media_releases(
            body: MediaSearchRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> MediaSearchResponse:
            """Execute concurrent multi-indexer search strictly for this enabled media domain."""
            indexer_service: IndexerOrchestrationService = request.app.state.indexer_service
            transport = getattr(request.app.state, "plugin_http_transport", None)
            query = SearchQuery(
                media_type=desc.media_type,
                mode=body.mode,
                query_text=body.query_text,
                external_ids=body.external_ids,
                season=body.season,
                episode=body.episode,
                author=body.author,
                artist=body.artist,
                album=body.album,
                title=body.title,
                year=body.year,
                categories=body.categories,
                bypass_cache=body.bypass_cache,
                limit=body.limit,
            )
            result = await indexer_service.search(
                desc.media_type,
                query,
                mode=body.mode,
                transport=transport,
            )
            return MediaSearchResponse.model_validate(result.model_dump())

        return router

    def get_scheduled_tasks(self) -> Sequence[ScheduledTaskDefinition]:
        desc = self._descriptor

        async def _domain_health_ping() -> None:
            return None

        return (
            ScheduledTaskDefinition(
                task_key=f"{desc.media_type}.health_ping",
                display_name=f"{desc.display_name} Domain Health Ping",
                handler=_domain_health_ping,
                media_type=desc.media_type,
                interval_seconds=3600,
                singleton=True,
                enabled=True,
                max_attempts=3,
            ),
        )

    def get_health_checks(self) -> Sequence[HealthCheck]:
        return ()

    def get_migrations_path(self) -> Path | None:
        return None
