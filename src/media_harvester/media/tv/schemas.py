"""Pydantic v2 request and response DTOs for the TV Series Media Module (`008-media-tv-series`).

Matches `specs/008-media-tv-series/contracts/openapi-tv.yaml`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

SeriesType = Literal["standard", "daily", "anime"]
SeriesStatus = Literal["continuing", "ended", "upcoming"]
MonitoringPolicy = Literal[
    "all",
    "future",
    "missing",
    "existing",
    "first_season",
    "latest_season",
    "pilot_only",
    "none",
]
MonitorNewSeasonsPolicy = Literal["all", "none"]
MultiEpisodeStyle = Literal["extend", "duplicate", "repeat", "scene", "range"]
TvCalendarStatus = Literal["unaired", "downloading", "downloaded", "missing"]


class TvVideoMediaInfo(BaseModel):
    """Read-only technical video metadata snapshot probed from an episode video file."""

    probed: bool = False
    probe_error: str | None = None
    resolution: str | None = None
    width: int | None = None
    height: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    audio_channels: str | None = None
    audio_languages: list[str] = Field(default_factory=list)
    subtitle_languages: list[str] = Field(default_factory=list)
    dynamic_range: str | None = None
    bit_depth: int | None = None
    runtime_minutes: int | None = None
    container_format: str | None = None


class TvLookupItem(BaseModel):
    """Normalized TVDB v4 / TMDB TV lookup candidate."""

    provider: str
    tvdb_id: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    title: str
    year: int | None = None
    status: SeriesStatus = "continuing"
    network: str = ""
    runtime_minutes: int | None = None
    season_count: int = 0
    overview: str = ""
    genres: list[str] = Field(default_factory=list)
    poster_url: str | None = None
    banner_url: str | None = None
    fanart_url: str | None = None
    in_library: bool = False
    existing_series_id: str | None = None


class EpisodeFileDTO(BaseModel):
    """Tracked physical episode video file (shared across episodes for multi-episode files)."""

    id: str
    series_id: str
    season_number: int
    tracked_file_id: str | None = None
    relative_path: str
    absolute_path: str
    size_bytes: int
    quality_id: str
    quality_title: str
    release_group: str | None = None
    release_title: str = ""
    edition: str | None = None
    custom_format_score: int = 0
    media_info: TvVideoMediaInfo = Field(default_factory=TvVideoMediaInfo)
    companion_subtitles: list[str] = Field(default_factory=list)
    linked_episode_ids: list[str] = Field(default_factory=list)
    imported_at: datetime


class EpisodeDTO(BaseModel):
    """Individual episode inside a Season."""

    id: str
    series_id: str
    season_id: str
    season_number: int
    episode_number: int
    absolute_episode_number: int | None = None
    title: str
    overview: str = ""
    air_date_utc: datetime | None = None
    runtime_minutes: int | None = None
    monitored: bool
    has_file: bool
    episode_file_id: str | None = None
    episode_file: EpisodeFileDTO | None = None
    status: TvCalendarStatus = "missing"


class SeasonDTO(BaseModel):
    """Collapsible season grouping with completion statistics."""

    id: str
    series_id: str
    season_number: int
    title: str
    overview: str = ""
    poster_url: str | None = None
    monitored: bool
    total_episodes: int = 0
    monitored_episodes: int = 0
    downloaded_episodes: int = 0
    percent_complete: float = 0.0
    size_bytes: int = 0
    episodes: list[EpisodeDTO] = Field(default_factory=list)


class SceneMappingDTO(BaseModel):
    """Per-series scene numbering or absolute episode offset override."""

    id: str
    series_id: str
    scene_title: str | None = None
    scene_season: int | None = None
    target_season: int | None = None
    episode_offset: int = 0
    absolute_offset: int = 0
    note: str = ""
    created_at: datetime


class SceneMappingCreateRequest(BaseModel):
    scene_title: str | None = None
    scene_season: int | None = None
    target_season: int | None = None
    episode_offset: int = 0
    absolute_offset: int = 0
    note: str = ""


class SeriesSummary(BaseModel):
    """Compact Series card/row summary for Library views."""

    id: str
    tvdb_id: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    title: str
    sort_title: str
    year: int | None = None
    series_type: SeriesType = "standard"
    status: SeriesStatus = "continuing"
    network: str = ""
    runtime_minutes: int | None = None
    overview: str = ""
    genres: list[str] = Field(default_factory=list)
    poster_url: str | None = None
    banner_url: str | None = None
    fanart_url: str | None = None
    monitored: bool
    monitor_new_seasons: MonitorNewSeasonsPolicy = "all"
    season_folder: bool = True
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    folder_path: str = ""
    tags: list[str] = Field(default_factory=list)
    season_count: int = 0
    total_episodes: int = 0
    monitored_episodes: int = 0
    downloaded_episodes: int = 0
    percent_complete: float = 0.0
    size_bytes: int = 0
    next_airing: datetime | None = None
    added_at: datetime
    refreshed_at: datetime | None = None


class SeriesDetail(SeriesSummary):
    """Full Series detail including Seasons, Episodes, Episode Files, and Scene Mappings."""

    alternate_titles: list[str] = Field(default_factory=list)
    seasons: list[SeasonDTO] = Field(default_factory=list)
    episode_files: list[EpisodeFileDTO] = Field(default_factory=list)
    scene_mappings: list[SceneMappingDTO] = Field(default_factory=list)


class SeriesCreateRequest(BaseModel):
    tvdb_id: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    title: str | None = None
    year: int | None = None
    series_type: SeriesType = "standard"
    monitoring_policy: MonitoringPolicy = "all"
    monitor_new_seasons: MonitorNewSeasonsPolicy | None = None
    season_folder: bool = True
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    search_on_add: bool = False


class SeriesUpdateRequest(BaseModel):
    monitored: bool | None = None
    monitor_new_seasons: MonitorNewSeasonsPolicy | None = None
    series_type: SeriesType | None = None
    season_folder: bool | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    tags: list[str] | None = None


class MonitorToggleRequest(BaseModel):
    monitored: bool


class SeriesBulkEditRequest(BaseModel):
    series_ids: list[str] = Field(min_length=1)
    monitored: bool | None = None
    monitor_new_seasons: MonitorNewSeasonsPolicy | None = None
    series_type: SeriesType | None = None
    season_folder: bool | None = None
    quality_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    tags: list[str] | None = None
    tags_mode: Literal["replace", "add", "remove"] = "replace"


class SeriesBulkDeleteRequest(BaseModel):
    series_ids: list[str] = Field(min_length=1)
    delete_files: bool = False


class SeriesBulkActionResponse(BaseModel):
    affected: int
    series_ids: list[str] = Field(default_factory=list)
    moved_files: int = 0
    deleted_files: int = 0
    warnings: list[str] = Field(default_factory=list)


class TvInteractiveCandidate(BaseModel):
    indexer_id: str
    indexer_name: str
    title: str
    protocol: Literal["torrent", "usenet"]
    download_url: str
    size_bytes: int
    seeders: int | None = None
    leechers: int | None = None
    publish_date: datetime | None = None
    quality_id: str
    quality_title: str
    numbering_kind: str = "standard"
    season_number: int | None = None
    season_numbers: list[int] = Field(default_factory=list)
    episode_numbers: list[int] = Field(default_factory=list)
    absolute_episode_numbers: list[int] = Field(default_factory=list)
    air_date: str | None = None
    is_season_pack: bool = False
    is_full_series_pack: bool = False
    subgroup: str | None = None
    dual_audio: bool = False
    dynamic_range: str | None = None
    release_group: str | None = None
    custom_format_score: int = 0
    matched_custom_formats: list[str] = Field(default_factory=list)
    approved: bool
    rejection_reasons: list[str] = Field(default_factory=list)


class TvInteractiveSearchResponse(BaseModel):
    series_id: str
    season_number: int | None = None
    episode_id: str | None = None
    categories_queried: list[str] = Field(default_factory=list)
    total_candidates: int = 0
    candidates: list[TvInteractiveCandidate] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TvAutoSearchResult(BaseModel):
    series_id: str
    season_number: int | None = None
    episode_id: str | None = None
    searched: bool = True
    grabbed: bool = False
    grabbed_count: int = 0
    grabbed_titles: list[str] = Field(default_factory=list)
    tracked_download_ids: list[str] = Field(default_factory=list)
    reason: str = ""
    candidates_evaluated: int = 0


class TvGrabRequest(BaseModel):
    indexer_id: str
    title: str
    protocol: Literal["torrent", "usenet"]
    download_url: str
    size_bytes: int = 0
    season_number: int | None = None
    episode_id: str | None = None
    force: bool = False


class TvRenamePreviewItem(BaseModel):
    episode_file_id: str
    season_number: int
    episode_numbers: list[int] = Field(default_factory=list)
    existing_path: str
    new_path: str
    changed: bool


class TvRenameApplyResponse(BaseModel):
    series_id: str
    renamed: int
    skipped: int
    items: list[TvRenamePreviewItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class WantedEpisodeItem(BaseModel):
    episode_id: str
    series_id: str
    series_title: str
    series_type: SeriesType
    season_number: int
    episode_number: int
    absolute_episode_number: int | None = None
    episode_title: str
    air_date_utc: datetime | None = None
    current_quality_id: str | None = None
    current_quality_title: str | None = None
    cutoff_quality_id: str | None = None


class TvWantedBatchSearchRequest(BaseModel):
    kind: Literal["missing", "cutoff_unmet"] = "missing"
    episode_ids: list[str] | None = None
    max_episodes: int = Field(default=25, ge=1, le=200)


class TvWantedBatchSearchResponse(BaseModel):
    kind: Literal["missing", "cutoff_unmet"]
    searched: int
    grabbed: int
    results: list[TvAutoSearchResult] = Field(default_factory=list)


class TvCalendarEvent(BaseModel):
    episode_id: str
    series_id: str
    series_title: str
    series_type: SeriesType
    network: str = ""
    season_number: int
    episode_number: int
    absolute_episode_number: int | None = None
    episode_code: str
    episode_title: str
    air_date_utc: datetime
    runtime_minutes: int | None = None
    monitored: bool
    has_file: bool
    is_premiere: bool = False
    is_finale: bool = False
    status: TvCalendarStatus


class TvLibraryScanRequest(BaseModel):
    root_folder_id: str | None = None
    path: str | None = None


class TvScannedEpisodePreview(BaseModel):
    file_path: str
    season_number: int | None = None
    episode_numbers: list[int] = Field(default_factory=list)
    absolute_episode_numbers: list[int] = Field(default_factory=list)
    air_date: str | None = None
    quality_id: str = "unknown"
    quality_title: str = "Unknown"
    size_bytes: int = 0
    media_info: TvVideoMediaInfo = Field(default_factory=TvVideoMediaInfo)


class TvScannedSeriesItem(BaseModel):
    folder_path: str
    inferred_title: str
    inferred_year: int | None = None
    inferred_series_type: SeriesType = "standard"
    confidence: Literal["high", "medium", "low"] = "medium"
    already_tracked: bool = False
    existing_series_id: str | None = None
    proposed_match: TvLookupItem | None = None
    episode_file_count: int = 0
    season_numbers_found: list[int] = Field(default_factory=list)
    episodes: list[TvScannedEpisodePreview] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TvLibraryScanResponse(BaseModel):
    root_folder_path: str
    root_folder_id: str | None = None
    total_folders: int
    items: list[TvScannedSeriesItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TvLibraryCommitItem(BaseModel):
    folder_path: str
    tvdb_id: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    title: str | None = None
    year: int | None = None
    series_type: SeriesType = "standard"
    monitoring_policy: MonitoringPolicy = "existing"
    monitor_new_seasons: MonitorNewSeasonsPolicy | None = None
    season_folder: bool = True
    quality_profile_id: str | None = None
    tags: list[str] = Field(default_factory=list)


class TvLibraryCommitRequest(BaseModel):
    root_folder_id: str | None = None
    items: list[TvLibraryCommitItem] = Field(min_length=1)


class TvLibraryCommitResponse(BaseModel):
    imported_series: int
    linked_episode_files: int
    series_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TvManualImportFileMapping(BaseModel):
    source_path: str
    series_id: str
    season_number: int
    episode_numbers: list[int] = Field(min_length=1)
    quality_id: str | None = None
    release_group: str | None = None


class TvManualImportRequest(BaseModel):
    tracked_download_id: str | None = None
    mappings: list[TvManualImportFileMapping] = Field(min_length=1)
    import_unmonitored: bool = True


class TvManualImportResponse(BaseModel):
    imported_files: int
    imported_episode_ids: list[str] = Field(default_factory=list)
    remaining_unmatched: list[str] = Field(default_factory=list)
    recycle_bin_paths: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TvRootFolderCreateRequest(BaseModel):
    path: str = Field(min_length=1)
    label: str = ""
    is_default: bool = False


class TvRootFolderResponse(BaseModel):
    id: str
    path: str
    label: str
    is_default: bool
    accessible: bool
    free_space_bytes: int | None = None
    total_space_bytes: int | None = None
    series_count: int = 0
    created_at: datetime


class TvPreferencesResponse(BaseModel):
    standard_episode_format: str
    daily_episode_format: str
    anime_episode_format: str
    series_folder_format: str
    season_folder_format: str
    specials_folder_format: str
    multi_episode_style: MultiEpisodeStyle
    import_unmonitored_in_season_pack: bool
    season_pack_min_eligibility_percent: int
    unmonitor_deleted_episodes: bool
    import_extra_subtitles: bool
    extra_subtitle_extensions: list[str]
    tv_indexer_categories: list[str]
    anime_indexer_categories: list[str]
    updated_at: datetime


class TvPreferencesUpdateRequest(BaseModel):
    standard_episode_format: str | None = None
    daily_episode_format: str | None = None
    anime_episode_format: str | None = None
    series_folder_format: str | None = None
    season_folder_format: str | None = None
    specials_folder_format: str | None = None
    multi_episode_style: MultiEpisodeStyle | None = None
    import_unmonitored_in_season_pack: bool | None = None
    season_pack_min_eligibility_percent: int | None = Field(default=None, ge=0, le=100)
    unmonitor_deleted_episodes: bool | None = None
    import_extra_subtitles: bool | None = None
    extra_subtitle_extensions: list[str] | None = None
    tv_indexer_categories: list[str] | None = None
    anime_indexer_categories: list[str] | None = None


class TvNamingPreviewRequest(BaseModel):
    standard_episode_format: str | None = None
    daily_episode_format: str | None = None
    anime_episode_format: str | None = None
    series_folder_format: str | None = None
    season_folder_format: str | None = None
    specials_folder_format: str | None = None
    multi_episode_style: MultiEpisodeStyle | None = None


class TvNamingPreviewResponse(BaseModel):
    series_folder: str
    season_folder: str
    specials_folder: str
    standard_single: str
    standard_multi: str
    daily_episode: str
    anime_single: str
    anime_multi: str
    multi_episode_style: MultiEpisodeStyle


class TvMetadataEpisodePayload(BaseModel):
    """Canonical normalized episode record returned by TMDB TV or TVDB v4 providers."""

    season_number: int
    episode_number: int
    absolute_episode_number: int | None = None
    title: str = "TBA"
    overview: str = ""
    air_date_utc: datetime | None = None
    runtime_minutes: int | None = None


class TvMetadataSeasonPayload(BaseModel):
    """Canonical normalized season record returned by TMDB TV or TVDB v4 providers."""

    season_number: int
    title: str = ""
    overview: str = ""
    poster_url: str | None = None
    episodes: list[TvMetadataEpisodePayload] = Field(default_factory=list)


class TvMetadataSeriesPayload(BaseModel):
    """Canonical full series + seasons + episodes payload returned by TMDB TV or TVDB v4."""

    provider: str
    tvdb_id: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    title: str
    alternate_titles: list[str] = Field(default_factory=list)
    year: int | None = None
    status: SeriesStatus = "continuing"
    network: str = ""
    runtime_minutes: int | None = None
    overview: str = ""
    genres: list[str] = Field(default_factory=list)
    poster_url: str | None = None
    banner_url: str | None = None
    fanart_url: str | None = None
    seasons: list[TvMetadataSeasonPayload] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)
