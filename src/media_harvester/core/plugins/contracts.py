from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime
from typing import Any, ClassVar, Literal, TypeVar

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class IndexerSearchQuery(BaseModel):
    query: str = ""
    media_type: MediaType | None = None
    categories: list[str] = Field(default_factory=list)
    external_ids: dict[str, str] = Field(default_factory=dict)
    limit: int = Field(default=100, ge=1, le=500)


class IndexerRelease(BaseModel):
    guid: str
    title: str
    download_url: str
    protocol: Literal["torrent", "usenet"]
    size_bytes: int | None = None
    published_at: datetime | None = None
    seeders: int | None = None
    leechers: int | None = None
    info_url: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class IndexerPlugin(BasePlugin[TConfig], ABC):
    """Contract for torrent and usenet release discovery indexers."""

    @abstractmethod
    async def search(
        self,
        config: TConfig,
        ctx: PluginContext,
        query: IndexerSearchQuery,
    ) -> list[IndexerRelease]: ...

    @abstractmethod
    async def rss_sync(
        self,
        config: TConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[IndexerRelease]: ...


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
