from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from media_harvester.core.api.schemas import (
    BlocklistEntryResponse,
    DelayProfileResponse,
    DelayProfileUpsertRequest,
    DownloadHistoryEventResponse,
    GrabReleaseRequest,
    MediaSearchRequest,
    MediaSearchResponse,
    MediaStatusResponse,
    QueueSyncResultResponse,
    TrackedDownloadResponse,
)
from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import require_media_access
from media_harvester.core.config import MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.downloads.models import (
    DownloadBlocklistedError,
    DownloadClientUnavailableError,
)
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.health.contracts import HealthCheck
from media_harvester.core.indexers.models import (
    DescriptorValidationError,
    IndexerQuotaExceededError,
)
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.logging import redact_string
from media_harvester.core.modules.contracts import MediaModuleDescriptor
from media_harvester.core.plugins.contracts import ReleaseCandidate, SearchQuery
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

        @router.post(
            "/grab",
            response_model=TrackedDownloadResponse,
            status_code=status.HTTP_201_CREATED,
        )
        async def grab_media_release(
            body: GrabReleaseRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> TrackedDownloadResponse:
            download_service: DownloadOrchestrationService = request.app.state.download_service
            transport = getattr(request.app.state, "plugin_http_transport", None)
            candidate = ReleaseCandidate(
                indexer_id=body.indexer_id,
                guid=body.guid,
                title=body.title,
                protocol=body.protocol,
                download_url=body.download_url,
                magnet_uri=body.magnet_uri,
                info_hash=body.info_hash,
                size_bytes=body.size_bytes,
                seed_ratio=body.seed_ratio,
                seed_time_minutes=body.seed_time_minutes,
            )
            try:
                tracked = await download_service.grab_release(
                    desc.media_type,
                    candidate,
                    media_item_id=body.media_item_id,
                    is_interactive=body.is_interactive,
                    is_highest_quality=body.is_highest_quality,
                    custom_format_score=body.custom_format_score,
                    tags=body.tags,
                    force_bypass_blocklist=body.force_bypass_blocklist,
                    transport=transport,
                )
            except DownloadBlocklistedError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=str(exc)
                ) from exc
            except (
                DownloadClientUnavailableError,
                DescriptorValidationError,
                IndexerQuotaExceededError,
            ) as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY, detail=redact_string(str(exc))
                ) from exc
            return TrackedDownloadResponse.model_validate(tracked.model_dump())

        @router.get("/queue", response_model=list[TrackedDownloadResponse])
        async def list_media_queue(
            request: Request,
            include_finished: bool = Query(default=False),
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[TrackedDownloadResponse]:
            db: DatabaseManager = request.app.state.db
            download_service: DownloadOrchestrationService = request.app.state.download_service
            async with db.session() as session:
                items = await download_service.list_queue(
                    session, desc.media_type, include_finished=include_finished
                )
            return [TrackedDownloadResponse.model_validate(i.model_dump()) for i in items]

        @router.post("/queue/sync", response_model=QueueSyncResultResponse)
        async def sync_media_queue(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> QueueSyncResultResponse:
            download_service: DownloadOrchestrationService = request.app.state.download_service
            transport = getattr(request.app.state, "plugin_http_transport", None)
            summary = await download_service.sync_queue(
                desc.media_type, force=True, transport=transport
            )
            return QueueSyncResultResponse.model_validate(summary.model_dump())

        @router.delete("/queue/{download_id}", status_code=status.HTTP_204_NO_CONTENT)
        async def remove_media_queue_item(
            download_id: str,
            request: Request,
            remove_from_client: bool = Query(default=True),
            delete_files: bool = Query(default=False),
            blocklist: bool = Query(default=False),
            search_for_replacement: bool = Query(default=False),
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> Response:
            download_service: DownloadOrchestrationService = request.app.state.download_service
            transport = getattr(request.app.state, "plugin_http_transport", None)
            removed = await download_service.remove_queue_item(
                desc.media_type,
                download_id,
                remove_from_client=remove_from_client,
                delete_files=delete_files,
                blocklist=blocklist,
                search_for_replacement=search_for_replacement,
                transport=transport,
            )
            if not removed:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Queued download not found"
                )
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        @router.get("/blocklist", response_model=list[BlocklistEntryResponse])
        async def list_media_blocklist(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[BlocklistEntryResponse]:
            db: DatabaseManager = request.app.state.db
            download_service: DownloadOrchestrationService = request.app.state.download_service
            async with db.session() as session:
                entries = await download_service.blocklist_service.list_entries(
                    session, desc.media_type
                )
            return [BlocklistEntryResponse.model_validate(e.model_dump()) for e in entries]

        @router.delete("/blocklist/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
        async def delete_media_blocklist_entry(
            entry_id: str,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> Response:
            db: DatabaseManager = request.app.state.db
            download_service: DownloadOrchestrationService = request.app.state.download_service
            async with db.session() as session:
                deleted = await download_service.blocklist_service.delete_entry(
                    session, desc.media_type, entry_id
                )
            if not deleted:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Blocklist entry not found"
                )
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        @router.get("/delay-profiles", response_model=list[DelayProfileResponse])
        async def list_media_delay_profiles(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[DelayProfileResponse]:
            db: DatabaseManager = request.app.state.db
            download_service: DownloadOrchestrationService = request.app.state.download_service
            async with db.session() as session:
                profiles = await download_service.delay_service.list_profiles(
                    session, desc.media_type
                )
            return [DelayProfileResponse.model_validate(p.model_dump()) for p in profiles]

        @router.post(
            "/delay-profiles",
            response_model=DelayProfileResponse,
            status_code=status.HTTP_201_CREATED,
        )
        async def create_media_delay_profile(
            body: DelayProfileUpsertRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> DelayProfileResponse:
            db: DatabaseManager = request.app.state.db
            download_service: DownloadOrchestrationService = request.app.state.download_service
            async with db.session() as session:
                created = await download_service.delay_service.create_profile(
                    session,
                    desc.media_type,
                    name=body.name,
                    order_index=body.order_index,
                    preferred_protocol=body.preferred_protocol,
                    usenet_delay_minutes=body.usenet_delay_minutes,
                    torrent_delay_minutes=body.torrent_delay_minutes,
                    bypass_if_highest_quality=body.bypass_if_highest_quality,
                    bypass_if_above_custom_format_score=body.bypass_if_above_custom_format_score,
                    tags=body.tags,
                    enabled=body.enabled,
                )
            return DelayProfileResponse.model_validate(created.model_dump())

        @router.put("/delay-profiles/{profile_id}", response_model=DelayProfileResponse)
        async def update_media_delay_profile(
            profile_id: str,
            body: DelayProfileUpsertRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> DelayProfileResponse:
            db: DatabaseManager = request.app.state.db
            download_service: DownloadOrchestrationService = request.app.state.download_service
            async with db.session() as session:
                updated = await download_service.delay_service.update_profile(
                    session,
                    desc.media_type,
                    profile_id,
                    name=body.name,
                    order_index=body.order_index,
                    preferred_protocol=body.preferred_protocol,
                    usenet_delay_minutes=body.usenet_delay_minutes,
                    torrent_delay_minutes=body.torrent_delay_minutes,
                    bypass_if_highest_quality=body.bypass_if_highest_quality,
                    bypass_if_above_custom_format_score=body.bypass_if_above_custom_format_score,
                    tags=body.tags,
                    enabled=body.enabled,
                )
            if updated is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Delay profile not found"
                )
            return DelayProfileResponse.model_validate(updated.model_dump())

        @router.delete("/delay-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
        async def delete_media_delay_profile(
            profile_id: str,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> Response:
            db: DatabaseManager = request.app.state.db
            download_service: DownloadOrchestrationService = request.app.state.download_service
            async with db.session() as session:
                deleted = await download_service.delay_service.delete_profile(
                    session, desc.media_type, profile_id
                )
            if not deleted:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Delay profile not found"
                )
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        @router.get("/download-history", response_model=list[DownloadHistoryEventResponse])
        async def list_media_download_history(
            request: Request,
            limit: int = Query(default=100, ge=1, le=500),
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[DownloadHistoryEventResponse]:
            db: DatabaseManager = request.app.state.db
            download_service: DownloadOrchestrationService = request.app.state.download_service
            async with db.session() as session:
                events = await download_service.list_history(session, desc.media_type, limit=limit)
            return [DownloadHistoryEventResponse.model_validate(e.model_dump()) for e in events]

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
