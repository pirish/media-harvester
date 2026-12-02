"""FastAPI router for the Movies Media Module mounted at `/api/v1/movies` (`006-media-movies`)."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import (
    get_calendar_principal,
    require_admin,
    require_media_access,
)
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.downloads.models import (
    DownloadBlocklistedError,
    DownloadClientUnavailableError,
)
from media_harvester.core.importing.models import ImportBlockedError
from media_harvester.media.movies.schemas import (
    CollectionAddMissingResponse,
    LibraryImportCommitRequest,
    LibraryImportCommitResponse,
    LibraryImportScanRequest,
    LibraryImportScanResponse,
    MovieAutoSearchResult,
    MovieBulkActionResponse,
    MovieBulkDeleteRequest,
    MovieBulkEditRequest,
    MovieCalendarEvent,
    MovieCollectionResponse,
    MovieCollectionUpdateRequest,
    MovieCreateRequest,
    MovieDetail,
    MovieGrabRequest,
    MovieImportExclusionResponse,
    MovieInteractiveSearchResponse,
    MovieLookupItem,
    MovieRenameApplyResponse,
    MovieRenamePreviewItem,
    MoviesPreferencesResponse,
    MoviesPreferencesUpdateRequest,
    MoviesRootFolderCreateRequest,
    MoviesRootFolderResponse,
    MovieStatus,
    MovieSummary,
    MovieUpdateRequest,
    WantedBatchSearchRequest,
    WantedBatchSearchResponse,
)
from media_harvester.media.movies.service import (
    MetadataProviderUnavailableError,
    MovieAlreadyExistsError,
    MovieNotFoundError,
    MoviesService,
    RootFolderInUseError,
)


def _get_movies_service(request: Request) -> MoviesService:
    svc: MoviesService = request.app.state.movies_service
    return svc


def _get_db(request: Request) -> DatabaseManager:
    db: DatabaseManager = request.app.state.db
    return db


def _get_transport(request: Request) -> Any:
    return getattr(request.app.state, "plugin_http_transport", None)


def build_movies_router() -> APIRouter:
    """Build all 27 Movies domain paths (32 HTTP operations) under `/api/v1/movies`."""
    router = APIRouter(tags=["movies"])

    # --- Lookup (TMDB / IMDB) ---

    @router.get(
        "/lookup",
        response_model=list[MovieLookupItem],
        operation_id="movies_lookup",
    )
    async def movies_lookup(
        request: Request,
        q: str = Query(..., min_length=1),
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MovieLookupItem]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.lookup_movies(
                    session, q, transport=_get_transport(request)
                )
        except MetadataProviderUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    # --- Library CRUD & Bulk Management ---

    @router.get(
        "/library",
        response_model=list[MovieSummary],
        operation_id="movies_list_library",
    )
    async def movies_list_library(
        request: Request,
        search: str | None = Query(default=None),
        status_filter: MovieStatus | None = Query(default=None, alias="status"),
        monitored: bool | None = Query(default=None),
        quality_profile_id: str | None = Query(default=None),
        root_folder_id: str | None = Query(default=None),
        collection_id: str | None = Query(default=None),
        tag: str | None = Query(default=None),
        sort_by: Literal["sort_title", "year", "added_at", "status", "size_bytes"] = Query(
            default="sort_title"
        ),
        sort_dir: Literal["asc", "desc"] = Query(default="asc"),
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MovieSummary]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.list_movies(
                session,
                search=search,
                status=status_filter,
                monitored=monitored,
                quality_profile_id=quality_profile_id,
                root_folder_id=root_folder_id,
                collection_id=collection_id,
                tag=tag,
                sort_by=sort_by,
                sort_dir=sort_dir,
            )

    @router.post(
        "/library",
        response_model=MovieDetail,
        status_code=status.HTTP_201_CREATED,
        operation_id="movies_add_movie",
    )
    async def movies_add_movie(
        request: Request,
        body: MovieCreateRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieDetail:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.add_movie(
                    session, body, transport=_get_transport(request)
                )
        except MovieAlreadyExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except MetadataProviderUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.post(
        "/library/bulk-edit",
        response_model=MovieBulkActionResponse,
        operation_id="movies_bulk_edit",
    )
    async def movies_bulk_edit(
        request: Request,
        body: MovieBulkEditRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieBulkActionResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.bulk_edit_movies(session, body)
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.post(
        "/library/bulk-delete",
        response_model=MovieBulkActionResponse,
        operation_id="movies_bulk_delete",
    )
    async def movies_bulk_delete(
        request: Request,
        body: MovieBulkDeleteRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieBulkActionResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.bulk_delete_movies(session, body)

    @router.get(
        "/library/{movie_id}",
        response_model=MovieDetail,
        operation_id="movies_get_detail",
    )
    async def movies_get_detail(
        request: Request,
        movie_id: str,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> MovieDetail:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.get_movie_detail(session, movie_id)
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.put(
        "/library/{movie_id}",
        response_model=MovieDetail,
        operation_id="movies_update_movie",
    )
    async def movies_update_movie(
        request: Request,
        movie_id: str,
        body: MovieUpdateRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieDetail:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.update_movie(session, movie_id, body)
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.delete(
        "/library/{movie_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="movies_delete_movie",
    )
    async def movies_delete_movie(
        request: Request,
        movie_id: str,
        delete_files: bool = Query(default=False),
        add_import_exclusion: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> Response:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                await svc.delete_movie(
                    session,
                    movie_id,
                    delete_files=delete_files,
                    add_import_exclusion=add_import_exclusion,
                )
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post(
        "/library/{movie_id}/refresh",
        response_model=MovieDetail,
        operation_id="movies_refresh_movie",
    )
    async def movies_refresh_movie(
        request: Request,
        movie_id: str,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieDetail:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.refresh_movie(
                    session, movie_id, transport=_get_transport(request)
                )
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except MetadataProviderUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    # --- Per-Movie Search, Grab & Single-Movie Organize/Rename (US2) ---

    @router.post(
        "/library/{movie_id}/search/auto",
        response_model=MovieAutoSearchResult,
        operation_id="movies_auto_search",
    )
    async def movies_auto_search(
        request: Request,
        movie_id: str,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieAutoSearchResult:
        svc = _get_movies_service(request)
        try:
            return await svc.auto_search_movie(movie_id, transport=_get_transport(request))
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except DownloadClientUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    @router.post(
        "/library/{movie_id}/search/interactive",
        response_model=MovieInteractiveSearchResponse,
        operation_id="movies_interactive_search",
    )
    async def movies_interactive_search(
        request: Request,
        movie_id: str,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> MovieInteractiveSearchResponse:
        svc = _get_movies_service(request)
        try:
            return await svc.interactive_search_movie(movie_id, transport=_get_transport(request))
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/library/{movie_id}/grab",
        response_model=MovieAutoSearchResult,
        operation_id="movies_grab_release",
    )
    async def movies_grab_release(
        request: Request,
        movie_id: str,
        body: MovieGrabRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieAutoSearchResult:
        svc = _get_movies_service(request)
        try:
            return await svc.grab_movie_release(movie_id, body, transport=_get_transport(request))
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except DownloadBlocklistedError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except DownloadClientUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    @router.post(
        "/library/{movie_id}/rename/preview",
        response_model=list[MovieRenamePreviewItem],
        operation_id="movies_rename_preview",
    )
    async def movies_rename_preview(
        request: Request,
        movie_id: str,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MovieRenamePreviewItem]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.preview_movie_rename(session, movie_id)
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/library/{movie_id}/rename",
        response_model=MovieRenameApplyResponse,
        operation_id="movies_rename_apply",
    )
    async def movies_rename_apply(
        request: Request,
        movie_id: str,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieRenameApplyResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.apply_movie_rename(session, movie_id)
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (ValueError, ImportBlockedError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    # --- Movies Root Folders (admin write) ---

    @router.get(
        "/root-folders",
        response_model=list[MoviesRootFolderResponse],
        operation_id="movies_list_root_folders",
    )
    async def movies_list_root_folders(
        request: Request,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MoviesRootFolderResponse]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.list_root_folders(session)

    @router.post(
        "/root-folders",
        response_model=MoviesRootFolderResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="movies_create_root_folder",
    )
    async def movies_create_root_folder(
        request: Request,
        body: MoviesRootFolderCreateRequest,
        _admin: Principal = Depends(require_admin),
    ) -> MoviesRootFolderResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.create_root_folder(
                    session, path=body.path, label=body.label, is_default=body.is_default
                )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.delete(
        "/root-folders/{root_folder_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="movies_delete_root_folder",
    )
    async def movies_delete_root_folder(
        request: Request,
        root_folder_id: str,
        _admin: Principal = Depends(require_admin),
    ) -> Response:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                await svc.delete_root_folder(session, root_folder_id)
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except RootFolderInUseError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # --- Two-Step Read-Only Library Import Scanner (US3, Q4) ---

    @router.post(
        "/library-import/scan",
        response_model=LibraryImportScanResponse,
        operation_id="movies_library_import_scan",
    )
    async def movies_library_import_scan(
        request: Request,
        body: LibraryImportScanRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> LibraryImportScanResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.scan_library_import(
                    session,
                    root_folder_id=body.root_folder_id,
                    path=body.path,
                    transport=_get_transport(request),
                )
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    @router.post(
        "/library-import/commit",
        response_model=LibraryImportCommitResponse,
        operation_id="movies_library_import_commit",
    )
    async def movies_library_import_commit(
        request: Request,
        body: LibraryImportCommitRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> LibraryImportCommitResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.commit_library_import(
                    session, body, transport=_get_transport(request)
                )
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    # --- Collections (US3) ---

    @router.get(
        "/collections",
        response_model=list[MovieCollectionResponse],
        operation_id="movies_list_collections",
    )
    async def movies_list_collections(
        request: Request,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MovieCollectionResponse]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.list_collections(session)

    @router.put(
        "/collections/{collection_id}",
        response_model=MovieCollectionResponse,
        operation_id="movies_update_collection",
    )
    async def movies_update_collection(
        request: Request,
        collection_id: str,
        body: MovieCollectionUpdateRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> MovieCollectionResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.update_collection(session, collection_id, body)
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post(
        "/collections/{collection_id}/add-missing",
        response_model=CollectionAddMissingResponse,
        operation_id="movies_collection_add_missing",
    )
    async def movies_collection_add_missing(
        request: Request,
        collection_id: str,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> CollectionAddMissingResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await svc.add_missing_collection_movies(
                    session, collection_id, transport=_get_transport(request)
                )
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except MetadataProviderUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    # --- Wanted Views & Batch Search (US4) ---

    @router.get(
        "/wanted/missing",
        response_model=list[MovieSummary],
        operation_id="movies_wanted_missing",
    )
    async def movies_wanted_missing(
        request: Request,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MovieSummary]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.list_wanted_missing(session)

    @router.get(
        "/wanted/cutoff-unmet",
        response_model=list[MovieSummary],
        operation_id="movies_wanted_cutoff_unmet",
    )
    async def movies_wanted_cutoff_unmet(
        request: Request,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MovieSummary]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.list_wanted_cutoff_unmet(session)

    @router.post(
        "/wanted/search",
        response_model=WantedBatchSearchResponse,
        operation_id="movies_wanted_batch_search",
    )
    async def movies_wanted_batch_search(
        request: Request,
        body: WantedBatchSearchRequest,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> WantedBatchSearchResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.batch_search_wanted(
                session, body, transport=_get_transport(request)
            )

    # --- Calendar JSON & RFC 5545 .ics Feed (US4, Q3) ---

    @router.get(
        "/calendar",
        response_model=list[MovieCalendarEvent],
        operation_id="movies_calendar_json",
    )
    async def movies_calendar_json(
        request: Request,
        start: date | None = Query(default=None),
        end: date | None = Query(default=None),
        unmonitored: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MovieCalendarEvent]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.get_calendar_events(
                session, start=start, end=end, include_unmonitored=unmonitored
            )

    @router.get(
        "/calendar.ics",
        operation_id="movies_calendar_ics",
        responses={200: {"content": {"text/calendar": {"schema": {"type": "string"}}}}},
    )
    async def movies_calendar_ics(
        request: Request,
        apikey: str | None = Query(default=None),
        past_days: int = Query(default=30, ge=0, le=365),
        future_days: int = Query(default=90, ge=1, le=730),
        unmonitored: bool = Query(default=False),
        _principal: Principal = Depends(get_calendar_principal),
    ) -> Response:
        _ = apikey  # Consumed and validated by get_calendar_principal
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            body = await svc.get_calendar_ics(
                session,
                past_days=past_days,
                future_days=future_days,
                include_unmonitored=unmonitored,
            )
        return Response(
            content=body,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'inline; filename="media-harvester-movies.ics"'},
        )

    # --- Cached Local Artwork Cover Route (Clarification Q5 & Principle II) ---

    @router.get(
        "/media-cover/{entity_type}/{tmdb_id}/{kind}",
        operation_id="movies_media_cover",
    )
    async def movies_media_cover(
        request: Request,
        entity_type: Literal["movies", "collections"],
        tmdb_id: int,
        kind: Literal["poster", "backdrop"],
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> FileResponse:
        svc = _get_movies_service(request)
        try:
            cover = svc.artwork_cache.cover_path(entity_type, tmdb_id, kind)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        exists = await asyncio.to_thread(cover.exists)
        if not exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Cached cover artwork not found."
            )
        return FileResponse(
            cover,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    # --- Exclusions & Isolated Movies Preferences ---

    @router.get(
        "/exclusions",
        response_model=list[MovieImportExclusionResponse],
        operation_id="movies_list_exclusions",
    )
    async def movies_list_exclusions(
        request: Request,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> list[MovieImportExclusionResponse]:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.list_exclusions(session)

    @router.delete(
        "/exclusions/{exclusion_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        operation_id="movies_delete_exclusion",
    )
    async def movies_delete_exclusion(
        request: Request,
        exclusion_id: str,
        _principal: Principal = Depends(require_media_access("movies", write=True)),
    ) -> Response:
        svc = _get_movies_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                await svc.delete_exclusion(session, exclusion_id)
        except MovieNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get(
        "/settings/preferences",
        response_model=MoviesPreferencesResponse,
        operation_id="movies_get_preferences",
    )
    async def movies_get_preferences(
        request: Request,
        _principal: Principal = Depends(require_media_access("movies", write=False)),
    ) -> MoviesPreferencesResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.get_preferences(session)

    @router.put(
        "/settings/preferences",
        response_model=MoviesPreferencesResponse,
        operation_id="movies_update_preferences",
    )
    async def movies_update_preferences(
        request: Request,
        body: MoviesPreferencesUpdateRequest,
        _admin: Principal = Depends(require_admin),
    ) -> MoviesPreferencesResponse:
        svc = _get_movies_service(request)
        db = _get_db(request)
        async with db.session() as session:
            return await svc.update_preferences(session, body)

    return router
