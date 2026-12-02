"""FastAPI router for the Music Media Module mounted strictly at `/api/v1/music`."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import (
    require_admin,
    require_calendar_access,
    require_media_access,
)
from media_harvester.core.downloads.models import (
    DownloadBlocklistedError,
    DownloadClientUnavailableError,
)
from media_harvester.media.music.schemas import (
    MusicAlbumDetailDTO,
    MusicAlbumUpdate,
    MusicArtistCreate,
    MusicArtistDetailDTO,
    MusicArtistSummaryDTO,
    MusicArtistUpdate,
    MusicAutoSearchResponse,
    MusicBulkDeleteRequest,
    MusicBulkDeleteResponse,
    MusicBulkEditRequest,
    MusicBulkEditResponse,
    MusicCalendarEventDTO,
    MusicGrabRequest,
    MusicGrabResponse,
    MusicInteractiveSearchResponse,
    MusicLibraryCommitRequest,
    MusicLibraryCommitResponse,
    MusicLibraryScanRequest,
    MusicLibraryScanResponse,
    MusicManualImportRequest,
    MusicManualImportResponse,
    MusicMetadataProfileCreate,
    MusicMetadataProfileDTO,
    MusicMetadataProfileUpdate,
    MusicNamingPreviewRequest,
    MusicNamingPreviewResponse,
    MusicOrganizeApplyResponse,
    MusicOrganizePreviewResponse,
    MusicOrganizeRequest,
    MusicRootFolderCreate,
    MusicRootFolderDTO,
    MusicSearchResultDTO,
    MusicSettingsDTO,
    MusicSettingsUpdate,
    MusicWantedListResponse,
    MusicWantedSearchRequest,
)
from media_harvester.media.music.service import (
    MusicConflictError,
    MusicMetadataUnavailableError,
    MusicNotFoundError,
    MusicService,
)


def _svc(request: Request) -> MusicService:
    svc: MusicService | None = getattr(request.app.state, "music_service", None)
    if svc is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Music service is not initialized.",
        )
    return svc


def _transport(request: Request) -> object:
    return getattr(request.app.state, "plugin_http_transport", None)


def _handle_domain_error(exc: Exception) -> HTTPException:
    if isinstance(exc, MusicNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (MusicConflictError, ValueError, DownloadBlocklistedError)):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, (MusicMetadataUnavailableError, DownloadClientUnavailableError)):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


def build_music_router() -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------------
    # Metadata Search & Internal Artwork Cache
    # ------------------------------------------------------------------

    @router.get("/search", response_model=list[MusicSearchResultDTO])
    async def search_music_metadata(
        request: Request,
        q: str = Query(..., min_length=1),
        entity: Literal["artist", "album"] = Query(default="artist"),
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> list[MusicSearchResultDTO]:
        try:
            return await _svc(request).search_metadata(
                q,
                entity=entity,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.get("/artwork/{kind}/{key}")
    async def get_cached_music_artwork(
        kind: str,
        key: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> FileResponse:
        path = _svc(request).resolve_cached_artwork_path(kind, key)
        if path is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artwork not found.")
        return FileResponse(path)

    # ------------------------------------------------------------------
    # Music Root Folders (`admin` writes)
    # ------------------------------------------------------------------

    @router.get("/root-folders", response_model=list[MusicRootFolderDTO])
    async def list_music_root_folders(
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> list[MusicRootFolderDTO]:
        return await _svc(request).list_root_folders()

    @router.post(
        "/root-folders",
        response_model=MusicRootFolderDTO,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_music_root_folder(
        payload: MusicRootFolderCreate,
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> MusicRootFolderDTO:
        try:
            return await _svc(request).create_root_folder(payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.delete("/root-folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_music_root_folder(
        folder_id: str,
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> Response:
        try:
            await _svc(request).delete_root_folder(folder_id)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    # ------------------------------------------------------------------
    # Metadata Profiles (`curator` writes + Q3 retroactivity)
    # ------------------------------------------------------------------

    @router.get("/metadata-profiles", response_model=list[MusicMetadataProfileDTO])
    async def list_music_metadata_profiles(
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> list[MusicMetadataProfileDTO]:
        return await _svc(request).list_metadata_profiles()

    @router.post(
        "/metadata-profiles",
        response_model=MusicMetadataProfileDTO,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_music_metadata_profile(
        payload: MusicMetadataProfileCreate,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicMetadataProfileDTO:
        try:
            return await _svc(request).create_metadata_profile(payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.patch("/metadata-profiles/{profile_id}", response_model=MusicMetadataProfileDTO)
    async def update_music_metadata_profile(
        profile_id: str,
        payload: MusicMetadataProfileUpdate,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicMetadataProfileDTO:
        try:
            return await _svc(request).update_metadata_profile(profile_id, payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.delete("/metadata-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_music_metadata_profile(
        profile_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> Response:
        try:
            await _svc(request).delete_metadata_profile(profile_id)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    # ------------------------------------------------------------------
    # Isolated Music Settings & Live 4-Scenario Naming Preview
    # ------------------------------------------------------------------

    @router.get("/settings", response_model=MusicSettingsDTO)
    async def get_music_settings(
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> MusicSettingsDTO:
        return await _svc(request).get_settings()

    @router.patch("/settings", response_model=MusicSettingsDTO)
    async def update_music_settings(
        payload: MusicSettingsUpdate,
        request: Request,
        principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicSettingsDTO:
        if payload.companion_file_extensions is not None and principal.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only administrators may modify Music companion file allowlist settings.",
            )
        try:
            return await _svc(request).update_settings(payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/naming/preview", response_model=MusicNamingPreviewResponse)
    async def preview_music_naming(
        request: Request,
        payload: MusicNamingPreviewRequest | None = None,
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> MusicNamingPreviewResponse:
        return await _svc(request).preview_naming(payload)

    # ------------------------------------------------------------------
    # Artists & Bulk Actions
    # ------------------------------------------------------------------

    @router.get("/artists", response_model=list[MusicArtistSummaryDTO])
    async def list_music_artists(
        request: Request,
        search: str | None = None,
        monitored: bool | None = None,
        quality_profile_id: str | None = None,
        metadata_profile_id: str | None = None,
        root_folder_id: str | None = None,
        tag: str | None = None,
        sort_by: str = "sort_name",
        sort_dir: Literal["asc", "desc"] = "asc",
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> list[MusicArtistSummaryDTO]:
        return await _svc(request).list_artists(
            search=search,
            monitored=monitored,
            quality_profile_id=quality_profile_id,
            metadata_profile_id=metadata_profile_id,
            root_folder_id=root_folder_id,
            tag=tag,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )

    @router.post(
        "/artists",
        response_model=MusicArtistDetailDTO,
        status_code=status.HTTP_201_CREATED,
    )
    async def add_music_artist(
        payload: MusicArtistCreate,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicArtistDetailDTO:
        try:
            return await _svc(request).add_artist(
                payload,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/artists/bulk-edit", response_model=MusicBulkEditResponse)
    async def bulk_edit_music_artists(
        payload: MusicBulkEditRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicBulkEditResponse:
        try:
            return await _svc(request).bulk_edit_artists(payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/artists/bulk-delete", response_model=MusicBulkDeleteResponse)
    async def bulk_delete_music_artists(
        payload: MusicBulkDeleteRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicBulkDeleteResponse:
        try:
            return await _svc(request).bulk_delete_artists(payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.get("/artists/{artist_id}", response_model=MusicArtistDetailDTO)
    async def get_music_artist(
        artist_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> MusicArtistDetailDTO:
        try:
            return await _svc(request).get_artist_detail(artist_id)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.patch("/artists/{artist_id}", response_model=MusicArtistDetailDTO)
    async def update_music_artist(
        artist_id: str,
        payload: MusicArtistUpdate,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicArtistDetailDTO:
        try:
            return await _svc(request).update_artist(artist_id, payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.delete("/artists/{artist_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_music_artist(
        artist_id: str,
        request: Request,
        delete_files: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> Response:
        try:
            await _svc(request).delete_artist(artist_id, delete_files=delete_files)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/artists/{artist_id}/refresh", response_model=MusicArtistDetailDTO)
    async def refresh_music_artist(
        artist_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicArtistDetailDTO:
        try:
            return await _svc(request).refresh_artist(
                artist_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/artists/{artist_id}/search", response_model=MusicAutoSearchResponse)
    async def search_music_artist(
        artist_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicAutoSearchResponse:
        try:
            return await _svc(request).search_artist_missing(
                artist_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    # ------------------------------------------------------------------
    # Albums, Editions, Search, Grab & TrackFile Deletion
    # ------------------------------------------------------------------

    @router.get("/albums/{album_id}", response_model=MusicAlbumDetailDTO)
    async def get_music_album(
        album_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> MusicAlbumDetailDTO:
        try:
            return await _svc(request).get_album_detail(
                album_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.patch("/albums/{album_id}", response_model=MusicAlbumDetailDTO)
    async def update_music_album(
        album_id: str,
        payload: MusicAlbumUpdate,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicAlbumDetailDTO:
        try:
            return await _svc(request).update_album(album_id, payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.delete(
        "/albums/{album_id}/files/{track_file_id}", status_code=status.HTTP_204_NO_CONTENT
    )
    async def delete_music_track_file(
        album_id: str,
        track_file_id: str,
        request: Request,
        delete_from_disk: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> Response:
        try:
            await _svc(request).delete_track_file(
                album_id, track_file_id, delete_from_disk=delete_from_disk
            )
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/albums/{album_id}/search", response_model=MusicGrabResponse)
    async def auto_search_music_album(
        album_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicGrabResponse:
        try:
            return await _svc(request).auto_search_album(
                album_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.get(
        "/albums/{album_id}/interactive-search", response_model=MusicInteractiveSearchResponse
    )
    async def interactive_search_music_album(
        album_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> MusicInteractiveSearchResponse:
        try:
            return await _svc(request).interactive_search_album(
                album_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/albums/{album_id}/grab", response_model=MusicGrabResponse)
    async def grab_music_album(
        album_id: str,
        payload: MusicGrabRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicGrabResponse:
        try:
            return await _svc(request).grab_album_release(
                album_id,
                payload,
                is_interactive=True,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    # ------------------------------------------------------------------
    # Manual Import, Two-Step Library Import Scanner & Organize/Rename
    # ------------------------------------------------------------------

    @router.post("/manual-import", response_model=MusicManualImportResponse)
    async def manual_import_music(
        payload: MusicManualImportRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicManualImportResponse:
        try:
            return await _svc(request).manual_import(payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/library-import/scan", response_model=MusicLibraryScanResponse)
    async def scan_music_library(
        payload: MusicLibraryScanRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicLibraryScanResponse:
        try:
            return await _svc(request).scan_library_import(
                payload,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/library-import/commit", response_model=MusicLibraryCommitResponse)
    async def commit_music_library(
        payload: MusicLibraryCommitRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicLibraryCommitResponse:
        try:
            return await _svc(request).commit_library_import(
                payload,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/organize/preview", response_model=MusicOrganizePreviewResponse)
    async def preview_music_organize(
        payload: MusicOrganizeRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicOrganizePreviewResponse:
        try:
            return await _svc(request).preview_organize(payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    @router.post("/organize/apply", response_model=MusicOrganizeApplyResponse)
    async def apply_music_organize(
        payload: MusicOrganizeRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicOrganizeApplyResponse:
        try:
            return await _svc(request).apply_organize(payload)
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    # ------------------------------------------------------------------
    # Calendar & Wanted
    # ------------------------------------------------------------------

    @router.get("/calendar", response_model=list[MusicCalendarEventDTO])
    async def get_music_calendar(
        request: Request,
        start: date | None = None,
        end: date | None = None,
        monitored_only: bool = True,
        primary_types: list[str] | None = Query(default=None),
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> list[MusicCalendarEventDTO]:
        return await _svc(request).get_calendar(
            start=start,
            end=end,
            monitored_only=monitored_only,
            primary_types=primary_types,
        )

    @router.get("/calendar.ics")
    async def get_music_calendar_ics(
        request: Request,
        start: date | None = None,
        end: date | None = None,
        monitored_only: bool = True,
        primary_types: list[str] | None = Query(default=None),
        _principal: Principal = Depends(require_calendar_access("music")),
    ) -> Response:
        body = await _svc(request).get_calendar_ics(
            start=start,
            end=end,
            monitored_only=monitored_only,
            primary_types=primary_types,
        )
        return Response(
            content=body,
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'inline; filename="media-harvester-music.ics"'},
        )

    @router.get("/wanted/missing", response_model=MusicWantedListResponse)
    async def list_wanted_missing_albums(
        request: Request,
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=50, ge=1, le=200),
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> MusicWantedListResponse:
        return await _svc(request).list_wanted(mode="missing", page=page, page_size=page_size)

    @router.get("/wanted/cutoff-unmet", response_model=MusicWantedListResponse)
    async def list_wanted_cutoff_unmet_albums(
        request: Request,
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=50, ge=1, le=200),
        _principal: Principal = Depends(require_media_access("music", write=False)),
    ) -> MusicWantedListResponse:
        return await _svc(request).list_wanted(mode="cutoff_unmet", page=page, page_size=page_size)

    @router.post("/wanted/search", response_model=MusicAutoSearchResponse)
    async def search_wanted_albums(
        payload: MusicWantedSearchRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("music", write=True)),
    ) -> MusicAutoSearchResponse:
        try:
            return await _svc(request).wanted_batch_search(
                payload,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_domain_error(exc) from exc

    return router
