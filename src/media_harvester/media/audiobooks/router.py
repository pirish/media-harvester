"""FastAPI router for the Audiobooks Media Module mounted at `/api/v1/audiobooks`."""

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
from media_harvester.media.audiobooks.db_models import Audiobook, AudiobookAuthor
from media_harvester.media.audiobooks.schemas import (
    AudiobookAuthorCreateRequest,
    AudiobookAuthorDetail,
    AudiobookAuthorSummary,
    AudiobookAuthorUpdateRequest,
    AudiobookAutoSearchResult,
    AudiobookBulkActionResponse,
    AudiobookBulkDeleteRequest,
    AudiobookBulkEditRequest,
    AudiobookCalendarEvent,
    AudiobookCreateRequest,
    AudiobookDetail,
    AudiobookEditionSelectRequest,
    AudiobookGrabRequest,
    AudiobookInteractiveSearchResponse,
    AudiobookLibraryCommitRequest,
    AudiobookLibraryCommitResponse,
    AudiobookLibraryScanRequest,
    AudiobookLibraryScanResponse,
    AudiobookLookupItem,
    AudiobookManualImportRequest,
    AudiobookManualImportResponse,
    AudiobookRenameApplyResponse,
    AudiobookRenamePreviewItem,
    AudiobookSeriesSummary,
    AudiobooksNamingPreviewRequest,
    AudiobooksNamingPreviewResponse,
    AudiobooksPreferencesResponse,
    AudiobooksPreferencesUpdateRequest,
    AudiobooksRootFolderCreateRequest,
    AudiobooksRootFolderResponse,
    AudiobookStatus,
    AudiobookSummary,
    AudiobookUpdateRequest,
    AudiobookWantedBatchSearchRequest,
    AudiobookWantedBatchSearchResponse,
)
from media_harvester.media.audiobooks.service import (
    AudiobookAlreadyExistsError,
    AudiobookNotFoundError,
    AudiobooksService,
    MetadataProviderUnavailableError,
    RootFolderInUseError,
)


def _get_service(request: Request) -> AudiobooksService:
    svc: AudiobooksService = request.app.state.audiobooks_service
    return svc


def _get_db(request: Request) -> DatabaseManager:
    db: DatabaseManager = request.app.state.db
    return db


def _get_transport(request: Request) -> Any:
    return getattr(request.app.state, "plugin_http_transport", None)


def build_audiobooks_router() -> APIRouter:
    """Build all Audiobooks domain endpoints under `/api/v1/audiobooks`."""
    router = APIRouter(tags=["audiobooks"])

    # --- Lookup (Audnexus / Audible / OpenLibrary) ---

    @router.get(
        "/lookup",
        response_model=list[AudiobookLookupItem],
        operation_id="audiobooks_lookup",
    )
    async def audiobooks_lookup(
        request: Request,
        q: str = Query(..., min_length=1),
        kind: Literal["audiobook", "author"] = Query(default="audiobook"),
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobookLookupItem]:
        svc = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.lookup(session, q, kind=kind, transport=_get_transport(request))
        except MetadataProviderUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    # --- Authors CRUD ---

    @router.get(
        "/authors",
        response_model=list[AudiobookAuthorSummary],
        operation_id="audiobooks_list_authors",
    )
    async def audiobooks_list_authors(
        request: Request,
        search: str | None = Query(default=None),
        monitored: bool | None = Query(default=None),
        tag: str | None = Query(default=None),
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobookAuthorSummary]:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.list_authors(session, search=search, monitored=monitored, tag=tag)

    @router.post(
        "/authors",
        response_model=AudiobookAuthorDetail,
        status_code=status.HTTP_201_CREATED,
        operation_id="audiobooks_add_author",
    )
    async def audiobooks_add_author(
        request: Request,
        body: AudiobookAuthorCreateRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookAuthorDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.add_author(session, body, transport=_get_transport(request))
        except AudiobookAlreadyExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.get(
        "/authors/{author_id}",
        response_model=AudiobookAuthorDetail,
        operation_id="audiobooks_get_author",
    )
    async def audiobooks_get_author(
        request: Request,
        author_id: str,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> AudiobookAuthorDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.get_author_detail(session, author_id)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.put(
        "/authors/{author_id}",
        response_model=AudiobookAuthorDetail,
        operation_id="audiobooks_update_author",
    )
    async def audiobooks_update_author(
        request: Request,
        author_id: str,
        body: AudiobookAuthorUpdateRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookAuthorDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.update_author(session, author_id, body)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.delete(
        "/authors/{author_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="audiobooks_delete_author",
    )
    async def audiobooks_delete_author(
        request: Request,
        author_id: str,
        delete_files: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> Response:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                await svc.delete_author(session, author_id, delete_files=delete_files)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post(
        "/authors/{author_id}/refresh",
        response_model=AudiobookAuthorDetail,
        operation_id="audiobooks_refresh_author",
    )
    async def audiobooks_refresh_author(
        request: Request,
        author_id: str,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookAuthorDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.refresh_author(
                    session, author_id, transport=_get_transport(request)
                )
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    # --- Library / Audiobooks CRUD & Bulk ---

    @router.get(
        "/library",
        response_model=list[AudiobookSummary],
        operation_id="audiobooks_list_library",
    )
    async def audiobooks_list_library(
        request: Request,
        search: str | None = Query(default=None),
        status_filter: AudiobookStatus | None = Query(default=None, alias="status"),
        monitored: bool | None = Query(default=None),
        author_id: str | None = Query(default=None),
        series_name: str | None = Query(default=None),
        narrator: str | None = Query(default=None),
        format_filter: str | None = Query(default=None, alias="format"),
        quality_profile_id: str | None = Query(default=None),
        root_folder_id: str | None = Query(default=None),
        tag: str | None = Query(default=None),
        sort_by: Literal[
            "sort_title",
            "author_name",
            "release_date",
            "series_position",
            "added_at",
            "status",
            "duration_minutes",
            "total_size_bytes",
        ] = Query(default="sort_title"),
        sort_dir: Literal["asc", "desc"] = Query(default="asc"),
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobookSummary]:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.list_audiobooks(
                session,
                search=search,
                status=status_filter,
                monitored=monitored,
                author_id=author_id,
                series_name=series_name,
                narrator=narrator,
                format_filter=format_filter,
                quality_profile_id=quality_profile_id,
                root_folder_id=root_folder_id,
                tag=tag,
                sort_by=sort_by,
                sort_dir=sort_dir,
            )

    @router.post(
        "/library",
        response_model=AudiobookDetail,
        status_code=status.HTTP_201_CREATED,
        operation_id="audiobooks_add_audiobook",
    )
    async def audiobooks_add_audiobook(
        request: Request,
        body: AudiobookCreateRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.add_audiobook(session, body, transport=_get_transport(request))
        except AudiobookAlreadyExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @router.post(
        "/library/bulk-edit",
        response_model=AudiobookBulkActionResponse,
        operation_id="audiobooks_bulk_edit",
    )
    async def audiobooks_bulk_edit(
        request: Request,
        body: AudiobookBulkEditRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookBulkActionResponse:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.bulk_edit(session, body)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/library/bulk-delete",
        response_model=AudiobookBulkActionResponse,
        operation_id="audiobooks_bulk_delete",
    )
    async def audiobooks_bulk_delete(
        request: Request,
        body: AudiobookBulkDeleteRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookBulkActionResponse:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.bulk_delete(session, body)

    @router.get(
        "/library/{audiobook_id}",
        response_model=AudiobookDetail,
        operation_id="audiobooks_get_audiobook",
    )
    async def audiobooks_get_audiobook(
        request: Request,
        audiobook_id: str,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> AudiobookDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.get_audiobook(session, audiobook_id)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.put(
        "/library/{audiobook_id}",
        response_model=AudiobookDetail,
        operation_id="audiobooks_update_audiobook",
    )
    async def audiobooks_update_audiobook(
        request: Request,
        audiobook_id: str,
        body: AudiobookUpdateRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.update_audiobook(session, audiobook_id, body)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.delete(
        "/library/{audiobook_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="audiobooks_delete_audiobook",
    )
    async def audiobooks_delete_audiobook(
        request: Request,
        audiobook_id: str,
        delete_files: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> Response:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                await svc.delete_audiobook(session, audiobook_id, delete_files=delete_files)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.put(
        "/library/{audiobook_id}/edition",
        response_model=AudiobookDetail,
        operation_id="audiobooks_select_edition",
    )
    async def audiobooks_select_edition(
        request: Request,
        audiobook_id: str,
        body: AudiobookEditionSelectRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.select_edition(session, audiobook_id, body.edition_id)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/library/{audiobook_id}/refresh",
        response_model=AudiobookDetail,
        operation_id="audiobooks_refresh_audiobook",
    )
    async def audiobooks_refresh_audiobook(
        request: Request,
        audiobook_id: str,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookDetail:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.refresh_audiobook(
                    session, audiobook_id, transport=_get_transport(request)
                )
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    # --- Search, Interactive Search & Grab ---

    @router.post(
        "/library/{audiobook_id}/search",
        response_model=AudiobookAutoSearchResult,
        operation_id="audiobooks_auto_search",
    )
    async def audiobooks_auto_search(
        request: Request,
        audiobook_id: str,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookAutoSearchResult:
        svc = _get_service(request)
        try:
            return await svc.auto_search_audiobook(audiobook_id, transport=_get_transport(request))
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get(
        "/library/{audiobook_id}/interactive-search",
        response_model=AudiobookInteractiveSearchResponse,
        operation_id="audiobooks_interactive_search",
    )
    async def audiobooks_interactive_search(
        request: Request,
        audiobook_id: str,
        bypass_cache: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> AudiobookInteractiveSearchResponse:
        svc = _get_service(request)
        try:
            return await svc.interactive_search(
                audiobook_id,
                bypass_cache=bypass_cache,
                transport=_get_transport(request),
            )
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/library/{audiobook_id}/grab",
        status_code=status.HTTP_201_CREATED,
        operation_id="audiobooks_grab_release",
    )
    async def audiobooks_grab_release(
        request: Request,
        audiobook_id: str,
        body: AudiobookGrabRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> dict[str, Any]:
        svc = _get_service(request)
        try:
            tracked = await svc.grab_release(audiobook_id, body, transport=_get_transport(request))
            return tracked.model_dump(mode="json")
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except DownloadBlocklistedError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except DownloadClientUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    # --- Organize / Rename ---

    @router.get(
        "/library/{audiobook_id}/rename-preview",
        response_model=list[AudiobookRenamePreviewItem],
        operation_id="audiobooks_rename_preview",
    )
    async def audiobooks_rename_preview(
        request: Request,
        audiobook_id: str,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobookRenamePreviewItem]:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.rename_preview(session, audiobook_id)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/library/{audiobook_id}/rename",
        response_model=AudiobookRenameApplyResponse,
        operation_id="audiobooks_rename_apply",
    )
    async def audiobooks_rename_apply(
        request: Request,
        audiobook_id: str,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookRenameApplyResponse:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.apply_rename(session, audiobook_id)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ImportBlockedError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # --- Series, Wanted & Calendar ---

    @router.get(
        "/series",
        response_model=list[AudiobookSeriesSummary],
        operation_id="audiobooks_list_series",
    )
    async def audiobooks_list_series(
        request: Request,
        author_id: str | None = Query(default=None),
        search: str | None = Query(default=None),
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobookSeriesSummary]:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.list_series(session, author_id=author_id, search=search)

    @router.get(
        "/wanted/missing",
        response_model=list[AudiobookSummary],
        operation_id="audiobooks_wanted_missing",
    )
    async def audiobooks_wanted_missing(
        request: Request,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobookSummary]:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.list_wanted_missing(session)

    @router.get(
        "/wanted/cutoff-unmet",
        response_model=list[AudiobookSummary],
        operation_id="audiobooks_wanted_cutoff_unmet",
    )
    async def audiobooks_wanted_cutoff_unmet(
        request: Request,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobookSummary]:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.list_wanted_cutoff_unmet(session)

    @router.post(
        "/wanted/search",
        response_model=AudiobookWantedBatchSearchResponse,
        operation_id="audiobooks_wanted_batch_search",
    )
    async def audiobooks_wanted_batch_search(
        request: Request,
        body: AudiobookWantedBatchSearchRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookWantedBatchSearchResponse:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.wanted_batch_search(session, body, transport=_get_transport(request))

    @router.get(
        "/calendar",
        response_model=list[AudiobookCalendarEvent],
        operation_id="audiobooks_calendar",
    )
    async def audiobooks_calendar(
        request: Request,
        start: date | None = Query(default=None),
        end: date | None = Query(default=None),
        include_unmonitored: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobookCalendarEvent]:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.list_calendar_events(
                session, start=start, end=end, include_unmonitored=include_unmonitored
            )

    @router.get(
        "/calendar.ics",
        operation_id="audiobooks_calendar_ics",
    )
    async def audiobooks_calendar_ics(
        request: Request,
        past_days: int = Query(default=7, ge=0, le=365),
        future_days: int = Query(default=90, ge=1, le=730),
        include_unmonitored: bool = Query(default=False),
        _principal: Principal = Depends(require_calendar_access("audiobooks")),
    ) -> Response:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            ics = await svc.render_calendar_ics(
                session,
                past_days=past_days,
                future_days=future_days,
                include_unmonitored=include_unmonitored,
            )
        return Response(
            content=ics,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'inline; filename="audiobooks-calendar.ics"'},
        )

    # --- Existing Library Scanner & Manual Import ---

    @router.post(
        "/import-scan",
        response_model=AudiobookLibraryScanResponse,
        operation_id="audiobooks_library_import_scan",
    )
    async def audiobooks_library_import_scan(
        request: Request,
        body: AudiobookLibraryScanRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookLibraryScanResponse:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.scan_library_folder(
                    session, body.root_folder_id, transport=_get_transport(request)
                )
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/import-commit",
        response_model=AudiobookLibraryCommitResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="audiobooks_library_import_commit",
    )
    async def audiobooks_library_import_commit(
        request: Request,
        body: AudiobookLibraryCommitRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookLibraryCommitResponse:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.commit_library_scan(
                    session, body, transport=_get_transport(request)
                )
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/manual-import",
        response_model=AudiobookManualImportResponse,
        operation_id="audiobooks_manual_import",
    )
    async def audiobooks_manual_import(
        request: Request,
        body: AudiobookManualImportRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=True)),
    ) -> AudiobookManualImportResponse:
        svc = _get_service(request)
        try:
            return await svc.manual_import(body)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ImportBlockedError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # --- Root Folders & Isolated Preferences ---

    @router.get(
        "/root-folders",
        response_model=list[AudiobooksRootFolderResponse],
        operation_id="audiobooks_list_root_folders",
    )
    async def audiobooks_list_root_folders(
        request: Request,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> list[AudiobooksRootFolderResponse]:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.list_root_folders(session)

    @router.post(
        "/root-folders",
        response_model=AudiobooksRootFolderResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="audiobooks_create_root_folder",
    )
    async def audiobooks_create_root_folder(
        request: Request,
        body: AudiobooksRootFolderCreateRequest,
        _principal: Principal = Depends(require_admin),
    ) -> AudiobooksRootFolderResponse:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await svc.create_root_folder(session, body)
        except AudiobookAlreadyExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.delete(
        "/root-folders/{root_folder_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="audiobooks_delete_root_folder",
    )
    async def audiobooks_delete_root_folder(
        request: Request,
        root_folder_id: str,
        _principal: Principal = Depends(require_admin),
    ) -> Response:
        svc = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                await svc.delete_root_folder(session, root_folder_id)
        except AudiobookNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except RootFolderInUseError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get(
        "/preferences",
        response_model=AudiobooksPreferencesResponse,
        operation_id="audiobooks_get_preferences",
    )
    async def audiobooks_get_preferences(
        request: Request,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> AudiobooksPreferencesResponse:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.get_preferences(session)

    @router.put(
        "/preferences",
        response_model=AudiobooksPreferencesResponse,
        operation_id="audiobooks_update_preferences",
    )
    async def audiobooks_update_preferences(
        request: Request,
        body: AudiobooksPreferencesUpdateRequest,
        _principal: Principal = Depends(require_admin),
    ) -> AudiobooksPreferencesResponse:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.update_preferences(session, body)

    @router.post(
        "/preferences/naming-preview",
        response_model=AudiobooksNamingPreviewResponse,
        operation_id="audiobooks_naming_preview",
    )
    async def audiobooks_naming_preview(
        request: Request,
        body: AudiobooksNamingPreviewRequest,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> AudiobooksNamingPreviewResponse:
        svc = _get_service(request)
        async with _get_db(request).session() as session:
            return await svc.preview_naming(session, body)

    # --- Internal Cached Artwork Proxy (Constitution Principle II) ---

    @router.get(
        "/artwork/{kind}/{entity_id}",
        operation_id="audiobooks_get_artwork",
    )
    async def audiobooks_get_artwork(
        request: Request,
        kind: Literal["cover", "author"],
        entity_id: str,
        _principal: Principal = Depends(require_media_access("audiobooks", write=False)),
    ) -> FileResponse:
        svc = _get_service(request)
        rel_cache: str | None = None
        async with _get_db(request).session() as session:
            if kind == "cover":
                book = await session.get(Audiobook, entity_id)
                rel_cache = book.cover_cache_path if book is not None else None
            else:
                author = await session.get(AudiobookAuthor, entity_id)
                rel_cache = author.image_cache_path if author is not None else None
        resolved = svc.artwork_cache.resolve_cached_path(rel_cache)
        if resolved is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Cached artwork not found."
            )
        return FileResponse(
            path=str(resolved),
            headers={"Cache-Control": "public, max-age=86400"},
        )

    return router
