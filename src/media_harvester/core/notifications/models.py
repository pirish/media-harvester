"""Typed DTOs & immutable event envelopes for Notifications (`011-notifications-media-hooks`)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from media_harvester.core.db.base import utcnow
from media_harvester.core.plugins.contracts import (
    ALL_NOTIFICATION_TRIGGERS,
    CircuitState,
    NotificationTrigger,
)

DeliveryStatus = Literal["pending", "retrying", "delivered", "failed"]

MEDIA_SERVER_DEFAULT_TRIGGERS: tuple[NotificationTrigger, ...] = (
    "on_import",
    "on_upgrade",
    "on_rename",
    "on_delete",
)

HEALTH_TRIGGERS: frozenset[str] = frozenset({"on_health_issue", "on_health_restored"})


class PathMappingDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_prefix: str = Field(min_length=1, max_length=1024)
    to_prefix: str = Field(min_length=1, max_length=1024)


class NotificationItemSummary(BaseModel):
    item_id: str | None = None
    title: str = ""
    year: int | None = None
    parent_title: str | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)


class NotificationReleaseSummary(BaseModel):
    release_title: str = ""
    quality_id: str | None = None
    quality_title: str | None = None
    custom_formats: list[str] = Field(default_factory=list)
    indexer_id: str | None = None
    download_client_id: str | None = None


class NotificationEvent(BaseModel):
    """Immutable normalized lifecycle event envelope (`FR-002`)."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    trigger: NotificationTrigger
    media_type: str = "core"
    timestamp: datetime = Field(default_factory=utcnow)
    item_summary: NotificationItemSummary = Field(default_factory=NotificationItemSummary)
    release_summary: NotificationReleaseSummary = Field(default_factory=NotificationReleaseSummary)
    file_paths: list[str] = Field(default_factory=list)
    folder_paths: list[str] = Field(default_factory=list)
    is_upgrade: bool = False
    tags: list[str] = Field(default_factory=list)
    coalesced_count: int = 1
    coalesced_titles: list[str] = Field(default_factory=list)
    message: str = ""
    health_check_key: str | None = None
    health_severity: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class NotificationCatalogEntryDTO(BaseModel):
    plugin_id: str
    name: str
    version: str
    author: str
    description: str
    source: str
    api_version: int = 1
    config_schema: dict[str, Any]
    ui_fields: list[dict[str, Any]] = Field(default_factory=list)
    supported_triggers: list[NotificationTrigger] = Field(
        default_factory=lambda: list(ALL_NOTIFICATION_TRIGGERS)
    )
    default_triggers: list[NotificationTrigger] = Field(default_factory=list)
    default_debounce_seconds: float = 5.0
    supports_path_mapping: bool = False
    requires_admin: bool = False
    available: bool = True
    unavailable_reason: str | None = None


class NotificationTargetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plugin_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    priority: int = Field(default=25, ge=1, le=100)
    media_types: list[str] = Field(default_factory=list)
    triggers: list[NotificationTrigger] | None = None
    tags: list[str] = Field(default_factory=list)
    path_mappings: list[PathMappingDTO] = Field(default_factory=list)
    debounce_seconds: float | None = Field(default=None, ge=0.0, le=300.0)
    settings: dict[str, Any] = Field(default_factory=dict)


class NotificationTargetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    enabled: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=100)
    media_types: list[str] | None = None
    triggers: list[NotificationTrigger] | None = None
    tags: list[str] | None = None
    path_mappings: list[PathMappingDTO] | None = None
    debounce_seconds: float | None = Field(default=None, ge=0.0, le=300.0)
    settings: dict[str, Any] | None = None


class NotificationTargetDTO(BaseModel):
    instance_id: str
    plugin_id: str
    plugin_name: str
    display_name: str
    enabled: bool
    media_types: list[str] = Field(default_factory=list)
    triggers: list[NotificationTrigger] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    path_mappings: list[PathMappingDTO] = Field(default_factory=list)
    debounce_seconds: float = 5.0
    supports_path_mapping: bool = False
    requires_admin: bool = False
    settings: dict[str, Any] = Field(default_factory=dict)
    secret_fields_set: list[str] = Field(default_factory=list)
    circuit_state: CircuitState = "closed"
    last_error: str | None = None
    managed_by: str | None = None
    sync_id: str | None = None
    locked_fields: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class NotificationDraftTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plugin_id: str = Field(min_length=1, max_length=64)
    settings: dict[str, Any] = Field(default_factory=dict)
    path_mappings: list[PathMappingDTO] = Field(default_factory=list)
    existing_instance_id: str | None = None
    media_types: list[str] | None = None


class NotificationTestResponse(BaseModel):
    ok: bool
    message: str
    latency_ms: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class NotificationDeliveryDTO(BaseModel):
    delivery_id: str
    instance_id: str
    target_name: str
    plugin_id: str
    event_id: str
    trigger: str
    media_type: str
    coalesce_key: str | None = None
    coalesced_count: int = 1
    status: DeliveryStatus
    attempt_count: int = 0
    max_attempts: int = 3
    next_retry_at: datetime | None = None
    latency_ms: int | None = None
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
