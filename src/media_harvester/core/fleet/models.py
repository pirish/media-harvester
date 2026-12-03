"""Multi-instance fleet federation, declarative shared config sync, and peer health models."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from media_harvester.core.config import MediaType
from media_harvester.core.notifications.models import PathMappingDTO
from media_harvester.core.plugins.contracts import NotificationTrigger

SyncResourceType = Literal[
    "download_client",
    "indexer",
    "remote_path_mapping",
    "notification",
]
SyncMissingPolicy = Literal["disable", "detach", "delete"]
SyncBindingStatus = Literal["active", "disabled_missing", "detached"]
SyncRunTrigger = Literal["startup", "scheduled", "manual"]
SyncRunStatus = Literal["succeeded", "failed", "skipped"]
PeerHealthStatus = Literal["healthy", "degraded", "unreachable", "unknown"]

_SYNC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,127}$")


def _validate_sync_id(value: str) -> str:
    cleaned = value.strip()
    if not _SYNC_ID_RE.match(cleaned):
        raise ValueError(
            "sync_id must match ^[a-z0-9][a-z0-9._-]{1,127}$ "
            "(lowercase alphanumeric, '.', '_', '-')"
        )
    return cleaned


class SharedPluginResourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sync_id: str
    plugin_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    priority: int = Field(default=25, ge=1, le=100)
    media_types: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)

    @field_validator("sync_id")
    @classmethod
    def _check_sync_id(cls, value: str) -> str:
        return _validate_sync_id(value)


class SharedRemotePathMappingSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sync_id: str
    host: str = Field(min_length=1, max_length=255)
    remote_path: str = Field(min_length=1, max_length=1024)
    local_path: str = Field(min_length=1, max_length=1024)

    @field_validator("sync_id")
    @classmethod
    def _check_sync_id(cls, value: str) -> str:
        return _validate_sync_id(value)


class SharedNotificationResourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sync_id: str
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

    @field_validator("sync_id")
    @classmethod
    def _check_sync_id(cls, value: str) -> str:
        return _validate_sync_id(value)


class SharedInfraManifest(BaseModel):
    """Versioned declarative infrastructure manifest shared across fleet instances."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    on_missing: SyncMissingPolicy = "disable"
    download_clients: list[SharedPluginResourceSpec] = Field(default_factory=list)
    indexers: list[SharedPluginResourceSpec] = Field(default_factory=list)
    remote_path_mappings: list[SharedRemotePathMappingSpec] = Field(default_factory=list)
    notifications: list[SharedNotificationResourceSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_unique_sync_ids(self) -> SharedInfraManifest:
        groups: list[tuple[str, list[Any]]] = [
            ("download_clients", self.download_clients),
            ("indexers", self.indexers),
            ("remote_path_mappings", self.remote_path_mappings),
            ("notifications", self.notifications),
        ]
        for group_name, items in groups:
            seen: set[str] = set()
            for item in items:
                if item.sync_id in seen:
                    raise ValueError(
                        f"Duplicate sync_id '{item.sync_id}' in manifest section '{group_name}'"
                    )
                seen.add(item.sync_id)
        return self


class SharedSyncBindingDTO(BaseModel):
    binding_id: str
    sync_id: str
    resource_type: SyncResourceType
    target_id: str
    managed_by: str = "shared_sync"
    locked_fields: list[str] = Field(default_factory=list)
    status: SyncBindingStatus
    last_synced_at: datetime


class SharedSyncRunDTO(BaseModel):
    run_id: str
    source: str
    trigger: SyncRunTrigger
    status: SyncRunStatus
    created_count: int = 0
    updated_count: int = 0
    unchanged_count: int = 0
    disabled_count: int = 0
    detached_count: int = 0
    deleted_count: int = 0
    skipped_count: int = 0
    error_message: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class SharedSyncStatusDTO(BaseModel):
    enabled: bool
    source: str | None = None
    interval_seconds: int
    bindings_count: int = 0
    last_run: SharedSyncRunDTO | None = None
    bindings: list[SharedSyncBindingDTO] = Field(default_factory=list)


class PeerInstanceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instance_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    media_types: list[MediaType] = Field(default_factory=list)
    public_url: str = Field(min_length=1, max_length=512)
    internal_health_url: str | None = Field(default=None, max_length=512)
    accent_color: str | None = Field(default=None, max_length=32)


class PeerHealthSnapshotDTO(BaseModel):
    instance_id: str
    display_name: str
    media_types: list[MediaType] = Field(default_factory=list)
    public_url: str
    accent_color: str
    status: PeerHealthStatus = "unknown"
    latency_ms: int | None = None
    last_checked_at: datetime | None = None
    detail: str | None = None
