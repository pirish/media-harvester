"""FastAPI router for the Books (eBooks) Media Module mounted strictly at `/api/v1/books`."""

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
    TrackedDownloadDTO,
)
from media_harvester.media.books.schemas import (
    AddAuthorOrBookRequest,
    AuthorBulkDeleteRequest,
    AuthorBulkEditRequest,
    AuthorDetailDTO,
    AuthorSummaryDTO,
    AuthorUpdateRequest,
    BookBulkEditRequest,
    BookDetailDTO,
    BookGrabRequest,
    BookLookupResponse,
    BookMetadataProfileCreate,
    BookMetadataProfileDTO,
    BookMetadataProfileUpdate,
    BookReleasesResponse,
    BookRootFolderCreate,
    BookRootFolderDTO,
    BooksCalendarEntryDTO,
    BookSearchResultDTO,
    BookSeriesDTO,
    BooksImportResultDTO,
    BooksManualImportRequest,
    BooksNamingConfigDTO,
    BooksNamingConfigUpdate,
    BooksNamingPreviewRequest,
    BooksNamingPreviewResponse,
    BookStatus,
    BookSummaryDTO,
    BookUpdateRequest,
    BulkOperationResultDTO,
    DiskSyncResultDTO,
    LibraryImportCommitRequest,
    LibraryImportCommitResponse,
    LibraryImportScanRequest,
    LibraryImportScanResponse,
    OrganizeApplyResponse,
    OrganizePreviewRequest,
    OrganizePreviewResponse,
    SeriesUpdateRequest,
    WantedSearchRequest,
)
from media_harvester.media.books.service import (
    BooksConflictError,
    BooksMetadataUnavailableError,
    BooksNotFoundError,
    BooksService,
)


def _svc(request: Request) -> BooksService:
    svc: BooksService | None = getattr(request.app.state, "books_service", None)
    if svc is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Books service is not initialized.",
        )
    return svc


def _transport(request: Request) -> object:
    return getattr(request.app.state, "plugin_http_transport", None)


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, BooksNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, (BooksConflictError, ValueError, DownloadBlocklistedError)):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, (BooksMetadataUnavailableError, DownloadClientUnavailableError)):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))


def build_books_router() -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------------
    # Metadata Lookup & Internal Cover Cache
    # ------------------------------------------------------------------

    @router.get("/lookup", response_model=BookLookupResponse)
    async def lookup_books_metadata(
        request: Request,
        q: str = Query(..., min_length=1),
        mode: Literal["auto", "isbn", "title", "author"] = Query(default="auto"),
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> BookLookupResponse:
        try:
            return await _svc(request).lookup_metadata(
                q,
                mode=mode,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.get("/artwork/{cache_key}")
    async def get_cached_book_cover(
        cache_key: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> FileResponse:
        try:
            target = _svc(request).get_cached_cover_path(cache_key)
            return FileResponse(path=target, media_type="image/jpeg")
        except Exception as exc:
            raise _handle_error(exc) from exc

    # ------------------------------------------------------------------
    # Root Folders (Admin write, Readonly read)
    # ------------------------------------------------------------------

    @router.get("/root-folders", response_model=list[BookRootFolderDTO])
    async def list_books_root_folders(
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> list[BookRootFolderDTO]:
        return await _svc(request).list_root_folders()

    @router.post(
        "/root-folders",
        response_model=BookRootFolderDTO,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_books_root_folder(
        req: BookRootFolderCreate,
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> BookRootFolderDTO:
        try:
            return await _svc(request).create_root_folder(req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.delete("/root-folders/{root_folder_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_books_root_folder(
        root_folder_id: str,
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> Response:
        try:
            await _svc(request).delete_root_folder(root_folder_id)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            raise _handle_error(exc) from exc

    # ------------------------------------------------------------------
    # Book Metadata Profiles (`FR-003`, `Q4`)
    # ------------------------------------------------------------------

    @router.get("/metadata-profiles", response_model=list[BookMetadataProfileDTO])
    async def list_books_metadata_profiles(
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> list[BookMetadataProfileDTO]:
        return await _svc(request).list_metadata_profiles()

    @router.post(
        "/metadata-profiles",
        response_model=BookMetadataProfileDTO,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_books_metadata_profile(
        req: BookMetadataProfileCreate,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BookMetadataProfileDTO:
        try:
            return await _svc(request).create_metadata_profile(req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.put("/metadata-profiles/{profile_id}", response_model=BookMetadataProfileDTO)
    async def update_books_metadata_profile(
        profile_id: str,
        req: BookMetadataProfileUpdate,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BookMetadataProfileDTO:
        try:
            return await _svc(request).update_metadata_profile(profile_id, req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.delete("/metadata-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_books_metadata_profile(
        profile_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> Response:
        try:
            await _svc(request).delete_metadata_profile(profile_id)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            raise _handle_error(exc) from exc

    # ------------------------------------------------------------------
    # Naming & Multi-Format Bundle Policy (`FR-008`, `FR-009`, `Q2`)
    # ------------------------------------------------------------------

    @router.get("/naming", response_model=BooksNamingConfigDTO)
    async def get_books_naming_config(
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> BooksNamingConfigDTO:
        return await _svc(request).get_naming_config()

    @router.put("/naming", response_model=BooksNamingConfigDTO)
    async def update_books_naming_config(
        req: BooksNamingConfigUpdate,
        request: Request,
        principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BooksNamingConfigDTO:
        # Filesystem-sensitive import settings require admin when RBAC is active
        if (
            req.multi_format_policy is not None or req.flat_folder_mode is not None
        ) and principal.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Admin role is required to modify multi-format or "
                    "flat-folder import settings."
                ),
            )
        return await _svc(request).update_naming_config(req)

    @router.post("/naming/preview", response_model=BooksNamingPreviewResponse)
    async def preview_books_naming_config(
        req: BooksNamingPreviewRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> BooksNamingPreviewResponse:
        return _svc(request).preview_naming(req)

    # ------------------------------------------------------------------
    # Authors, Series & Bulk Operations
    # ------------------------------------------------------------------

    @router.get("/authors", response_model=list[AuthorSummaryDTO])
    async def list_books_authors(
        request: Request,
        search: str | None = None,
        monitored: bool | None = None,
        quality_profile_id: str | None = None,
        metadata_profile_id: str | None = None,
        root_folder_id: str | None = None,
        tag: str | None = None,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> list[AuthorSummaryDTO]:
        return await _svc(request).list_authors(
            search=search,
            monitored=monitored,
            quality_profile_id=quality_profile_id,
            metadata_profile_id=metadata_profile_id,
            root_folder_id=root_folder_id,
            tag=tag,
        )

    @router.post("/authors", response_model=AuthorDetailDTO, status_code=status.HTTP_201_CREATED)
    async def add_books_author_or_book(
        req: AddAuthorOrBookRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> AuthorDetailDTO:
        try:
            return await _svc(request).add_author_or_book(
                req,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.put("/authors/bulk", response_model=BulkOperationResultDTO)
    async def bulk_edit_books_authors(
        req: AuthorBulkEditRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BulkOperationResultDTO:
        try:
            return await _svc(request).bulk_edit_authors(req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.delete("/authors/bulk", response_model=BulkOperationResultDTO)
    async def bulk_delete_books_authors(
        req: AuthorBulkDeleteRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BulkOperationResultDTO:
        try:
            return await _svc(request).bulk_delete_authors(req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.get("/authors/{author_id}", response_model=AuthorDetailDTO)
    async def get_books_author_detail(
        author_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> AuthorDetailDTO:
        try:
            return await _svc(request).get_author_detail(author_id)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.put("/authors/{author_id}", response_model=AuthorDetailDTO)
    async def update_books_author(
        author_id: str,
        req: AuthorUpdateRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> AuthorDetailDTO:
        try:
            return await _svc(request).update_author(author_id, req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.delete("/authors/{author_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_books_author(
        author_id: str,
        request: Request,
        delete_files: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> Response:
        try:
            await _svc(request).delete_author(author_id, delete_files=delete_files)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/authors/{author_id}/refresh", response_model=AuthorDetailDTO)
    async def refresh_books_author(
        author_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> AuthorDetailDTO:
        try:
            return await _svc(request).refresh_author_metadata(
                author_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/authors/{author_id}/search", response_model=BookSearchResultDTO)
    async def search_books_author(
        author_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BookSearchResultDTO:
        try:
            return await _svc(request).search_author(
                author_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.put("/series/{series_id}", response_model=BookSeriesDTO)
    async def update_books_series(
        series_id: str,
        req: SeriesUpdateRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BookSeriesDTO:
        try:
            return await _svc(request).update_series(series_id, req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/series/{series_id}/search", response_model=BookSearchResultDTO)
    async def search_books_series(
        series_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BookSearchResultDTO:
        try:
            return await _svc(request).search_series(
                series_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    # ------------------------------------------------------------------
    # Books, Releases, Grab & Manual Import
    # ------------------------------------------------------------------

    @router.get("/books", response_model=list[BookSummaryDTO])
    async def list_books_items(
        request: Request,
        author_id: str | None = None,
        series_id: str | None = None,
        status_filter: BookStatus | None = Query(default=None, alias="status"),
        monitored: bool | None = None,
        format_filter: str | None = Query(default=None, alias="format"),
        language: str | None = None,
        search: str | None = None,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> list[BookSummaryDTO]:
        return await _svc(request).list_books(
            author_id=author_id,
            series_id=series_id,
            status=status_filter,
            monitored=monitored,
            book_format=format_filter,
            language=language,
            search=search,
        )

    @router.put("/books/bulk", response_model=BulkOperationResultDTO)
    async def bulk_edit_books_items(
        req: BookBulkEditRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BulkOperationResultDTO:
        return await _svc(request).bulk_edit_books(req)

    @router.get("/books/{book_id}", response_model=BookDetailDTO)
    async def get_books_item_detail(
        book_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> BookDetailDTO:
        try:
            return await _svc(request).get_book_detail(book_id)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.put("/books/{book_id}", response_model=BookDetailDTO)
    async def update_books_item(
        book_id: str,
        req: BookUpdateRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BookDetailDTO:
        try:
            return await _svc(request).update_book(book_id, req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.delete("/books/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_books_item(
        book_id: str,
        request: Request,
        delete_files: bool = Query(default=False),
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> Response:
        try:
            await _svc(request).delete_book(book_id, delete_files=delete_files)
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.get("/books/{book_id}/releases", response_model=BookReleasesResponse)
    async def list_books_item_releases(
        book_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> BookReleasesResponse:
        try:
            return await _svc(request).get_book_releases(
                book_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/books/{book_id}/search", response_model=BookSearchResultDTO)
    async def search_books_item(
        book_id: str,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BookSearchResultDTO:
        try:
            return await _svc(request).search_book(
                book_id,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/books/{book_id}/grab", response_model=TrackedDownloadDTO)
    async def grab_books_item(
        book_id: str,
        req: BookGrabRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> TrackedDownloadDTO:
        try:
            return await _svc(request).grab_book_release(
                book_id,
                req,
                is_interactive=True,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/manual-import", response_model=BooksImportResultDTO)
    async def manual_import_books(
        req: BooksManualImportRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BooksImportResultDTO:
        try:
            return await _svc(request).manual_import(req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    # ------------------------------------------------------------------
    # Organize / Rename, Two-Step Library Scanner & Disk Sync
    # ------------------------------------------------------------------

    @router.post("/organize/preview", response_model=OrganizePreviewResponse)
    async def preview_books_organize(
        req: OrganizePreviewRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> OrganizePreviewResponse:
        return await _svc(request).preview_organize(req)

    @router.post("/organize/apply", response_model=OrganizeApplyResponse)
    async def apply_books_organize(
        req: OrganizePreviewRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> OrganizeApplyResponse:
        return await _svc(request).apply_organize(req)

    @router.post("/library-import/scan", response_model=LibraryImportScanResponse)
    async def scan_books_library_import(
        req: LibraryImportScanRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> LibraryImportScanResponse:
        try:
            return await _svc(request).scan_library_import(
                req,
                transport=_transport(request),  # type: ignore[arg-type]
            )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/library-import/commit", response_model=LibraryImportCommitResponse)
    async def commit_books_library_import(
        req: LibraryImportCommitRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> LibraryImportCommitResponse:
        try:
            return await _svc(request).commit_library_import(req)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/disk-sync", response_model=DiskSyncResultDTO)
    async def run_books_disk_sync(
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> DiskSyncResultDTO:
        return await _svc(request).run_disk_sync()

    # ------------------------------------------------------------------
    # Calendar (JSON + .ics) & Wanted
    # ------------------------------------------------------------------

    @router.get("/calendar", response_model=list[BooksCalendarEntryDTO])
    async def list_books_calendar(
        request: Request,
        start: date | None = None,
        end: date | None = None,
        monitored_only: bool = Query(default=True),
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> list[BooksCalendarEntryDTO]:
        return await _svc(request).list_calendar(
            start=start, end=end, monitored_only=monitored_only
        )

    @router.get("/calendar.ics")
    async def get_books_calendar_ics(
        request: Request,
        monitored_only: bool = Query(default=True),
        _principal: Principal = Depends(require_calendar_access("books")),
    ) -> Response:
        ics_text = await _svc(request).render_calendar_ics(monitored_only=monitored_only)
        return Response(content=ics_text, media_type="text/calendar; charset=utf-8")

    @router.get("/wanted/missing", response_model=list[BookSummaryDTO])
    async def list_books_wanted_missing(
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> list[BookSummaryDTO]:
        return await _svc(request).list_wanted_missing()

    @router.get("/wanted/cutoff-unmet", response_model=list[BookSummaryDTO])
    async def list_books_wanted_cutoff_unmet(
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=False)),
    ) -> list[BookSummaryDTO]:
        return await _svc(request).list_wanted_cutoff_unmet()

    @router.post("/wanted/search", response_model=BookSearchResultDTO)
    async def search_books_wanted(
        req: WantedSearchRequest,
        request: Request,
        _principal: Principal = Depends(require_media_access("books", write=True)),
    ) -> BookSearchResultDTO:
        return await _svc(request).search_wanted(
            req,
            transport=_transport(request),  # type: ignore[arg-type]
        )

    return router
