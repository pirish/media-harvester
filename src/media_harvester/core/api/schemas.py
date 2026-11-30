from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from media_harvester.core.auth.contracts import AuthSource
from media_harvester.core.config import AuthMode, InstanceMode, MediaType, ProcessRole, Role
from media_harvester.core.health.contracts import HealthSeverity
from media_harvester.core.modules.contracts import MediaModuleDescriptor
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
