"""Pydantic v2 request/response schemas for the Audiobooks Media Module (`007-media-audiobooks`)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

AudiobookStatus = Literal["upcoming", "missing", "downloaded", "upgraded"]
MonitorMode = Literal["selected_book", "all_books", "future_releases", "none"]
AuthorMonitorPolicy = Literal["none", "future", "all"]
MetadataSource = Literal["audnexus", "audible", "openlibrary"]


class AudiobookEditionDTO(BaseModel):
    id: str
    audiobook_id: str
    asin: str | None = None
    isbn: str | None = None
    openlibrary_key: str | None = None
    title: str
    narrators: list[str] = Field(default_factory=list)
    duration_minutes: int | None = None
    is_abridged: bool = False
    language: str = "English"
    publisher: str = ""
    release_date: date | None = None
    cover_url: str | None = None


class AudiobookManifestFileDTO(BaseModel):
    part_number: int = Field(ge=1)
    relative_path: str
    absolute_path: str = ""
    size_bytes: int = Field(ge=0)
    duration_seconds: float = Field(ge=0.0)
    codec: str = ""
    bitrate_kbps: int = Field(default=0, ge=0)
    sample_rate_hz: int | None = None
    channels: int | None = None


class AudiobookAssetDTO(BaseModel):
    id: str
    audiobook_id: str
    edition_id: str | None = None
    folder_path: str
    relative_folder_path: str = ""
    format: str
    codec: str = ""
    total_size_bytes: int = 0
    total_duration_seconds: float = 0.0
    avg_bitrate_kbps: int = 0
    file_count: int = 1
    has_chapters: bool = False
    chapter_count: int = 0
    quality_id: str = "unknown"
    quality_title: str = "Unknown"
    release_group: str | None = None
    release_title: str = ""
    custom_format_score: int = 0
    duration_mismatch_overridden: bool = False
    files: list[AudiobookManifestFileDTO] = Field(default_factory=list)
    imported_at: datetime


class AudiobookLookupItem(BaseModel):
    external_id: str
    asin: str | None = None
    isbn: str | None = None
    openlibrary_key: str | None = None
    source: MetadataSource = "audnexus"
    kind: Literal["audiobook", "author"] = "audiobook"
    title: str
    subtitle: str = ""
    authors: list[str] = Field(default_factory=list)
    narrators: list[str] = Field(default_factory=list)
    series_name: str | None = None
    series_position: str | None = None
    release_date: date | None = None
    release_year: int | None = None
    duration_minutes: int | None = None
    is_abridged: bool = False
    language: str = "English"
    publisher: str = ""
    overview: str = ""
    cover_url: str | None = None
    in_library: bool = False
    existing_id: str | None = None


class AudiobookSummary(BaseModel):
    id: str
    author_id: str
    author_name: str
    title: str
    sort_title: str
    series_name: str | None = None
    series_position: str | None = None
    release_date: date | None = None
    release_year: int | None = None
    status: AudiobookStatus = "missing"
    monitored: bool = True
    selected_edition_id: str | None = None
    asin: str | None = None
    narrators: list[str] = Field(default_factory=list)
    duration_minutes: int | None = None
    is_abridged: bool = False
    cover_url: str | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    folder_path: str = ""
    tags: list[str] = Field(default_factory=list)
    has_asset: bool = False
    asset_format: str | None = None
    asset_file_count: int | None = None
    asset_has_chapters: bool | None = None
    asset_quality_title: str | None = None
    asset_total_size_bytes: int = 0
    asset_total_duration_seconds: float = 0.0
    added_at: datetime


class AudiobookDetail(AudiobookSummary):
    subtitle: str = ""
    overview: str = ""
    genres: list[str] = Field(default_factory=list)
    editions: list[AudiobookEditionDTO] = Field(default_factory=list)
    asset: AudiobookAssetDTO | None = None


class AudiobookAuthorSummary(BaseModel):
    id: str
    name: str
    sort_name: str
    monitored: bool = False
    monitor_new_books: AuthorMonitorPolicy = "none"
    image_url: str | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    total_books: int = 0
    downloaded_books: int = 0
    missing_books: int = 0
    total_duration_seconds: float = 0.0
    total_size_bytes: int = 0


class AudiobookAuthorDetail(AudiobookAuthorSummary):
    overview: str = ""
    external_ids: dict[str, str] = Field(default_factory=dict)
    folder_path: str = ""
    audiobooks: list[AudiobookSummary] = Field(default_factory=list)


class AudiobookCreateRequest(BaseModel):
    asin: str | None = None
    isbn: str | None = None
    openlibrary_key: str | None = None
    title: str | None = None
    author_name: str | None = None
    narrators: list[str] = Field(default_factory=list)
    series_name: str | None = None
    series_position: str | None = None
    duration_minutes: int | None = Field(default=None, ge=1)
    is_abridged: bool = False
    release_date: date | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    monitored: bool = True
    monitor_mode: MonitorMode = "selected_book"
    search_on_add: bool = False
    tags: list[str] = Field(default_factory=list)


class AudiobookAuthorCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    external_id: str | None = None
    monitor_mode: MonitorMode = "all_books"
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    search_on_add: bool = False
    tags: list[str] = Field(default_factory=list)


class AudiobookAuthorUpdateRequest(BaseModel):
    monitored: bool | None = None
    monitor_new_books: AuthorMonitorPolicy | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    tags: list[str] | None = None


class AudiobookUpdateRequest(BaseModel):
    monitored: bool | None = None
    selected_edition_id: str | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    series_name: str | None = None
    series_position: str | None = None
    tags: list[str] | None = None


class AudiobookEditionSelectRequest(BaseModel):
    edition_id: str = Field(min_length=1)


class AudiobookAutoSearchResult(BaseModel):
    audiobook_id: str
    candidates_evaluated: int = 0
    grabbed: bool = False
    grabbed_title: str | None = None
    download_id: str | None = None
    message: str = ""


class AudiobookInteractiveSearchResponse(BaseModel):
    audiobook_id: str
    total_candidates: int
    candidates: list[dict[str, Any]] = Field(default_factory=list)


class AudiobookGrabRequest(BaseModel):
    guid: str = Field(min_length=1)
    title: str = Field(min_length=1)
    indexer_id: str = Field(min_length=1)
    protocol: Literal["torrent", "usenet"]
    download_url: str | None = None
    magnet_uri: str | None = None
    info_hash: str | None = None
    size_bytes: int | None = Field(default=None, ge=0)
    force: bool = False


class AudiobookRenamePreviewItem(BaseModel):
    part_number: int = Field(ge=1)
    current_relative_path: str
    proposed_relative_path: str
    changed: bool


class AudiobookRenameApplyResponse(BaseModel):
    audiobook_id: str
    files_renamed: int
    new_folder_path: str


class AudiobookBulkEditRequest(BaseModel):
    audiobook_ids: list[str] = Field(min_length=1)
    monitored: bool | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    tags: list[str] | None = None
    tag_mode: Literal["replace", "add", "remove"] = "replace"


class AudiobookBulkDeleteRequest(BaseModel):
    audiobook_ids: list[str] = Field(min_length=1)
    delete_files: bool = False


class AudiobookBulkActionResponse(BaseModel):
    affected_count: int
    audiobook_ids: list[str] = Field(default_factory=list)


class AudiobookSeriesSummary(BaseModel):
    series_name: str
    author_id: str
    author_name: str
    total_books: int
    downloaded_books: int
    missing_books: int
    upcoming_books: int
    total_owned_duration_seconds: float = 0.0
    narrators: list[str] = Field(default_factory=list)
    books: list[AudiobookSummary] = Field(default_factory=list)


class AudiobookWantedBatchSearchRequest(BaseModel):
    audiobook_ids: list[str] = Field(default_factory=list)
    mode: Literal["missing", "cutoff_unmet"] = "missing"


class AudiobookWantedBatchSearchResponse(BaseModel):
    searched_count: int
    grabbed_count: int
    results: list[AudiobookAutoSearchResult] = Field(default_factory=list)


class AudiobookCalendarEvent(BaseModel):
    audiobook_id: str
    title: str
    author_name: str
    series_name: str | None = None
    series_position: str | None = None
    narrators: list[str] = Field(default_factory=list)
    duration_minutes: int | None = None
    release_date: date
    status: AudiobookStatus
    monitored: bool
    cover_url: str | None = None


class AudiobookLibraryScanRequest(BaseModel):
    root_folder_id: str = Field(min_length=1)


class AudiobookLibraryScanItem(BaseModel):
    scan_key: str
    folder_path: str
    relative_folder_path: str = ""
    inferred_author: str | None = None
    inferred_title: str | None = None
    inferred_series: str | None = None
    inferred_narrator: str | None = None
    file_count: int = 1
    format: str = "M4B"
    codec: str = ""
    total_size_bytes: int = 0
    total_duration_seconds: float = 0.0
    avg_bitrate_kbps: int = 0
    has_chapters: bool = False
    chapter_count: int = 0
    confidence: Literal["high", "medium", "low"] = "low"
    warnings: list[str] = Field(default_factory=list)
    proposed_match: AudiobookLookupItem | None = None
    files: list[AudiobookManifestFileDTO] = Field(default_factory=list)


class AudiobookLibraryScanResponse(BaseModel):
    root_folder_id: str
    root_folder_path: str
    candidates: list[AudiobookLibraryScanItem] = Field(default_factory=list)


class AudiobookLibraryCommitItem(BaseModel):
    folder_path: str = Field(min_length=1)
    file_paths: list[str] = Field(min_length=1)
    asin: str | None = None
    title: str | None = None
    author_name: str | None = None
    narrators: list[str] = Field(default_factory=list)
    series_name: str | None = None
    series_position: str | None = None
    duration_minutes: int | None = None
    is_abridged: bool = False


class AudiobookLibraryCommitRequest(BaseModel):
    root_folder_id: str = Field(min_length=1)
    quality_profile_id: str | None = None
    monitored: bool = True
    items: list[AudiobookLibraryCommitItem] = Field(min_length=1)


class AudiobookLibraryCommitResponse(BaseModel):
    imported_count: int
    skipped_count: int
    audiobook_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AudiobookManualImportRequest(BaseModel):
    download_id: str | None = None
    source_path: str | None = None
    audiobook_id: str = Field(min_length=1)
    edition_id: str | None = None
    override_duration_mismatch: bool = False
    transfer_mode: Literal["hardlink", "copy", "move"] | None = None


class AudiobookManualImportResponse(BaseModel):
    status: Literal["imported", "upgraded", "manual_import_required", "import_blocked"]
    audiobook_id: str
    file_count: int = 0
    total_duration_seconds: float = 0.0
    duration_mismatch_overridden: bool = False
    warnings: list[str] = Field(default_factory=list)


class AudiobooksRootFolderCreateRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    label: str = Field(default="", max_length=128)
    is_default: bool = False


class AudiobooksRootFolderResponse(BaseModel):
    id: str
    path: str
    label: str
    is_default: bool
    accessible: bool
    free_space_bytes: int | None = None
    total_space_bytes: int | None = None


class AudiobooksPreferencesResponse(BaseModel):
    duration_tolerance_percent: float = Field(default=15.0, ge=0.0, le=100.0)
    multi_file_format: str = "{Book Title} - Part {PartNumber:00}"
    author_folder_format: str = "{Author Name}"
    default_monitor_mode: MonitorMode = "selected_book"
    prefer_unabridged: bool = True


class AudiobooksPreferencesUpdateRequest(BaseModel):
    duration_tolerance_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    multi_file_format: str | None = Field(default=None, min_length=1, max_length=512)
    author_folder_format: str | None = Field(default=None, min_length=1, max_length=512)
    default_monitor_mode: MonitorMode | None = None
    prefer_unabridged: bool | None = None


class AudiobooksNamingPreviewRequest(BaseModel):
    folder_format: str | None = None
    file_format: str | None = None
    multi_file_format: str | None = None
    author_folder_format: str | None = None
    part_count: int = Field(default=12, ge=1, le=500)
    include_series: bool = True


class AudiobooksNamingPreviewResponse(BaseModel):
    author_folder: str
    book_folder: str
    single_file_path: str
    multi_file_sample_paths: list[str] = Field(default_factory=list)
