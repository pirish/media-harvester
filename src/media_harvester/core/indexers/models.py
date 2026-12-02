from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from media_harvester.core.config import MediaType
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    IndexerCapabilities,
    IndexerProtocol,
    PluginConfigSchema,
    PluginInstanceStatus,
    ReleaseCandidate,
)

DEFAULT_MEDIA_CATEGORIES: dict[MediaType, list[str]] = {
    "movies": ["2000"],
    "audiobooks": ["3030"],
    "tv": ["5000"],
    "music": ["3000", "3010", "3040"],
    "books": ["7000", "7020"],
}


class BaseIndexerConfig(PluginConfigSchema):
    """Shared declarative operational configuration inherited by built-in & custom indexers."""

    enable_rss: bool = Field(
        default=True,
        title="Enable RSS Sync",
        description="Include this indexer in scheduled passive RSS Sync polls.",
        json_schema_extra={"x-ui": {"order": 20}},
    )
    enable_automatic_search: bool = Field(
        default=True,
        title="Enable Automatic Search",
        description="Include this indexer in background automated searches.",
        json_schema_extra={"x-ui": {"order": 21}},
    )
    enable_interactive_search: bool = Field(
        default=True,
        title="Enable Interactive Search",
        description="Include this indexer in manual interactive searches.",
        json_schema_extra={"x-ui": {"order": 22}},
    )

    categories_movies: list[str] = Field(
        default_factory=lambda: list(DEFAULT_MEDIA_CATEGORIES["movies"]),
        title="Movies Categories",
        description="Comma-separated category IDs used for Movies searches and RSS.",
        json_schema_extra={"x-ui": {"order": 30, "placeholder": "2000, 2040"}},
    )
    categories_audiobooks: list[str] = Field(
        default_factory=lambda: list(DEFAULT_MEDIA_CATEGORIES["audiobooks"]),
        title="Audiobooks Categories",
        description="Comma-separated category IDs used for Audiobooks searches and RSS.",
        json_schema_extra={"x-ui": {"order": 31, "placeholder": "3030"}},
    )
    categories_tv: list[str] = Field(
        default_factory=lambda: list(DEFAULT_MEDIA_CATEGORIES["tv"]),
        title="TV Categories",
        description="Comma-separated category IDs used for TV searches and RSS.",
        json_schema_extra={"x-ui": {"order": 32, "placeholder": "5000, 5040"}},
    )
    categories_music: list[str] = Field(
        default_factory=lambda: list(DEFAULT_MEDIA_CATEGORIES["music"]),
        title="Music Categories",
        description="Comma-separated category IDs used for Music searches and RSS.",
        json_schema_extra={"x-ui": {"order": 33, "placeholder": "3000, 3040"}},
    )
    categories_books: list[str] = Field(
        default_factory=lambda: list(DEFAULT_MEDIA_CATEGORIES["books"]),
        title="Books Categories",
        description="Comma-separated category IDs used for Books searches and RSS.",
        json_schema_extra={"x-ui": {"order": 34, "placeholder": "7000, 7020"}},
    )

    minimum_seeders: int | None = Field(
        default=None,
        ge=0,
        title="Minimum Seeders",
        description="Flag torrent candidates below this seeder count (non-destructive).",
        json_schema_extra={"x-ui": {"order": 40, "placeholder": "1"}},
    )
    seed_ratio: float | None = Field(
        default=None,
        ge=0.0,
        title="Seed Ratio Goal",
        description="Preferred seeding ratio metadata attached to torrent candidates.",
        json_schema_extra={"x-ui": {"order": 41, "placeholder": "1.0"}},
    )
    seed_time_minutes: int | None = Field(
        default=None,
        ge=0,
        title="Seed Time (minutes)",
        description="Preferred seeding duration metadata attached to torrent candidates.",
        json_schema_extra={"x-ui": {"order": 42, "placeholder": "1440"}},
    )
    retention_days: int | None = Field(
        default=None,
        ge=1,
        title="Usenet Retention (days)",
        description="Flag Usenet candidates older than this retention window.",
        json_schema_extra={"x-ui": {"order": 43, "placeholder": "1500"}},
    )
    max_daily_queries: int | None = Field(
        default=None,
        ge=1,
        title="Max Daily API Queries",
        description="Daily query cap per indexer instance (resets at UTC midnight).",
        json_schema_extra={"x-ui": {"order": 50, "placeholder": "1000"}},
    )
    max_daily_grabs: int | None = Field(
        default=None,
        ge=1,
        title="Max Daily Grabs",
        description="Daily descriptor grab cap per indexer instance (resets at UTC midnight).",
        json_schema_extra={"x-ui": {"order": 51, "placeholder": "100"}},
    )

    def categories_for_media_type(self, media_type: MediaType) -> list[str]:
        mapping: dict[MediaType, list[str]] = {
            "movies": self.categories_movies,
            "audiobooks": self.categories_audiobooks,
            "tv": self.categories_tv,
            "music": self.categories_music,
            "books": self.categories_books,
        }
        configured = [c.strip() for c in mapping[media_type] if str(c).strip()]
        return configured if configured else list(DEFAULT_MEDIA_CATEGORIES[media_type])


class IndexerQuotaExceededError(RuntimeError):
    """Raised when an indexer hits its local daily quota or upstream quota error code."""

    def __init__(
        self,
        instance_id: str,
        message: str,
        *,
        code: str = "INDEXER_QUOTA_EXCEEDED",
        paused_until: datetime | None = None,
    ) -> None:
        super().__init__(redact_string(message))
        self.instance_id = instance_id
        self.code = code
        self.paused_until = paused_until


class DescriptorValidationError(ValueError):
    """Raised when a fetched or returned release descriptor fails Principle I safety checks."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(redact_string(message))
        self.code = code


class NabProtocolError(RuntimeError):
    """Structured error parsed from Torznab/Newznab <error code='...' description='...'/>."""

    def __init__(
        self,
        error_code: int,
        description: str,
        *,
        is_auth_error: bool = False,
        is_quota_error: bool = False,
    ) -> None:
        self.error_code = error_code
        self.description = redact_string(description)
        self.is_auth_error = is_auth_error
        self.is_quota_error = is_quota_error
        super().__init__(f"Indexer protocol error {error_code}: {self.description}")


class IndexerQuotaStateDTO(BaseModel):
    instance_id: str
    queries_today: int = 0
    grabs_today: int = 0
    max_daily_queries: int | None = None
    max_daily_grabs: int | None = None
    quota_reset_at: datetime
    paused_until: datetime | None = None
    pause_reason: str | None = None


class IndexerSyncStateDTO(BaseModel):
    instance_id: str
    media_type: MediaType
    last_seen_guid: str | None = None
    last_seen_published_at: datetime | None = None
    last_synced_at: datetime | None = None
    last_item_count: int = 0


class IndexerSummaryDTO(BaseModel):
    instance_id: str
    plugin_id: str
    display_name: str
    protocol: IndexerProtocol
    enabled: bool
    priority: int
    status: PluginInstanceStatus
    media_types: list[MediaType]
    enable_rss: bool
    enable_automatic_search: bool
    enable_interactive_search: bool
    capabilities: IndexerCapabilities | None = None
    quota: IndexerQuotaStateDTO
    sync_states: list[IndexerSyncStateDTO] = Field(default_factory=list)


class IndexerSearchWarning(BaseModel):
    indexer_id: str
    indexer_name: str
    code: str
    message: str


class MediaSearchResult(BaseModel):
    media_type: MediaType
    mode: Literal["interactive", "automatic"]
    candidates: list[ReleaseCandidate] = Field(default_factory=list)
    warnings: list[IndexerSearchWarning] = Field(default_factory=list)
    notice: str | None = None
    indexers_queried: int = 0
    indexers_succeeded: int = 0
    cache_hits: int = 0
    elapsed_ms: int = 0
