from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime
from typing import Any, ClassVar, Literal, TypeVar

import httpx
from fastapi import APIRouter
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.modules.contracts import MediaModule
from media_harvester.core.tasks.contracts import TaskQueueBackend

PLUGIN_API_VERSION = 1

PluginCategory = Literal[
    "indexers",
    "download_clients",
    "metadata",
    "notifications",
    "media_types",
    "task_queues",
    "api_compat",
]

PLUGIN_CATEGORIES: tuple[PluginCategory, ...] = (
    "indexers",
    "download_clients",
    "metadata",
    "notifications",
    "media_types",
    "task_queues",
    "api_compat",
)

PLUGIN_ENTRY_POINT_GROUPS: dict[PluginCategory, str] = {
    category: f"media_harvester.plugins.{category}" for category in PLUGIN_CATEGORIES
}

PluginSource = Literal["builtin", "package", "local"]
PluginLoadStatus = Literal["available", "incompatible", "error", "collision"]
PluginInstanceStatus = Literal["active", "disabled", "missing_plugin"]
CircuitState = Literal["closed", "open", "half_open"]

_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")


class PluginMetadata(BaseModel):
    """Immutable metadata manifest declared by every built-in or third-party plugin."""

    model_config = ConfigDict(frozen=True)

    plugin_id: str
    name: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    api_version: int = Field(default=PLUGIN_API_VERSION, ge=1)
    category: PluginCategory
    author: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1000)
    capabilities: dict[str, Any] = Field(default_factory=dict)

    @field_validator("plugin_id")
    @classmethod
    def _validate_plugin_id(cls, value: str) -> str:
        if not _PLUGIN_ID_RE.match(value):
            raise ValueError(
                "plugin_id must match ^[a-z0-9][a-z0-9._-]{1,63}$ "
                "(lowercase letters, digits, '.', '_', '-')"
            )
        return value


class PluginConfigSchema(BaseModel):
    """Base Pydantic v2 model for plugin configuration with strict field validation."""

    model_config = ConfigDict(extra="forbid")


class PluginExecutionPolicy(BaseModel):
    """Optional per-instance fault-isolation guard overrides."""

    timeout_seconds: float | None = Field(default=None, gt=0.0)
    rate_limit_requests: int | None = Field(default=None, ge=1)
    rate_limit_period_seconds: float | None = Field(default=None, gt=0.0)
    circuit_failure_threshold: int | None = Field(default=None, ge=1)
    circuit_base_cooldown_seconds: int | None = Field(default=None, ge=1)
    circuit_max_cooldown_seconds: int | None = Field(default=None, ge=1)


class ConnectionTestResult(BaseModel):
    ok: bool
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int | None = None


class PluginContext(BaseModel):
    """Runtime execution context injected into every plugin method invocation."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    instance_id: str
    plugin_id: str
    http_client: httpx.AsyncClient
    logger: Any


TConfig = TypeVar("TConfig", bound=PluginConfigSchema)


class BasePlugin[TConfig: PluginConfigSchema](ABC):
    """Versioned base contract implemented by all Media Harvester plugins."""

    metadata: ClassVar[PluginMetadata]
    config_schema: ClassVar[type[PluginConfigSchema]]

    @abstractmethod
    async def test_connection(
        self,
        config: TConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        """Verify connectivity and credentials within the host timeout guard."""


IndexerProtocol = Literal["torrent", "usenet"]
SearchMode = Literal["automatic", "interactive", "rss"]
ReleasePayloadKind = Literal["torrent_bytes", "magnet_uri", "nzb_bytes", "remote_url"]


class IndexerCategory(BaseModel):
    """Hierarchical category node advertised by an indexer."""

    id: str
    name: str
    parent_id: str | None = None
    subcategories: list[IndexerCategory] = Field(default_factory=list)


class IndexerCapabilities(BaseModel):
    """Discovered search modes, supported identifier params, limits, and category tree."""

    supports_search: bool = True
    supports_movie_search: bool = False
    supports_tv_search: bool = False
    supports_music_search: bool = False
    supports_book_search: bool = False
    supports_audio_search: bool = False
    supported_params: dict[str, list[str]] = Field(default_factory=dict)
    categories: list[IndexerCategory] = Field(default_factory=list)
    default_limit: int = Field(default=100, ge=1)
    max_limit: int = Field(default=100, ge=1)
    cached_at: datetime | None = None


class SearchQuery(BaseModel):
    """Media-type-aware release search query (backward-compatible with IndexerSearchQuery)."""

    media_type: MediaType | None = None
    mode: SearchMode = "interactive"
    query_text: str = Field(default="", validation_alias=AliasChoices("query_text", "query"))
    external_ids: dict[str, str] = Field(default_factory=dict)
    season: int | None = Field(default=None, ge=0)
    episode: int | None = Field(default=None, ge=0)
    author: str | None = None
    artist: str | None = None
    album: str | None = None
    title: str | None = None
    year: int | None = Field(default=None, ge=1850, le=2200)
    categories: list[str] = Field(default_factory=list)
    bypass_cache: bool = False
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)

    @property
    def query(self) -> str:
        """Backward-compatible alias for query_text."""
        return self.query_text


class RssQuery(BaseModel):
    """Passive RSS feed polling request scoped to a single media domain."""

    media_type: MediaType
    categories: list[str] = Field(default_factory=list)
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class ReleaseCandidate(BaseModel):
    """Canonical normalized release item emitted by Torrent, Usenet, and custom indexers."""

    indexer_id: str = ""
    indexer_name: str = ""
    indexer_priority: int = Field(default=25, ge=1, le=100)
    guid: str
    title: str
    protocol: IndexerProtocol
    size_bytes: int | None = Field(default=None, ge=0)
    published_at: datetime | None = None
    age_hours: float | None = Field(default=None, ge=0.0)
    download_url: str | None = None
    magnet_uri: str | None = None
    info_hash: str | None = None
    info_url: str | None = None
    categories: list[str] = Field(default_factory=list)
    seeders: int | None = Field(default=None, ge=0)
    leechers: int | None = Field(default=None, ge=0)
    grabs: int | None = Field(default=None, ge=0)
    download_volume_factor: float | None = Field(default=None, ge=0.0)
    upload_volume_factor: float | None = Field(default=None, ge=0.0)
    minimum_seeders: int | None = Field(default=None, ge=0)
    seed_ratio: float | None = Field(default=None, ge=0.0)
    seed_time_minutes: int | None = Field(default=None, ge=0)
    flags: list[str] = Field(default_factory=list)
    raw_attributes: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("raw_attributes", "extra"),
    )


class ReleasePayload(BaseModel):
    """Validated, size-capped descriptor artifact returned by fetch_release_payload."""

    kind: ReleasePayloadKind
    filename: str | None = None
    content_bytes: bytes | None = None
    magnet_uri: str | None = None
    remote_url: str | None = None
    info_hash: str | None = None
    info_hash_v2: str | None = None
    size_bytes: int = Field(default=0, ge=0)


# Backward-compatible aliases preserved from Feature 002
IndexerSearchQuery = SearchQuery
IndexerRelease = ReleaseCandidate


class IndexerPlugin(BasePlugin[TConfig], ABC):
    """Contract for torrent, usenet, and custom website release discovery indexers."""

    protocol: ClassVar[IndexerProtocol] = "torrent"

    def get_protocol(self, config: TConfig) -> IndexerProtocol:
        """Return effective protocol for this plugin instance."""
        configured = getattr(config, "protocol", None)
        if configured in ("torrent", "usenet"):
            return configured  # type: ignore[no-any-return]
        return self.protocol

    async def get_capabilities(
        self,
        config: TConfig,
        ctx: PluginContext,
    ) -> IndexerCapabilities:
        """Discover supported search modes, parameters, pagination limits, and categories."""
        return IndexerCapabilities(
            supports_search=True,
            supported_params={"search": ["q"]},
        )

    @abstractmethod
    async def search(
        self,
        config: TConfig,
        ctx: PluginContext,
        query: SearchQuery,
        *,
        capabilities: IndexerCapabilities | None = None,
    ) -> list[ReleaseCandidate]: ...

    async def fetch_rss(
        self,
        config: TConfig,
        ctx: PluginContext,
        query: RssQuery,
    ) -> list[ReleaseCandidate]:
        """Fetch passive RSS items (defaults to legacy rss_sync when overridden)."""
        if type(self).rss_sync is not IndexerPlugin.rss_sync:
            return await self.rss_sync(config, ctx, categories=query.categories)
        return await self.search(
            config,
            ctx,
            SearchQuery(
                media_type=query.media_type,
                mode="rss",
                categories=list(query.categories),
                limit=query.limit,
                offset=query.offset,
            ),
        )

    async def rss_sync(
        self,
        config: TConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[ReleaseCandidate]:
        """Legacy Feature 002 RSS hook delegating to fetch_rss."""
        return await self.fetch_rss(
            config,
            ctx,
            RssQuery(media_type="movies", categories=list(categories)),
        )

    async def fetch_release_payload(
        self,
        config: TConfig,
        ctx: PluginContext,
        candidate: ReleaseCandidate,
        *,
        max_descriptor_bytes: int = 10_485_760,
    ) -> ReleasePayload:
        """Fetch & validate ONLY a size-capped .torrent, magnet:, or .nzb descriptor."""
        from media_harvester.core.indexers.payload import fetch_and_validate_descriptor

        return await fetch_and_validate_descriptor(
            http_client=ctx.http_client,
            candidate=candidate,
            max_descriptor_bytes=max_descriptor_bytes,
        )


class DownloadSubmitRequest(BaseModel):
    """Delegation-only descriptor passed to an external download client (Principle I)."""

    title: str
    protocol: Literal["torrent", "usenet"]
    download_url: str | None = None
    magnet_uri: str | None = None
    payload_bytes: bytes | None = None
    category: str | None = None
    paused: bool = False


class DownloadSubmissionResult(BaseModel):
    external_id: str
    status: str = "queued"
    message: str = ""


class DownloadQueueItem(BaseModel):
    external_id: str
    title: str
    protocol: Literal["torrent", "usenet"]
    status: str
    progress_percent: float = 0.0
    category: str | None = None
    output_path: str | None = None


class DownloadClientPlugin(BasePlugin[TConfig], ABC):
    """Strictly delegation-only contract for external download clients (zero direct transfers)."""

    @abstractmethod
    async def submit_grab(
        self,
        config: TConfig,
        ctx: PluginContext,
        request: DownloadSubmitRequest,
    ) -> DownloadSubmissionResult: ...

    @abstractmethod
    async def list_queue(
        self,
        config: TConfig,
        ctx: PluginContext,
        category: str | None = None,
    ) -> list[DownloadQueueItem]: ...

    @abstractmethod
    async def remove_item(
        self,
        config: TConfig,
        ctx: PluginContext,
        external_id: str,
        *,
        delete_files: bool = False,
    ) -> bool: ...


class MetadataSearchResult(BaseModel):
    external_id: str
    title: str
    year: int | None = None
    media_type: MediaType
    overview: str = ""
    extra: dict[str, Any] = Field(default_factory=dict)


class MetadataProviderPlugin(BasePlugin[TConfig], ABC):
    """Contract for external catalog and identifier metadata lookups."""

    @abstractmethod
    async def search(
        self,
        config: TConfig,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
    ) -> list[MetadataSearchResult]: ...

    @abstractmethod
    async def get_by_id(
        self,
        config: TConfig,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None: ...


class NotificationPlugin(BasePlugin[TConfig], ABC):
    """Contract for messaging webhooks and read-only downstream library scan pings."""

    @abstractmethod
    async def send(
        self,
        config: TConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None: ...


class MediaModulePlugin(BasePlugin[TConfig], ABC):
    """Contract for pluggable MediaModule definitions within canonical media domains."""

    @abstractmethod
    def build_media_module(self, config: TConfig) -> MediaModule: ...


class TaskQueueBackendPlugin(BasePlugin[TConfig], ABC):
    """Contract for pluggable external TaskQueueBackend adapters (e.g., Redis/RabbitMQ)."""

    backend_name: ClassVar[str]

    @abstractmethod
    def create_backend(
        self,
        config: TConfig,
        app_config: InstanceConfig,
        db: DatabaseManager,
    ) -> TaskQueueBackend: ...


class ApiCompatPlugin(BasePlugin[TConfig], ABC):
    """Contract for optional post-MVP API compatibility shims mounted outside /api/v1."""

    prefix: ClassVar[str]

    @abstractmethod
    def build_router(self, config: TConfig) -> APIRouter: ...


CATEGORY_BASE_CLASSES: dict[PluginCategory, type[Any]] = {
    "indexers": IndexerPlugin,
    "download_clients": DownloadClientPlugin,
    "metadata": MetadataProviderPlugin,
    "notifications": NotificationPlugin,
    "media_types": MediaModulePlugin,
    "task_queues": TaskQueueBackendPlugin,
    "api_compat": ApiCompatPlugin,
}
