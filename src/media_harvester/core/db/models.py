from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from media_harvester.core.db.base import Base, TimestampMixin, utcnow


def _uuid_str() -> str:
    return str(uuid4())


class ScopedSetting(Base, TimestampMixin):
    __tablename__ = "scoped_settings"

    scope: Mapped[str] = mapped_column(String(64), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ScheduledTask(Base):
    __tablename__ = "scheduled_tasks"

    task_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False, default="core")
    interval_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    singleton: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    runs: Mapped[list[TaskRun]] = relationship(back_populates="task", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_scheduled_tasks_media_type", "media_type"),
        Index("ix_scheduled_tasks_next_run_at", "next_run_at"),
    )


class TaskRun(Base):
    __tablename__ = "task_runs"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    task_key: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("scheduled_tasks.task_key", ondelete="CASCADE"),
        nullable=False,
    )
    media_type: Mapped[str] = mapped_column(String(32), nullable=False, default="core")
    trigger_source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False, default=_uuid_str)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    task: Mapped[ScheduledTask] = relationship(back_populates="runs")

    __table_args__ = (
        Index("ix_task_runs_claim", "status", "available_at", "created_at"),
        Index("ix_task_runs_task_key_status", "task_key", "status"),
        Index("ix_task_runs_lease", "status", "lease_expires_at"),
        Index("ix_task_runs_media_type_created", "media_type", "created_at"),
    )


class HealthCheckResult(Base):
    __tablename__ = "health_check_results"

    check_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False, default="core")
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    remediation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class UserAccount(Base, TimestampMixin):
    __tablename__ = "user_accounts"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    auth_source: Mapped[str] = mapped_column(String(16), nullable=False, default="local")
    external_subject: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    role_bindings: Mapped[list[RoleBinding]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    sessions: Mapped[list[AuthSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class ApiKey(Base):
    __tablename__ = "api_keys"

    key_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(24), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    role_bindings: Mapped[list[RoleBinding]] = relationship(
        back_populates="api_key", cascade="all, delete-orphan"
    )


class RoleBinding(Base):
    __tablename__ = "role_bindings"

    binding_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("user_accounts.user_id", ondelete="CASCADE"), nullable=True
    )
    api_key_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("api_keys.key_id", ondelete="CASCADE"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    allowed_media_types_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    user: Mapped[UserAccount | None] = relationship(back_populates="role_bindings")
    api_key: Mapped[ApiKey | None] = relationship(back_populates="role_bindings")

    __table_args__ = (
        CheckConstraint(
            "(user_id IS NOT NULL AND api_key_id IS NULL) OR "
            "(user_id IS NULL AND api_key_id IS NOT NULL)",
            name="ck_role_bindings_single_owner",
        ),
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("user_accounts.user_id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    user: Mapped[UserAccount] = relationship(back_populates="sessions")


class PluginInstance(Base, TimestampMixin):
    __tablename__ = "plugin_instances"

    instance_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    plugin_id: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=25, nullable=False)
    media_types_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    tags_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    settings_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    execution_policy_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    health_state: Mapped[PluginHealthState | None] = relationship(
        back_populates="instance",
        uselist=False,
        cascade="all, delete-orphan",
    )
    indexer_capabilities: Mapped[IndexerCapabilitiesCache | None] = relationship(
        back_populates="instance",
        uselist=False,
        cascade="all, delete-orphan",
    )
    indexer_quota: Mapped[IndexerQuotaState | None] = relationship(
        back_populates="instance",
        uselist=False,
        cascade="all, delete-orphan",
    )
    indexer_sync_states: Mapped[list[IndexerSyncState]] = relationship(
        back_populates="instance",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("priority >= 1 AND priority <= 100", name="ck_plugin_instances_priority"),
        Index(
            "ix_plugin_instances_category_enabled_priority",
            "category",
            "enabled",
            "priority",
            "display_name",
        ),
        Index("ix_plugin_instances_plugin_id", "plugin_id"),
    )


class PluginHealthState(Base):
    __tablename__ = "plugin_health_states"

    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        primary_key=True,
    )
    circuit_state: Mapped[str] = mapped_column(String(16), default="closed", nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_invocations: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rate_limited_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    instance: Mapped[PluginInstance] = relationship(back_populates="health_state")

    __table_args__ = (Index("ix_plugin_health_states_circuit_state", "circuit_state"),)


class IndexerCapabilitiesCache(Base):
    __tablename__ = "indexer_capabilities_cache"

    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        primary_key=True,
    )
    capabilities_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    cached_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    instance: Mapped[PluginInstance] = relationship(back_populates="indexer_capabilities")


class IndexerQuotaState(Base):
    __tablename__ = "indexer_quota_states"

    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        primary_key=True,
    )
    queries_today: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    grabs_today: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    quota_reset_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pause_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    instance: Mapped[PluginInstance] = relationship(back_populates="indexer_quota")

    __table_args__ = (
        CheckConstraint("queries_today >= 0", name="ck_indexer_quota_queries_nonneg"),
        CheckConstraint("grabs_today >= 0", name="ck_indexer_quota_grabs_nonneg"),
        Index("ix_indexer_quota_states_paused_until", "paused_until"),
    )


class IndexerSyncState(Base):
    __tablename__ = "indexer_sync_states"

    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        primary_key=True,
    )
    media_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    last_seen_guid: Mapped[str | None] = mapped_column(String(512), nullable=True)
    last_seen_published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_item_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    instance: Mapped[PluginInstance] = relationship(back_populates="indexer_sync_states")

    __table_args__ = (
        CheckConstraint("last_item_count >= 0", name="ck_indexer_sync_item_count_nonneg"),
        Index("ix_indexer_sync_states_media_type", "media_type"),
    )


class RemotePathMapping(Base, TimestampMixin):
    __tablename__ = "remote_path_mappings"

    mapping_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    remote_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    local_path: Mapped[str] = mapped_column(String(1024), nullable=False)

    __table_args__ = (Index("ix_remote_path_mappings_host", "host"),)


class TrackedDownload(Base, TimestampMixin):
    __tablename__ = "tracked_downloads"

    download_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    media_item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    client_instance_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="SET NULL"),
        nullable=True,
    )
    client_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    external_download_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    protocol: Mapped[str] = mapped_column(String(16), nullable=False)
    indexer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    release_guid: Mapped[str | None] = mapped_column(String(512), nullable=True)
    info_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    release_title: Mapped[str] = mapped_column(String(512), nullable=False)
    category: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    remaining_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    progress_percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    eta_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    remote_output_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    mapped_local_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    seeding_complete: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_orphan: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    delay_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pending_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    warnings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "size_bytes IS NULL OR size_bytes >= 0", name="ck_tracked_downloads_size_nonneg"
        ),
        CheckConstraint(
            "remaining_bytes IS NULL OR remaining_bytes >= 0",
            name="ck_tracked_downloads_remaining_nonneg",
        ),
        Index("ix_tracked_downloads_media_status", "media_type", "status"),
        Index("ix_tracked_downloads_client_ext", "client_instance_id", "external_download_id"),
        Index("ix_tracked_downloads_media_item", "media_type", "media_item_id"),
    )


class DelayProfile(Base, TimestampMixin):
    __tablename__ = "delay_profiles"

    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    preferred_protocol: Mapped[str] = mapped_column(String(16), default="usenet", nullable=False)
    usenet_delay_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    torrent_delay_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bypass_if_highest_quality: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    bypass_if_above_custom_format_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tags_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        CheckConstraint("order_index >= 1", name="ck_delay_profiles_order_pos"),
        CheckConstraint("usenet_delay_minutes >= 0", name="ck_delay_profiles_usenet_nonneg"),
        CheckConstraint("torrent_delay_minutes >= 0", name="ck_delay_profiles_torrent_nonneg"),
        Index("ix_delay_profiles_media_order", "media_type", "order_index"),
    )


class BlocklistEntry(Base):
    __tablename__ = "blocklist_entries"

    entry_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    indexer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    release_guid: Mapped[str | None] = mapped_column(String(512), nullable=True)
    info_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    release_title: Mapped[str] = mapped_column(String(512), nullable=False)
    normalized_title: Mapped[str] = mapped_column(String(512), nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    protocol: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="automatic", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_blocklist_media_guid", "media_type", "indexer_id", "release_guid"),
        Index("ix_blocklist_media_hash", "media_type", "info_hash"),
        Index("ix_blocklist_media_title_proto", "media_type", "normalized_title", "protocol"),
    )


class DownloadHistoryEvent(Base):
    __tablename__ = "download_history_events"

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    download_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    client_instance_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    release_title: Mapped[str] = mapped_column(String(512), nullable=False)
    protocol: Mapped[str] = mapped_column(String(16), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_download_history_media_created", "media_type", "created_at"),
    )


class QualityDefinition(Base):
    __tablename__ = "quality_definitions"

    definition_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    quality_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sizing_mode: Mapped[str] = mapped_column(String(32), default="mb_per_minute", nullable=False)
    fallback_runtime_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_size: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    preferred_size: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_size: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("media_type", "quality_id", name="uq_quality_definitions_media_quality"),
        Index("ix_quality_definitions_media_rank", "media_type", "rank"),
    )


class QualityProfile(Base):
    __tablename__ = "quality_profiles"

    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    upgrade_allowed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    cutoff_quality_id: Mapped[str] = mapped_column(String(64), nullable=False)
    min_custom_format_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    upgrade_until_custom_format_score: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    min_upgrade_format_score: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    preferred_protocol: Mapped[str] = mapped_column(String(16), default="usenet", nullable=False)
    items_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    format_scores_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("media_type", "name", name="uq_quality_profiles_media_name"),
        Index("ix_quality_profiles_media", "media_type"),
    )


class CustomFormat(Base):
    __tablename__ = "custom_formats"

    format_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    include_when_renaming: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    conditions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("media_type", "name", name="uq_custom_formats_media_name"),
        Index("ix_custom_formats_media", "media_type"),
    )


class ReleaseProfile(Base):
    __tablename__ = "release_profiles"

    profile_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    must_contain_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    must_not_contain_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    preferred_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    tags_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (Index("ix_release_profiles_media", "media_type"),)


class NamingConfig(Base):
    __tablename__ = "naming_configs"

    media_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    rename_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    replace_illegal_characters: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    colon_replacement: Mapped[str] = mapped_column(String(32), default="space_dash", nullable=False)
    folder_format: Mapped[str] = mapped_column(String(512), nullable=False)
    file_format: Mapped[str] = mapped_column(String(512), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ImportSettings(Base):
    __tablename__ = "import_settings"

    media_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    root_folder: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    use_hardlinks: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    min_free_space_mb: Mapped[int] = mapped_column(Integer, default=500, nullable=False)
    recycle_bin_path: Mapped[str] = mapped_column(String(1024), default="", nullable=False)
    recycle_bin_cleanup_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    file_permissions: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    folder_permissions: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    allowed_extensions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    ignore_samples: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(16), default="builtin", nullable=False)
    media_cron_options_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class TrackedLibraryFile(Base):
    __tablename__ = "tracked_library_files"

    file_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    media_item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    absolute_path: Mapped[str] = mapped_column(String(2048), nullable=False)
    quality_id: Mapped[str] = mapped_column(String(64), nullable=False)
    custom_formats_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    release_group: Mapped[str | None] = mapped_column(String(128), nullable=True)
    edition: Mapped[str | None] = mapped_column(String(256), nullable=True)
    release_title: Mapped[str] = mapped_column(String(512), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    transfer_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    source_download_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    extra_tokens_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("media_type", "absolute_path", name="uq_tracked_library_files_media_path"),
        Index("ix_tracked_library_files_media_item", "media_type", "media_item_id"),
    )


class MediaHistoryEvent(Base):
    __tablename__ = "media_history_events"

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    media_item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    release_title: Mapped[str] = mapped_column(String(512), nullable=False)
    quality_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    custom_formats_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    indexer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    download_client_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    destination_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    transfer_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_media_history_media_created", "media_type", "created_at"),
        Index("ix_media_history_media_item", "media_type", "media_item_id"),
        Index("ix_media_history_media_type_event", "media_type", "event_type"),
    )


class NotificationTargetConfig(Base):
    __tablename__ = "notification_target_configs"

    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        primary_key=True,
    )
    triggers_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    tags_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    path_mappings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    debounce_seconds: Mapped[float] = mapped_column(Float, default=5.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"

    delivery_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        nullable=False,
    )
    target_name: Mapped[str] = mapped_column(String(128), nullable=False)
    plugin_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_id: Mapped[str] = mapped_column(String(36), nullable=False)
    trigger: Mapped[str] = mapped_column(String(64), nullable=False)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    coalesce_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    coalesced_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_notif_deliveries_instance", "instance_id"),
        Index("ix_notif_deliveries_event", "event_id"),
        Index("ix_notif_deliveries_trigger", "trigger"),
        Index("ix_notif_deliveries_media_type", "media_type"),
        Index("ix_notif_deliveries_status_retry", "status", "next_retry_at"),
        Index("ix_notif_deliveries_created_at", "created_at"),
    )


class SharedSyncBinding(Base):
    __tablename__ = "shared_sync_bindings"

    binding_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    sync_id: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False)
    managed_by: Mapped[str] = mapped_column(String(32), default="shared_sync", nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    locked_fields_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("resource_type", "sync_id", name="uq_shared_sync_type_key"),
        Index("ix_shared_sync_target", "resource_type", "target_id"),
        Index("ix_shared_sync_status", "status"),
    )


class SharedSyncRun(Base):
    __tablename__ = "shared_sync_runs"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    source: Mapped[str] = mapped_column(String(512), nullable=False)
    trigger: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unchanged_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    disabled_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    detached_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deleted_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_shared_sync_runs_started_at", "started_at"),)


class ChatAuthorizedSender(Base):
    __tablename__ = "chat_authorized_senders"

    sender_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        nullable=False,
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    external_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    allowed_chat_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    display_label: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    role: Mapped[str] = mapped_column(String(16), default="readonly", nullable=False)
    allowed_media_types_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("instance_id", "external_user_id", name="uq_chat_sender_instance_user"),
        Index("ix_chat_senders_instance", "instance_id"),
        Index("ix_chat_senders_platform", "platform"),
    )


class ChatPendingInteraction(Base):
    __tablename__ = "chat_pending_interactions"

    interaction_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        nullable=False,
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    chat_id: Mapped[str] = mapped_column(String(128), nullable=False)
    external_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action_kind: Mapped[str] = mapped_column(String(32), default="search_add", nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_chat_pending_lookup", "instance_id", "chat_id", "external_user_id"),
        Index("ix_chat_pending_expires", "expires_at"),
    )


class ChatProcessedUpdate(Base):
    __tablename__ = "chat_processed_updates"

    receipt_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        nullable=False,
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    external_update_id: Mapped[str] = mapped_column(String(192), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "instance_id", "platform", "external_update_id", name="uq_chat_processed_update"
        ),
        Index("ix_chat_processed_at", "processed_at"),
    )


class ChatCommandAuditLog(Base):
    __tablename__ = "chat_command_audit_logs"

    audit_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        nullable=False,
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    sender_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    chat_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    command: Mapped[str] = mapped_column(String(64), nullable=False)
    media_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_chat_audit_instance", "instance_id"),
        Index("ix_chat_audit_platform", "platform"),
        Index("ix_chat_audit_status", "status"),
        Index("ix_chat_audit_created_at", "created_at"),
    )


class ChatPollerState(Base):
    __tablename__ = "chat_poller_states"

    instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
        primary_key=True,
    )
    platform: Mapped[str] = mapped_column(String(16), default="telegram", nullable=False)
    last_update_id: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (Index("ix_chat_poller_platform", "platform"),)


class DelegatedImportJob(Base):
    __tablename__ = "delegated_import_jobs"

    job_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: f"job_{uuid4().hex[:24]}"
    )
    job_type: Mapped[str] = mapped_column(String(32), default="import_download", nullable=False)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    tracked_download_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tracked_downloads.download_id", ondelete="SET NULL"),
        nullable=True,
    )
    media_item_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    progress_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    result_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    quarantine_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_idempotency_key: Mapped[str | None] = mapped_column(String(192), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_delegated_jobs_claim", "status", "media_type", "next_retry_at", "created_at"),
        Index("ix_delegated_jobs_download", "tracked_download_id"),
        Index("ix_delegated_jobs_media_item", "media_item_id"),
        Index("ix_delegated_jobs_worker", "worker_id"),
        Index("ix_delegated_jobs_lease_exp", "lease_expires_at"),
        Index("ix_delegated_jobs_idempotency", "last_idempotency_key"),
    )


class RegisteredIntegrationWorker(Base):
    __tablename__ = "registered_integration_workers"

    worker_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    version: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="cron", nullable=False)
    supported_media_types_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    capabilities_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    active_job_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (Index("ix_integration_workers_last_seen", "last_seen_at"),)


class AdHocIntakeSubmission(Base):
    __tablename__ = "ad_hoc_intake_submissions"

    intake_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: f"int_{uuid4().hex[:24]}"
    )
    idempotency_key: Mapped[str] = mapped_column(String(192), nullable=False)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="directory", nullable=False)
    disposition: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    auto_created: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    matched_entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    imported_file_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    files_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    detected_metadata_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    response_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_adhoc_intake_idempotency"),
        Index("ix_adhoc_intake_worker", "worker_id"),
        Index("ix_adhoc_intake_media_type", "media_type"),
        Index("ix_adhoc_intake_status", "status"),
        Index("ix_adhoc_intake_created_at", "created_at"),
    )


class ExternalReviewItem(Base):
    __tablename__ = "external_review_items"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: f"extrev_{uuid4().hex[:24]}"
    )
    review_item_id: Mapped[str] = mapped_column(String(128), nullable=False)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    media_type_guess: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_path: Mapped[str] = mapped_column(Text, nullable=False)
    review_path: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    detected_hints_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)
    resolution_action: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("review_item_id", name="uq_external_review_item_id"),
        Index("ix_external_review_worker", "worker_id"),
        Index("ix_external_review_media_guess", "media_type_guess"),
        Index("ix_external_review_status", "status"),
        Index("ix_external_review_created_at", "created_at"),
    )
