"""Core Media-Cron Integration Service: leasing, callbacks, ad-hoc & fallback (`014`)."""

from __future__ import annotations

import asyncio
import hmac
import importlib.metadata
import json
import os
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import httpx
import structlog
from sqlalchemy import delete, func, select, update

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.config import VALID_MEDIA_TYPE_SET, InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    AdHocIntakeSubmission,
    DelegatedImportJob,
    ExternalReviewItem,
    ImportSettings,
    PluginInstance,
    RegisteredIntegrationWorker,
    TrackedDownload,
    TrackedLibraryFile,
)
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.events import EventBus
from media_harvester.core.importing.models import (
    ImportResultDTO,
    ImportSettingsDTO,
    TransferMode,
)
from media_harvester.core.importing.naming import NamingTemplateEngine
from media_harvester.core.importing.service import ImportPipelineService
from media_harvester.core.integrations.media_cron.adapters import MediaCronDomainAdapter
from media_harvester.core.integrations.media_cron.models import (
    INTEGRATION_PROTOCOL_VERSION,
    ActiveManagedDownloadEntry,
    AdHocIntakeRequest,
    AdHocIntakeResponse,
    AdHocIntakeStatus,
    ClaimedDelegatedJobDTO,
    DelegatedFileMapping,
    DelegatedJobDestination,
    DelegatedJobMetadata,
    DelegatedJobPayload,
    DelegatedJobQuality,
    DelegatedJobSource,
    DelegatedJobStatus,
    DelegatedJobSummaryDTO,
    DelegatedJobType,
    DelegatedProcessingDirectives,
    DelegatedRelocateSeedDirective,
    ExternalReviewEventRequest,
    ExternalReviewEventResponse,
    ExternalReviewEventType,
    ExternalReviewItemDTO,
    ExternalReviewStatus,
    ExternalReviewStatusUpdateRequest,
    HandshakeResponse,
    JobActionResponse,
    JobClaimRequest,
    JobClaimResponse,
    JobCompleteRequest,
    JobCompleteResponse,
    JobFailRequest,
    JobFailResponse,
    JobHeartbeatRequest,
    JobHeartbeatResponse,
    ManagedCategoryEntry,
    ManagedDownloadsSnapshotResponse,
    MediaCronAdminStatusResponse,
    RegisteredWorkerDTO,
    WorkerHeartbeatRequest,
    WorkerHeartbeatResponse,
    WorkerMode,
)
from media_harvester.core.integrations.media_cron.paths import (
    PathContainmentError,
    validate_canonical_path,
    verify_existing_canonical_file,
    verify_path_within_roots,
)
from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.models import (
    NotificationEvent,
    NotificationItemSummary,
    NotificationReleaseSummary,
)
from media_harvester.core.plugins.service import PluginInstanceService

logger = structlog.get_logger(__name__)


class MediaCronNotFoundError(LookupError):
    """Raised when a job, review item, or enabled media domain does not exist (HTTP 404)."""


class MediaCronConflictError(ValueError):
    """Raised on stale/superseded lease token or invalid state transition (HTTP 409)."""


class MediaCronForbiddenError(PermissionError):
    """Raised when a caller lacks RBAC scope for the requested media domain (HTTP 403)."""


class MediaCronValidationError(ValueError):
    """Raised on path containment failures or invalid callback payloads (HTTP 422)."""


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _package_version() -> str:
    try:
        return importlib.metadata.version("media-harvester")
    except Exception:
        return "0.3.0"


def _walk_source_files_sync(root: Path) -> list[tuple[Path, int]]:
    if not root.exists():
        return []
    if root.is_file():
        return [(root, int(root.stat().st_size))]
    out: list[tuple[Path, int]] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            try:
                if fpath.is_file():
                    out.append((fpath, int(fpath.stat().st_size)))
            except OSError:
                continue
    return out


def _collect_skipped_directives(payload: DelegatedJobPayload) -> list[str]:
    directives = payload.processing_directives
    skipped: list[str] = []
    if directives.validate_integrity:
        skipped.append("validate_integrity")
    if directives.purge_junk:
        skipped.append("purge_junk")
    if directives.purge_samples:
        skipped.append("purge_samples")
    if directives.ebook_convert_epub:
        skipped.append("ebook_convert_epub")
    if directives.ebook_inject_opf_udc:
        skipped.append("ebook_inject_opf_udc")
    if directives.relocate_seed.enabled:
        skipped.append("relocate_seed")
    return skipped


class MediaCronIntegrationService:
    """Orchestrates delegated Media-Cron jobs, worker heartbeats, ad-hoc intake & fallback."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        event_bus: EventBus,
        import_service: ImportPipelineService,
        download_service: DownloadOrchestrationService,
        plugin_service: PluginInstanceService,
        domain_adapters: dict[MediaType, MediaCronDomainAdapter],
        transport_provider: Callable[[], httpx.AsyncBaseTransport | None] | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._event_bus = event_bus
        self._import_service = import_service
        self._download_service = download_service
        self._plugin_service = plugin_service
        self._adapters = domain_adapters
        self._transport_provider = transport_provider

    def _get_transport(self) -> httpx.AsyncBaseTransport | None:
        return self._transport_provider() if self._transport_provider else None

    def _ensure_domain_enabled_and_permitted(
        self,
        media_type: str,
        principal: Principal,
    ) -> MediaType:
        if (
            media_type not in VALID_MEDIA_TYPE_SET
            or media_type not in self._config.enabled_media_types_tuple
        ):
            raise MediaCronNotFoundError(
                f"Media domain '{media_type}' is not enabled on this instance."
            )
        mt: MediaType = media_type  # narrowed via enabled_media_types_tuple check
        if (
            principal.role != "admin"
            and principal.allowed_media_types
            and mt not in principal.allowed_media_types
        ):
            raise MediaCronForbiddenError(
                f"Caller is not permitted to access media domain '{mt}'."
            )
        return mt

    def _permitted_enabled_domains(
        self,
        principal: Principal,
        requested: list[MediaType] | None = None,
    ) -> list[MediaType]:
        enabled = list(self._config.enabled_media_types_tuple)
        if requested:
            for item in requested:
                self._ensure_domain_enabled_and_permitted(item, principal)
            candidates = [mt for mt in requested if mt in enabled]
        else:
            candidates = enabled

        if principal.role == "admin" or not principal.allowed_media_types:
            return candidates
        return [mt for mt in candidates if mt in principal.allowed_media_types]

    async def _list_delegated_media_types(self) -> list[MediaType]:
        enabled = list(self._config.enabled_media_types_tuple)
        async with self._db.session() as session:
            stmt = select(ImportSettings).where(
                ImportSettings.media_type.in_(enabled),
                ImportSettings.execution_mode == "media_cron",
            )
            rows = (await session.execute(stmt)).scalars().all()
        delegated_set = {r.media_type for r in rows}
        return [mt for mt in enabled if mt in delegated_set]

    async def _authorized_roots_for_domain(self, media_type: MediaType) -> list[Path]:
        roots: list[Path] = []
        async with self._db.session() as session:
            settings = await self._import_service.get_import_settings(session, media_type)
        if settings.root_folder.strip():
            roots.append(Path(settings.root_folder.strip()))
        adapter = self._adapters.get(media_type)
        if adapter is not None:
            for r in await adapter.list_root_folders():
                if r not in roots:
                    roots.append(r)
        return roots

    # ------------------------------------------------------------------
    # Handshake, Heartbeat & Managed Downloads Deconfliction
    # ------------------------------------------------------------------

    async def get_handshake(self, principal: Principal) -> HandshakeResponse:
        permitted = self._permitted_enabled_domains(principal)
        delegated = [mt for mt in await self._list_delegated_media_types() if mt in permitted]
        return HandshakeResponse(
            integration_protocol_version=INTEGRATION_PROTOCOL_VERSION,
            instance_id=self._config.instance_id,
            instance_name=self._config.instance_name,
            harvester_version=_package_version(),
            enabled_media_types=permitted,
            delegated_media_types=delegated,
            worker_heartbeat_interval_seconds=60,
            default_lease_seconds=self._config.media_cron_default_lease_seconds,
            server_time=utcnow(),
        )

    async def register_worker_heartbeat(
        self,
        req: WorkerHeartbeatRequest,
        principal: Principal,
    ) -> WorkerHeartbeatResponse:
        permitted = self._permitted_enabled_domains(principal)
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(RegisteredIntegrationWorker, req.worker_id)
            if row is None:
                row = RegisteredIntegrationWorker(
                    worker_id=req.worker_id,
                    hostname=req.hostname,
                    version=req.version,
                    mode=req.mode,
                    supported_media_types_json=json.dumps(list(req.supported_media_types)),
                    capabilities_json=json.dumps(list(req.capabilities)),
                    active_job_ids_json=json.dumps(list(req.active_job_ids)),
                    last_seen_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.hostname = req.hostname
                row.version = req.version
                row.mode = req.mode
                row.supported_media_types_json = json.dumps(list(req.supported_media_types))
                row.capabilities_json = json.dumps(list(req.capabilities))
                row.active_job_ids_json = json.dumps(list(req.active_job_ids))
                row.last_seen_at = now
                row.updated_at = now

            counts_stmt = (
                select(DelegatedImportJob.media_type, func.count(DelegatedImportJob.job_id))
                .where(
                    DelegatedImportJob.status == "pending",
                    DelegatedImportJob.media_type.in_(permitted),
                )
                .group_by(DelegatedImportJob.media_type)
            )
            counts = {
                str(mt): int(cnt) for mt, cnt in (await session.execute(counts_stmt)).all()
            }
            await session.commit()

        return WorkerHeartbeatResponse(
            ok=True,
            worker_id=req.worker_id,
            server_time=now,
            pending_job_counts=counts,
        )

    async def get_managed_downloads_snapshot(
        self,
        principal: Principal,
        *,
        media_types: list[MediaType] | None = None,
    ) -> ManagedDownloadsSnapshotResponse:
        scoped = self._permitted_enabled_domains(principal, requested=media_types)
        categories: list[ManagedCategoryEntry] = []
        active_entries: list[ActiveManagedDownloadEntry] = []
        source_paths: set[str] = set()

        async with self._db.session() as session:
            # 1. Configured download clients & their per-media categories
            client_rows = list(
                (
                    await session.execute(
                        select(PluginInstance).where(
                            PluginInstance.category == "download_clients",
                            PluginInstance.enabled.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for crow in client_rows:
                raw_settings = self._plugin_service.decrypt_settings_for_runtime(crow)
                client_type = crow.plugin_id.split(".")[-1]
                raw_mts = json.loads(crow.media_types_json or "[]")
                client_mts = [mt for mt in scoped if not raw_mts or mt in raw_mts]
                cat_map = raw_settings.get("category_map") or raw_settings.get("categories") or {}
                default_cat = str(raw_settings.get("category") or "").strip()
                for mt in client_mts:
                    cat_val = (
                        str(cat_map.get(mt) or "").strip()
                        if isinstance(cat_map, dict)
                        else ""
                    ) or default_cat or f"harvester-{mt}"
                    categories.append(
                        ManagedCategoryEntry(
                            download_client_id=crow.instance_id,
                            client_type=client_type,
                            category=cat_val,
                            media_type=mt,
                        )
                    )

            # 2. Active tracked downloads in scoped enabled domains
            active_statuses = [
                "pending_delay",
                "queued",
                "downloading",
                "paused",
                "completed_pending_import",
                "importing",
                "import_blocked",
                "manual_import_required",
            ]
            dl_rows = list(
                (
                    await session.execute(
                        select(TrackedDownload).where(
                            TrackedDownload.media_type.in_(scoped),
                            TrackedDownload.status.in_(active_statuses),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for dl in dl_rows:
                mt = cast(MediaType, dl.media_type)
                active_entries.append(
                    ActiveManagedDownloadEntry(
                        tracked_download_id=dl.download_id,
                        download_client_id=dl.client_instance_id or "",
                        external_download_id=dl.external_download_id or dl.info_hash or "",
                        media_type=mt,
                        status=dl.status,
                        category=dl.category or "",
                    )
                )
                src = (dl.mapped_local_path or dl.remote_output_path or "").strip()
                if src:
                    parent = str(Path(src).parent)
                    source_paths.add(parent)

            # 3. Remote path mapping local prefixes (authoritative Harvester managed paths)
            mappings = await self._download_service.list_remote_path_mappings(session)
            for m in mappings:
                if getattr(m, "local_path", None):
                    source_paths.add(str(m.local_path).strip())

        return ManagedDownloadsSnapshotResponse(
            snapshot_version=utcnow(),
            instance_id=self._config.instance_id,
            managed_categories=categories,
            active_downloads=active_entries,
            managed_source_paths=sorted(p for p in source_paths if p),
        )

    # ------------------------------------------------------------------
    # Delegation Hook & Enqueueing Unified `import_download` Jobs
    # ------------------------------------------------------------------

    async def enqueue_delegated_import(
        self,
        tracked: TrackedDownloadDTO,
        settings: ImportSettingsDTO,
    ) -> ImportResultDTO:
        """Create a durable unified `import_download` job instead of local file transfer."""
        media_type = tracked.media_type
        opts = settings.media_cron_options
        local_raw = (tracked.mapped_local_path or tracked.remote_output_path or "").strip()
        if not local_raw:
            msg = "Completed download has no local or mapped output path for Media-Cron."
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        adapter = self._adapters.get(media_type)
        ctx = (
            await adapter.resolve_delegated_context(
                media_item_id=tracked.media_item_id,
                release_title=tracked.release_title,
            )
            if adapter is not None
            else None
        )
        root_folder = (
            str(ctx.root_folder)
            if (ctx is not None and ctx.root_folder is not None)
            else settings.root_folder.strip()
        )
        if not root_folder:
            msg = f"No library root_folder configured in Import Settings for {media_type}."
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        # Build canonical source->target file mappings via NamingTemplateEngine
        source_root = Path(local_raw)
        async with self._db.session() as session:
            naming = await self._import_service.get_naming_config(session, media_type)
        parsed = self._import_service.get_parser(media_type).parse_release(tracked.release_title)
        title = (
            ctx.title if (ctx and ctx.title) else (parsed.normalized_title or tracked.release_title)
        )
        year = ctx.year if (ctx and ctx.year is not None) else parsed.year
        source_files = await asyncio.to_thread(_walk_source_files_sync, source_root)
        strategy = self._import_service.get_strategy(media_type)
        file_mappings: list[DelegatedFileMapping] = []

        source_is_file = await asyncio.to_thread(source_root.is_file)
        subtitle_exts = {".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt"}
        subtitle_files: list[Path] = []
        primary_target_rel: str | None = None
        for fpath, fsize in source_files:
            cls = strategy.classify_file(
                fpath,
                size_bytes=fsize,
                allowed_extensions=settings.allowed_extensions,
                ignore_samples=settings.ignore_samples,
            )
            if cls.kind != "media":
                if fpath.suffix.lower() in subtitle_exts:
                    subtitle_files.append(fpath)
                continue
            rel_src = fpath.name if source_is_file else str(fpath.relative_to(source_root))
            tokens = strategy.build_naming_tokens(
                parsed=parsed, title=title, year=year, custom_formats=()
            )
            preview = NamingTemplateEngine.format_relative_path(
                naming, tokens, extension=fpath.suffix
            )
            if primary_target_rel is None:
                primary_target_rel = preview.relative_path
            file_mappings.append(
                DelegatedFileMapping(
                    source_relative_path=rel_src,
                    target_relative_path=preview.relative_path,
                    media_role="primary",
                )
            )
        if primary_target_rel is not None and subtitle_files:
            base_stem = str(Path(primary_target_rel).with_suffix(""))
            for sub_path in subtitle_files:
                rel_sub = (
                    sub_path.name if source_is_file else str(sub_path.relative_to(source_root))
                )
                sub_stem_lower = sub_path.stem.lower()
                lang_suffix = ""
                for tok in ("en", "eng", "es", "spa", "fr", "fre", "de", "ger", "ja", "jpn"):
                    if (
                        sub_stem_lower == tok
                        or sub_stem_lower.endswith(f".{tok}")
                        or tok in sub_stem_lower.split(".")
                    ):
                        lang_suffix = f".{tok[:2]}"
                        break
                file_mappings.append(
                    DelegatedFileMapping(
                        source_relative_path=rel_sub,
                        target_relative_path=f"{base_stem}{lang_suffix}{sub_path.suffix.lower()}",
                        media_role="subtitle",
                    )
                )
        if not file_mappings:
            fallback_ext = source_root.suffix or ".mkv"
            tokens = strategy.build_naming_tokens(
                parsed=parsed, title=title, year=year, custom_formats=()
            )
            preview = NamingTemplateEngine.format_relative_path(
                naming, tokens, extension=fallback_ext
            )
            file_mappings.append(
                DelegatedFileMapping(
                    source_relative_path=source_root.name,
                    target_relative_path=preview.relative_path,
                    media_role="primary",
                )
            )

        is_torrent = tracked.protocol == "torrent"
        transfer_mode: Literal["hardlink", "copy", "move"] = (
            ("hardlink" if settings.use_hardlinks else "copy") if is_torrent else "move"
        )
        payload = DelegatedJobPayload(
            source=DelegatedJobSource(
                download_client_id=tracked.client_instance_id,
                client_type=tracked.client_name or "",
                external_download_id=tracked.external_download_id or tracked.info_hash or "",
                category=tracked.category or "",
                source_path=local_raw,
                remote_path=tracked.remote_output_path,
                preserve_seeding=is_torrent,
            ),
            authoritative_metadata=DelegatedJobMetadata(
                entity_id=ctx.entity_id if ctx else tracked.media_item_id,
                entity_type=ctx.entity_type if ctx else media_type,
                title=title,
                sort_title=ctx.sort_title if ctx else title.lower(),
                year=year,
                parent_title=ctx.parent_title if ctx else None,
                external_ids=dict(ctx.external_ids) if ctx else {},
                quality=DelegatedJobQuality(
                    quality_id=parsed.quality_id,
                    quality_title=parsed.quality_title,
                    resolution=parsed.resolution,
                ),
                custom_formats=[],
                release_title=tracked.release_title,
            ),
            destination=DelegatedJobDestination(
                root_folder=root_folder,
                transfer_mode=transfer_mode,
                file_mappings=file_mappings,
                upgrade_existing_files=(
                    list(ctx.upgrade_existing_files) if ctx else []
                ),
                recycle_bin_path=settings.recycle_bin_path.strip() or None,
            ),
            processing_directives=DelegatedProcessingDirectives(
                validate_integrity=opts.validate_integrity,
                purge_junk=opts.purge_junk,
                purge_samples=opts.purge_samples,
                ebook_convert_epub=(opts.ebook_convert_epub if media_type == "books" else False),
                ebook_inject_opf_udc=(
                    opts.ebook_inject_opf_udc if media_type == "books" else False
                ),
                relocate_seed=DelegatedRelocateSeedDirective(
                    enabled=(opts.relocate_seed_enabled and is_torrent),
                    target_path=(
                        opts.relocate_seed_target_path
                        if (opts.relocate_seed_enabled and is_torrent)
                        else None
                    ),
                    completion_tag=opts.relocate_seed_completion_tag,
                    completion_category=opts.relocate_seed_completion_category,
                    pause_after_relocate=opts.relocate_seed_pause,
                ),
                suppress_media_server_notify=True,
            ),
        )

        now = utcnow()
        async with self._db.session() as session:
            # Avoid creating duplicate active jobs for the same tracked download
            existing = (
                await session.execute(
                    select(DelegatedImportJob).where(
                        DelegatedImportJob.tracked_download_id == tracked.download_id,
                        DelegatedImportJob.status.in_(["pending", "leased"]),
                    )
                )
            ).scalars().first()
            if existing is not None:
                return ImportResultDTO(
                    status="delegated",
                    warnings=[f"Delegated job {existing.job_id} already active."],
                )

            job = DelegatedImportJob(
                job_type="import_download",
                media_type=media_type,
                tracked_download_id=tracked.download_id,
                media_item_id=ctx.entity_id if ctx else tracked.media_item_id,
                status="pending",
                attempt_count=0,
                max_attempts=opts.max_attempts,
                payload_json=payload.model_dump_json(),
                created_at=now,
                updated_at=now,
            )
            session.add(job)
            await session.flush()
            job_id = job.job_id
            await session.commit()

        await self._emit_job_ready_events(job_id=job_id, media_type=media_type, title=title)
        return ImportResultDTO(
            status="delegated",
            warnings=[f"Delegated to Media-Cron as {job_id}."],
        )

    async def _emit_job_ready_events(
        self,
        *,
        job_id: str,
        media_type: MediaType,
        title: str,
    ) -> None:
        await self._event_bus.publish(
            "media_cron.job_created",
            {"job_id": job_id, "media_type": media_type, "status": "pending", "title": title},
            media_type=media_type,
        )
        notif_event = NotificationEvent(
            trigger="on_delegated_job_ready",
            media_type=media_type,
            item_summary=NotificationItemSummary(title=title),
            message=f"[{media_type}] Delegated Media-Cron job ready: {job_id}",
            details={
                "job_id": job_id,
                "instance_id": self._config.instance_id,
                "media_type": media_type,
            },
        )
        await self._event_bus.publish(
            "lifecycle.notification",
            notif_event.model_dump(mode="json"),
            media_type=media_type,
        )

    async def cancel_jobs_for_download(self, download_id: str, *, reason: str = "") -> int:
        """Cancel active delegated jobs when a tracked download is manually removed (`C1`)."""
        now = utcnow()
        async with self._db.session() as session:
            stmt = (
                update(DelegatedImportJob)
                .where(
                    DelegatedImportJob.tracked_download_id == download_id,
                    DelegatedImportJob.status.in_(["pending", "leased"]),
                )
                .values(
                    status="canceled",
                    lease_token=None,
                    lease_expires_at=None,
                    failure_message=redact_string(reason or "Tracked download removed."),
                    completed_at=now,
                    updated_at=now,
                )
            )
            res = await session.execute(stmt)
            await session.commit()
            return int(getattr(res, "rowcount", 0) or 0)

    async def cancel_superseded_jobs_for_item(
        self,
        media_type: MediaType,
        media_item_id: str,
        *,
        exclude_job_id: str | None = None,
        reason: str = "Superseded by a newer library upgrade.",
    ) -> int:
        """Cancel open delegated jobs superseded by a newer import/upgrade (`T038`)."""
        now = utcnow()
        async with self._db.session() as session:
            stmt = update(DelegatedImportJob).where(
                DelegatedImportJob.media_type == media_type,
                DelegatedImportJob.media_item_id == media_item_id,
                DelegatedImportJob.status.in_(["pending", "leased"]),
            )
            if exclude_job_id is not None:
                stmt = stmt.where(DelegatedImportJob.job_id != exclude_job_id)
            res = await session.execute(
                stmt.values(
                    status="canceled",
                    lease_token=None,
                    lease_expires_at=None,
                    failure_message=redact_string(reason),
                    completed_at=now,
                    updated_at=now,
                )
            )
            await session.commit()
            return int(getattr(res, "rowcount", 0) or 0)

    # ------------------------------------------------------------------
    # Atomic Claiming, Heartbeat, Completion & Failure Callbacks
    # ------------------------------------------------------------------

    def _row_to_claimed_dto(
        self, row: DelegatedImportJob, *, include_lease: bool
    ) -> ClaimedDelegatedJobDTO:
        payload = DelegatedJobPayload.model_validate_json(row.payload_json or "{}")
        return ClaimedDelegatedJobDTO(
            job_id=row.job_id,
            lease_token=row.lease_token if include_lease else None,
            attempt_number=row.attempt_count,
            max_attempts=row.max_attempts,
            job_type=cast(DelegatedJobType, row.job_type),
            media_type=cast(MediaType, row.media_type),
            tracked_download_id=row.tracked_download_id,
            created_at=_ensure_utc(row.created_at) or utcnow(),
            lease_expires_at=_ensure_utc(row.lease_expires_at) if include_lease else None,
            source=payload.source,
            authoritative_metadata=payload.authoritative_metadata,
            destination=payload.destination,
            processing_directives=payload.processing_directives,
        )

    async def claim_jobs(
        self,
        req: JobClaimRequest,
        principal: Principal,
    ) -> JobClaimResponse:
        scoped = self._permitted_enabled_domains(
            principal, requested=req.media_types if req.media_types else None
        )
        if not scoped:
            return JobClaimResponse(dry_run=req.dry_run, jobs=[])

        now = utcnow()
        lease_secs = req.lease_seconds or self._config.media_cron_default_lease_seconds
        claimed: list[ClaimedDelegatedJobDTO] = []

        async with self._db.session() as session:
            base_stmt = (
                select(DelegatedImportJob)
                .where(
                    DelegatedImportJob.status == "pending",
                    DelegatedImportJob.media_type.in_(scoped),
                    (DelegatedImportJob.next_retry_at.is_(None))
                    | (DelegatedImportJob.next_retry_at <= now),
                )
                .order_by(DelegatedImportJob.created_at.asc())
                .limit(req.max_jobs)
            )
            if req.dry_run:
                rows = list((await session.execute(base_stmt)).scalars().all())
                return JobClaimResponse(
                    dry_run=True,
                    jobs=[self._row_to_claimed_dto(r, include_lease=False) for r in rows],
                )

            is_postgres = self._db.dialect == "postgresql"
            if is_postgres:
                rows = list(
                    (await session.execute(base_stmt.with_for_update(skip_locked=True)))
                    .scalars()
                    .all()
                )
                for row in rows:
                    token = f"lt_{secrets.token_hex(24)}"
                    exp = now + timedelta(seconds=lease_secs)
                    row.status = "leased"
                    row.worker_id = req.worker_id
                    row.lease_token = token
                    row.lease_expires_at = exp
                    row.attempt_count += 1
                    row.updated_at = now
                    if row.tracked_download_id:
                        dl_row = await session.get(TrackedDownload, row.tracked_download_id)
                        if dl_row is not None and dl_row.status == "completed_pending_import":
                            dl_row.status = "importing"
                            dl_row.updated_at = now
                    claimed.append(self._row_to_claimed_dto(row, include_lease=True))
                await session.commit()
            else:
                # SQLite optimistic CAS claiming prevents double-leases across concurrent callers
                candidate_ids = [
                    r.job_id for r in (await session.execute(base_stmt)).scalars().all()
                ]
                for jid in candidate_ids:
                    token = f"lt_{secrets.token_hex(24)}"
                    exp = now + timedelta(seconds=lease_secs)
                    cas = (
                        update(DelegatedImportJob)
                        .where(
                            DelegatedImportJob.job_id == jid,
                            DelegatedImportJob.status == "pending",
                        )
                        .values(
                            status="leased",
                            worker_id=req.worker_id,
                            lease_token=token,
                            lease_expires_at=exp,
                            attempt_count=DelegatedImportJob.attempt_count + 1,
                            updated_at=now,
                        )
                    )
                    res = await session.execute(cas)
                    if int(getattr(res, "rowcount", 0) or 0) == 1:
                        claimed_row = await session.get(DelegatedImportJob, jid)
                        if claimed_row is not None:
                            if claimed_row.tracked_download_id:
                                dl_row = await session.get(
                                    TrackedDownload, claimed_row.tracked_download_id
                                )
                                if (
                                    dl_row is not None
                                    and dl_row.status == "completed_pending_import"
                                ):
                                    dl_row.status = "importing"
                                    dl_row.updated_at = now
                            claimed.append(
                                self._row_to_claimed_dto(claimed_row, include_lease=True)
                            )
                await session.commit()

        return JobClaimResponse(dry_run=False, jobs=claimed)

    async def renew_job_lease(
        self,
        job_id: str,
        req: JobHeartbeatRequest,
        principal: Principal,
    ) -> JobHeartbeatResponse:
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(DelegatedImportJob, job_id)
            if row is None:
                raise MediaCronNotFoundError(f"Delegated job '{job_id}' not found.")
            mt = self._ensure_domain_enabled_and_permitted(row.media_type, principal)
            if (
                row.status != "leased"
                or not row.lease_token
                or not hmac.compare_digest(row.lease_token, req.lease_token)
            ):
                raise MediaCronConflictError("Stale or invalid lease_token for delegated job.")
            new_exp = now + timedelta(seconds=req.extend_lease_seconds)
            row.lease_expires_at = new_exp
            row.progress_json = json.dumps(
                {
                    "current_phase": req.current_phase,
                    "progress_percent": req.progress_percent,
                    "bytes_transferred": req.bytes_transferred,
                    "total_bytes": req.total_bytes,
                    "updated_at": now.isoformat(),
                }
            )
            row.updated_at = now
            if row.tracked_download_id:
                dl_row = await session.get(TrackedDownload, row.tracked_download_id)
                if dl_row is not None and dl_row.status in (
                    "completed_pending_import",
                    "importing",
                ):
                    dl_row.status = "importing"
                    if req.progress_percent is not None:
                        dl_row.progress_percent = float(req.progress_percent)
                    dl_row.updated_at = now
            await session.commit()

        await self._event_bus.publish(
            "media_cron.job_progress",
            {
                "job_id": job_id,
                "media_type": mt,
                "current_phase": req.current_phase,
                "progress_percent": req.progress_percent,
            },
            media_type=mt,
        )
        return JobHeartbeatResponse(ok=True, lease_expires_at=new_exp)

    async def complete_job(
        self,
        job_id: str,
        req: JobCompleteRequest,
        principal: Principal,
    ) -> JobCompleteResponse:
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(DelegatedImportJob, job_id)
            if row is None:
                raise MediaCronNotFoundError(f"Delegated job '{job_id}' not found.")
            mt = self._ensure_domain_enabled_and_permitted(row.media_type, principal)

            # 1. Idempotent replay check before lease check (FR-007, SC-004)
            if (
                row.status == "completed"
                and row.last_idempotency_key
                and hmac.compare_digest(row.last_idempotency_key, req.idempotency_key)
            ):
                prev_result = json.loads(row.result_json or "{}")
                return JobCompleteResponse(
                    ok=True,
                    job_id=job_id,
                    status="completed",
                    idempotent_replay=True,
                    imported_file_ids=list(prev_result.get("imported_file_ids", [])),
                    notifications_dispatched=False,
                )

            # 2. Lease fencing check
            if (
                row.status != "leased"
                or not row.lease_token
                or not hmac.compare_digest(row.lease_token, req.lease_token)
            ):
                raise MediaCronConflictError(
                    "Superseded or invalid lease_token; job is no longer leased by this worker."
                )

            # 3. Guard against removed downloads & superseded upgrades (`C1`, `T038`)
            tracked_row: TrackedDownload | None = None
            if row.tracked_download_id:
                tracked_row = await session.get(TrackedDownload, row.tracked_download_id)
                if tracked_row is None or tracked_row.status == "removed":
                    row.status = "canceled"
                    row.lease_token = None
                    row.lease_expires_at = None
                    row.failure_message = (
                        "Originating tracked download was removed before completion."
                    )
                    row.completed_at = now
                    row.updated_at = now
                    await session.commit()
                    raise MediaCronConflictError(
                        "Tracked download was removed prior to completion callback."
                    )

            job_created_utc = _ensure_utc(row.created_at) or now
            if row.media_item_id:
                newer_file = (
                    await session.execute(
                        select(TrackedLibraryFile)
                        .where(
                            TrackedLibraryFile.media_type == mt,
                            TrackedLibraryFile.media_item_id == row.media_item_id,
                        )
                        .order_by(TrackedLibraryFile.imported_at.desc())
                        .limit(1)
                    )
                ).scalars().first()
                if (
                    newer_file is not None
                    and newer_file.source_download_id != row.tracked_download_id
                    and (_ensure_utc(newer_file.imported_at) or now) > job_created_utc
                ):
                    row.status = "canceled"
                    row.lease_token = None
                    row.lease_expires_at = None
                    row.failure_message = (
                        "Library item was upgraded by a newer import prior to completion."
                    )
                    row.completed_at = now
                    row.updated_at = now
                    await session.commit()
                    raise MediaCronConflictError(
                        "Delegated job superseded by a newer library upgrade."
                    )

            payload = DelegatedJobPayload.model_validate_json(row.payload_json or "{}")
            tracked_download_id = row.tracked_download_id
            media_item_id = row.media_item_id

        # 4. Strict canonical path validation & read-only root-folder containment check (FR-008)
        allowed_roots = await self._authorized_roots_for_domain(mt)
        if payload.destination.root_folder:
            dest_root_p = Path(payload.destination.root_folder)
            if dest_root_p not in allowed_roots:
                allowed_roots.append(dest_root_p)

        verified_entries: list[tuple[Any, Path, Path, int]] = []
        try:
            for item in req.imported_files:
                validate_canonical_path(item.source_path, field_name="source_path")
                resolved_dest, matched_root, actual_size = await verify_path_within_roots(
                    item.destination_path,
                    allowed_roots,
                    field_name="destination_path",
                    require_exists=True,
                )
                verified_entries.append((item, resolved_dest, matched_root, actual_size))
            for rec in req.recycled_files:
                validate_canonical_path(rec.original_path, field_name="recycled.original_path")
                validate_canonical_path(
                    rec.recycle_bin_path, field_name="recycled.recycle_bin_path"
                )
        except PathContainmentError as exc:
            raise MediaCronValidationError(str(exc)) from exc

        # 5. Register imported/converted files read-only via ImportPipelineService
        is_upgrade = bool(req.recycled_files or payload.destination.upgrade_existing_files)
        replace_file_ids = [r.existing_file_id for r in req.recycled_files if r.existing_file_id]
        t_mode: TransferMode = cast(TransferMode, payload.destination.transfer_mode)
        imported_file_ids: list[str] = []
        for idx, (item, resolved_dest, matched_root, actual_size) in enumerate(verified_entries):
            rel_path = str(resolved_dest.relative_to(matched_root))
            hist_details: dict[str, Any] = {
                "delegated_via": "media_cron",
                "job_id": job_id,
                "worker_id": req.worker_id,
                "transfer_strategy_used": item.transfer_strategy_used,
                "fallback_used": item.fallback_used,
                "duration_ms": item.duration_ms,
                "original_format": item.original_format,
                "converted_format": item.converted_format,
                "recycled_files": [r.model_dump() for r in req.recycled_files],
                "purged_files": [p.model_dump() for p in req.purged_files],
                "processing_metadata": req.processing_metadata,
            }
            if req.torrent_relocation is not None:
                hist_details["torrent_relocation"] = req.torrent_relocation.model_dump()
            file_dto, _hist = await self._import_service.register_delegated_file(
                media_type=mt,
                media_item_id=media_item_id or payload.authoritative_metadata.entity_id,
                title=payload.authoritative_metadata.title,
                year=payload.authoritative_metadata.year,
                relative_path=rel_path,
                absolute_path=str(resolved_dest),
                size_bytes=actual_size or item.size_bytes,
                quality_id=payload.authoritative_metadata.quality.quality_id,
                custom_formats=payload.authoritative_metadata.custom_formats,
                release_title=payload.authoritative_metadata.release_title
                or payload.authoritative_metadata.title,
                source_path=item.source_path,
                source_download_id=tracked_download_id,
                download_client_id=payload.source.download_client_id,
                transfer_mode=t_mode,
                is_upgrade=is_upgrade,
                replace_file_ids=replace_file_ids if idx == 0 else (),
                history_details=hist_details,
            )
            imported_file_ids.append(file_dto.file_id)

        # 6. Commit terminal completed state, clear lease_token, honor post-import safeguards
        result_blob = {
            "imported_file_ids": imported_file_ids,
            "recycled_files": [r.model_dump() for r in req.recycled_files],
            "purged_files": [p.model_dump() for p in req.purged_files],
            "torrent_relocation": (
                req.torrent_relocation.model_dump() if req.torrent_relocation else None
            ),
            "processing_metadata": req.processing_metadata,
        }
        async with self._db.session() as session:
            row = await session.get(DelegatedImportJob, job_id)
            if row is not None:
                row.status = "completed"
                row.lease_token = None
                row.lease_expires_at = None
                row.last_idempotency_key = req.idempotency_key
                row.result_json = json.dumps(result_blob)
                row.completed_at = now
                row.updated_at = now
            await session.commit()

        if tracked_download_id:
            await self._download_service.mark_imported(
                tracked_download_id, transport=self._get_transport()
            )
        effective_item_id = media_item_id or payload.authoritative_metadata.entity_id
        if effective_item_id:
            await self.cancel_superseded_jobs_for_item(
                mt,
                effective_item_id,
                exclude_job_id=job_id,
                reason=f"Superseded by completed delegated job {job_id}.",
            )

        await self._event_bus.publish(
            "media_cron.job_completed",
            {
                "job_id": job_id,
                "media_type": mt,
                "status": "completed",
                "imported_file_ids": imported_file_ids,
            },
            media_type=mt,
        )
        return JobCompleteResponse(
            ok=True,
            job_id=job_id,
            status="completed",
            idempotent_replay=False,
            imported_file_ids=imported_file_ids,
            notifications_dispatched=bool(imported_file_ids),
        )

    async def fail_job(
        self,
        job_id: str,
        req: JobFailRequest,
        principal: Principal,
    ) -> JobFailResponse:
        now = utcnow()
        if req.quarantine_path:
            try:
                validate_canonical_path(req.quarantine_path, field_name="quarantine_path")
            except PathContainmentError as exc:
                raise MediaCronValidationError(str(exc)) from exc

        async with self._db.session() as session:
            row = await session.get(DelegatedImportJob, job_id)
            if row is None:
                raise MediaCronNotFoundError(f"Delegated job '{job_id}' not found.")
            mt = self._ensure_domain_enabled_and_permitted(row.media_type, principal)

            if (
                row.last_idempotency_key
                and hmac.compare_digest(row.last_idempotency_key, req.idempotency_key)
                and row.status in ("pending", "failed")
            ):
                dl_status = "completed_pending_import"
                if row.tracked_download_id:
                    dl_row = await session.get(TrackedDownload, row.tracked_download_id)
                    if dl_row is not None:
                        dl_status = dl_row.status
                return JobFailResponse(
                    ok=True,
                    job_id=job_id,
                    status=cast(DelegatedJobStatus, row.status),
                    idempotent_replay=True,
                    tracked_download_status=dl_status,
                    next_retry_at=_ensure_utc(row.next_retry_at),
                )

            if (
                row.status != "leased"
                or not row.lease_token
                or not hmac.compare_digest(row.lease_token, req.lease_token)
            ):
                raise MediaCronConflictError(
                    "Superseded or invalid lease_token; job is no longer leased by this worker."
                )

            safe_msg = redact_string(req.message)
            will_retry = req.retryable and row.attempt_count < row.max_attempts
            row.lease_token = None
            row.lease_expires_at = None
            row.failure_code = req.failure_code
            row.failure_message = safe_msg
            row.quarantine_path = req.quarantine_path
            row.last_idempotency_key = req.idempotency_key
            row.result_json = json.dumps({"diagnostics": req.diagnostics})
            row.updated_at = now
            tracked_download_id = row.tracked_download_id

            if will_retry:
                backoff_s = min(3600, 30 * (2 ** max(0, row.attempt_count - 1)))
                next_retry = now + timedelta(seconds=backoff_s)
                row.status = "pending"
                row.next_retry_at = next_retry
                await session.commit()
                return JobFailResponse(
                    ok=True,
                    job_id=job_id,
                    status="pending",
                    idempotent_replay=False,
                    tracked_download_status="completed_pending_import",
                    next_retry_at=next_retry,
                )

            row.status = "failed"
            row.next_retry_at = None
            row.completed_at = now
            await session.commit()

        # Terminal failure -> transition TrackedDownload & emit unified manual-interaction alert
        dl_terminal: Literal["import_blocked", "manual_import_required"] = (
            "manual_import_required"
            if req.failure_code in ("corrupt_container", "unrecognized", "conversion_failed")
            else "import_blocked"
        )
        diag_warning = f"Media-Cron {req.failure_code}: {redact_string(req.message)}"
        if req.quarantine_path:
            diag_warning += f" (quarantined: {req.quarantine_path})"
        if tracked_download_id:
            await self._import_service.set_download_blocked_status(
                tracked_download_id, status=dl_terminal, warning=diag_warning
            )
        else:
            await self._emit_manual_interaction_alert(
                media_type=mt,
                title=f"Delegated job {job_id}",
                message=diag_warning,
                file_paths=[req.quarantine_path] if req.quarantine_path else [],
            )

        await self._event_bus.publish(
            "media_cron.job_failed",
            {
                "job_id": job_id,
                "media_type": mt,
                "status": "failed",
                "failure_code": req.failure_code,
            },
            media_type=mt,
        )
        return JobFailResponse(
            ok=True,
            job_id=job_id,
            status="failed",
            idempotent_replay=False,
            tracked_download_status=dl_terminal,
            next_retry_at=None,
        )

    async def _emit_manual_interaction_alert(
        self,
        *,
        media_type: str,
        title: str,
        message: str,
        file_paths: list[str],
        details: dict[str, Any] | None = None,
    ) -> None:
        notif_event = NotificationEvent(
            trigger="on_manual_interaction_required",
            media_type=media_type,
            item_summary=NotificationItemSummary(title=title),
            release_summary=NotificationReleaseSummary(release_title=title),
            file_paths=file_paths,
            folder_paths=[str(Path(p).parent) for p in file_paths if p],
            message=redact_string(message),
            details=details or {},
        )
        await self._event_bus.publish(
            "lifecycle.notification",
            notif_event.model_dump(mode="json"),
            media_type=media_type,
        )

    # ------------------------------------------------------------------
    # Ad-Hoc Intake & External Review Escalations (US4 & US5)
    # ------------------------------------------------------------------

    async def submit_adhoc_intake(
        self,
        req: AdHocIntakeRequest,
        principal: Principal,
    ) -> AdHocIntakeResponse:
        mt = self._ensure_domain_enabled_and_permitted(req.media_type, principal)

        # 1. Idempotency check
        async with self._db.session() as session:
            existing = (
                await session.execute(
                    select(AdHocIntakeSubmission).where(
                        AdHocIntakeSubmission.idempotency_key == req.idempotency_key
                    )
                )
            ).scalars().first()
            if existing is not None:
                return AdHocIntakeResponse(
                    intake_id=existing.intake_id,
                    idempotent_replay=True,
                    status=cast(AdHocIntakeStatus, existing.status),
                    auto_created=existing.auto_created,
                    matched_entity_id=existing.matched_entity_id,
                    imported_file_ids=list(json.loads(existing.imported_file_ids_json or "[]")),
                    media_server_notified=False,
                    message=existing.response_message,
                )
            settings = await self._import_service.get_import_settings(session, mt)

        # 2. Strict canonical path & containment verification (FR-008, FR-015, FR-018)
        allowed_roots = await self._authorized_roots_for_domain(mt)
        verified_files: list[tuple[Any, Path, Path | None, int]] = []
        try:
            for f in req.files:
                if req.disposition == "already_organized":
                    resolved, matched_root, actual_size = await verify_path_within_roots(
                        f.path, allowed_roots, field_name="files.path", require_exists=True
                    )
                    verified_files.append((f, resolved, matched_root, actual_size))
                else:
                    resolved, actual_size = await verify_existing_canonical_file(
                        f.path, field_name="files.path"
                    )
                    verified_files.append((f, resolved, None, actual_size))
        except PathContainmentError as exc:
            raise MediaCronValidationError(str(exc)) from exc

        # 3. Match existing tracked library entity (or opt-in unmonitored auto-create)
        adapter = self._adapters.get(mt)
        matched = (
            await adapter.match_adhoc_entity(req.detected_metadata)
            if adapter is not None
            else None
        )
        if (
            matched is None
            and settings.media_cron_options.auto_add_untracked_adhoc
            and adapter is not None
        ):
            try:
                matched = await adapter.auto_create_untracked_entity(
                    req.detected_metadata, transport=self._get_transport()
                )
            except Exception as exc:
                logger.warning(
                    "media_cron_adhoc_auto_add_failed",
                    media_type=mt,
                    error=redact_string(str(exc)),
                )
                matched = None

        imported_file_ids: list[str] = []
        notified = False
        auto_created = bool(matched.auto_created) if matched else False
        matched_entity_id = matched.entity_id if matched else None

        if matched is None:
            # Default safe behavior: hold untracked item for interactive Manual Import + alert
            status_out: AdHocIntakeStatus = "manual_import_required"
            display_label = req.detected_metadata.title or req.files[0].path
            message = (
                f"No tracked {mt} library match for '{display_label}'; "
                "queued for interactive Manual Import."
            )
            review_id = f"adhoc_{req.idempotency_key[:48]}"
            primary_path = str(verified_files[0][1])
            async with self._db.session() as session:
                rev_existing = (
                    await session.execute(
                        select(ExternalReviewItem).where(
                            ExternalReviewItem.review_item_id == review_id
                        )
                    )
                ).scalars().first()
                if rev_existing is None:
                    now_r = utcnow()
                    session.add(
                        ExternalReviewItem(
                            review_item_id=review_id,
                            worker_id=req.worker_id,
                            event_type="unrecognized",
                            media_type_guess=mt,
                            source_path=primary_path,
                            review_path=primary_path,
                            reason=message,
                            detected_hints_json=req.detected_metadata.model_dump_json(),
                            status="open",
                            created_at=now_r,
                            updated_at=now_r,
                        )
                    )
                    await session.commit()
            await self._emit_manual_interaction_alert(
                media_type=mt,
                title=req.detected_metadata.title or Path(primary_path).name,
                message=message,
                file_paths=[str(p) for _, p, _, _ in verified_files],
                details={"intake_disposition": req.disposition, "worker_id": req.worker_id},
            )
            notified = True
        elif req.disposition == "already_organized":
            # Read-only verification & library registration without re-copying
            for f_entry, resolved, matched_root_opt, actual_size in verified_files:
                assert matched_root_opt is not None
                rel_path = str(resolved.relative_to(matched_root_opt))
                file_dto, _hist = await self._import_service.register_delegated_file(
                    media_type=mt,
                    media_item_id=matched.entity_id,
                    title=matched.title,
                    year=matched.year,
                    relative_path=rel_path,
                    absolute_path=str(resolved),
                    size_bytes=actual_size or f_entry.size_bytes,
                    quality_id="unknown",
                    release_title=resolved.name,
                    source_path=str(resolved),
                    transfer_mode="hardlink",
                    is_upgrade=False,
                    history_details={
                        "source": "media_cron_adhoc",
                        "disposition": "already_organized",
                        "worker_id": req.worker_id,
                        "auto_created": auto_created,
                        "original_format": f_entry.original_format,
                        "converted_format": f_entry.converted_format,
                    },
                )
                imported_file_ids.append(file_dto.file_id)
            status_out = "imported"
            notified = True
            message = (
                f"Registered already-organized {mt} item '{matched.title}'"
                + (" (auto-created unmonitored)." if auto_created else ".")
            )
        else:
            # staged_for_import: transfer via ImportPipelineService's safe manual-import path
            t_mode: Literal["hardlink", "copy", "move"] = (
                ("hardlink" if settings.use_hardlinks else "copy")
                if req.preserve_seeding
                else "move"
            )
            from media_harvester.core.importing.models import ManualImportExecuteItemDTO

            exec_items = [
                ManualImportExecuteItemDTO(
                    source_path=str(resolved),
                    title=matched.title,
                    year=matched.year,
                    media_item_id=matched.entity_id,
                )
                for _, resolved, _, _ in verified_files
            ]
            # Ensure domain root folder is populated in ImportSettings if only in domain roots
            if not settings.root_folder.strip() and matched.root_folder is not None:
                async with self._db.session() as session:
                    await self._import_service.update_import_settings(
                        session, mt, root_folder=str(matched.root_folder)
                    )
            imp_res = await self._import_service.execute_manual_import(
                mt, exec_items, transfer_mode=t_mode
            )
            imported_file_ids = [f.file_id for f in imp_res.imported_files]
            status_out = "imported" if imported_file_ids else "manual_import_required"
            notified = bool(imported_file_ids)
            message = (
                f"Matched {'newly created unmonitored' if auto_created else 'existing'} "
                f"{mt} item '{matched.title}' and imported."
                if imported_file_ids
                else ("; ".join(imp_res.warnings) or "Staged import requires manual intervention.")
            )

        now = utcnow()
        async with self._db.session() as session:
            sub = AdHocIntakeSubmission(
                idempotency_key=req.idempotency_key,
                worker_id=req.worker_id,
                media_type=mt,
                source_type=req.source_type,
                disposition=req.disposition,
                status=status_out,
                auto_created=auto_created,
                matched_entity_id=matched_entity_id,
                imported_file_ids_json=json.dumps(imported_file_ids),
                files_json=json.dumps([f.model_dump() for f in req.files]),
                detected_metadata_json=req.detected_metadata.model_dump_json(),
                response_message=message,
                created_at=now,
            )
            session.add(sub)
            await session.flush()
            intake_id = sub.intake_id
            await session.commit()

        await self._event_bus.publish(
            "media_cron.adhoc_intake",
            {
                "intake_id": intake_id,
                "media_type": mt,
                "disposition": req.disposition,
                "status": status_out,
                "auto_created": auto_created,
            },
            media_type=mt,
        )
        return AdHocIntakeResponse(
            intake_id=intake_id,
            idempotent_replay=False,
            status=status_out,
            auto_created=auto_created,
            matched_entity_id=matched_entity_id,
            imported_file_ids=imported_file_ids,
            media_server_notified=notified,
            message=message,
        )

    async def submit_review_event(
        self,
        req: ExternalReviewEventRequest,
        principal: Principal,
    ) -> tuple[ExternalReviewEventResponse, bool]:
        if req.media_type_guess is not None:
            self._ensure_domain_enabled_and_permitted(req.media_type_guess, principal)
        try:
            validate_canonical_path(req.source_path, field_name="source_path")
            validate_canonical_path(req.review_path, field_name="review_path")
        except PathContainmentError as exc:
            raise MediaCronValidationError(str(exc)) from exc

        now = utcnow()
        created_new = False
        async with self._db.session() as session:
            existing = (
                await session.execute(
                    select(ExternalReviewItem).where(
                        ExternalReviewItem.review_item_id == req.review_item_id
                    )
                )
            ).scalars().first()
            if existing is not None:
                return (
                    ExternalReviewEventResponse(
                        id=existing.id,
                        review_item_id=existing.review_item_id,
                        status=cast(ExternalReviewStatus, existing.status),
                        notification_dispatched=False,
                    ),
                    False,
                )
            row = ExternalReviewItem(
                review_item_id=req.review_item_id,
                worker_id=req.worker_id,
                event_type=req.event_type,
                media_type_guess=req.media_type_guess,
                source_path=req.source_path.strip(),
                review_path=req.review_path.strip(),
                reason=redact_string(req.reason),
                detected_hints_json=json.dumps(req.detected_hints),
                status="open",
                created_at=req.created_at or now,
                updated_at=now,
            )
            session.add(row)
            await session.flush()
            rec_id = row.id
            created_new = True
            await session.commit()

        mt_label = req.media_type_guess or "core"
        await self._emit_manual_interaction_alert(
            media_type=mt_label,
            title=Path(req.source_path).name,
            message=(
                f"Media-Cron {req.event_type} review escalation: "
                f"{redact_string(req.reason) or req.source_path}"
            ),
            file_paths=[req.review_path],
            details={
                "review_item_id": req.review_item_id,
                "event_type": req.event_type,
                "worker_id": req.worker_id,
            },
        )
        await self._event_bus.publish(
            "media_cron.review_opened",
            {
                "id": rec_id,
                "review_item_id": req.review_item_id,
                "event_type": req.event_type,
                "media_type": mt_label,
            },
            media_type=mt_label,
        )
        return (
            ExternalReviewEventResponse(
                id=rec_id,
                review_item_id=req.review_item_id,
                status="open",
                notification_dispatched=True,
            ),
            created_new,
        )

    async def update_review_event_status(
        self,
        review_item_id: str,
        req: ExternalReviewStatusUpdateRequest,
        principal: Principal,
    ) -> ExternalReviewItemDTO:
        now = utcnow()
        async with self._db.session() as session:
            row = (
                await session.execute(
                    select(ExternalReviewItem).where(
                        ExternalReviewItem.review_item_id == review_item_id
                    )
                )
            ).scalars().first()
            if row is None:
                raise MediaCronNotFoundError(
                    f"External review item '{review_item_id}' not found."
                )
            if row.media_type_guess:
                self._ensure_domain_enabled_and_permitted(row.media_type_guess, principal)
            row.status = req.status
            row.resolution_action = req.resolution_action
            row.resolved_at = req.resolved_at or now
            row.updated_at = now
            await session.commit()
            await session.refresh(row)
            return self._review_row_to_dto(row)

    # ------------------------------------------------------------------
    # Background Reaper, Retention Pruning & Principle-II Built-In Fallback
    # ------------------------------------------------------------------

    async def execute_builtin_fallback(self, job_id: str) -> JobActionResponse:
        """Cancel delegation, clear lease_token & run Principle-II built-in import (`FR-011`)."""
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(DelegatedImportJob, job_id)
            if row is None:
                raise MediaCronNotFoundError(f"Delegated job '{job_id}' not found.")
            if row.status in ("completed", "fallback_builtin"):
                raise MediaCronConflictError(
                    f"Delegated job '{job_id}' is already in terminal status '{row.status}'."
                )
            mt = cast(MediaType, row.media_type)
            payload = DelegatedJobPayload.model_validate_json(row.payload_json or "{}")
            skipped = _collect_skipped_directives(payload)
            tracked_download_id = row.tracked_download_id

            # Invalidate lease_token atomically BEFORE running built-in transfer
            row.status = "fallback_builtin"
            row.lease_token = None
            row.lease_expires_at = None
            row.completed_at = now
            row.updated_at = now

            tracked_dto: TrackedDownloadDTO | None = None
            if tracked_download_id:
                dl_row = await session.get(TrackedDownload, tracked_download_id)
                if dl_row is not None:
                    tracked_dto = TrackedDownloadDTO(
                        download_id=dl_row.download_id,
                        media_type=cast(MediaType, dl_row.media_type),
                        media_item_id=dl_row.media_item_id,
                        client_instance_id=dl_row.client_instance_id,
                        client_name=dl_row.client_name,
                        external_download_id=dl_row.external_download_id,
                        protocol=cast(Literal["torrent", "usenet"], dl_row.protocol),
                        indexer_id=dl_row.indexer_id,
                        release_guid=dl_row.release_guid,
                        info_hash=dl_row.info_hash,
                        release_title=dl_row.release_title,
                        category=dl_row.category,
                        size_bytes=dl_row.size_bytes,
                        remaining_bytes=dl_row.remaining_bytes,
                        progress_percent=dl_row.progress_percent,
                        eta_seconds=dl_row.eta_seconds,
                        status=cast(Any, dl_row.status),
                        remote_output_path=dl_row.remote_output_path,
                        mapped_local_path=dl_row.mapped_local_path,
                        seeding_complete=dl_row.seeding_complete,
                        is_orphan=dl_row.is_orphan,
                        delay_until=_ensure_utc(dl_row.delay_until),
                        warnings=list(json.loads(dl_row.warnings_json or "[]")),
                        failure_reason=dl_row.failure_reason,
                        created_at=_ensure_utc(dl_row.created_at) or now,
                        updated_at=_ensure_utc(dl_row.updated_at) or now,
                    )
            row.result_json = json.dumps(
                {
                    "fallback_from_media_cron": True,
                    "skipped_media_cron_directives": skipped,
                }
            )
            await session.commit()

        import_status = "fallback_builtin"
        if tracked_dto is not None:
            res = await self._import_service.handle_completed_download(
                tracked_dto, force_builtin=True
            )
            import_status = res.status
            # Record explicit Principle-II skipped-directives History note (FR-011)
            async with self._db.session() as session:
                await self._import_service.record_history_event(
                    session,
                    media_type=mt,
                    event_type="imported" if res.status in ("imported", "upgraded") else "ignored",
                    release_title=tracked_dto.release_title,
                    media_item_id=tracked_dto.media_item_id,
                    download_client_id=tracked_dto.client_instance_id,
                    source_path=tracked_dto.mapped_local_path or tracked_dto.remote_output_path,
                    details={
                        "title": payload.authoritative_metadata.title,
                        "fallback_from_media_cron": True,
                        "delegated_job_id": job_id,
                        "builtin_import_status": res.status,
                        "skipped_media_cron_directives": skipped,
                    },
                )
                await session.commit()

        await self._event_bus.publish(
            "media_cron.job_fallback",
            {
                "job_id": job_id,
                "media_type": mt,
                "status": "fallback_builtin",
                "skipped_directives": skipped,
            },
            media_type=mt,
        )
        return JobActionResponse(
            ok=True,
            job_id=job_id,
            status="fallback_builtin",
            message=(
                f"Executed built-in fallback ({import_status}); skipped Media-Cron-only "
                f"directives: {', '.join(skipped) if skipped else 'none'}."
            ),
            skipped_directives=skipped,
        )

    async def reap_expired_leases_and_timeouts(self) -> dict[str, int]:
        """Reclaim expired leases, run opt-in timeout fallback & prune aged records (`T026`)."""
        now = utcnow()
        reclaimed = 0
        exhausted = 0
        fallbacks = 0
        pruned = 0

        # 1. Reclaim expired leases
        terminal_alert_jobs: list[tuple[str, str, str | None]] = []
        async with self._db.session() as session:
            expired_rows = list(
                (
                    await session.execute(
                        select(DelegatedImportJob).where(
                            DelegatedImportJob.status == "leased",
                            DelegatedImportJob.lease_expires_at.is_not(None),
                            DelegatedImportJob.lease_expires_at < now,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for row in expired_rows:
                row.lease_token = None
                row.lease_expires_at = None
                row.updated_at = now
                if row.attempt_count < row.max_attempts:
                    backoff_s = min(3600, 30 * (2 ** max(0, row.attempt_count - 1)))
                    row.status = "pending"
                    row.next_retry_at = now + timedelta(seconds=backoff_s)
                    reclaimed += 1
                else:
                    row.status = "failed"
                    row.failure_code = "timeout"
                    row.failure_message = "Worker lease expired and max attempts exhausted."
                    row.completed_at = now
                    exhausted += 1
                    terminal_alert_jobs.append(
                        (row.job_id, row.media_type, row.tracked_download_id)
                    )
            await session.commit()

        for jid, mt_str, dl_id in terminal_alert_jobs:
            msg = f"Media-Cron job {jid} lease expired after max attempts."
            if dl_id:
                await self._import_service.set_download_blocked_status(
                    dl_id, status="manual_import_required", warning=msg
                )
            else:
                await self._emit_manual_interaction_alert(
                    media_type=mt_str, title=jid, message=msg, file_paths=[]
                )

        # 2. Opt-in automatic timeout fallback when no healthy compatible worker is available
        stale_cutoff = now - timedelta(seconds=self._config.media_cron_worker_stale_seconds)
        fallback_job_ids: list[str] = []
        async with self._db.session() as session:
            fresh_workers = list(
                (
                    await session.execute(
                        select(RegisteredIntegrationWorker).where(
                            RegisteredIntegrationWorker.last_seen_at >= stale_cutoff
                        )
                    )
                )
                .scalars()
                .all()
            )
            healthy_domains: set[str] = set()
            for w in fresh_workers:
                raw_mts = json.loads(w.supported_media_types_json or "[]")
                if not raw_mts:
                    healthy_domains.update(self._config.enabled_media_types_tuple)
                elif isinstance(raw_mts, list):
                    healthy_domains.update(str(m) for m in raw_mts)

            for mt in self._config.enabled_media_types_tuple:
                if mt in healthy_domains:
                    continue
                settings = await self._import_service.get_import_settings(session, mt)
                if settings.execution_mode != "media_cron":
                    continue
                timeout_s = settings.media_cron_options.fallback_to_builtin_after_seconds
                if timeout_s is None:
                    continue
                cutoff = now - timedelta(seconds=timeout_s)
                timed_out = list(
                    (
                        await session.execute(
                            select(DelegatedImportJob.job_id).where(
                                DelegatedImportJob.media_type == mt,
                                DelegatedImportJob.status == "pending",
                                DelegatedImportJob.created_at <= cutoff,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                fallback_job_ids.extend(timed_out)

        for jid in fallback_job_ids:
            try:
                await self.execute_builtin_fallback(jid)
                fallbacks += 1
            except Exception as exc:
                logger.warning(
                    "media_cron_timeout_fallback_failed",
                    job_id=jid,
                    error=redact_string(str(exc)),
                )

        # 3. Prune aged terminal jobs & ad-hoc intake submissions (`C2`)
        retention_cutoff = now - timedelta(days=self._config.media_cron_job_retention_days)
        async with self._db.session() as session:
            r1 = await session.execute(
                delete(DelegatedImportJob).where(
                    DelegatedImportJob.status.in_(
                        ["completed", "failed", "canceled", "fallback_builtin"]
                    ),
                    DelegatedImportJob.updated_at < retention_cutoff,
                )
            )
            r2 = await session.execute(
                delete(AdHocIntakeSubmission).where(
                    AdHocIntakeSubmission.created_at < retention_cutoff
                )
            )
            await session.commit()
            pruned = int(getattr(r1, "rowcount", 0) or 0) + int(getattr(r2, "rowcount", 0) or 0)

        return {
            "reclaimed": reclaimed,
            "exhausted": exhausted,
            "fallbacks": fallbacks,
            "pruned": pruned,
        }

    # ------------------------------------------------------------------
    # Admin Visibility & Management Endpoints (US6)
    # ------------------------------------------------------------------

    def _job_row_to_summary(self, row: DelegatedImportJob) -> DelegatedJobSummaryDTO:
        payload_dict = json.loads(row.payload_json or "{}")
        meta = (
            payload_dict.get("authoritative_metadata", {})
            if isinstance(payload_dict, dict)
            else {}
        )
        progress = json.loads(row.progress_json or "{}")
        return DelegatedJobSummaryDTO(
            job_id=row.job_id,
            job_type=cast(DelegatedJobType, row.job_type),
            media_type=cast(MediaType, row.media_type),
            tracked_download_id=row.tracked_download_id,
            media_item_id=row.media_item_id,
            title=str(meta.get("title") or ""),
            status=cast(DelegatedJobStatus, row.status),
            attempt_count=row.attempt_count,
            max_attempts=row.max_attempts,
            worker_id=row.worker_id,
            lease_expires_at=_ensure_utc(row.lease_expires_at),
            next_retry_at=_ensure_utc(row.next_retry_at),
            progress=progress if isinstance(progress, dict) else {},
            failure_code=row.failure_code,
            failure_message=row.failure_message,
            quarantine_path=row.quarantine_path,
            created_at=_ensure_utc(row.created_at) or utcnow(),
            updated_at=_ensure_utc(row.updated_at) or utcnow(),
            completed_at=_ensure_utc(row.completed_at),
        )

    def _review_row_to_dto(self, row: ExternalReviewItem) -> ExternalReviewItemDTO:
        hints = json.loads(row.detected_hints_json or "{}")
        return ExternalReviewItemDTO(
            id=row.id,
            review_item_id=row.review_item_id,
            worker_id=row.worker_id,
            event_type=cast(ExternalReviewEventType, row.event_type),
            media_type_guess=(
                cast(MediaType, row.media_type_guess) if row.media_type_guess else None
            ),
            source_path=row.source_path,
            review_path=row.review_path,
            reason=row.reason,
            detected_hints=hints if isinstance(hints, dict) else {},
            status=cast(ExternalReviewStatus, row.status),
            resolution_action=row.resolution_action,
            created_at=_ensure_utc(row.created_at) or utcnow(),
            resolved_at=_ensure_utc(row.resolved_at),
        )

    async def get_admin_status(self) -> MediaCronAdminStatusResponse:
        now = utcnow()
        stale_cutoff = now - timedelta(seconds=self._config.media_cron_worker_stale_seconds)
        enabled = list(self._config.enabled_media_types_tuple)
        delegated = await self._list_delegated_media_types()

        async with self._db.session() as session:
            w_rows = list(
                (
                    await session.execute(
                        select(RegisteredIntegrationWorker).order_by(
                            RegisteredIntegrationWorker.last_seen_at.desc()
                        )
                    )
                )
                .scalars()
                .all()
            )
            workers: list[RegisteredWorkerDTO] = []
            for w in w_rows:
                last_seen = _ensure_utc(w.last_seen_at) or now
                raw_mts = [
                    cast(MediaType, m)
                    for m in json.loads(w.supported_media_types_json or "[]")
                    if m in VALID_MEDIA_TYPE_SET
                ]
                workers.append(
                    RegisteredWorkerDTO(
                        worker_id=w.worker_id,
                        hostname=w.hostname,
                        version=w.version,
                        mode=cast(WorkerMode, w.mode),
                        supported_media_types=raw_mts,
                        capabilities=list(json.loads(w.capabilities_json or "[]")),
                        active_job_ids=list(json.loads(w.active_job_ids_json or "[]")),
                        stale=(last_seen < stale_cutoff),
                        last_seen_at=last_seen,
                    )
                )

            q_stmt = (
                select(
                    DelegatedImportJob.media_type,
                    DelegatedImportJob.status,
                    func.count(DelegatedImportJob.job_id),
                )
                .where(DelegatedImportJob.media_type.in_(enabled))
                .group_by(DelegatedImportJob.media_type, DelegatedImportJob.status)
            )
            queue_counts: dict[str, dict[str, int]] = {}
            for mt_val, st_val, cnt in (await session.execute(q_stmt)).all():
                bucket = queue_counts.setdefault(
                    str(mt_val), {"pending": 0, "leased": 0, "failed": 0, "completed": 0}
                )
                bucket[str(st_val)] = int(cnt)

            open_rev_cnt = int(
                (
                    await session.execute(
                        select(func.count(ExternalReviewItem.id)).where(
                            ExternalReviewItem.status == "open"
                        )
                    )
                ).scalar_one()
                or 0
            )

        return MediaCronAdminStatusResponse(
            enabled_media_types=enabled,
            delegated_media_types=delegated,
            workers=workers,
            queue_counts=queue_counts,
            open_review_count=open_rev_cnt,
        )

    async def list_jobs(
        self,
        *,
        media_type: MediaType | None = None,
        status: DelegatedJobStatus | None = None,
        limit: int = 50,
    ) -> list[DelegatedJobSummaryDTO]:
        enabled = list(self._config.enabled_media_types_tuple)
        if media_type is not None and media_type not in enabled:
            raise MediaCronNotFoundError(
                f"Media domain '{media_type}' is not enabled on this instance."
            )
        async with self._db.session() as session:
            stmt = (
                select(DelegatedImportJob)
                .where(DelegatedImportJob.media_type.in_(enabled))
                .order_by(DelegatedImportJob.created_at.desc())
                .limit(max(1, min(limit, 200)))
            )
            if media_type is not None:
                stmt = stmt.where(DelegatedImportJob.media_type == media_type)
            if status is not None:
                stmt = stmt.where(DelegatedImportJob.status == status)
            rows = (await session.execute(stmt)).scalars().all()
        return [self._job_row_to_summary(r) for r in rows]

    async def retry_job(self, job_id: str) -> JobActionResponse:
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(DelegatedImportJob, job_id)
            if row is None:
                raise MediaCronNotFoundError(f"Delegated job '{job_id}' not found.")
            if row.status not in ("failed", "canceled"):
                raise MediaCronConflictError(
                    f"Only failed or canceled jobs can be retried (current status: '{row.status}')."
                )
            row.status = "pending"
            row.lease_token = None
            row.lease_expires_at = None
            row.next_retry_at = None
            row.attempt_count = 0
            row.failure_code = None
            row.failure_message = None
            row.completed_at = None
            row.updated_at = now
            mt = cast(MediaType, row.media_type)
            payload_dict = json.loads(row.payload_json or "{}")
            title = str(
                (payload_dict.get("authoritative_metadata") or {}).get("title") or job_id
            )
            await session.commit()

        await self._emit_job_ready_events(job_id=job_id, media_type=mt, title=title)
        return JobActionResponse(
            ok=True,
            job_id=job_id,
            status="pending",
            message=f"Reset delegated job '{job_id}' to pending.",
        )

    async def list_review_items(
        self,
        *,
        status: ExternalReviewStatus | None = None,
        media_type: MediaType | None = None,
        limit: int = 100,
    ) -> list[ExternalReviewItemDTO]:
        async with self._db.session() as session:
            stmt = (
                select(ExternalReviewItem)
                .order_by(ExternalReviewItem.created_at.desc())
                .limit(max(1, min(limit, 200)))
            )
            if status is not None:
                stmt = stmt.where(ExternalReviewItem.status == status)
            if media_type is not None:
                stmt = stmt.where(ExternalReviewItem.media_type_guess == media_type)
            rows = (await session.execute(stmt)).scalars().all()
        return [self._review_row_to_dto(r) for r in rows]

    async def dismiss_review_item(self, item_id: str) -> ExternalReviewItemDTO:
        """Dismiss an external review item by internal `id` or external `review_item_id` (`U1`)."""
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(ExternalReviewItem, item_id)
            if row is None:
                row = (
                    await session.execute(
                        select(ExternalReviewItem).where(
                            ExternalReviewItem.review_item_id == item_id
                        )
                    )
                ).scalars().first()
            if row is None:
                raise MediaCronNotFoundError(f"External review item '{item_id}' not found.")
            row.status = "dismissed"
            row.resolution_action = "dismissed_by_admin"
            row.resolved_at = now
            row.updated_at = now
            await session.commit()
            await session.refresh(row)
            return self._review_row_to_dto(row)
