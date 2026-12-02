"""Pydantic v2 request/response schemas for the Music Media Module (`/api/v1/music/*`)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, cast

from pydantic import BaseModel, Field

from media_harvester.core.importing.models import ColonReplacementMode

ArtistMonitorPolicy = Literal[
    "all",
    "future",
    "missing",
    "existing",
    "first",
    "latest",
    "none",
]

AlbumStatus = Literal[
    "unreleased",
    "downloading",
    "owned",
    "partial",
    "missing",
    "unmonitored",
]

PrimaryReleaseType = Literal["Album", "EP", "Single", "Broadcast", "Other"]
SecondaryReleaseType = Literal[
    "Studio",
    "Live",
    "Compilation",
    "Soundtrack",
    "Remix",
    "Demo",
    "DJ-mix",
]


# ---------------------------------------------------------------------------
# Root Folders & Metadata Profiles & Isolated Music Settings
# ---------------------------------------------------------------------------


class MusicRootFolderCreate(BaseModel):
    path: str = Field(..., min_length=1, max_length=1024)
    label: str = Field(default="", max_length=128)
    is_default: bool = False
    create_if_missing: bool = False


class MusicRootFolderDTO(BaseModel):
    id: str
    path: str
    label: str
    is_default: bool
    accessible: bool = True
    free_space_bytes: int = 0
    total_space_bytes: int = 0
    artist_count: int = 0
    created_at: datetime
    updated_at: datetime


class MusicMetadataProfileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    primary_types: list[PrimaryReleaseType] = Field(
        default_factory=lambda: cast(list[PrimaryReleaseType], ["Album", "EP"])
    )
    allowed_secondary_types: list[SecondaryReleaseType] = Field(
        default_factory=lambda: cast(list[SecondaryReleaseType], ["Studio"])
    )
    excluded_secondary_types: list[SecondaryReleaseType] = Field(
        default_factory=lambda: cast(
            list[SecondaryReleaseType],
            ["Live", "Compilation", "Soundtrack", "Remix", "Demo", "DJ-mix"],
        )
    )
    is_default: bool = False


class MusicMetadataProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    primary_types: list[PrimaryReleaseType] | None = None
    allowed_secondary_types: list[SecondaryReleaseType] | None = None
    excluded_secondary_types: list[SecondaryReleaseType] | None = None
    is_default: bool | None = None


class MusicMetadataProfileDTO(BaseModel):
    id: str
    name: str
    primary_types: list[str]
    allowed_secondary_types: list[str]
    excluded_secondary_types: list[str]
    is_default: bool
    artist_count: int = 0
    created_at: datetime
    updated_at: datetime


class MusicSettingsDTO(BaseModel):
    artist_folder_format: str
    album_folder_format: str
    standard_track_format: str
    multi_disc_track_format: str
    various_artists_track_format: str
    colon_replacement: ColonReplacementMode
    companion_file_extensions: list[str]
    updated_at: datetime


class MusicSettingsUpdate(BaseModel):
    artist_folder_format: str | None = Field(default=None, min_length=1, max_length=512)
    album_folder_format: str | None = Field(default=None, min_length=1, max_length=512)
    standard_track_format: str | None = Field(default=None, min_length=1, max_length=512)
    multi_disc_track_format: str | None = Field(default=None, min_length=1, max_length=512)
    various_artists_track_format: str | None = Field(default=None, min_length=1, max_length=512)
    colon_replacement: ColonReplacementMode | None = None
    companion_file_extensions: list[str] | None = None


class MusicNamingPreviewRequest(BaseModel):
    artist_folder_format: str | None = None
    album_folder_format: str | None = None
    standard_track_format: str | None = None
    multi_disc_track_format: str | None = None
    various_artists_track_format: str | None = None
    colon_replacement: ColonReplacementMode | None = None


class MusicNamingPreviewItem(BaseModel):
    scenario: str
    template_used: str
    relative_path: str


class MusicNamingPreviewResponse(BaseModel):
    examples: list[MusicNamingPreviewItem]


# ---------------------------------------------------------------------------
# Metadata Search
# ---------------------------------------------------------------------------


class MusicSearchResultDTO(BaseModel):
    entity: Literal["artist", "album"]
    musicbrainz_id: str
    title: str
    sort_name: str = ""
    disambiguation: str = ""
    artist_name: str = ""
    artist_mbid: str | None = None
    artist_type: str = ""
    primary_type: str = ""
    secondary_types: list[str] = Field(default_factory=list)
    release_year: int | None = None
    genres: list[str] = Field(default_factory=list)
    artwork_url: str | None = None
    already_in_library: bool = False
    existing_artist_id: str | None = None
    existing_album_id: str | None = None
    score: int = 0


# ---------------------------------------------------------------------------
# Track File, Track, Album Release, Album, Artist
# ---------------------------------------------------------------------------


class MusicTrackFileDTO(BaseModel):
    id: str
    artist_id: str
    album_id: str
    disc_number: int
    track_number: int
    relative_path: str
    absolute_path: str
    size_bytes: int
    quality_id: str
    quality_title: str
    release_group: str = ""
    source_type: str = ""
    edition_tags: list[str] = Field(default_factory=list)
    codec: str
    is_lossless: bool
    bitrate_kbps: int | None = None
    bitrate_mode: str | None = None
    sample_rate_hz: int | None = None
    bit_depth: int | None = None
    channels: int | None = None
    duration_ms: int = 0
    audio_tags: dict[str, Any] = Field(default_factory=dict)
    companion_files: list[str] = Field(default_factory=list)
    file_sha256: str = ""
    imported_at: datetime


class MusicTrackDTO(BaseModel):
    id: str
    album_release_id: str
    album_id: str
    musicbrainz_recording_id: str | None = None
    musicbrainz_track_id: str | None = None
    medium_number: int
    medium_format: str
    medium_title: str = ""
    track_number: int
    title: str
    track_artist: str = ""
    duration_ms: int = 0
    track_file_id: str | None = None
    track_file: MusicTrackFileDTO | None = None


class MusicAlbumReleaseDTO(BaseModel):
    id: str
    album_id: str
    musicbrainz_release_id: str | None = None
    title: str
    status: str
    country: str = ""
    media_format: str
    label: str = ""
    catalog_number: str = ""
    release_date: date | None = None
    medium_count: int
    track_count: int
    is_selected: bool


class MusicAlbumSummaryDTO(BaseModel):
    id: str
    artist_id: str
    artist_name: str = ""
    musicbrainz_release_group_id: str | None = None
    title: str
    sort_title: str
    disambiguation: str = ""
    primary_type: str
    secondary_types: list[str] = Field(default_factory=list)
    group_label: str = "Albums"
    release_date: date | None = None
    release_year: int | None = None
    artwork_url: str | None = None
    is_local_unlinked: bool = False
    monitored: bool
    selected_release_id: str | None = None
    status: AlbumStatus = "missing"
    total_track_count: int = 0
    owned_track_count: int = 0
    is_partial: bool = False
    size_on_disk_bytes: int = 0
    quality_summary: str | None = None
    cutoff_met: bool = False


class MusicAlbumDetailDTO(MusicAlbumSummaryDTO):
    overview: str = ""
    genres: list[str] = Field(default_factory=list)
    releases: list[MusicAlbumReleaseDTO] = Field(default_factory=list)
    selected_release: MusicAlbumReleaseDTO | None = None
    tracks: list[MusicTrackDTO] = Field(default_factory=list)
    track_files: list[MusicTrackFileDTO] = Field(default_factory=list)
    history: list[dict[str, Any]] = Field(default_factory=list)


class MusicAlbumUpdate(BaseModel):
    monitored: bool | None = None
    selected_release_id: str | None = None


class MusicArtistCreate(BaseModel):
    musicbrainz_artist_id: str = Field(..., min_length=1, max_length=64)
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    root_folder_id: str | None = None
    monitored: bool = True
    monitor_policy: ArtistMonitorPolicy = "all"
    tags: list[str] = Field(default_factory=list)
    search_for_missing: bool = False
    target_release_group_mbid: str | None = None


class MusicArtistUpdate(BaseModel):
    monitored: bool | None = None
    monitor_policy: ArtistMonitorPolicy | None = None
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    tags: list[str] | None = None


class MusicArtistSummaryDTO(BaseModel):
    id: str
    musicbrainz_artist_id: str | None = None
    name: str
    sort_name: str
    disambiguation: str = ""
    artist_type: str = ""
    status: str
    genres: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    is_various_artists: bool = False
    is_local_unlinked: bool = False
    monitored: bool
    monitor_policy: str
    quality_profile_id: str
    metadata_profile_id: str
    root_folder_id: str
    folder_path: str
    artwork_url: str | None = None
    album_count: int = 0
    monitored_album_count: int = 0
    owned_album_count: int = 0
    total_track_count: int = 0
    owned_track_count: int = 0
    size_on_disk_bytes: int = 0
    last_metadata_refresh_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class MusicArtistDetailDTO(MusicArtistSummaryDTO):
    overview: str = ""
    albums: list[MusicAlbumSummaryDTO] = Field(default_factory=list)
    discography_groups: dict[str, list[MusicAlbumSummaryDTO]] = Field(default_factory=dict)


class MusicBulkEditRequest(BaseModel):
    artist_ids: list[str] = Field(..., min_length=1)
    monitored: bool | None = None
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    root_folder_id: str | None = None
    move_files: bool = False
    tags_add: list[str] | None = None
    tags_remove: list[str] | None = None
    tags_replace: list[str] | None = None


class MusicBulkEditResponse(BaseModel):
    updated_count: int
    moved_file_count: int = 0
    reevaluated_album_count: int = 0
    artist_ids: list[str]


class MusicBulkDeleteRequest(BaseModel):
    artist_ids: list[str] = Field(..., min_length=1)
    delete_files: bool = False


class MusicBulkDeleteResponse(BaseModel):
    deleted_count: int
    deleted_file_count: int = 0


# ---------------------------------------------------------------------------
# Search, Interactive Search, Grab, Manual Import
# ---------------------------------------------------------------------------


class MusicSearchCandidateDTO(BaseModel):
    guid: str
    title: str
    indexer_id: str
    indexer_name: str
    protocol: Literal["torrent", "usenet"]
    download_url: str
    size_bytes: int = 0
    seeders: int | None = None
    leechers: int | None = None
    published_at: datetime | None = None
    quality_id: str
    quality_title: str
    is_lossless: bool = False
    source_type: str = ""
    bit_depth: int | None = None
    sample_rate_hz: int | None = None
    edition_tags: list[str] = Field(default_factory=list)
    release_group: str = ""
    approved: bool = False
    score: int = 0
    custom_format_score: int = 0
    rejections: list[str] = Field(default_factory=list)


class MusicInteractiveSearchResponse(BaseModel):
    album_id: str
    candidates: list[MusicSearchCandidateDTO]
    warnings: list[str] = Field(default_factory=list)


class MusicGrabRequest(BaseModel):
    guid: str
    title: str
    indexer_id: str
    protocol: Literal["torrent", "usenet"]
    download_url: str
    size_bytes: int = 0
    release_group: str = ""
    quality_id: str | None = None


class MusicGrabResponse(BaseModel):
    grabbed: bool
    album_id: str
    download_id: str | None = None
    title: str = ""
    message: str = ""


class MusicAutoSearchResponse(BaseModel):
    searched_albums: int
    grabbed_count: int
    results: list[MusicGrabResponse] = Field(default_factory=list)


class MusicManualImportRequest(BaseModel):
    source_path: str = Field(..., min_length=1)
    artist_id: str | None = None
    album_id: str | None = None
    album_release_id: str | None = None
    download_id: str | None = None
    allow_partial_import: bool = False
    allow_quality_override: bool = False
    import_as_local: bool = False
    root_folder_id: str | None = None
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    transfer_mode: Literal["hardlink", "copy", "move"] = "hardlink"


class MusicManualImportResponse(BaseModel):
    imported: bool
    artist_id: str
    album_id: str
    album_release_id: str
    imported_track_count: int
    expected_track_count: int
    is_partial: bool = False
    effective_quality_id: str
    effective_quality_title: str
    companion_files: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Two-Step Read-Only Library Import Scanner & Organize/Rename
# ---------------------------------------------------------------------------


class MusicLibraryScanRequest(BaseModel):
    root_folder_id: str | None = None
    path: str | None = None


class MusicLibraryScanAlbumItem(BaseModel):
    folder_path: str
    inferred_artist: str
    inferred_album: str
    inferred_year: int | None = None
    is_various_artists: bool = False
    disc_count: int = 1
    track_count: int = 0
    probed_quality_id: str = "mp3_320"
    probed_quality_title: str = "MP3-320"
    probed_codec: str = ""
    status: Literal["matched", "unmatched", "already_tracked", "unreadable"] = "unmatched"
    proposed_artist_mbid: str | None = None
    proposed_artist_name: str | None = None
    proposed_release_group_mbid: str | None = None
    proposed_album_title: str | None = None
    confidence: float = 0.0
    sample_tracks: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class MusicLibraryScanResponse(BaseModel):
    root_folder_id: str | None = None
    scan_path: str
    total_folders_scanned: int
    matched_count: int
    unmatched_count: int
    already_tracked_count: int
    items: list[MusicLibraryScanAlbumItem]


class MusicLibraryCommitSelection(BaseModel):
    folder_path: str
    musicbrainz_artist_id: str | None = None
    musicbrainz_release_group_id: str | None = None
    import_as_local: bool = False
    artist_name: str | None = None
    album_title: str | None = None
    is_various_artists: bool = False


class MusicLibraryCommitRequest(BaseModel):
    root_folder_id: str
    quality_profile_id: str | None = None
    metadata_profile_id: str | None = None
    monitored: bool = True
    selections: list[MusicLibraryCommitSelection] = Field(..., min_length=1)


class MusicLibraryCommitResponse(BaseModel):
    imported_artists: int
    imported_albums: int
    imported_track_files: int
    local_unlinked_albums: int = 0
    errors: list[str] = Field(default_factory=list)


class MusicOrganizeRequest(BaseModel):
    artist_id: str | None = None
    album_id: str | None = None


class MusicOrganizeItem(BaseModel):
    track_file_id: str
    album_id: str
    current_path: str
    target_path: str
    changed: bool


class MusicOrganizePreviewResponse(BaseModel):
    total_files: int
    changed_count: int
    items: list[MusicOrganizeItem]


class MusicOrganizeApplyResponse(BaseModel):
    renamed_count: int
    unchanged_count: int
    errors: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Calendar & Wanted
# ---------------------------------------------------------------------------


class MusicCalendarEventDTO(BaseModel):
    album_id: str
    artist_id: str
    artist_name: str
    album_title: str
    primary_type: str
    secondary_types: list[str] = Field(default_factory=list)
    release_date: date
    artwork_url: str | None = None
    monitored: bool
    status: AlbumStatus


class MusicWantedListResponse(BaseModel):
    items: list[MusicAlbumSummaryDTO]
    total: int
    page: int
    page_size: int


class MusicWantedSearchRequest(BaseModel):
    album_ids: list[str] | None = None
    mode: Literal["missing", "cutoff_unmet"] = "missing"
    search_all: bool = False
    limit: int = Field(default=25, ge=1, le=200)
