"""Strict Pydantic v2 API DTOs for the Books (eBooks) Media Module (`010-media-books`)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from media_harvester.core.decisions.models import EvaluatedCandidateDTO

BookMonitorPolicy = Literal[
    "all_books",
    "future_books",
    "specific_book",
    "series_books",
    "none",
]

MultiFormatPolicy = Literal[
    "import_best_format_only",
    "import_all_allowed_formats",
]

BookStatus = Literal[
    "unreleased",
    "downloading",
    "owned",
    "missing",
    "unmonitored",
]


# ---------------------------------------------------------------------------
# Root Folders
# ---------------------------------------------------------------------------


class BookRootFolderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=1024)
    label: str = Field(default="", max_length=128)
    is_default: bool = False


class BookRootFolderDTO(BaseModel):
    id: str
    path: str
    label: str
    is_default: bool
    accessible: bool = True
    free_space_bytes: int | None = None
    total_space_bytes: int | None = None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Book Metadata Profiles (`FR-003`, `Q4`)
# ---------------------------------------------------------------------------


class BookMetadataProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    is_default: bool = False
    allowed_languages: list[str] = Field(default_factory=lambda: ["en"])
    min_pages: int = Field(default=30, ge=0, le=50000)
    skip_missing_isbn: bool = False
    skip_summaries: bool = True
    skip_box_sets: bool = False


class BookMetadataProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    is_default: bool | None = None
    allowed_languages: list[str] | None = None
    min_pages: int | None = Field(default=None, ge=0, le=50000)
    skip_missing_isbn: bool | None = None
    skip_summaries: bool | None = None
    skip_box_sets: bool | None = None


class BookMetadataProfileDTO(BaseModel):
    id: str
    name: str
    is_default: bool
    allowed_languages: list[str]
    min_pages: int
    skip_missing_isbn: bool
    skip_summaries: bool
    skip_box_sets: bool
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Books Naming & Multi-Format Import Config (`FR-008`, `FR-009`, `Q2`)
# ---------------------------------------------------------------------------


class BooksNamingConfigDTO(BaseModel):
    rename_books: bool = True
    flat_folder_mode: bool = False
    author_folder_format: str = "{Author Name}"
    book_folder_format: str = "{Book Series}/{Book SeriesPosition} - {Book Title} ({Release Year})"
    book_file_format: str = "{Book Title} - {Author Name}"
    illegal_char_replacement: str = "-"
    multi_format_policy: MultiFormatPolicy = "import_best_format_only"
    updated_at: datetime | None = None


class BooksNamingConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rename_books: bool | None = None
    flat_folder_mode: bool | None = None
    author_folder_format: str | None = Field(default=None, max_length=512)
    book_folder_format: str | None = Field(default=None, max_length=512)
    book_file_format: str | None = Field(default=None, max_length=512)
    illegal_char_replacement: str | None = Field(default=None, max_length=16)
    multi_format_policy: MultiFormatPolicy | None = None


class BooksNamingPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flat_folder_mode: bool = False
    author_folder_format: str = "{Author Name}"
    book_folder_format: str = "{Book Series}/{Book SeriesPosition} - {Book Title} ({Release Year})"
    book_file_format: str = "{Book Title} - {Author Name}"
    illegal_char_replacement: str = "-"


class BooksNamingPreviewResponse(BaseModel):
    standalone_book_path: str
    series_book_path: str
    flat_dropin_path: str
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Metadata Lookup (`FR-002`, `Q1`)
# ---------------------------------------------------------------------------


class BookLookupEditionDTO(BaseModel):
    external_id: str | None = None
    isbn10: str | None = None
    isbn13: str | None = None
    asin: str | None = None
    title: str
    edition_notes: str = ""
    language: str = "en"
    publisher: str = ""
    page_count: int | None = None
    publication_date: date | None = None
    format_type: str = "ebook"
    cover_url: str | None = None
    completeness_score: int = 0


class BookLookupResultDTO(BaseModel):
    provider: str
    result_type: Literal["book", "author"] = "book"
    external_id: str
    author_external_id: str | None = None
    author_name: str
    title: str
    overview: str = ""
    release_year: int | None = None
    release_date: date | None = None
    series_title: str | None = None
    series_position: str | None = None
    isbn10: str | None = None
    isbn13: str | None = None
    language: str = "en"
    page_count: int | None = None
    cover_url: str | None = None
    in_library: bool = False
    existing_author_id: str | None = None
    existing_book_id: str | None = None
    editions: list[BookLookupEditionDTO] = Field(default_factory=list)


class BookLookupResponse(BaseModel):
    query: str
    provider_used: str | None = None
    results: list[BookLookupResultDTO] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Core Entities: Edition, File, Book, Series, Author
# ---------------------------------------------------------------------------


class BookEditionDTO(BaseModel):
    id: str
    book_id: str
    external_id: str | None = None
    isbn10: str | None = None
    isbn13: str | None = None
    asin: str | None = None
    title: str
    edition_notes: str = ""
    language: str = "en"
    publisher: str = ""
    page_count: int | None = None
    publication_date: date | None = None
    format_type: str = "ebook"
    cover_url: str | None = None
    completeness_score: int = 0


class BookFileDTO(BaseModel):
    id: str
    book_id: str
    edition_id: str | None = None
    root_folder_id: str
    relative_path: str
    size_bytes: int
    format: str
    quality_id: str
    quality_title: str
    release_group: str | None = None
    embedded_metadata: dict[str, Any] = Field(default_factory=dict)
    imported_at: datetime


class BookSummaryDTO(BaseModel):
    id: str
    author_id: str
    author_name: str = ""
    series_id: str | None = None
    series_title: str | None = None
    series_position: str | None = None
    series_position_num: float | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    local_only: bool = False
    title: str
    sort_title: str
    overview: str = ""
    release_date: date | None = None
    release_year: int | None = None
    is_omnibus: bool = False
    cover_url: str | None = None
    monitored: bool
    selected_edition_id: str | None = None
    selected_edition_isbn13: str | None = None
    selected_edition_language: str = "en"
    status: BookStatus = "missing"
    owned_formats: list[str] = Field(default_factory=list)
    best_quality_id: str | None = None
    best_quality_title: str | None = None
    cutoff_met: bool = False
    file_count: int = 0
    size_bytes: int = 0
    tags: list[str] = Field(default_factory=list)


class BookDetailDTO(BookSummaryDTO):
    editions: list[BookEditionDTO] = Field(default_factory=list)
    files: list[BookFileDTO] = Field(default_factory=list)
    history: list[dict[str, Any]] = Field(default_factory=list)


class BookSeriesDTO(BaseModel):
    id: str
    author_id: str
    external_id: str | None = None
    title: str
    description: str = ""
    monitored: bool = True
    book_count: int = 0
    owned_count: int = 0
    books: list[BookSummaryDTO] = Field(default_factory=list)


class AuthorSummaryDTO(BaseModel):
    id: str
    external_ids: dict[str, str] = Field(default_factory=dict)
    primary_provider: str = "openlibrary"
    local_only: bool = False
    name: str
    sort_name: str
    bio: str = ""
    cover_url: str | None = None
    monitored: bool
    monitor_policy: BookMonitorPolicy = "all_books"
    quality_profile_id: str
    metadata_profile_id: str
    root_folder_id: str
    folder_path: str
    tags: list[str] = Field(default_factory=list)
    book_count: int = 0
    monitored_book_count: int = 0
    owned_book_count: int = 0
    total_size_bytes: int = 0
    last_refreshed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AuthorDetailDTO(AuthorSummaryDTO):
    series: list[BookSeriesDTO] = Field(default_factory=list)
    standalone_books: list[BookSummaryDTO] = Field(default_factory=list)
    books: list[BookSummaryDTO] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Author / Book / Series Requests
# ---------------------------------------------------------------------------


class AddAuthorOrBookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = "openlibrary"
    author_external_id: str | None = None
    book_external_id: str | None = None
    isbn: str | None = None
    author_name: str | None = None
    book_title: str | None = None
    root_folder_id: str | None = None
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    monitored: bool = True
    monitor_policy: BookMonitorPolicy = "specific_book"
    selected_series_title: str | None = None
    search_on_add: bool = False
    tags: list[str] = Field(default_factory=list)


class AuthorUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monitored: bool | None = None
    monitor_policy: BookMonitorPolicy | None = None
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    tags: list[str] | None = None


class BookUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monitored: bool | None = None
    selected_edition_id: str | None = None
    is_omnibus: bool | None = None
    tags: list[str] | None = None


class SeriesUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monitored: bool
    apply_to_unowned_books: bool = True


class AuthorBulkEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    author_ids: list[str] = Field(min_length=1)
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    monitored: bool | None = None
    add_tags: list[str] = Field(default_factory=list)
    remove_tags: list[str] = Field(default_factory=list)


class AuthorBulkDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    author_ids: list[str] = Field(min_length=1)
    delete_files: bool = False


class BookBulkEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    book_ids: list[str] = Field(min_length=1)
    monitored: bool | None = None
    add_tags: list[str] = Field(default_factory=list)
    remove_tags: list[str] = Field(default_factory=list)


class BulkOperationResultDTO(BaseModel):
    updated_count: int = 0
    deleted_count: int = 0
    re_evaluated_books: int = 0
    moved_files: int = 0


# ---------------------------------------------------------------------------
# Search, Grab & Manual Import (`FR-007`, `FR-008`, `Q2`, `Q5`)
# ---------------------------------------------------------------------------


class BookReleasesResponse(BaseModel):
    book_id: str
    book_title: str
    candidates: list[EvaluatedCandidateDTO] = Field(default_factory=list)


class BookGrabRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guid: str
    indexer_id: str = ""
    title: str
    protocol: Literal["torrent", "usenet"] = "torrent"
    download_url: str | None = None
    magnet_uri: str | None = None
    info_hash: str | None = None
    size_bytes: int | None = None


class BookSearchResultDTO(BaseModel):
    searched_books: int = 0
    candidates_found: int = 0
    grabbed_count: int = 0
    grabbed_titles: list[str] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)


class BooksManualImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_path: str = Field(min_length=1)
    book_id: str
    edition_id: str | None = None
    tracked_download_id: str | None = None
    protocol: Literal["torrent", "usenet"] = "torrent"
    override_validation: bool = False
    override_reason: str | None = None


class BooksImportResultDTO(BaseModel):
    imported: bool
    status: str
    book_id: str
    imported_files: list[BookFileDTO] = Field(default_factory=list)
    replaced_files: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    rejection_code: str | None = None
    message: str = ""


# ---------------------------------------------------------------------------
# Organize / Rename, Library Import Scanner & Disk Sync (`FR-010`)
# ---------------------------------------------------------------------------


class OrganizePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    author_id: str | None = None
    book_id: str | None = None


class OrganizeChangeDTO(BaseModel):
    book_file_id: str
    book_id: str
    book_title: str
    current_relative_path: str
    target_relative_path: str
    changed: bool


class OrganizePreviewResponse(BaseModel):
    changes: list[OrganizeChangeDTO] = Field(default_factory=list)
    changed_count: int = 0


class OrganizeApplyResponse(BaseModel):
    renamed_count: int = 0
    skipped_count: int = 0
    errors: list[str] = Field(default_factory=list)


class LibraryImportScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_folder_id: str | None = None
    path: str | None = None


class LibraryImportCandidateDTO(BaseModel):
    source_path: str
    relative_path: str
    size_bytes: int
    format: str
    embedded_title: str | None = None
    embedded_author: str | None = None
    embedded_isbn: str | None = None
    embedded_language: str | None = None
    embedded_page_count: int | None = None
    valid: bool = True
    validation_error: str | None = None
    match_status: Literal["matched", "unmatched", "already_tracked", "invalid"] = "unmatched"
    proposed_provider: str | None = None
    proposed_author_external_id: str | None = None
    proposed_book_external_id: str | None = None
    proposed_author_name: str | None = None
    proposed_book_title: str | None = None
    proposed_series_title: str | None = None
    proposed_series_position: str | None = None
    proposed_release_year: int | None = None
    proposed_isbn13: str | None = None
    proposed_language: str = "en"


class LibraryImportScanResponse(BaseModel):
    root_folder_id: str | None = None
    scanned_path: str
    total_files: int = 0
    matched_count: int = 0
    unmatched_count: int = 0
    already_tracked_count: int = 0
    invalid_count: int = 0
    candidates: list[LibraryImportCandidateDTO] = Field(default_factory=list)


class LibraryImportCommitItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_path: str
    provider: str | None = None
    author_external_id: str | None = None
    book_external_id: str | None = None
    author_name: str | None = None
    book_title: str | None = None
    series_title: str | None = None
    series_position: str | None = None
    release_year: int | None = None
    isbn13: str | None = None
    language: str = "en"
    local_only: bool = False


class LibraryImportCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_folder_id: str
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    monitored: bool = True
    allow_local_unmatched: bool = False
    items: list[LibraryImportCommitItem] = Field(min_length=1)


class LibraryImportCommitResponse(BaseModel):
    imported_count: int = 0
    skipped_count: int = 0
    created_authors: int = 0
    created_books: int = 0
    errors: list[str] = Field(default_factory=list)


class DiskSyncResultDTO(BaseModel):
    checked_files: int = 0
    removed_orphans: int = 0
    missing_paths: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Calendar & Wanted (`FR-011`)
# ---------------------------------------------------------------------------


class BooksCalendarEntryDTO(BaseModel):
    book_id: str
    author_id: str
    author_name: str
    title: str
    series_title: str | None = None
    series_position: str | None = None
    release_date: date
    cover_url: str | None = None
    monitored: bool
    status: BookStatus
    owned_formats: list[str] = Field(default_factory=list)


class WantedSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    book_ids: list[str] = Field(default_factory=list)
    search_all: bool = False
    mode: Literal["missing", "cutoff_unmet"] = "missing"
