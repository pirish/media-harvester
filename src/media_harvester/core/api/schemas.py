from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from media_harvester.core.auth.contracts import AuthSource
from media_harvester.core.config import AuthMode, InstanceMode, MediaType, ProcessRole, Role
from media_harvester.core.downloads.models import (
    DownloadHistoryEventType,
    TrackedDownloadStatus,
)
from media_harvester.core.health.contracts import HealthSeverity
from media_harvester.core.modules.contracts import MediaModuleDescriptor
from media_harvester.core.plugins.contracts import (
    CircuitState,
    DownloadProtocol,
    IndexerProtocol,
    PluginCategory,
    PluginExecutionPolicy,
    PluginInstanceStatus,
    PluginLoadStatus,
    PluginSource,
)
from media_harvester.core.plugins.schema import UiFieldHint
from media_harvester.core.tasks.contracts import TaskRunStatus, TriggerSource


class PrincipalSummaryResponse(BaseModel):
    authenticated: bool
    user_id: str | None = None
    username: str | None = None
    auth_source: AuthSource | None = None
    role: Role | None = None
    allowed_media_types: list[MediaType] = Field(default_factory=list)


class BootstrapResponse(BaseModel):
    instance_id: str
    instance_name: str
    instance_mode: InstanceMode
    auth_mode: AuthMode
    rbac_enabled: bool
    setup_required: bool
    oidc_enabled: bool
    local_admin_fallback_enabled: bool
    enabled_media_types: list[MediaType]
    workspaces: list[MediaModuleDescriptor]
    principal: PrincipalSummaryResponse


class SystemStatusResponse(BaseModel):
    instance_id: str
    instance_name: str
    version: str
    instance_mode: InstanceMode
    process_role: ProcessRole
    enabled_media_types: list[MediaType]
    database_dialect: Literal["sqlite", "postgresql"]
    db_schema: str | None
    task_queue_backend: str
    auth_mode: AuthMode
    rbac_enabled: bool
    uptime_seconds: float
    health_summary: HealthSeverity


class HealthCheckItemResponse(BaseModel):
    check_key: str
    source: str
    media_type: str
    severity: HealthSeverity
    code: str
    message: str
    remediation: str
    checked_at: datetime


class ScopedSettingItemResponse(BaseModel):
    scope: str
    key: str
    value: Any = None
    is_secret: bool
    has_value: bool
    updated_at: datetime


class ScopedSettingUpsertRequest(BaseModel):
    key: str = Field(min_length=1, max_length=128)
    value: Any
    is_secret: bool = False


class ScheduledTaskItemResponse(BaseModel):
    task_key: str
    display_name: str
    media_type: str
    interval_seconds: int | None
    singleton: bool
    enabled: bool
    max_attempts: int
    next_run_at: datetime | None
    last_run_at: datetime | None


class TaskRunItemResponse(BaseModel):
    run_id: str
    task_key: str
    media_type: str
    trigger_source: TriggerSource
    attempt: int
    max_attempts: int
    status: TaskRunStatus
    worker_id: str | None = None
    lease_expires_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    correlation_id: str
    error_message: str | None = None
    created_at: datetime


class SetupRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    role: Role
    allowed_media_types: list[MediaType] | None = None


class UserSummaryResponse(BaseModel):
    user_id: str
    username: str
    auth_source: str
    is_active: bool
    role: Role
    allowed_media_types: list[MediaType]
    created_at: datetime


class ApiKeyCreateRequest(BaseModel):
    label: str = Field(min_length=1, max_length=128)
    role: Role = "admin"
    allowed_media_types: list[MediaType] | None = None


class ApiKeySummaryResponse(BaseModel):
    key_id: str
    label: str
    key_prefix: str
    is_revoked: bool
    role: Role
    allowed_media_types: list[MediaType]
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class ApiKeyCreatedResponse(BaseModel):
    key_id: str
    label: str
    key_prefix: str
    raw_key: str
    created_at: datetime


class MediaStatusResponse(BaseModel):
    media_type: MediaType
    display_name: str
    accent_color: str
    accent_name: str
    settings_scope: str
    status: Literal["ok"] = "ok"


class ErrorResponse(BaseModel):
    detail: str
    code: str


class PluginDescriptorResponse(BaseModel):
    plugin_id: str
    name: str
    version: str
    api_version: int
    category: PluginCategory
    source: PluginSource
    source_location: str
    load_status: PluginLoadStatus
    author: str
    description: str
    capabilities: dict[str, Any] = Field(default_factory=dict)
    load_error: str | None = None


class PluginSchemaResponse(BaseModel):
    plugin_id: str
    category: PluginCategory
    api_version: int
    json_schema: dict[str, Any]
    ui_fields: list[UiFieldHint]


class PluginHealthStateResponse(BaseModel):
    instance_id: str
    circuit_state: CircuitState
    consecutive_failures: int
    total_invocations: int
    total_failures: int
    cooldown_until: datetime | None = None
    rate_limited_until: datetime | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_error: str | None = None
    last_latency_ms: int | None = None


class PluginInstanceResponse(BaseModel):
    instance_id: str
    plugin_id: str
    category: PluginCategory
    display_name: str
    enabled: bool
    priority: int
    media_types: list[MediaType]
    tags: list[str]
    settings: dict[str, Any]
    secret_fields_set: list[str]
    execution_policy: PluginExecutionPolicy | None = None
    status: PluginInstanceStatus
    health: PluginHealthStateResponse
    created_at: datetime
    updated_at: datetime


class PluginInstanceCreateRequest(BaseModel):
    plugin_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    priority: int = Field(default=25, ge=1, le=100)
    media_types: list[MediaType] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)
    execution_policy: PluginExecutionPolicy | None = None


class PluginInstanceUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    enabled: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=100)
    media_types: list[MediaType] | None = None
    tags: list[str] | None = None
    settings: dict[str, Any] | None = None
    execution_policy: PluginExecutionPolicy | None = None


class PluginDraftTestRequest(BaseModel):
    settings: dict[str, Any] = Field(default_factory=dict)
    instance_id: str | None = None
    media_types: list[MediaType] | None = None
    execution_policy: PluginExecutionPolicy | None = None


class ConnectionTestResponse(BaseModel):
    ok: bool
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int | None = None


class FieldValidationErrorResponse(BaseModel):
    detail: str
    code: str
    field_errors: dict[str, list[str]]


class IndexerCategorySchema(BaseModel):
    id: str
    name: str
    parent_id: str | None = None
    subcategories: list[IndexerCategorySchema] = Field(default_factory=list)


class IndexerCapabilitiesResponse(BaseModel):
    supports_search: bool
    supports_movie_search: bool
    supports_tv_search: bool
    supports_music_search: bool
    supports_book_search: bool
    supports_audio_search: bool
    supported_params: dict[str, list[str]] = Field(default_factory=dict)
    categories: list[IndexerCategorySchema] = Field(default_factory=list)
    default_limit: int = Field(ge=1)
    max_limit: int = Field(ge=1)
    cached_at: datetime | None = None


class IndexerQuotaStateResponse(BaseModel):
    instance_id: str
    queries_today: int = Field(ge=0)
    grabs_today: int = Field(ge=0)
    max_daily_queries: int | None = None
    max_daily_grabs: int | None = None
    quota_reset_at: datetime
    paused_until: datetime | None = None
    pause_reason: str | None = None


class IndexerSyncStateResponse(BaseModel):
    instance_id: str
    media_type: MediaType
    last_seen_guid: str | None = None
    last_seen_published_at: datetime | None = None
    last_synced_at: datetime | None = None
    last_item_count: int = Field(ge=0)


class IndexerSummaryResponse(BaseModel):
    instance_id: str
    plugin_id: str
    display_name: str
    protocol: IndexerProtocol
    enabled: bool
    priority: int = Field(ge=1, le=100)
    status: PluginInstanceStatus
    media_types: list[MediaType]
    enable_rss: bool
    enable_automatic_search: bool
    enable_interactive_search: bool
    capabilities: IndexerCapabilitiesResponse | None = None
    quota: IndexerQuotaStateResponse
    sync_states: list[IndexerSyncStateResponse] = Field(default_factory=list)


class IndexerTestResponse(BaseModel):
    ok: bool
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int | None = None
    capabilities: IndexerCapabilitiesResponse | None = None


class MediaSearchRequest(BaseModel):
    mode: Literal["interactive", "automatic"] = "interactive"
    query_text: str = ""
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


class IndexerSearchWarningResponse(BaseModel):
    indexer_id: str
    indexer_name: str
    code: str
    message: str


class ReleaseCandidateResponse(BaseModel):
    indexer_id: str
    indexer_name: str
    indexer_priority: int
    guid: str
    title: str
    protocol: IndexerProtocol
    size_bytes: int | None = None
    published_at: datetime | None = None
    age_hours: float | None = None
    download_url: str | None = None
    magnet_uri: str | None = None
    info_hash: str | None = None
    info_url: str | None = None
    categories: list[str] = Field(default_factory=list)
    seeders: int | None = None
    leechers: int | None = None
    grabs: int | None = None
    download_volume_factor: float | None = None
    upload_volume_factor: float | None = None
    minimum_seeders: int | None = None
    seed_ratio: float | None = None
    seed_time_minutes: int | None = None
    flags: list[str] = Field(default_factory=list)
    raw_attributes: dict[str, Any] = Field(default_factory=dict)


class MediaSearchResponse(BaseModel):
    media_type: MediaType
    mode: Literal["interactive", "automatic"]
    candidates: list[ReleaseCandidateResponse] = Field(default_factory=list)
    warnings: list[IndexerSearchWarningResponse] = Field(default_factory=list)
    notice: str | None = None
    indexers_queried: int = Field(ge=0)
    indexers_succeeded: int = Field(ge=0)
    cache_hits: int = Field(ge=0)
    elapsed_ms: int = Field(ge=0)


class DownloadClientCapabilitiesSchema(BaseModel):
    supports_categories: bool
    supports_tags: bool
    supports_priority: bool
    supports_paused_start: bool
    supports_seed_limits: bool
    supports_remove_with_data: bool
    supports_history: bool


class DownloadClientSummaryResponse(BaseModel):
    instance_id: str
    plugin_id: str
    display_name: str
    protocol: DownloadProtocol
    host: str
    enabled: bool
    priority: int = Field(ge=1, le=100)
    status: PluginInstanceStatus
    media_types: list[MediaType]
    remove_completed: bool
    remove_failed: bool
    remove_data: bool
    categories_by_media_type: dict[str, str] = Field(default_factory=dict)
    capabilities: DownloadClientCapabilitiesSchema


class DownloadClientTestResponse(BaseModel):
    ok: bool
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int | None = None
    categories: list[str] = Field(default_factory=list)


class RemotePathMappingCreateRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    remote_path: str = Field(min_length=1, max_length=1024)
    local_path: str = Field(min_length=1, max_length=1024)


class RemotePathMappingResponse(BaseModel):
    mapping_id: str
    host: str
    remote_path: str
    local_path: str
    created_at: datetime
    updated_at: datetime


class GrabReleaseRequest(BaseModel):
    indexer_id: str
    guid: str
    title: str
    protocol: DownloadProtocol
    download_url: str | None = None
    magnet_uri: str | None = None
    info_hash: str | None = None
    size_bytes: int | None = Field(default=None, ge=0)
    seed_ratio: float | None = Field(default=None, ge=0.0)
    seed_time_minutes: int | None = Field(default=None, ge=0)
    media_item_id: str | None = None
    is_interactive: bool = True
    is_highest_quality: bool = False
    custom_format_score: int | None = None
    tags: list[str] = Field(default_factory=list)
    force_bypass_blocklist: bool = False


class TrackedDownloadResponse(BaseModel):
    download_id: str
    media_type: MediaType
    media_item_id: str | None = None
    client_instance_id: str | None = None
    client_name: str
    external_download_id: str | None = None
    protocol: DownloadProtocol
    indexer_id: str | None = None
    release_guid: str | None = None
    info_hash: str | None = None
    release_title: str
    category: str
    size_bytes: int | None = None
    remaining_bytes: int | None = None
    progress_percent: float
    eta_seconds: int | None = None
    status: TrackedDownloadStatus
    remote_output_path: str | None = None
    mapped_local_path: str | None = None
    seeding_complete: bool
    is_orphan: bool
    delay_until: datetime | None = None
    warnings: list[str] = Field(default_factory=list)
    failure_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class QueueSyncResultResponse(BaseModel):
    media_type: MediaType
    clients_polled: int = Field(ge=0)
    promoted_from_delay: int = Field(ge=0)
    completed_ready: int = Field(ge=0)
    failed_handled: int = Field(ge=0)
    import_blocked: int = Field(ge=0)
    orphans_detected: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


class BlocklistEntryResponse(BaseModel):
    entry_id: str
    media_type: MediaType
    indexer_id: str | None = None
    release_guid: str | None = None
    info_hash: str | None = None
    release_title: str
    size_bytes: int | None = None
    protocol: DownloadProtocol
    reason: str
    source: Literal["automatic", "manual"]
    created_at: datetime


class DelayProfileUpsertRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    order_index: int = Field(default=10, ge=1)
    preferred_protocol: DownloadProtocol = "usenet"
    usenet_delay_minutes: int = Field(default=0, ge=0)
    torrent_delay_minutes: int = Field(default=0, ge=0)
    bypass_if_highest_quality: bool = True
    bypass_if_above_custom_format_score: int | None = None
    tags: list[str] = Field(default_factory=list)
    enabled: bool = True


class DelayProfileResponse(BaseModel):
    profile_id: str
    media_type: MediaType
    name: str
    order_index: int
    preferred_protocol: DownloadProtocol
    usenet_delay_minutes: int
    torrent_delay_minutes: int
    bypass_if_highest_quality: bool
    bypass_if_above_custom_format_score: int | None = None
    tags: list[str] = Field(default_factory=list)
    enabled: bool
    created_at: datetime
    updated_at: datetime


class DownloadHistoryEventResponse(BaseModel):
    event_id: str
    media_type: MediaType
    download_id: str | None = None
    client_instance_id: str | None = None
    event_type: DownloadHistoryEventType
    release_title: str
    protocol: DownloadProtocol
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
