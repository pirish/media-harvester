"""Pydantic v2 DTOs & HTTP schemas for the Movies Media Module (`006-media-movies`)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

MinimumAvailability = Literal["announced", "in_cinemas", "released"]
MovieStatus = Literal["announced", "in_cinemas", "released", "missing", "downloaded", "upgraded"]
ProbeStatus = Literal["ok", "unavailable", "failed"]


class VideoMediaInfo(BaseModel):
    probe_status: ProbeStatus = "unavailable"
    resolution: str | None = None
    width: int | None = None
    height: int | None = None
    video_codec: str | None = None
    video_bit_depth: int | None = None
    video_dynamic_range: str | None = None
    audio_codec: str | None = None
    audio_channels: str | None = None
    audio_languages: list[str] = Field(default_factory=list)
    subtitle_languages: list[str] = Field(default_factory=list)
    runtime_seconds: float | None = None
    container: str | None = None


class MovieLookupItem(BaseModel):
    tmdb_id: int
    imdb_id: str | None = None
    title: str
    original_title: str = ""
    year: int | None = None
    overview: str = ""
    runtime_minutes: int | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None
    vote_average: float | None = None
    in_library: bool = False
    existing_movie_id: str | None = None


class MovieFileResponse(BaseModel):
    movie_file_id: str
    relative_path: str
    absolute_path: str
    size_bytes: int
    quality_id: str
    quality_title: str
    edition: str | None = None
    release_group: str | None = None
    media_info: VideoMediaInfo = Field(default_factory=VideoMediaInfo)
    subtitle_paths: list[str] = Field(default_factory=list)
    imported_at: datetime


class MovieSummary(BaseModel):
    movie_id: str
    tmdb_id: int
    imdb_id: str | None = None
    title: str
    sort_title: str
    year: int | None = None
    runtime_minutes: int | None = None
    certification: str = ""
    genres: list[str] = Field(default_factory=list)
    status: MovieStatus
    minimum_availability: MinimumAvailability
    is_available: bool = False
    cutoff_unmet: bool = False
    monitored: bool = True
    quality_profile_id: str
    root_folder_id: str | None = None
    folder_path: str = ""
    collection_id: str | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None
    has_file: bool = False
    size_bytes: int = 0
    file_quality_title: str | None = None
    in_cinemas_at: date | None = None
    digital_release_at: date | None = None
    physical_release_at: date | None = None
    tags: list[str] = Field(default_factory=list)
    added_at: datetime


class MovieDetail(MovieSummary):
    original_title: str = ""
    alternate_titles: list[str] = Field(default_factory=list)
    overview: str = ""
    ratings: dict[str, Any] = Field(default_factory=dict)
    tmdb_status: str = "Released"
    collection_title: str | None = None
    movie_file: MovieFileResponse | None = None
    last_refreshed_at: datetime | None = None


class MovieCreateRequest(BaseModel):
    tmdb_id: int
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    minimum_availability: MinimumAvailability = "released"
    monitored: bool = True
    search_on_add: bool = False
    tags: list[str] = Field(default_factory=list)


class MovieUpdateRequest(BaseModel):
    monitored: bool | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    minimum_availability: MinimumAvailability | None = None
    tags: list[str] | None = None


class MovieBulkEditRequest(BaseModel):
    movie_ids: list[str] = Field(..., min_length=1)
    monitored: bool | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    minimum_availability: MinimumAvailability | None = None
    tags: list[str] | None = None
    tag_mode: Literal["replace", "add", "remove"] = "replace"


class MovieBulkDeleteRequest(BaseModel):
    movie_ids: list[str] = Field(..., min_length=1)
    delete_files: bool = False
    add_import_exclusion: bool = False


class MovieBulkActionResponse(BaseModel):
    affected_count: int
    movie_ids: list[str]
    warnings: list[str] = Field(default_factory=list)


class MovieAutoSearchResult(BaseModel):
    movie_id: str
    status: Literal[
        "grabbed",
        "no_approved_candidates",
        "skipped_unavailable",
        "skipped_unmonitored",
        "error",
    ]
    candidates_evaluated: int = 0
    grabbed_title: str | None = None
    download_id: str | None = None
    message: str = ""


class MovieInteractiveSearchResponse(BaseModel):
    movie_id: str
    title: str
    year: int | None = None
    imdb_id: str | None = None
    tmdb_id: int
    total_results: int
    results: list[dict[str, Any]] = Field(default_factory=list)
    indexer_errors: list[dict[str, Any]] = Field(default_factory=list)


class MovieGrabRequest(BaseModel):
    indexer_id: str
    release_title: str
    protocol: Literal["torrent", "usenet"]
    download_url: str | None = None
    magnet_uri: str | None = None
    info_hash: str | None = None
    guid: str | None = None
    size_bytes: int | None = None
    force_bypass_blocklist: bool = False


class MovieRenamePreviewItem(BaseModel):
    movie_file_id: str
    current_relative_path: str
    target_relative_path: str
    will_change: bool


class MovieRenameApplyResponse(BaseModel):
    renamed_count: int
    items: list[MovieRenamePreviewItem] = Field(default_factory=list)


class MoviesRootFolderCreateRequest(BaseModel):
    path: str = Field(..., min_length=1)
    label: str = ""
    is_default: bool = False


class MoviesRootFolderResponse(BaseModel):
    root_folder_id: str
    path: str
    label: str
    is_default: bool
    accessible: bool
    free_space_bytes: int | None = None
    total_space_bytes: int | None = None
    movie_count: int = 0


class LibraryImportScanRequest(BaseModel):
    root_folder_id: str | None = None
    path: str | None = None


class LibraryImportCandidate(BaseModel):
    file_path: str
    relative_path: str
    folder_name: str
    size_bytes: int
    parsed_title: str
    parsed_year: int | None = None
    parsed_quality_id: str
    parsed_quality_title: str = "Unknown"
    parsed_edition: str | None = None
    parsed_release_group: str | None = None
    matched_tmdb_id: int | None = None
    matched_title: str | None = None
    matched_year: int | None = None
    matched_poster_url: str | None = None
    confidence: Literal["high", "medium", "low", "unmatched"]
    already_in_library: bool = False
    media_info: VideoMediaInfo = Field(default_factory=VideoMediaInfo)
    warnings: list[str] = Field(default_factory=list)


class LibraryImportScanResponse(BaseModel):
    root_folder_id: str | None = None
    root_path: str
    candidates: list[LibraryImportCandidate] = Field(default_factory=list)
    ignored_count: int = 0


class LibraryImportCommitItem(BaseModel):
    file_path: str
    tmdb_id: int
    quality_id: str | None = None
    edition: str | None = None
    release_group: str | None = None


class LibraryImportCommitRequest(BaseModel):
    root_folder_id: str
    quality_profile_id: str | None = None
    minimum_availability: MinimumAvailability = "released"
    monitored: bool = True
    tags: list[str] = Field(default_factory=list)
    items: list[LibraryImportCommitItem] = Field(..., min_length=1)


class LibraryImportCommitResponse(BaseModel):
    imported_count: int
    skipped_count: int
    movie_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class MovieCollectionPart(BaseModel):
    tmdb_id: int
    title: str
    year: int | None = None
    overview: str = ""
    poster_url: str | None = None
    in_library: bool = False
    movie_id: str | None = None
    status: str | None = None
    excluded: bool = False


class MovieCollectionResponse(BaseModel):
    collection_id: str
    tmdb_collection_id: int
    title: str
    overview: str = ""
    poster_url: str | None = None
    backdrop_url: str | None = None
    monitored: bool
    search_on_add: bool
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    minimum_availability: MinimumAvailability
    owned_count: int
    missing_count: int
    parts: list[MovieCollectionPart] = Field(default_factory=list)


class MovieCollectionUpdateRequest(BaseModel):
    monitored: bool | None = None
    search_on_add: bool | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    minimum_availability: MinimumAvailability | None = None


class CollectionAddMissingResponse(BaseModel):
    collection_id: str
    added_count: int
    skipped_excluded_count: int
    movie_ids: list[str] = Field(default_factory=list)


class WantedBatchSearchRequest(BaseModel):
    movie_ids: list[str] = Field(default_factory=list)
    scope: Literal["selected", "missing", "cutoff_unmet"] = "selected"


class WantedBatchSearchResponse(BaseModel):
    searched_count: int
    grabbed_count: int
    results: list[MovieAutoSearchResult] = Field(default_factory=list)


class MovieCalendarEvent(BaseModel):
    movie_id: str
    tmdb_id: int
    title: str
    year: int | None = None
    milestone: Literal["in_cinemas", "digital", "physical"]
    date: date
    status: MovieStatus
    monitored: bool
    has_file: bool
    poster_url: str | None = None


class MovieImportExclusionResponse(BaseModel):
    exclusion_id: str
    tmdb_id: int
    title: str
    year: int | None = None
    created_at: datetime


class MoviesPreferencesResponse(BaseModel):
    release_delay_days: int = Field(default=90, ge=0, le=365)
    import_extra_subtitles: bool = True
    extra_subtitle_extensions: list[str] = Field(
        default_factory=lambda: [".srt", ".ass", ".sub", ".idx"]
    )
    download_client_category: str = "harvester-movies"
    default_indexer_categories: list[str] = Field(
        default_factory=lambda: ["2000", "2010", "2020", "2030", "2040", "2045", "2050", "2060"]
    )


class MoviesPreferencesUpdateRequest(BaseModel):
    release_delay_days: int | None = Field(default=None, ge=0, le=365)
    import_extra_subtitles: bool | None = None
    extra_subtitle_extensions: list[str] | None = None
    download_client_category: str | None = None
    default_indexer_categories: list[str] | None = None
