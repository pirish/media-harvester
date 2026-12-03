"""Declarative download client config base, operational DTOs & domain errors (Feature 004)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from media_harvester.core.config import MediaType
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    DownloadClientCapabilities,
    DownloadPriority,
    DownloadProtocol,
    PluginConfigSchema,
    PluginInstanceStatus,
)

DEFAULT_DOWNLOAD_CATEGORIES: dict[MediaType, str] = {
    "movies": "harvester-movies",
    "audiobooks": "harvester-audiobooks",
    "tv": "harvester-tv",
    "music": "harvester-music",
    "books": "harvester-books",
}

TrackedDownloadStatus = Literal[
    "pending_delay",
    "queued",
    "downloading",
    "paused",
    "completed_pending_import",
    "importing",
    "imported",
    "failed",
    "import_blocked",
    "manual_import_required",
    "removed",
]

DownloadHistoryEventType = Literal[
    "grabbed",
    "completed",
    "failed",
    "removed",
    "blocklisted",
]


class BaseDownloadClientConfig(PluginConfigSchema):
    """Shared declarative config inherited by qBittorrent, SABnzbd & custom download clients."""

    category_movies: str = Field(
        default=DEFAULT_DOWNLOAD_CATEGORIES["movies"],
        min_length=1,
        max_length=128,
        title="Movies Category",
        description="Category/label assigned to Movies downloads.",
        json_schema_extra={"x-ui": {"order": 20}},
    )
    category_audiobooks: str = Field(
        default=DEFAULT_DOWNLOAD_CATEGORIES["audiobooks"],
        min_length=1,
        max_length=128,
        title="Audiobooks Category",
        description="Category/label assigned to Audiobooks downloads.",
        json_schema_extra={"x-ui": {"order": 21}},
    )
    category_tv: str = Field(
        default=DEFAULT_DOWNLOAD_CATEGORIES["tv"],
        min_length=1,
        max_length=128,
        title="TV Category",
        description="Category/label assigned to TV downloads.",
        json_schema_extra={"x-ui": {"order": 22}},
    )
    category_music: str = Field(
        default=DEFAULT_DOWNLOAD_CATEGORIES["music"],
        min_length=1,
        max_length=128,
        title="Music Category",
        description="Category/label assigned to Music downloads.",
        json_schema_extra={"x-ui": {"order": 23}},
    )
    category_books: str = Field(
        default=DEFAULT_DOWNLOAD_CATEGORIES["books"],
        min_length=1,
        max_length=128,
        title="Books Category",
        description="Category/label assigned to Books downloads.",
        json_schema_extra={"x-ui": {"order": 24}},
    )

    default_priority: DownloadPriority = Field(
        default="normal",
        title="Default Download Priority",
        description="Default priority requested when submitting jobs.",
        json_schema_extra={"x-ui": {"order": 30}},
    )
    add_paused: bool = Field(
        default=False,
        title="Add Paused",
        description="Submit newly grabbed downloads in a paused state.",
        json_schema_extra={"x-ui": {"order": 31}},
    )
    remove_completed: bool = Field(
        default=False,
        title="Remove Completed Downloads (Opt-In)",
        description=(
            "When enabled, remove Usenet jobs after import and Torrent jobs strictly after "
            "both import and client-confirmed seeding completion."
        ),
        json_schema_extra={"x-ui": {"order": 40}},
    )
    remove_failed: bool = Field(
        default=False,
        title="Remove Failed Downloads (Opt-In)",
        description="When enabled, remove failed jobs from the external client after blocklisting.",
        json_schema_extra={"x-ui": {"order": 41}},
    )
    remove_data: bool = Field(
        default=True,
        title="Delete Client Data on Removal",
        description="Pass delete_files=true when opt-in removal removes a job from the client.",
        json_schema_extra={"x-ui": {"order": 42}},
    )

    def category_for_media_type(self, media_type: MediaType) -> str:
        mapping: dict[MediaType, str] = {
            "movies": self.category_movies,
            "audiobooks": self.category_audiobooks,
            "tv": self.category_tv,
            "music": self.category_music,
            "books": self.category_books,
        }
        val = mapping[media_type].strip()
        return val or DEFAULT_DOWNLOAD_CATEGORIES[media_type]

    def categories_map(self) -> dict[MediaType, str]:
        return {
            "movies": self.category_for_media_type("movies"),
            "audiobooks": self.category_for_media_type("audiobooks"),
            "tv": self.category_for_media_type("tv"),
            "music": self.category_for_media_type("music"),
            "books": self.category_for_media_type("books"),
        }

    def configured_host(self) -> str:
        raw_url = getattr(self, "base_url", None) or getattr(self, "host_url", None)
        if raw_url is None:
            return ""
        parsed = urlsplit(str(raw_url))
        return (parsed.hostname or "").lower()


class DownloadBlocklistedError(ValueError):
    """Raised when attempting to grab a release that matches the media type's Blocklist."""

    def __init__(self, message: str, *, entry_id: str | None = None) -> None:
        super().__init__(redact_string(message))
        self.entry_id = entry_id


class DownloadClientUnavailableError(RuntimeError):
    """Raised when no healthy enabled download client can accept a grab for protocol/media_type."""

    def __init__(self, message: str) -> None:
        super().__init__(redact_string(message))


class DownloadClientProtocolError(RuntimeError):
    """Raised when an external download client returns a protocol, auth, or version error."""

    def __init__(self, message: str, *, code: str = "DOWNLOAD_CLIENT_ERROR") -> None:
        super().__init__(redact_string(message))
        self.code = code


class DownloadClientSummaryDTO(BaseModel):
    instance_id: str
    plugin_id: str
    display_name: str
    protocol: DownloadProtocol
    host: str
    enabled: bool
    priority: int
    status: PluginInstanceStatus
    media_types: list[MediaType]
    remove_completed: bool
    remove_failed: bool
    remove_data: bool
    categories_by_media_type: dict[str, str] = Field(default_factory=dict)
    capabilities: DownloadClientCapabilities


class RemotePathMappingDTO(BaseModel):
    mapping_id: str
    host: str
    remote_path: str
    local_path: str
    managed_by: str | None = None
    sync_id: str | None = None
    locked_fields: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TrackedDownloadDTO(BaseModel):
    download_id: str
    media_type: MediaType
    media_item_id: str | None = None
    client_instance_id: str | None = None
    client_name: str = ""
    external_download_id: str | None = None
    protocol: DownloadProtocol
    indexer_id: str | None = None
    release_guid: str | None = None
    info_hash: str | None = None
    release_title: str
    category: str = ""
    size_bytes: int | None = None
    remaining_bytes: int | None = None
    progress_percent: float = 0.0
    eta_seconds: int | None = None
    status: TrackedDownloadStatus
    remote_output_path: str | None = None
    mapped_local_path: str | None = None
    seeding_complete: bool = False
    is_orphan: bool = False
    delay_until: datetime | None = None
    warnings: list[str] = Field(default_factory=list)
    failure_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class DelayProfileDTO(BaseModel):
    profile_id: str
    media_type: MediaType
    name: str
    order_index: int = 10
    preferred_protocol: DownloadProtocol = "usenet"
    usenet_delay_minutes: int = 0
    torrent_delay_minutes: int = 0
    bypass_if_highest_quality: bool = True
    bypass_if_above_custom_format_score: int | None = None
    tags: list[str] = Field(default_factory=list)
    enabled: bool = True
    created_at: datetime
    updated_at: datetime


class BlocklistEntryDTO(BaseModel):
    entry_id: str
    media_type: MediaType
    indexer_id: str | None = None
    release_guid: str | None = None
    info_hash: str | None = None
    release_title: str
    size_bytes: int | None = None
    protocol: DownloadProtocol
    reason: str = ""
    source: Literal["automatic", "manual"] = "automatic"
    created_at: datetime


class DownloadHistoryEventDTO(BaseModel):
    event_id: str
    media_type: MediaType
    download_id: str | None = None
    client_instance_id: str | None = None
    event_type: DownloadHistoryEventType
    release_title: str
    protocol: DownloadProtocol
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class QueueSyncResultDTO(BaseModel):
    media_type: MediaType
    clients_polled: int = 0
    promoted_from_delay: int = 0
    completed_ready: int = 0
    failed_handled: int = 0
    import_blocked: int = 0
    orphans_detected: int = 0
    warnings: list[str] = Field(default_factory=list)
