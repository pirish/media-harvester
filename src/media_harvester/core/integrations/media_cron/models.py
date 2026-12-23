"""Pydantic v2 API & payload contracts for Media-Cron Integration (`014`, Protocol v1)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from media_harvester.core.config import MediaType

INTEGRATION_PROTOCOL_VERSION = "1"
SUPPORTED_INTEGRATION_PROTOCOLS: tuple[str, ...] = ("1",)

DelegatedJobType = Literal["import_download", "post_process", "relocate_seed"]
DelegatedJobStatus = Literal[
    "pending", "leased", "completed", "failed", "canceled", "fallback_builtin"
]
WorkerMode = Literal["cron", "listener", "poll"]
FailureCode = Literal[
    "corrupt_container",
    "disk_full",
    "permission_denied",
    "transfer_failed",
    "conversion_failed",
    "source_missing",
    "timeout",
    "unrecognized",
]
AdHocDisposition = Literal["staged_for_import", "already_organized"]
AdHocIntakeStatus = Literal[
    "imported", "queued_for_import", "manual_import_required", "already_exists"
]
ExternalReviewEventType = Literal["unrecognized", "corrupt_container"]
ExternalReviewStatus = Literal["open", "resolved", "dismissed"]


# ---------------------------------------------------------------------------
# Handshake, Worker Heartbeat & Managed Downloads Snapshot
# ---------------------------------------------------------------------------


class HandshakeResponse(BaseModel):
    integration_protocol_version: str = INTEGRATION_PROTOCOL_VERSION
    instance_id: str
    instance_name: str
    harvester_version: str
    enabled_media_types: list[MediaType]
    delegated_media_types: list[MediaType]
    worker_heartbeat_interval_seconds: int = 60
    default_lease_seconds: int = 900
    server_time: datetime


class WorkerHeartbeatRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    hostname: str = Field(default="", max_length=255)
    version: str = Field(default="", max_length=64)
    mode: WorkerMode = "cron"
    supported_media_types: list[MediaType] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    active_job_ids: list[str] = Field(default_factory=list)


class WorkerHeartbeatResponse(BaseModel):
    ok: bool = True
    worker_id: str
    server_time: datetime
    pending_job_counts: dict[str, int] = Field(default_factory=dict)


class ManagedCategoryEntry(BaseModel):
    download_client_id: str
    client_type: str
    category: str
    media_type: MediaType


class ActiveManagedDownloadEntry(BaseModel):
    tracked_download_id: str
    download_client_id: str
    external_download_id: str
    media_type: MediaType
    status: str
    category: str


class ManagedDownloadsSnapshotResponse(BaseModel):
    snapshot_version: datetime
    instance_id: str
    managed_categories: list[ManagedCategoryEntry] = Field(default_factory=list)
    active_downloads: list[ActiveManagedDownloadEntry] = Field(default_factory=list)
    managed_source_paths: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Delegated Job Payload & Claim / Heartbeat / Complete / Fail
# ---------------------------------------------------------------------------


class DelegatedJobSource(BaseModel):
    download_client_id: str | None = None
    client_type: str = ""
    external_download_id: str = ""
    category: str = ""
    source_path: str
    remote_path: str | None = None
    preserve_seeding: bool = False


class DelegatedJobQuality(BaseModel):
    quality_id: str = "unknown"
    quality_title: str = "Unknown"
    resolution: str | None = None


class DelegatedJobMetadata(BaseModel):
    entity_id: str | None = None
    entity_type: str = "media"
    title: str
    sort_title: str = ""
    year: int | None = None
    parent_title: str | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    quality: DelegatedJobQuality = Field(default_factory=DelegatedJobQuality)
    custom_formats: list[str] = Field(default_factory=list)
    release_title: str = ""


class DelegatedFileMapping(BaseModel):
    source_relative_path: str
    target_relative_path: str
    media_role: str = "primary"


class DelegatedUpgradeExistingFile(BaseModel):
    existing_file_id: str
    existing_path: str


class DelegatedJobDestination(BaseModel):
    root_folder: str
    transfer_mode: Literal["hardlink", "copy", "move"] = "hardlink"
    file_mappings: list[DelegatedFileMapping] = Field(default_factory=list)
    upgrade_existing_files: list[DelegatedUpgradeExistingFile] = Field(default_factory=list)
    recycle_bin_path: str | None = None


class DelegatedRelocateSeedDirective(BaseModel):
    enabled: bool = False
    target_path: str | None = None
    completion_tag: str | None = None
    completion_category: str | None = None
    pause_after_relocate: bool = False


class DelegatedProcessingDirectives(BaseModel):
    validate_integrity: bool = True
    purge_junk: bool = True
    purge_samples: bool = True
    ebook_convert_epub: bool = False
    ebook_inject_opf_udc: bool = False
    relocate_seed: DelegatedRelocateSeedDirective = Field(
        default_factory=DelegatedRelocateSeedDirective
    )
    suppress_media_server_notify: bool = True


class DelegatedJobPayload(BaseModel):
    source: DelegatedJobSource
    authoritative_metadata: DelegatedJobMetadata
    destination: DelegatedJobDestination
    processing_directives: DelegatedProcessingDirectives = Field(
        default_factory=DelegatedProcessingDirectives
    )


class ClaimedDelegatedJobDTO(BaseModel):
    job_id: str
    lease_token: str | None = None
    attempt_number: int
    max_attempts: int
    job_type: DelegatedJobType = "import_download"
    media_type: MediaType
    tracked_download_id: str | None = None
    created_at: datetime
    lease_expires_at: datetime | None = None
    source: DelegatedJobSource
    authoritative_metadata: DelegatedJobMetadata
    destination: DelegatedJobDestination
    processing_directives: DelegatedProcessingDirectives


class JobClaimRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    media_types: list[MediaType] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    max_jobs: int = Field(default=5, ge=1, le=50)
    lease_seconds: int | None = Field(default=None, ge=60, le=7200)
    dry_run: bool = False


class JobClaimResponse(BaseModel):
    dry_run: bool = False
    jobs: list[ClaimedDelegatedJobDTO] = Field(default_factory=list)


class JobHeartbeatRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    lease_token: str = Field(min_length=1, max_length=64)
    current_phase: str = Field(default="processing", max_length=64)
    progress_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    bytes_transferred: int = Field(default=0, ge=0)
    total_bytes: int = Field(default=0, ge=0)
    extend_lease_seconds: int = Field(default=900, ge=60, le=7200)


class JobHeartbeatResponse(BaseModel):
    ok: bool = True
    lease_expires_at: datetime


class CompletedImportedFileEntry(BaseModel):
    source_path: str
    destination_path: str
    size_bytes: int = Field(default=0, ge=0)
    sha256: str | None = None
    media_role: str = "primary"
    original_format: str | None = None
    converted_format: str | None = None
    transfer_strategy_used: str = "native"
    fallback_used: bool = False
    duration_ms: float = 0.0


class CompletedRecycledFileEntry(BaseModel):
    existing_file_id: str | None = None
    original_path: str
    recycle_bin_path: str


class CompletedPurgedFileEntry(BaseModel):
    path: str
    reason: str = "junk"


class TorrentRelocationResult(BaseModel):
    relocated: bool = False
    new_location: str | None = None
    tag_applied: str | None = None
    category_applied: str | None = None
    paused: bool = False


class JobCompleteRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    lease_token: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=1, max_length=192)
    imported_files: list[CompletedImportedFileEntry] = Field(min_length=1)
    recycled_files: list[CompletedRecycledFileEntry] = Field(default_factory=list)
    purged_files: list[CompletedPurgedFileEntry] = Field(default_factory=list)
    torrent_relocation: TorrentRelocationResult | None = None
    processing_metadata: dict[str, Any] = Field(default_factory=dict)


class JobCompleteResponse(BaseModel):
    ok: bool = True
    job_id: str
    status: DelegatedJobStatus
    idempotent_replay: bool = False
    imported_file_ids: list[str] = Field(default_factory=list)
    notifications_dispatched: bool = False


class JobFailRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    lease_token: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=1, max_length=192)
    failure_code: FailureCode
    retryable: bool = False
    message: str = Field(min_length=1, max_length=2000)
    quarantine_path: str | None = None
    review_item_id: str | None = None
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class JobFailResponse(BaseModel):
    ok: bool = True
    job_id: str
    status: DelegatedJobStatus
    idempotent_replay: bool = False
    tracked_download_status: str
    next_retry_at: datetime | None = None


# ---------------------------------------------------------------------------
# Ad-Hoc Intake & External Review Escalation
# ---------------------------------------------------------------------------


class AdHocFileEntry(BaseModel):
    path: str
    size_bytes: int = Field(default=0, ge=0)
    media_role: str = "primary"
    original_format: str | None = None
    converted_format: str | None = None


class AdHocDetectedMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: str = ""
    author: str | None = None
    artist: str | None = None
    year: int | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    udc_code: str | None = None


class AdHocIntakeRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=192)
    media_type: MediaType
    source_type: str = Field(default="directory", max_length=32)
    disposition: AdHocDisposition
    files: list[AdHocFileEntry] = Field(min_length=1)
    detected_metadata: AdHocDetectedMetadata = Field(default_factory=AdHocDetectedMetadata)
    preserve_seeding: bool = False
    torrent_info_hash: str | None = None


class AdHocIntakeResponse(BaseModel):
    intake_id: str
    idempotent_replay: bool = False
    status: AdHocIntakeStatus
    auto_created: bool = False
    matched_entity_id: str | None = None
    imported_file_ids: list[str] = Field(default_factory=list)
    media_server_notified: bool = False
    message: str = ""


class ExternalReviewEventRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    review_item_id: str = Field(min_length=1, max_length=128)
    event_type: ExternalReviewEventType
    media_type_guess: MediaType | None = None
    source_path: str
    review_path: str
    reason: str = Field(default="", max_length=2000)
    detected_hints: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class ExternalReviewEventResponse(BaseModel):
    id: str
    review_item_id: str
    status: ExternalReviewStatus
    notification_dispatched: bool = False


class ExternalReviewStatusUpdateRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    status: Literal["resolved", "dismissed"]
    resolution_action: str | None = Field(default=None, max_length=64)
    resolved_at: datetime | None = None


# ---------------------------------------------------------------------------
# Admin Status, Job Summary & External Review Triage DTOs
# ---------------------------------------------------------------------------


class RegisteredWorkerDTO(BaseModel):
    worker_id: str
    hostname: str
    version: str
    mode: WorkerMode
    supported_media_types: list[MediaType] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    active_job_ids: list[str] = Field(default_factory=list)
    stale: bool = False
    last_seen_at: datetime


class DelegatedJobSummaryDTO(BaseModel):
    job_id: str
    job_type: DelegatedJobType
    media_type: MediaType
    tracked_download_id: str | None = None
    media_item_id: str | None = None
    title: str = ""
    status: DelegatedJobStatus
    attempt_count: int
    max_attempts: int
    worker_id: str | None = None
    lease_expires_at: datetime | None = None
    next_retry_at: datetime | None = None
    progress: dict[str, Any] = Field(default_factory=dict)
    failure_code: str | None = None
    failure_message: str | None = None
    quarantine_path: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class ExternalReviewItemDTO(BaseModel):
    id: str
    review_item_id: str
    worker_id: str
    event_type: ExternalReviewEventType
    media_type_guess: MediaType | None = None
    source_path: str
    review_path: str
    reason: str
    detected_hints: dict[str, Any] = Field(default_factory=dict)
    status: ExternalReviewStatus
    resolution_action: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class MediaCronAdminStatusResponse(BaseModel):
    enabled_media_types: list[MediaType] = Field(default_factory=list)
    delegated_media_types: list[MediaType] = Field(default_factory=list)
    workers: list[RegisteredWorkerDTO] = Field(default_factory=list)
    queue_counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    open_review_count: int = 0


class JobActionResponse(BaseModel):
    ok: bool = True
    job_id: str
    status: DelegatedJobStatus
    message: str
    skipped_directives: list[str] = Field(default_factory=list)
