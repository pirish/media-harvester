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
