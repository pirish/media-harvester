from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import IntegrityError

from media_harvester.core.api.schemas import (
    BlocklistEntryResponse,
    CustomFormatResponse,
    CustomFormatUpsertRequest,
    DecisionEvaluateRequest,
    DecisionEvaluateResponse,
    DecisionResultSchema,
    DelayProfileResponse,
    DelayProfileUpsertRequest,
    DownloadHistoryEventResponse,
    EvaluatedCandidateResponse,
    GrabReleaseRequest,
    ImportResultResponse,
    ImportSettingsResponse,
    ImportSettingsUpdateRequest,
    LibraryRenameExecuteRequest,
    LibraryRenamePreviewItemResponse,
    LibraryRenamePreviewRequest,
    LibraryRenameResultResponse,
    ManualImportCandidateResponse,
    ManualImportExecuteRequest,
    ManualImportScanRequest,
    MediaHistoryEventResponse,
    MediaSearchRequest,
    MediaSearchResponse,
    MediaStatusResponse,
    NamingConfigResponse,
    NamingConfigUpdateRequest,
    NamingPreviewRequest,
    NamingPreviewResponse,
    QualityDefinitionResponse,
    QualityDefinitionUpdateRequest,
    QualityProfileResponse,
    QualityProfileUpsertRequest,
    QueueSyncResultResponse,
    ReleaseCandidateResponse,
    ReleaseProfileResponse,
    ReleaseProfileUpsertRequest,
    TrackedDownloadResponse,
)
from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import require_admin, require_media_access
from media_harvester.core.config import MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.decisions.models import (
    CustomFormatConditionDTO,
    DecisionContext,
    PreferredTermDTO,
    QualityProfileItemDTO,
)
from media_harvester.core.decisions.parser import BaselineMediaParser, MediaParser
from media_harvester.core.decisions.service import DecisionProfileService
from media_harvester.core.downloads.models import (
    DownloadBlocklistedError,
    DownloadClientUnavailableError,
)
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.health.contracts import HealthCheck
from media_harvester.core.importing.models import (
    ImportBlockedError,
    ManualImportExecuteItemDTO,
)
from media_harvester.core.importing.service import ImportPipelineService
from media_harvester.core.importing.strategy import BaselineImportStrategy, ImportStrategy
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
            response_model = MediaSearchResponse.model_validate(result.model_dump())
            if body.evaluate and result.candidates:
                decision_service: DecisionProfileService = request.app.state.decision_service
                ctx = DecisionContext(
                    media_type=desc.media_type,
                    expected_title=body.title or (body.query_text or None),
                    expected_year=body.year,
                    expected_external_ids=body.external_ids,
                    existing_quality_id=body.existing_quality_id,
                    existing_custom_format_score=body.existing_custom_format_score,
                    duration_minutes=body.duration_minutes,
                    tags=body.tags,
                )
                try:
                    _, ranked, _ = await decision_service.evaluate_candidates(
                        desc.media_type,
                        result.candidates,
                        quality_profile_id=body.quality_profile_id,
                        context=ctx,
                    )
                except KeyError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
                    ) from exc
                if body.sort_by_decision:
                    enriched: list[ReleaseCandidateResponse] = []
                    for ev in ranked:
                        c_resp = ReleaseCandidateResponse.model_validate(ev.candidate.model_dump())
                        c_resp.decision = DecisionResultSchema.model_validate(
                            ev.decision.model_dump()
                        )
                        enriched.append(c_resp)
                    response_model.candidates = enriched
                else:
                    dec_by_key = {
                        (
                            ev.candidate.indexer_id,
                            ev.candidate.guid,
                        ): DecisionResultSchema.model_validate(ev.decision.model_dump())
                        for ev in ranked
                    }
                    for cand_resp in response_model.candidates:
                        cand_resp.decision = dec_by_key.get((cand_resp.indexer_id, cand_resp.guid))
            return response_model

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
            # Record immutable `grabbed` event in per-media Media History (FR-011)
            import_service: ImportPipelineService = request.app.state.import_service
            db: DatabaseManager = request.app.state.db
            parsed_grab = import_service.get_parser(desc.media_type).parse_release(body.title)
            async with db.session() as session:
                await import_service.record_history_event(
                    session,
                    media_type=desc.media_type,
                    event_type="grabbed",
                    release_title=body.title,
                    media_item_id=body.media_item_id,
                    quality_id=parsed_grab.quality_id,
                    indexer_id=body.indexer_id or None,
                    download_client_id=tracked.client_instance_id,
                    details={
                        "download_id": tracked.download_id,
                        "protocol": body.protocol,
                        "is_interactive": body.is_interactive,
                        "force_bypass_blocklist": body.force_bypass_blocklist,
                    },
                )
                await session.commit()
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

        # --- Feature 005: Decision Engine, Quality Profiles & File Import Pipeline ---

        @router.post("/decisions/evaluate", response_model=DecisionEvaluateResponse)
        async def evaluate_media_decisions(
            body: DecisionEvaluateRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> DecisionEvaluateResponse:
            decision_service: DecisionProfileService = request.app.state.decision_service
            candidates = [
                ReleaseCandidate.model_validate(c.model_dump()) for c in body.candidates
            ]
            ctx = DecisionContext(
                media_type=desc.media_type,
                expected_title=body.expected_title,
                expected_year=body.expected_year,
                existing_quality_id=body.existing_quality_id,
                existing_custom_format_score=body.existing_custom_format_score,
                duration_minutes=body.duration_minutes,
                tags=body.tags,
                max_usenet_age_days=body.max_usenet_age_days,
                enforce_client_availability=body.enforce_client_availability,
            )
            try:
                profile, ranked, elapsed_ms = await decision_service.evaluate_candidates(
                    desc.media_type,
                    candidates,
                    quality_profile_id=body.quality_profile_id,
                    context=ctx,
                )
            except KeyError as exc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
                ) from exc

            out_results: list[EvaluatedCandidateResponse] = []
            approved_count = 0
            for ev in ranked:
                if ev.decision.approved:
                    approved_count += 1
                c_resp = ReleaseCandidateResponse.model_validate(ev.candidate.model_dump())
                d_resp = DecisionResultSchema.model_validate(ev.decision.model_dump())
                c_resp.decision = d_resp
                out_results.append(EvaluatedCandidateResponse(candidate=c_resp, decision=d_resp))

            return DecisionEvaluateResponse(
                media_type=desc.media_type,
                quality_profile_id=profile.profile_id,
                quality_profile_name=profile.name,
                results=out_results,
                approved_count=approved_count,
                rejected_count=len(out_results) - approved_count,
                elapsed_ms=elapsed_ms,
            )

        @router.get("/quality-definitions", response_model=list[QualityDefinitionResponse])
        async def list_media_quality_definitions(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[QualityDefinitionResponse]:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            async with db.session() as session:
                items = await decision_service.list_quality_definitions(session, desc.media_type)
            return [QualityDefinitionResponse.model_validate(i.model_dump()) for i in items]

        @router.put(
            "/quality-definitions/{quality_id}",
            response_model=QualityDefinitionResponse,
        )
        async def update_media_quality_definition(
            quality_id: str,
            body: QualityDefinitionUpdateRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> QualityDefinitionResponse:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            try:
                async with db.session() as session:
                    updated = await decision_service.update_quality_definition(
                        session,
                        desc.media_type,
                        quality_id,
                        title=body.title,
                        sizing_mode=body.sizing_mode,
                        fallback_runtime_minutes=body.fallback_runtime_minutes,
                        min_size=body.min_size,
                        preferred_size=body.preferred_size,
                        max_size=body.max_size,
                    )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
                ) from exc
            if updated is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Quality definition not found"
                )
            return QualityDefinitionResponse.model_validate(updated.model_dump())

        @router.get("/quality-profiles", response_model=list[QualityProfileResponse])
        async def list_media_quality_profiles(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[QualityProfileResponse]:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            async with db.session() as session:
                items = await decision_service.list_quality_profiles(session, desc.media_type)
            return [QualityProfileResponse.model_validate(i.model_dump()) for i in items]

        @router.post(
            "/quality-profiles",
            response_model=QualityProfileResponse,
            status_code=status.HTTP_201_CREATED,
        )
        async def create_media_quality_profile(
            body: QualityProfileUpsertRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> QualityProfileResponse:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            try:
                async with db.session() as session:
                    created = await decision_service.create_quality_profile(
                        session,
                        desc.media_type,
                        name=body.name,
                        is_default=body.is_default,
                        upgrade_allowed=body.upgrade_allowed,
                        cutoff_quality_id=body.cutoff_quality_id,
                        min_custom_format_score=body.min_custom_format_score,
                        upgrade_until_custom_format_score=body.upgrade_until_custom_format_score,
                        min_upgrade_format_score=body.min_upgrade_format_score,
                        preferred_protocol=body.preferred_protocol,
                        items=[
                            QualityProfileItemDTO.model_validate(i.model_dump())
                            for i in body.items
                        ],
                        format_scores=body.format_scores,
                    )
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Quality profile '{body.name}' already exists for {desc.media_type}.",
                ) from exc
            return QualityProfileResponse.model_validate(created.model_dump())

        @router.put("/quality-profiles/{profile_id}", response_model=QualityProfileResponse)
        async def update_media_quality_profile(
            profile_id: str,
            body: QualityProfileUpsertRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> QualityProfileResponse:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            try:
                async with db.session() as session:
                    updated = await decision_service.update_quality_profile(
                        session,
                        desc.media_type,
                        profile_id,
                        name=body.name,
                        is_default=body.is_default,
                        upgrade_allowed=body.upgrade_allowed,
                        cutoff_quality_id=body.cutoff_quality_id,
                        min_custom_format_score=body.min_custom_format_score,
                        upgrade_until_custom_format_score=body.upgrade_until_custom_format_score,
                        min_upgrade_format_score=body.min_upgrade_format_score,
                        preferred_protocol=body.preferred_protocol,
                        items=[
                            QualityProfileItemDTO.model_validate(i.model_dump())
                            for i in body.items
                        ],
                        format_scores=body.format_scores,
                    )
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Quality profile '{body.name}' already exists for {desc.media_type}.",
                ) from exc
            if updated is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Quality profile not found"
                )
            return QualityProfileResponse.model_validate(updated.model_dump())

        @router.delete("/quality-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
        async def delete_media_quality_profile(
            profile_id: str,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> Response:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            try:
                async with db.session() as session:
                    deleted = await decision_service.delete_quality_profile(
                        session, desc.media_type, profile_id
                    )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
                ) from exc
            if not deleted:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Quality profile not found"
                )
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        @router.get("/custom-formats", response_model=list[CustomFormatResponse])
        async def list_media_custom_formats(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[CustomFormatResponse]:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            async with db.session() as session:
                items = await decision_service.list_custom_formats(session, desc.media_type)
            return [CustomFormatResponse.model_validate(i.model_dump()) for i in items]

        @router.post(
            "/custom-formats",
            response_model=CustomFormatResponse,
            status_code=status.HTTP_201_CREATED,
        )
        async def create_media_custom_format(
            body: CustomFormatUpsertRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> CustomFormatResponse:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            try:
                async with db.session() as session:
                    created = await decision_service.create_custom_format(
                        session,
                        desc.media_type,
                        name=body.name,
                        include_when_renaming=body.include_when_renaming,
                        conditions=[
                            CustomFormatConditionDTO.model_validate(c.model_dump())
                            for c in body.conditions
                        ],
                    )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
                ) from exc
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Custom format '{body.name}' already exists for {desc.media_type}.",
                ) from exc
            return CustomFormatResponse.model_validate(created.model_dump())

        @router.put("/custom-formats/{format_id}", response_model=CustomFormatResponse)
        async def update_media_custom_format(
            format_id: str,
            body: CustomFormatUpsertRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> CustomFormatResponse:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            try:
                async with db.session() as session:
                    updated = await decision_service.update_custom_format(
                        session,
                        desc.media_type,
                        format_id,
                        name=body.name,
                        include_when_renaming=body.include_when_renaming,
                        conditions=[
                            CustomFormatConditionDTO.model_validate(c.model_dump())
                            for c in body.conditions
                        ],
                    )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
                ) from exc
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Custom format '{body.name}' already exists for {desc.media_type}.",
                ) from exc
            if updated is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Custom format not found"
                )
            return CustomFormatResponse.model_validate(updated.model_dump())

        @router.delete("/custom-formats/{format_id}", status_code=status.HTTP_204_NO_CONTENT)
        async def delete_media_custom_format(
            format_id: str,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> Response:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            async with db.session() as session:
                deleted = await decision_service.delete_custom_format(
                    session, desc.media_type, format_id
                )
            if not deleted:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Custom format not found"
                )
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        @router.get("/release-profiles", response_model=list[ReleaseProfileResponse])
        async def list_media_release_profiles(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[ReleaseProfileResponse]:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            async with db.session() as session:
                items = await decision_service.list_release_profiles(session, desc.media_type)
            return [ReleaseProfileResponse.model_validate(i.model_dump()) for i in items]

        @router.post(
            "/release-profiles",
            response_model=ReleaseProfileResponse,
            status_code=status.HTTP_201_CREATED,
        )
        async def create_media_release_profile(
            body: ReleaseProfileUpsertRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> ReleaseProfileResponse:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            try:
                async with db.session() as session:
                    created = await decision_service.create_release_profile(
                        session,
                        desc.media_type,
                        name=body.name,
                        enabled=body.enabled,
                        must_contain=body.must_contain,
                        must_not_contain=body.must_not_contain,
                        preferred=[
                            PreferredTermDTO.model_validate(p.model_dump()) for p in body.preferred
                        ],
                        tags=body.tags,
                    )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
                ) from exc
            return ReleaseProfileResponse.model_validate(created.model_dump())

        @router.put("/release-profiles/{profile_id}", response_model=ReleaseProfileResponse)
        async def update_media_release_profile(
            profile_id: str,
            body: ReleaseProfileUpsertRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> ReleaseProfileResponse:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            try:
                async with db.session() as session:
                    updated = await decision_service.update_release_profile(
                        session,
                        desc.media_type,
                        profile_id,
                        name=body.name,
                        enabled=body.enabled,
                        must_contain=body.must_contain,
                        must_not_contain=body.must_not_contain,
                        preferred=[
                            PreferredTermDTO.model_validate(p.model_dump()) for p in body.preferred
                        ],
                        tags=body.tags,
                    )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
                ) from exc
            if updated is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Release profile not found"
                )
            return ReleaseProfileResponse.model_validate(updated.model_dump())

        @router.delete("/release-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
        async def delete_media_release_profile(
            profile_id: str,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> Response:
            db: DatabaseManager = request.app.state.db
            decision_service: DecisionProfileService = request.app.state.decision_service
            async with db.session() as session:
                deleted = await decision_service.delete_release_profile(
                    session, desc.media_type, profile_id
                )
            if not deleted:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Release profile not found"
                )
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        @router.get("/naming", response_model=NamingConfigResponse)
        async def get_media_naming_config(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> NamingConfigResponse:
            db: DatabaseManager = request.app.state.db
            import_service: ImportPipelineService = request.app.state.import_service
            async with db.session() as session:
                cfg = await import_service.get_naming_config(session, desc.media_type)
            return NamingConfigResponse.model_validate(cfg.model_dump())

        @router.put("/naming", response_model=NamingConfigResponse)
        async def update_media_naming_config(
            body: NamingConfigUpdateRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> NamingConfigResponse:
            db: DatabaseManager = request.app.state.db
            import_service: ImportPipelineService = request.app.state.import_service
            async with db.session() as session:
                cfg = await import_service.update_naming_config(
                    session,
                    desc.media_type,
                    rename_enabled=body.rename_enabled,
                    replace_illegal_characters=body.replace_illegal_characters,
                    colon_replacement=body.colon_replacement,
                    folder_format=body.folder_format,
                    file_format=body.file_format,
                )
            return NamingConfigResponse.model_validate(cfg.model_dump())

        @router.post("/naming/preview", response_model=NamingPreviewResponse)
        async def preview_media_naming(
            body: NamingPreviewRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> NamingPreviewResponse:
            db: DatabaseManager = request.app.state.db
            import_service: ImportPipelineService = request.app.state.import_service
            async with db.session() as session:
                preview = await import_service.preview_naming(
                    session,
                    desc.media_type,
                    title=body.title,
                    year=body.year,
                    quality_title=body.quality_title,
                    edition=body.edition,
                    release_group=body.release_group,
                    custom_formats=body.custom_formats,
                    extension=body.extension,
                    extra_tokens=body.extra_tokens,
                    folder_format_override=body.folder_format_override,
                    file_format_override=body.file_format_override,
                    colon_replacement_override=body.colon_replacement_override,
                )
            return NamingPreviewResponse.model_validate(preview.model_dump())

        @router.get("/import-settings", response_model=ImportSettingsResponse)
        async def get_media_import_settings(
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> ImportSettingsResponse:
            db: DatabaseManager = request.app.state.db
            import_service: ImportPipelineService = request.app.state.import_service
            async with db.session() as session:
                cfg = await import_service.get_import_settings(session, desc.media_type)
            return ImportSettingsResponse.model_validate(cfg.model_dump())

        @router.put("/import-settings", response_model=ImportSettingsResponse)
        async def update_media_import_settings(
            body: ImportSettingsUpdateRequest,
            request: Request,
            _admin: Principal = Depends(require_admin),
            _media_access: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> ImportSettingsResponse:
            """Admin-only write for filesystem-sensitive Import Settings (Clarification Q5)."""
            db: DatabaseManager = request.app.state.db
            import_service: ImportPipelineService = request.app.state.import_service
            async with db.session() as session:
                cfg = await import_service.update_import_settings(
                    session,
                    desc.media_type,
                    root_folder=body.root_folder,
                    use_hardlinks=body.use_hardlinks,
                    min_free_space_mb=body.min_free_space_mb,
                    recycle_bin_path=body.recycle_bin_path,
                    recycle_bin_cleanup_days=body.recycle_bin_cleanup_days,
                    file_permissions=body.file_permissions,
                    folder_permissions=body.folder_permissions,
                    allowed_extensions=body.allowed_extensions,
                    ignore_samples=body.ignore_samples,
                    execution_mode=body.execution_mode,
                    media_cron_options=body.media_cron_options,
                )
            return ImportSettingsResponse.model_validate(cfg.model_dump())

        @router.post("/manual-import/scan", response_model=list[ManualImportCandidateResponse])
        async def scan_media_manual_import(
            body: ManualImportScanRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[ManualImportCandidateResponse]:
            import_service: ImportPipelineService = request.app.state.import_service
            items = await import_service.scan_manual_import(desc.media_type, body.path)
            return [ManualImportCandidateResponse.model_validate(i.model_dump()) for i in items]

        @router.post("/manual-import", response_model=ImportResultResponse)
        async def execute_media_manual_import(
            body: ManualImportExecuteRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> ImportResultResponse:
            import_service: ImportPipelineService = request.app.state.import_service
            items = [
                ManualImportExecuteItemDTO.model_validate(i.model_dump()) for i in body.items
            ]
            try:
                res = await import_service.execute_manual_import(
                    desc.media_type,
                    items,
                    transfer_mode=body.transfer_mode,
                )
            except ImportBlockedError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=str(exc)
                ) from exc
            return ImportResultResponse.model_validate(res.model_dump())

        @router.post(
            "/library/rename/preview",
            response_model=list[LibraryRenamePreviewItemResponse],
        )
        async def preview_media_library_rename(
            request: Request,
            body: LibraryRenamePreviewRequest | None = None,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[LibraryRenamePreviewItemResponse]:
            db: DatabaseManager = request.app.state.db
            import_service: ImportPipelineService = request.app.state.import_service
            async with db.session() as session:
                items = await import_service.preview_library_rename(
                    session,
                    desc.media_type,
                    file_ids=(body.file_ids if body and body.file_ids else None),
                )
            return [
                LibraryRenamePreviewItemResponse.model_validate(i.model_dump()) for i in items
            ]

        @router.post("/library/rename", response_model=LibraryRenameResultResponse)
        async def execute_media_library_rename(
            body: LibraryRenameExecuteRequest,
            request: Request,
            _principal: Principal = Depends(require_media_access(desc.media_type, write=True)),
        ) -> LibraryRenameResultResponse:
            import_service: ImportPipelineService = request.app.state.import_service
            try:
                res = await import_service.execute_library_rename(
                    desc.media_type,
                    file_ids=body.file_ids,
                )
            except ImportBlockedError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=str(exc)
                ) from exc
            return LibraryRenameResultResponse.model_validate(res.model_dump())

        @router.get("/history", response_model=list[MediaHistoryEventResponse])
        async def list_media_history(
            request: Request,
            event_type: str | None = Query(default=None),
            media_item_id: str | None = Query(default=None),
            limit: int = Query(default=100, ge=1, le=500),
            _principal: Principal = Depends(require_media_access(desc.media_type, write=False)),
        ) -> list[MediaHistoryEventResponse]:
            db: DatabaseManager = request.app.state.db
            import_service: ImportPipelineService = request.app.state.import_service
            async with db.session() as session:
                items = await import_service.list_history(
                    session,
                    desc.media_type,
                    event_type=event_type,
                    media_item_id=media_item_id,
                    limit=limit,
                )
            return [MediaHistoryEventResponse.model_validate(i.model_dump()) for i in items]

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

    def get_media_parser(self) -> MediaParser:
        return BaselineMediaParser(self._descriptor.media_type)

    def get_import_strategy(self) -> ImportStrategy:
        return BaselineImportStrategy(self._descriptor.media_type)
