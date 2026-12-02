"""FastAPI router for the TV Series Media Module mounted at `/api/v1/tv`."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import (
    require_admin,
    require_calendar_access,
    require_media_access,
)
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.downloads.models import (
    DownloadBlocklistedError,
    DownloadClientUnavailableError,
)
from media_harvester.core.importing.models import ImportBlockedError
from media_harvester.media.tv.schemas import (
    EpisodeDTO,
    MonitorToggleRequest,
    SceneMappingCreateRequest,
    SceneMappingDTO,
    SeriesBulkActionResponse,
    SeriesBulkDeleteRequest,
    SeriesBulkEditRequest,
    SeriesCreateRequest,
    SeriesDetail,
    SeriesStatus,
    SeriesSummary,
    SeriesType,
    SeriesUpdateRequest,
    TvAutoSearchResult,
    TvCalendarEvent,
    TvGrabRequest,
    TvInteractiveSearchResponse,
    TvLibraryCommitRequest,
    TvLibraryCommitResponse,
    TvLibraryScanRequest,
    TvLibraryScanResponse,
    TvLookupItem,
    TvManualImportRequest,
    TvManualImportResponse,
    TvNamingPreviewRequest,
    TvNamingPreviewResponse,
    TvPreferencesResponse,
    TvPreferencesUpdateRequest,
    TvRenameApplyResponse,
    TvRenamePreviewItem,
    TvRootFolderCreateRequest,
    TvRootFolderResponse,
    TvWantedBatchSearchRequest,
    TvWantedBatchSearchResponse,
    WantedEpisodeItem,
)
from media_harvester.media.tv.service import (
    TvConflictError,
    TvMetadataUnavailableError,
    TvNotFoundError,
    TvService,
)


def _svc(request: Request) -> TvService:
    svc: TvService | None = getattr(request.app.state, "tv_service", None)
    if svc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="TV Series module is not enabled"
        )
    return svc


def _db(request: Request) -> DatabaseManager:
    db: DatabaseManager = request.app.state.db
    return db


def _transport(request: Request) -> Any:
    return getattr(request.app.state, "plugin_http_transport", None)


def build_tv_router() -> APIRouter:
    """Build the `/api/v1/tv/*` FastAPI APIRouter with strict RBAC enforcement."""
    router = APIRouter(tags=["tv"])
    require_tv_read = require_media_access("tv", write=False)
    require_tv_write = require_media_access("tv", write=True)
    require_tv_calendar = require_calendar_access("tv")

    # ------------------------------------------------------------------
    # Metadata Lookup
    # ------------------------------------------------------------------

    @router.get("/lookup", response_model=list[TvLookupItem], operation_id="tv_lookup")
    async def tv_lookup(
        request: Request,
        q: str = Query(..., min_length=1),
        _principal: Principal = Depends(require_tv_read),
    ) -> list[TvLookupItem]:
        try:
            return await _svc(request).lookup(q, transport=_transport(request))
        except TvMetadataUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    # ------------------------------------------------------------------
    # Series CRUD & Bulk Actions
    # ------------------------------------------------------------------

    @router.get("/series", response_model=list[SeriesSummary], operation_id="tv_list_series")
    async def tv_list_series(
        request: Request,
        search: str | None = Query(default=None),
        series_status: SeriesStatus | None = Query(default=None, alias="status"),
        series_type: SeriesType | None = Query(default=None),
        monitored: bool | None = Query(default=None),
        network: str | None = Query(default=None),
        quality_profile_id: str | None = Query(default=None),
        root_folder_id: str | None = Query(default=None),
        tag: str | None = Query(default=None),
        sort_by: Literal[
            "sort_title", "year", "added_at", "status", "size_bytes", "percent_complete"
        ] = Query(default="sort_title"),
        sort_dir: Literal["asc", "desc"] = Query(default="asc"),
        _principal: Principal = Depends(require_tv_read),
    ) -> list[SeriesSummary]:
        async with _db(request).session() as session:
            return await _svc(request).list_series(
                session,
                search=search,
                status=series_status,
                series_type=series_type,
                monitored=monitored,
                network=network,
                quality_profile_id=quality_profile_id,
                root_folder_id=root_folder_id,
                tag=tag,
                sort_by=sort_by,
                sort_dir=sort_dir,
            )

    @router.post(
        "/series",
        response_model=SeriesDetail,
        status_code=status.HTTP_201_CREATED,
        operation_id="tv_add_series",
    )
    async def tv_add_series(
        request: Request,
        body: SeriesCreateRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> SeriesDetail:
        try:
            return await _svc(request).add_series(body, transport=_transport(request))
        except TvConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @router.post(
        "/series/bulk-edit",
        response_model=SeriesBulkActionResponse,
        operation_id="tv_bulk_edit_series",
    )
    async def tv_bulk_edit_series(
        request: Request,
        body: SeriesBulkEditRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> SeriesBulkActionResponse:
        try:
            async with _db(request).session() as session:
                return await _svc(request).bulk_edit_series(session, body)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/series/bulk-delete",
        response_model=SeriesBulkActionResponse,
        operation_id="tv_bulk_delete_series",
    )
    async def tv_bulk_delete_series(
        request: Request,
        body: SeriesBulkDeleteRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> SeriesBulkActionResponse:
        async with _db(request).session() as session:
            return await _svc(request).bulk_delete_series(session, body)

    @router.get("/series/{series_id}", response_model=SeriesDetail, operation_id="tv_get_series")
    async def tv_get_series(
        request: Request,
        series_id: str,
        _principal: Principal = Depends(require_tv_read),
    ) -> SeriesDetail:
        try:
            async with _db(request).session() as session:
                return await _svc(request).get_series(session, series_id)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.put("/series/{series_id}", response_model=SeriesDetail, operation_id="tv_update_series")
    async def tv_update_series(
        request: Request,
        series_id: str,
        body: SeriesUpdateRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> SeriesDetail:
        try:
            async with _db(request).session() as session:
                return await _svc(request).update_series(session, series_id, body)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.delete(
        "/series/{series_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="tv_delete_series",
    )
    async def tv_delete_series(
        request: Request,
        series_id: str,
        delete_files: bool = Query(default=False),
        _principal: Principal = Depends(require_tv_write),
    ) -> Response:
        try:
            async with _db(request).session() as session:
                await _svc(request).delete_series(session, series_id, delete_files=delete_files)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/series/{series_id}/refresh",
        response_model=SeriesDetail,
        operation_id="tv_refresh_series",
    )
    async def tv_refresh_series(
        request: Request,
        series_id: str,
        _principal: Principal = Depends(require_tv_write),
    ) -> SeriesDetail:
        try:
            return await _svc(request).refresh_series(series_id, transport=_transport(request))
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except TvMetadataUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    # ------------------------------------------------------------------
    # Season & Episode Monitoring + Episode Files + Scene Mappings
    # ------------------------------------------------------------------

    @router.put(
        "/series/{series_id}/seasons/{season_number}/monitor",
        response_model=SeriesDetail,
        operation_id="tv_toggle_season_monitor",
    )
    async def tv_toggle_season_monitor(
        request: Request,
        series_id: str,
        season_number: int,
        body: MonitorToggleRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> SeriesDetail:
        try:
            async with _db(request).session() as session:
                return await _svc(request).toggle_season_monitor(
                    session, series_id, season_number, body.monitored
                )
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.put(
        "/episodes/{episode_id}/monitor",
        response_model=EpisodeDTO,
        operation_id="tv_toggle_episode_monitor",
    )
    async def tv_toggle_episode_monitor(
        request: Request,
        episode_id: str,
        body: MonitorToggleRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> EpisodeDTO:
        try:
            async with _db(request).session() as session:
                return await _svc(request).toggle_episode_monitor(
                    session, episode_id, body.monitored
                )
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.delete(
        "/episode-files/{episode_file_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="tv_delete_episode_file",
    )
    async def tv_delete_episode_file(
        request: Request,
        episode_file_id: str,
        delete_file: bool = Query(default=False),
        _principal: Principal = Depends(require_tv_write),
    ) -> Response:
        try:
            async with _db(request).session() as session:
                await _svc(request).delete_episode_file(
                    session, episode_file_id, delete_file=delete_file
                )
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get(
        "/series/{series_id}/scene-mappings",
        response_model=list[SceneMappingDTO],
        operation_id="tv_list_scene_mappings",
    )
    async def tv_list_scene_mappings(
        request: Request,
        series_id: str,
        _principal: Principal = Depends(require_tv_read),
    ) -> list[SceneMappingDTO]:
        try:
            async with _db(request).session() as session:
                return await _svc(request).list_scene_mappings(session, series_id)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/series/{series_id}/scene-mappings",
        response_model=SceneMappingDTO,
        status_code=status.HTTP_201_CREATED,
        operation_id="tv_create_scene_mapping",
    )
    async def tv_create_scene_mapping(
        request: Request,
        series_id: str,
        body: SceneMappingCreateRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> SceneMappingDTO:
        try:
            async with _db(request).session() as session:
                return await _svc(request).create_scene_mapping(session, series_id, body)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.delete(
        "/series/{series_id}/scene-mappings/{mapping_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="tv_delete_scene_mapping",
    )
    async def tv_delete_scene_mapping(
        request: Request,
        series_id: str,
        mapping_id: str,
        _principal: Principal = Depends(require_tv_write),
    ) -> Response:
        try:
            async with _db(request).session() as session:
                await _svc(request).delete_scene_mapping(session, series_id, mapping_id)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Search, Interactive Search, Grab & Rename
    # ------------------------------------------------------------------

    @router.post(
        "/series/{series_id}/search",
        response_model=TvAutoSearchResult,
        operation_id="tv_search_series",
    )
    async def tv_search_series(
        request: Request,
        series_id: str,
        season_number: int | None = Query(default=None),
        _principal: Principal = Depends(require_tv_write),
    ) -> TvAutoSearchResult:
        try:
            return await _svc(request).auto_search_series(
                series_id, season_number=season_number, transport=_transport(request)
            )
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (DownloadBlocklistedError, DownloadClientUnavailableError) as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.post(
        "/episodes/{episode_id}/search",
        response_model=TvAutoSearchResult,
        operation_id="tv_search_episode",
    )
    async def tv_search_episode(
        request: Request,
        episode_id: str,
        _principal: Principal = Depends(require_tv_write),
    ) -> TvAutoSearchResult:
        try:
            return await _svc(request).auto_search_episode(
                episode_id, transport=_transport(request)
            )
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (DownloadBlocklistedError, DownloadClientUnavailableError) as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.get(
        "/series/{series_id}/interactive-search",
        response_model=TvInteractiveSearchResponse,
        operation_id="tv_interactive_search",
    )
    async def tv_interactive_search(
        request: Request,
        series_id: str,
        season_number: int | None = Query(default=None),
        episode_id: str | None = Query(default=None),
        bypass_cache: bool = Query(default=False),
        _principal: Principal = Depends(require_tv_write),
    ) -> TvInteractiveSearchResponse:
        try:
            return await _svc(request).interactive_search(
                series_id,
                season_number=season_number,
                episode_id=episode_id,
                bypass_cache=bypass_cache,
                transport=_transport(request),
            )
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/series/{series_id}/grab",
        status_code=status.HTTP_201_CREATED,
        operation_id="tv_grab_release",
    )
    async def tv_grab_release(
        request: Request,
        series_id: str,
        body: TvGrabRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> dict[str, Any]:
        try:
            tracked = await _svc(request).grab_release(
                series_id, body, is_interactive=True, transport=_transport(request)
            )
            return tracked.model_dump(mode="json")
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (DownloadBlocklistedError, DownloadClientUnavailableError) as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.get(
        "/series/{series_id}/rename-preview",
        response_model=list[TvRenamePreviewItem],
        operation_id="tv_rename_preview",
    )
    async def tv_rename_preview(
        request: Request,
        series_id: str,
        season_number: int | None = Query(default=None),
        _principal: Principal = Depends(require_tv_read),
    ) -> list[TvRenamePreviewItem]:
        try:
            async with _db(request).session() as session:
                return await _svc(request).rename_preview(
                    session, series_id, season_number=season_number
                )
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/series/{series_id}/rename",
        response_model=TvRenameApplyResponse,
        operation_id="tv_rename_apply",
    )
    async def tv_rename_apply(
        request: Request,
        series_id: str,
        season_number: int | None = Query(default=None),
        _principal: Principal = Depends(require_tv_write),
    ) -> TvRenameApplyResponse:
        try:
            async with _db(request).session() as session:
                return await _svc(request).rename_apply(
                    session, series_id, season_number=season_number
                )
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Wanted & Calendar (.ics)
    # ------------------------------------------------------------------

    @router.get(
        "/wanted/missing",
        response_model=list[WantedEpisodeItem],
        operation_id="tv_wanted_missing",
    )
    async def tv_wanted_missing(
        request: Request,
        _principal: Principal = Depends(require_tv_read),
    ) -> list[WantedEpisodeItem]:
        async with _db(request).session() as session:
            return await _svc(request).list_wanted_missing(session)

    @router.get(
        "/wanted/cutoff-unmet",
        response_model=list[WantedEpisodeItem],
        operation_id="tv_wanted_cutoff_unmet",
    )
    async def tv_wanted_cutoff_unmet(
        request: Request,
        _principal: Principal = Depends(require_tv_read),
    ) -> list[WantedEpisodeItem]:
        async with _db(request).session() as session:
            return await _svc(request).list_wanted_cutoff_unmet(session)

    @router.post(
        "/wanted/search",
        response_model=TvWantedBatchSearchResponse,
        operation_id="tv_wanted_batch_search",
    )
    async def tv_wanted_batch_search(
        request: Request,
        body: TvWantedBatchSearchRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> TvWantedBatchSearchResponse:
        return await _svc(request).wanted_batch_search(body, transport=_transport(request))

    @router.get("/calendar", response_model=list[TvCalendarEvent], operation_id="tv_calendar")
    async def tv_calendar(
        request: Request,
        start: date | None = Query(default=None),
        end: date | None = Query(default=None),
        include_unmonitored: bool = Query(default=False),
        premieres_only: bool = Query(default=False),
        finales_only: bool = Query(default=False),
        _principal: Principal = Depends(require_tv_read),
    ) -> list[TvCalendarEvent]:
        async with _db(request).session() as session:
            return await _svc(request).get_calendar(
                session,
                start=start,
                end=end,
                include_unmonitored=include_unmonitored,
                premieres_only=premieres_only,
                finales_only=finales_only,
            )

    @router.get("/calendar.ics", operation_id="tv_calendar_ics")
    async def tv_calendar_ics(
        request: Request,
        past_days: int = Query(default=7, ge=0, le=365),
        future_days: int = Query(default=30, ge=1, le=730),
        include_unmonitored: bool = Query(default=False),
        premieres_only: bool = Query(default=False),
        finales_only: bool = Query(default=False),
        _principal: Principal = Depends(require_tv_calendar),
    ) -> Response:
        async with _db(request).session() as session:
            ics = await _svc(request).get_calendar_ics(
                session,
                past_days=past_days,
                future_days=future_days,
                include_unmonitored=include_unmonitored,
                premieres_only=premieres_only,
                finales_only=finales_only,
            )
        return Response(
            content=ics,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'inline; filename="tv-calendar.ics"'},
        )

    # ------------------------------------------------------------------
    # Two-Step Read-Only Library Import Scanner & Manual Import
    # ------------------------------------------------------------------

    @router.post(
        "/import-scan",
        response_model=TvLibraryScanResponse,
        operation_id="tv_library_import_scan",
    )
    async def tv_library_import_scan(
        request: Request,
        body: TvLibraryScanRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> TvLibraryScanResponse:
        try:
            return await _svc(request).scan_library_folder(body, transport=_transport(request))
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/import-commit",
        response_model=TvLibraryCommitResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="tv_library_import_commit",
    )
    async def tv_library_import_commit(
        request: Request,
        body: TvLibraryCommitRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> TvLibraryCommitResponse:
        return await _svc(request).commit_library_scan(body, transport=_transport(request))

    @router.post(
        "/manual-import",
        response_model=TvManualImportResponse,
        operation_id="tv_manual_import",
    )
    async def tv_manual_import(
        request: Request,
        body: TvManualImportRequest,
        _principal: Principal = Depends(require_tv_write),
    ) -> TvManualImportResponse:
        try:
            return await _svc(request).manual_import(body)
        except ImportBlockedError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    # ------------------------------------------------------------------
    # Isolated TV Root Folders, Preferences & Naming Preview
    # ------------------------------------------------------------------

    @router.get(
        "/root-folders",
        response_model=list[TvRootFolderResponse],
        operation_id="tv_list_root_folders",
    )
    async def tv_list_root_folders(
        request: Request,
        _principal: Principal = Depends(require_tv_read),
    ) -> list[TvRootFolderResponse]:
        async with _db(request).session() as session:
            return await _svc(request).list_root_folders(session)

    @router.post(
        "/root-folders",
        response_model=TvRootFolderResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="tv_create_root_folder",
    )
    async def tv_create_root_folder(
        request: Request,
        body: TvRootFolderCreateRequest,
        _principal: Principal = Depends(require_admin),
    ) -> TvRootFolderResponse:
        try:
            async with _db(request).session() as session:
                return await _svc(request).create_root_folder(session, body)
        except TvConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.delete(
        "/root-folders/{root_folder_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="tv_delete_root_folder",
    )
    async def tv_delete_root_folder(
        request: Request,
        root_folder_id: str,
        _principal: Principal = Depends(require_admin),
    ) -> Response:
        try:
            async with _db(request).session() as session:
                await _svc(request).delete_root_folder(session, root_folder_id)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except TvNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except TvConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.get(
        "/preferences",
        response_model=TvPreferencesResponse,
        operation_id="tv_get_preferences",
    )
    async def tv_get_preferences(
        request: Request,
        _principal: Principal = Depends(require_tv_read),
    ) -> TvPreferencesResponse:
        async with _db(request).session() as session:
            return await _svc(request).get_preferences(session)

    @router.put(
        "/preferences",
        response_model=TvPreferencesResponse,
        operation_id="tv_update_preferences",
    )
    async def tv_update_preferences(
        request: Request,
        body: TvPreferencesUpdateRequest,
        _principal: Principal = Depends(require_admin),
    ) -> TvPreferencesResponse:
        async with _db(request).session() as session:
            return await _svc(request).update_preferences(session, body)

    @router.post(
        "/preferences/naming-preview",
        response_model=TvNamingPreviewResponse,
        operation_id="tv_naming_preview",
    )
    async def tv_naming_preview(
        request: Request,
        body: TvNamingPreviewRequest,
        _principal: Principal = Depends(require_tv_read),
    ) -> TvNamingPreviewResponse:
        async with _db(request).session() as session:
            return await _svc(request).preview_naming(session, body)

    # ------------------------------------------------------------------
    # Internal Cached Artwork Proxy (<data_dir>/media_cover/tv/)
    # ------------------------------------------------------------------

    @router.get("/artwork/{kind}/{series_id}", operation_id="tv_get_artwork")
    async def tv_get_artwork(
        request: Request,
        kind: Literal["poster", "banner", "fanart"],
        series_id: str,
        _principal: Principal = Depends(require_tv_read),
    ) -> FileResponse:
        async with _db(request).session() as session:
            path = await _svc(request).get_cached_artwork_path(session, kind, series_id)
        if path is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artwork not cached")
        return FileResponse(path)

    return router
