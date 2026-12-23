"""Import Pipeline Service: Naming, Safe Import, Manual Import, Library Rename & History."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    ImportSettings,
    MediaHistoryEvent,
    NamingConfig,
    TrackedDownload,
    TrackedLibraryFile,
)
from media_harvester.core.decisions.defaults import (
    STARTER_IMPORT_SETTINGS,
    STARTER_NAMING_CONFIGS,
)
from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.decisions.parser import BaselineMediaParser, MediaParser
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.events import EventBus
from media_harvester.core.importing.models import (
    ColonReplacementMode,
    FileClassification,
    ImportBlockedError,
    ImportExecutionMode,
    ImportResultDTO,
    ImportSettingsDTO,
    LibraryRenamePreviewItemDTO,
    LibraryRenameResultDTO,
    ManualImportCandidateDTO,
    ManualImportExecuteItemDTO,
    ManualImportRequiredError,
    MediaCronOptionsDTO,
    MediaHistoryEventDTO,
    MediaHistoryEventType,
    NamingConfigDTO,
    NamingPreviewResultDTO,
    TrackedLibraryFileDTO,
    TransferMode,
)
from media_harvester.core.importing.naming import NamingTemplateEngine
from media_harvester.core.importing.strategy import BaselineImportStrategy, ImportStrategy
from media_harvester.core.importing.transfer import SafeFileTransferEngine
from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.models import (
    NotificationEvent,
    NotificationItemSummary,
    NotificationReleaseSummary,
)
from media_harvester.core.plugins.contracts import NotificationTrigger

logger = structlog.get_logger(__name__)

_HISTORY_EVENT_TO_TRIGGER: dict[str, NotificationTrigger] = {
    "grabbed": "on_grab",
    "imported": "on_import",
    "upgraded": "on_upgrade",
    "renamed": "on_rename",
    "deleted": "on_delete",
    "download_failed": "on_download_failed",
}


@dataclass(slots=True)
class CompanionFileSpec:
    """Companion file (e.g., external subtitle) transferred alongside the main media file."""

    source_path: Path
    suffix_tag: str  # e.g. ".en.srt", ".en.forced.srt", ".srt"


@dataclass(slots=True)
class DomainImportContext:
    """Domain-provided overrides resolved before formatting paths & transferring files."""

    root_folder: Path | None = None
    title: str | None = None
    year: int | None = None
    media_item_id: str | None = None
    extra_tokens: dict[str, Any] = field(default_factory=dict)
    companion_files: list[CompanionFileSpec] = field(default_factory=list)
    domain_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PostImportPayload:
    """Payload delivered to registered domain post-import listeners after commit."""

    media_type: MediaType
    media_item_id: str | None
    tracked_file: TrackedLibraryFileDTO
    source_path: str
    is_upgrade: bool
    companion_relative_paths: list[str] = field(default_factory=list)
    domain_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PostRenamePayload:
    """Payload delivered to registered domain post-rename listeners after file rename."""

    media_type: MediaType
    file_id: str
    media_item_id: str | None
    previous_absolute_path: str
    new_absolute_path: str
    new_relative_path: str


DomainImportContextResolver = Callable[
    [MediaType, str | None, Path, Path, ParsedReleaseInfo],
    Awaitable[DomainImportContext | None],
]
DomainCompletedDownloadImporter = Callable[
    [TrackedDownloadDTO],
    Awaitable[ImportResultDTO],
]
PostImportListener = Callable[[PostImportPayload], Awaitable[None]]
PostRenameListener = Callable[[PostRenamePayload], Awaitable[None]]
MediaCronDelegationHook = Callable[
    [TrackedDownloadDTO, ImportSettingsDTO],
    Awaitable[ImportResultDTO | None],
]


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _naming_to_dto(row: NamingConfig) -> NamingConfigDTO:
    return NamingConfigDTO(
        media_type=cast(MediaType, row.media_type),
        rename_enabled=row.rename_enabled,
        replace_illegal_characters=row.replace_illegal_characters,
        colon_replacement=cast(ColonReplacementMode, row.colon_replacement),
        folder_format=row.folder_format,
        file_format=row.file_format,
        updated_at=_ensure_utc(row.updated_at),
    )


def _import_settings_to_dto(row: ImportSettings) -> ImportSettingsDTO:
    raw_exts = json.loads(row.allowed_extensions_json or "[]")
    exts = [str(e) for e in raw_exts] if isinstance(raw_exts, list) else []
    raw_mc = json.loads(getattr(row, "media_cron_options_json", "{}") or "{}")
    mc_opts = (
        MediaCronOptionsDTO.model_validate(raw_mc)
        if isinstance(raw_mc, dict)
        else MediaCronOptionsDTO()
    )
    raw_mode = getattr(row, "execution_mode", "builtin") or "builtin"
    exec_mode: ImportExecutionMode = "media_cron" if raw_mode == "media_cron" else "builtin"
    return ImportSettingsDTO(
        media_type=cast(MediaType, row.media_type),
        root_folder=row.root_folder,
        use_hardlinks=row.use_hardlinks,
        min_free_space_mb=row.min_free_space_mb,
        recycle_bin_path=row.recycle_bin_path,
        recycle_bin_cleanup_days=row.recycle_bin_cleanup_days,
        file_permissions=row.file_permissions,
        folder_permissions=row.folder_permissions,
        allowed_extensions=exts,
        ignore_samples=row.ignore_samples,
        execution_mode=exec_mode,
        media_cron_options=mc_opts,
        updated_at=_ensure_utc(row.updated_at),
    )


def _library_file_to_dto(row: TrackedLibraryFile) -> TrackedLibraryFileDTO:
    cfs = [str(c) for c in json.loads(row.custom_formats_json or "[]")]
    extra = json.loads(row.extra_tokens_json or "{}")
    return TrackedLibraryFileDTO(
        file_id=row.file_id,
        media_type=cast(MediaType, row.media_type),
        media_item_id=row.media_item_id,
        title=row.title,
        year=row.year,
        relative_path=row.relative_path,
        absolute_path=row.absolute_path,
        quality_id=row.quality_id,
        custom_formats=cfs,
        release_group=row.release_group,
        edition=row.edition,
        release_title=row.release_title,
        size_bytes=row.size_bytes,
        transfer_mode=cast(TransferMode, row.transfer_mode),
        source_download_id=row.source_download_id,
        extra_tokens=extra if isinstance(extra, dict) else {},
        imported_at=_ensure_utc(row.imported_at),
        updated_at=_ensure_utc(row.updated_at),
    )


def _history_to_dto(row: MediaHistoryEvent) -> MediaHistoryEventDTO:
    cfs = [str(c) for c in json.loads(row.custom_formats_json or "[]")]
    details = json.loads(row.details_json or "{}")
    return MediaHistoryEventDTO(
        event_id=row.event_id,
        media_type=cast(MediaType, row.media_type),
        event_type=cast(MediaHistoryEventType, row.event_type),
        media_item_id=row.media_item_id,
        file_id=row.file_id,
        release_title=row.release_title,
        quality_id=row.quality_id,
        custom_formats=cfs,
        indexer_id=row.indexer_id,
        download_client_id=row.download_client_id,
        source_path=row.source_path,
        destination_path=row.destination_path,
        transfer_mode=row.transfer_mode,
        details=details if isinstance(details, dict) else {},
        created_at=_ensure_utc(row.created_at),
    )


def _walk_files_sync(root: Path) -> list[tuple[Path, int]]:
    if not root.exists():
        return []
    if root.is_file():
        return [(root, root.stat().st_size)]
    found: list[tuple[Path, int]] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            try:
                if fpath.is_file():
                    found.append((fpath, fpath.stat().st_size))
            except OSError:
                continue
    return found


def _purge_old_recycle_files_sync(recycle_root: Path, cleanup_days: int) -> int:
    if cleanup_days <= 0 or not recycle_root.exists():
        return 0
    cutoff_ts = time.time() - (cleanup_days * 86400)
    removed = 0
    for dirpath, _dirnames, filenames in os.walk(recycle_root, topdown=False):
        for fname in filenames:
            fpath = Path(dirpath) / fname
            try:
                if fpath.stat().st_mtime < cutoff_ts:
                    fpath.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
        current = Path(dirpath)
        if current != recycle_root:
            with contextlib.suppress(OSError):
                current.rmdir()
    return removed


class ImportPipelineService:
    """Orchestrates Naming, Safe File Transfer, Manual Import, Library Rename & Media History."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        event_bus: EventBus,
        download_service: DownloadOrchestrationService | None = None,
        parsers: dict[MediaType, MediaParser] | None = None,
        strategies: dict[MediaType, ImportStrategy] | None = None,
        transfer_engine: SafeFileTransferEngine | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._event_bus = event_bus
        self._download_service = download_service
        self._parsers: dict[MediaType, MediaParser] = dict(parsers or {})
        self._strategies: dict[MediaType, ImportStrategy] = dict(strategies or {})
        self._transfer = transfer_engine or SafeFileTransferEngine(
            concurrency=config.import_io_concurrency,
            stability_check_ms=config.import_stability_check_ms,
        )
        self._context_resolvers: dict[MediaType, DomainImportContextResolver] = {}
        self._domain_importers: dict[MediaType, DomainCompletedDownloadImporter] = {}
        self._post_import_listeners: dict[MediaType, list[PostImportListener]] = {}
        self._post_rename_listeners: dict[MediaType, list[PostRenameListener]] = {}
        self._delegation_hook: MediaCronDelegationHook | None = None

    def set_delegation_hook(self, hook: MediaCronDelegationHook | None) -> None:
        """Register optional Media-Cron delegation hook (`014`, `FR-004`)."""
        self._delegation_hook = hook

    @property
    def transfer_engine(self) -> SafeFileTransferEngine:
        return self._transfer

    def register_domain_importer(
        self,
        media_type: MediaType,
        importer: DomainCompletedDownloadImporter,
    ) -> None:
        """Register a cohesive domain-owned completed-download importer (e.g., audiobooks)."""
        self._domain_importers[media_type] = importer

    def register_import_context_resolver(
        self,
        media_type: MediaType,
        resolver: DomainImportContextResolver,
    ) -> None:
        """Register domain-specific root folder, token, and companion-file resolver (006-010)."""
        self._context_resolvers[media_type] = resolver

    def register_post_import_listener(
        self,
        media_type: MediaType,
        listener: PostImportListener,
    ) -> None:
        """Register domain-specific listener invoked after tracked file + history commit."""
        self._post_import_listeners.setdefault(media_type, []).append(listener)

    def register_post_rename_listener(
        self,
        media_type: MediaType,
        listener: PostRenameListener,
    ) -> None:
        """Register domain-specific listener invoked after library rename commits."""
        self._post_rename_listeners.setdefault(media_type, []).append(listener)

    def get_parser(self, media_type: MediaType) -> MediaParser:
        parser = self._parsers.get(media_type)
        if parser is None:
            parser = BaselineMediaParser(media_type)
            self._parsers[media_type] = parser
        return parser

    def get_strategy(self, media_type: MediaType) -> ImportStrategy:
        strat = self._strategies.get(media_type)
        if strat is None:
            strat = BaselineImportStrategy(media_type)
            self._strategies[media_type] = strat
        return strat

    async def seed_defaults_for_media_type(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> None:
        now = utcnow()
        naming_row = await session.get(NamingConfig, media_type)
        if naming_row is None:
            nseed = STARTER_NAMING_CONFIGS[media_type]
            session.add(
                NamingConfig(
                    media_type=media_type,
                    rename_enabled=True,
                    replace_illegal_characters=True,
                    colon_replacement=nseed.colon_replacement,
                    folder_format=nseed.folder_format,
                    file_format=nseed.file_format,
                    updated_at=now,
                )
            )

        settings_row = await session.get(ImportSettings, media_type)
        if settings_row is None:
            iseed = STARTER_IMPORT_SETTINGS[media_type]
            session.add(
                ImportSettings(
                    media_type=media_type,
                    root_folder="",
                    use_hardlinks=iseed.use_hardlinks,
                    min_free_space_mb=iseed.min_free_space_mb,
                    recycle_bin_path="",
                    recycle_bin_cleanup_days=iseed.recycle_bin_cleanup_days,
                    file_permissions="",
                    folder_permissions="",
                    allowed_extensions_json=json.dumps(list(iseed.allowed_extensions)),
                    ignore_samples=iseed.ignore_samples,
                    updated_at=now,
                )
            )
        await session.commit()

    # --- Naming Config & Preview ---

    async def get_naming_config(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> NamingConfigDTO:
        await self.seed_defaults_for_media_type(session, media_type)
        row = await session.get(NamingConfig, media_type)
        assert row is not None
        return _naming_to_dto(row)

    async def update_naming_config(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        rename_enabled: bool,
        replace_illegal_characters: bool,
        colon_replacement: ColonReplacementMode,
        folder_format: str,
        file_format: str,
    ) -> NamingConfigDTO:
        await self.seed_defaults_for_media_type(session, media_type)
        row = await session.get(NamingConfig, media_type)
        assert row is not None
        row.rename_enabled = rename_enabled
        row.replace_illegal_characters = replace_illegal_characters
        row.colon_replacement = colon_replacement
        row.folder_format = folder_format.strip()
        row.file_format = file_format.strip()
        row.updated_at = utcnow()
        await session.commit()
        return _naming_to_dto(row)

    async def preview_naming(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        title: str,
        year: int | None = None,
        quality_title: str | None = None,
        edition: str | None = None,
        release_group: str | None = None,
        custom_formats: Sequence[str] = (),
        extension: str = ".mkv",
        extra_tokens: Mapping[str, Any] | None = None,
        folder_format_override: str | None = None,
        file_format_override: str | None = None,
        colon_replacement_override: ColonReplacementMode | None = None,
    ) -> NamingPreviewResultDTO:
        cfg = await self.get_naming_config(session, media_type)
        if folder_format_override is not None:
            cfg.folder_format = folder_format_override
        if file_format_override is not None:
            cfg.file_format = file_format_override
        if colon_replacement_override is not None:
            cfg.colon_replacement = colon_replacement_override

        parsed = self.get_parser(media_type).parse_release(title)
        if quality_title:
            parsed.quality_title = quality_title
        if edition is not None:
            parsed.edition = edition
        if release_group is not None:
            parsed.release_group = release_group

        tokens = self.get_strategy(media_type).build_naming_tokens(
            parsed=parsed,
            title=title,
            year=year,
            custom_formats=custom_formats,
            extra_tokens=extra_tokens,
        )
        return NamingTemplateEngine.format_relative_path(cfg, tokens, extension=extension)

    # --- Import Settings ---

    async def get_import_settings(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> ImportSettingsDTO:
        await self.seed_defaults_for_media_type(session, media_type)
        row = await session.get(ImportSettings, media_type)
        assert row is not None
        return _import_settings_to_dto(row)

    async def update_import_settings(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        root_folder: str | None = None,
        use_hardlinks: bool | None = None,
        min_free_space_mb: int | None = None,
        recycle_bin_path: str | None = None,
        recycle_bin_cleanup_days: int | None = None,
        file_permissions: str | None = None,
        folder_permissions: str | None = None,
        allowed_extensions: list[str] | None = None,
        ignore_samples: bool | None = None,
        execution_mode: ImportExecutionMode | None = None,
        media_cron_options: MediaCronOptionsDTO | None = None,
    ) -> ImportSettingsDTO:
        await self.seed_defaults_for_media_type(session, media_type)
        row = await session.get(ImportSettings, media_type)
        assert row is not None
        if root_folder is not None:
            row.root_folder = root_folder.strip()
        if use_hardlinks is not None:
            row.use_hardlinks = use_hardlinks
        if min_free_space_mb is not None:
            row.min_free_space_mb = max(0, min_free_space_mb)
        if recycle_bin_path is not None:
            row.recycle_bin_path = recycle_bin_path.strip()
        if recycle_bin_cleanup_days is not None:
            row.recycle_bin_cleanup_days = max(0, recycle_bin_cleanup_days)
        if file_permissions is not None:
            row.file_permissions = file_permissions.strip()
        if folder_permissions is not None:
            row.folder_permissions = folder_permissions.strip()
        if allowed_extensions is not None:
            cleaned_exts = sorted(
                {
                    e.strip().lower() if e.strip().startswith(".") else f".{e.strip().lower()}"
                    for e in allowed_extensions
                    if e.strip()
                }
            )
            row.allowed_extensions_json = json.dumps(cleaned_exts)
        if ignore_samples is not None:
            row.ignore_samples = ignore_samples
        if execution_mode is not None:
            row.execution_mode = execution_mode
        if media_cron_options is not None:
            opts = media_cron_options.model_copy()
            if media_type != "books":
                opts.ebook_convert_epub = False
                opts.ebook_inject_opf_udc = False
            row.media_cron_options_json = opts.model_dump_json()
        row.updated_at = utcnow()
        await session.commit()
        return _import_settings_to_dto(row)

    # --- Immutable Media History ---

    async def record_history_event(
        self,
        session: AsyncSession,
        *,
        media_type: MediaType,
        event_type: MediaHistoryEventType,
        release_title: str,
        media_item_id: str | None = None,
        file_id: str | None = None,
        quality_id: str | None = None,
        custom_formats: Sequence[str] = (),
        indexer_id: str | None = None,
        download_client_id: str | None = None,
        source_path: str | None = None,
        destination_path: str | None = None,
        transfer_mode: str | None = None,
        details: Mapping[str, Any] | None = None,
        tags: Sequence[str] | None = None,
    ) -> MediaHistoryEventDTO:
        details_dict = dict(details or {})
        row = MediaHistoryEvent(
            media_type=media_type,
            event_type=event_type,
            media_item_id=media_item_id,
            file_id=file_id,
            release_title=release_title,
            quality_id=quality_id,
            custom_formats_json=json.dumps(list(custom_formats)),
            indexer_id=indexer_id,
            download_client_id=download_client_id,
            source_path=source_path,
            destination_path=destination_path,
            transfer_mode=transfer_mode,
            details_json=json.dumps(details_dict),
            created_at=utcnow(),
        )
        session.add(row)
        await session.flush()
        dto = _history_to_dto(row)

        trigger = _HISTORY_EVENT_TO_TRIGGER.get(event_type)
        if trigger is not None:
            raw_tags: list[str] = []
            if tags:
                raw_tags.extend(str(t) for t in tags)
            detail_tags = details_dict.get("tags")
            if isinstance(detail_tags, (list, tuple, set)):
                raw_tags.extend(str(t) for t in detail_tags)
            norm_tags = sorted({t.strip().lower() for t in raw_tags if t and t.strip()})

            dest_paths = [destination_path] if destination_path else []
            if not dest_paths and source_path:
                dest_paths = [source_path]
            parent_folder = details_dict.get("parent_folder")
            if not parent_folder and destination_path:
                parent_folder = str(Path(destination_path).parent)
            elif not parent_folder and source_path:
                parent_folder = str(Path(source_path).parent)
            folder_paths = [str(parent_folder)] if parent_folder else []

            item_title = str(details_dict.get("title") or release_title)
            raw_year = details_dict.get("year")
            year_val = raw_year if isinstance(raw_year, int) else None
            parent_title = details_dict.get("parent_title")

            notif_event = NotificationEvent(
                trigger=trigger,
                media_type=media_type,
                is_upgrade=(event_type == "upgraded"),
                tags=norm_tags,
                item_summary=NotificationItemSummary(
                    item_id=media_item_id,
                    title=item_title,
                    year=year_val,
                    parent_title=str(parent_title) if parent_title else None,
                ),
                release_summary=NotificationReleaseSummary(
                    release_title=release_title,
                    quality_id=quality_id,
                    quality_title=str(details_dict.get("quality_name") or quality_id or "") or None,
                    custom_formats=list(custom_formats),
                    indexer_id=indexer_id,
                    download_client_id=download_client_id,
                ),
                file_paths=dest_paths,
                folder_paths=folder_paths,
                message=f"[{media_type}] {event_type.replace('_', ' ').title()}: {release_title}",
                details=details_dict,
            )
            await self._event_bus.publish(
                "lifecycle.notification",
                notif_event.model_dump(mode="json"),
                media_type=media_type,
            )

        return dto

    async def list_history(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        event_type: str | None = None,
        media_item_id: str | None = None,
        limit: int = 100,
    ) -> list[MediaHistoryEventDTO]:
        stmt = select(MediaHistoryEvent).where(MediaHistoryEvent.media_type == media_type)
        if event_type:
            stmt = stmt.where(MediaHistoryEvent.event_type == event_type)
        if media_item_id:
            stmt = stmt.where(MediaHistoryEvent.media_item_id == media_item_id)
        stmt = stmt.order_by(MediaHistoryEvent.created_at.desc()).limit(max(1, min(limit, 500)))
        rows = (await session.execute(stmt)).scalars().all()
        return [_history_to_dto(r) for r in rows]

    async def handle_failed_download_event(self, payload: dict[str, Any]) -> None:
        """Bridge Feature 004 `download.failed` events into per-media immutable History (U1)."""
        media_type = payload.get("media_type")
        if media_type not in ("movies", "audiobooks", "tv", "music", "books"):
            return
        mt = cast(MediaType, media_type)
        async with self._db.session() as session:
            await self.record_history_event(
                session,
                media_type=mt,
                event_type="download_failed",
                release_title=str(payload.get("release_title") or "Unknown Release"),
                media_item_id=payload.get("media_item_id"),
                indexer_id=payload.get("indexer_id"),
                download_client_id=payload.get("client_instance_id"),
                details={"failure_reason": payload.get("failure_reason")},
            )
            await session.commit()

    # --- Internal TrackedDownload Status Update Helper ---

    async def _set_download_blocked_status(
        self,
        download_id: str,
        *,
        status: Literal["import_blocked", "manual_import_required"],
        warning: str,
    ) -> None:
        media_type_str: str | None = None
        release_title = "Unknown Download"
        media_item_id: str | None = None
        source_path: str | None = None
        client_id: str | None = None
        async with self._db.session() as session:
            row = await session.get(TrackedDownload, download_id)
            if row is None:
                return
            row.status = status
            existing_warnings = json.loads(row.warnings_json or "[]")
            if not isinstance(existing_warnings, list):
                existing_warnings = []
            if warning not in existing_warnings:
                existing_warnings.append(warning)
            row.warnings_json = json.dumps(existing_warnings)
            row.updated_at = utcnow()
            media_type_str = row.media_type
            release_title = row.release_title or "Unknown Download"
            media_item_id = row.media_item_id
            source_path = row.mapped_local_path or row.remote_output_path
            client_id = row.client_instance_id
            await session.commit()

        if media_type_str in ("movies", "audiobooks", "tv", "music", "books"):
            notif_event = NotificationEvent(
                trigger="on_manual_interaction_required",
                media_type=media_type_str,
                item_summary=NotificationItemSummary(
                    item_id=media_item_id,
                    title=release_title,
                ),
                release_summary=NotificationReleaseSummary(
                    release_title=release_title,
                    download_client_id=client_id,
                ),
                file_paths=[source_path] if source_path else [],
                folder_paths=[str(Path(source_path).parent)] if source_path else [],
                message=f"[{media_type_str}] Manual interaction required ({status}): {warning}",
                details={
                    "download_id": download_id,
                    "status": status,
                    "warning": redact_string(warning),
                },
            )
            await self._event_bus.publish(
                "lifecycle.notification",
                notif_event.model_dump(mode="json"),
                media_type=media_type_str,
            )

    # --- Automated Completed Download Import (Feature 004 Listener) ---

    async def set_download_blocked_status(
        self,
        download_id: str,
        *,
        status: Literal["import_blocked", "manual_import_required"],
        warning: str,
    ) -> None:
        await self._set_download_blocked_status(download_id, status=status, warning=warning)

    async def register_delegated_file(
        self,
        *,
        media_type: MediaType,
        media_item_id: str | None,
        title: str,
        year: int | None,
        relative_path: str,
        absolute_path: str,
        size_bytes: int,
        quality_id: str,
        custom_formats: Sequence[str] = (),
        release_title: str = "",
        source_path: str = "",
        source_download_id: str | None = None,
        download_client_id: str | None = None,
        transfer_mode: TransferMode = "hardlink",
        is_upgrade: bool = False,
        replace_file_ids: Sequence[str] = (),
        history_details: Mapping[str, Any] | None = None,
        companion_relative_paths: Sequence[str] = (),
        domain_metadata: Mapping[str, Any] | None = None,
    ) -> tuple[TrackedLibraryFileDTO, MediaHistoryEventDTO]:
        """Register an externally transferred/verified file read-only & notify listeners (`014`)."""
        now = utcnow()
        async with self._db.session() as session:
            for old_id in replace_file_ids:
                if not old_id:
                    continue
                old_row = await session.get(TrackedLibraryFile, old_id)
                if (
                    old_row is not None
                    and old_row.media_type == media_type
                    and old_row.absolute_path != absolute_path
                ):
                    await session.delete(old_row)
            if replace_file_ids:
                await session.flush()

            existing_stmt = select(TrackedLibraryFile).where(
                TrackedLibraryFile.media_type == media_type,
                TrackedLibraryFile.absolute_path == absolute_path,
            )
            row = (await session.execute(existing_stmt)).scalars().first()
            if row is None:
                row = TrackedLibraryFile(
                    media_type=media_type,
                    media_item_id=media_item_id,
                    title=title,
                    year=year,
                    relative_path=relative_path,
                    absolute_path=absolute_path,
                    quality_id=quality_id or "unknown",
                    custom_formats_json=json.dumps(list(custom_formats)),
                    release_title=release_title or title,
                    size_bytes=max(0, size_bytes),
                    transfer_mode=transfer_mode,
                    source_download_id=source_download_id,
                    extra_tokens_json="{}",
                    imported_at=now,
                    updated_at=now,
                )
                session.add(row)
                await session.flush()
            else:
                row.media_item_id = media_item_id or row.media_item_id
                row.title = title or row.title
                row.year = year if year is not None else row.year
                row.relative_path = relative_path
                row.quality_id = quality_id or row.quality_id
                row.custom_formats_json = json.dumps(list(custom_formats))
                row.release_title = release_title or row.release_title
                row.size_bytes = max(0, size_bytes)
                row.transfer_mode = transfer_mode
                row.source_download_id = source_download_id or row.source_download_id
                row.updated_at = now
                await session.flush()

            file_dto = _library_file_to_dto(row)
            details_map = dict(history_details or {})
            details_map.setdefault("title", title)
            if year is not None:
                details_map.setdefault("year", year)
            hist_dto = await self.record_history_event(
                session,
                media_type=media_type,
                event_type="upgraded" if is_upgrade else "imported",
                release_title=release_title or title,
                media_item_id=media_item_id,
                file_id=file_dto.file_id,
                quality_id=quality_id or "unknown",
                custom_formats=custom_formats,
                download_client_id=download_client_id,
                source_path=source_path or None,
                destination_path=absolute_path,
                transfer_mode=transfer_mode,
                details=details_map,
            )
            await session.commit()

        payload = PostImportPayload(
            media_type=media_type,
            media_item_id=media_item_id,
            tracked_file=file_dto,
            source_path=source_path,
            is_upgrade=is_upgrade,
            companion_relative_paths=list(companion_relative_paths),
            domain_metadata=dict(domain_metadata or {}),
        )
        for listener in list(self._post_import_listeners.get(media_type, [])):
            try:
                await listener(payload)
            except Exception as exc:
                logger.warning(
                    "delegated_post_import_listener_failed",
                    media_type=media_type,
                    error=redact_string(str(exc)),
                )
        return file_dto, hist_dto

    async def handle_completed_download(
        self,
        tracked: TrackedDownloadDTO,
        *,
        force_builtin: bool = False,
    ) -> ImportResultDTO:
        """Validate & safely import a completed download handed off from Feature 004."""
        media_type = tracked.media_type
        if not force_builtin and self._delegation_hook is not None:
            async with self._db.session() as session:
                pre_settings = await self.get_import_settings(session, media_type)
            if pre_settings.execution_mode == "media_cron":
                delegated_result = await self._delegation_hook(tracked, pre_settings)
                if delegated_result is not None:
                    return delegated_result
        domain_importer = self._domain_importers.get(media_type)
        if domain_importer is not None:
            return await domain_importer(tracked)
        local_raw = tracked.mapped_local_path or tracked.remote_output_path or ""
        if not local_raw.strip():
            msg = "Completed download has no local or mapped output path."
            await self._set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        async with self._db.session() as session:
            settings = await self.get_import_settings(session, media_type)
            naming = await self.get_naming_config(session, media_type)

        source_root = Path(local_raw)
        files = await asyncio.to_thread(_walk_files_sync, source_root)
        if not files:
            if not settings.root_folder.strip() and media_type not in self._context_resolvers:
                msg = f"No library root_folder configured in Import Settings for {media_type}."
                return ImportResultDTO(status="import_blocked", warnings=[msg])
            if not settings.root_folder.strip():
                # Check if domain resolver has a root folder; if not, keep completed_pending_import
                resolver_pre = self._context_resolvers.get(media_type)
                pre_ctx = (
                    await resolver_pre(
                        media_type,
                        tracked.media_item_id,
                        source_root,
                        source_root,
                        self.get_parser(media_type).parse_release(tracked.release_title),
                    )
                    if resolver_pre is not None
                    else None
                )
                if pre_ctx is None or pre_ctx.root_folder is None:
                    msg = f"No library root_folder configured in Import Settings for {media_type}."
                    return ImportResultDTO(status="import_blocked", warnings=[msg])
            msg = f"Completed download path contains no readable files: {source_root}"
            await self._set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        strategy = self.get_strategy(media_type)
        classifications: list[FileClassification] = [
            strategy.classify_file(
                fpath,
                size_bytes=fsize,
                allowed_extensions=settings.allowed_extensions,
                ignore_samples=settings.ignore_samples,
            )
            for fpath, fsize in files
        ]
        media_files = [c for c in classifications if c.kind == "media"]
        archives = [c for c in classifications if c.kind == "archive"]
        suspicious = [c for c in classifications if c.kind == "suspicious"]
        samples = [c for c in classifications if c.kind == "sample"]

        if suspicious and not media_files:
            msg = suspicious[0].reason or "Download contains suspicious executable files."
            await self._set_download_blocked_status(
                tracked.download_id, status="manual_import_required", warning=msg
            )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        if archives and not media_files:
            msg = archives[0].reason or "Download contains packed archives; unpack required."
            await self._set_download_blocked_status(
                tracked.download_id, status="manual_import_required", warning=msg
            )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        if not media_files:
            msg = (
                samples[0].reason
                if samples and samples[0].reason
                else "No valid media files found (sample-only or unsupported extensions)."
            )
            await self._set_download_blocked_status(
                tracked.download_id, status="manual_import_required", warning=msg
            )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        # Single-item domains (movies/books) with multiple media files require Manual Import
        if media_type in ("movies", "books") and len(media_files) > 1:
            msg = (
                f"Ambiguous download: found {len(media_files)} media files; "
                f"use Manual Import to select files."
            )
            await self._set_download_blocked_status(
                tracked.download_id, status="manual_import_required", warning=msg
            )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        parser = self.get_parser(media_type)
        parsed = parser.parse_release(tracked.release_title)

        # Resolve optional domain context (multi-root folder, canonical metadata, companions)
        resolver = self._context_resolvers.get(media_type)
        domain_ctx: DomainImportContext | None = None
        if resolver is not None:
            domain_ctx = await resolver(
                media_type,
                tracked.media_item_id,
                source_root,
                media_files[0].source_path,
                parsed,
            )

        effective_root_str = (
            str(domain_ctx.root_folder)
            if domain_ctx is not None and domain_ctx.root_folder is not None
            else settings.root_folder.strip()
        )
        if not effective_root_str:
            # No library root folder configured yet — leave download in completed_pending_import
            msg = f"No library root_folder configured in Import Settings for {media_type}."
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        if self._download_service is not None:
            await self._download_service.mark_importing(tracked.download_id)

        requested_mode: TransferMode = (
            "hardlink" if tracked.protocol == "torrent" else "move"
        )
        root_dir = Path(effective_root_str)
        effective_media_item_id = (
            domain_ctx.media_item_id
            if domain_ctx is not None and domain_ctx.media_item_id
            else tracked.media_item_id
        )

        imported_dtos: list[TrackedLibraryFileDTO] = []
        recycled_paths: list[str] = []
        history_ids: list[str] = []
        is_upgrade = False

        source_is_dir = await asyncio.to_thread(source_root.is_dir)
        cleanup_root = source_root if source_is_dir else source_root.parent
        try:
            for idx, mfile in enumerate(media_files, start=1):
                extra_toks: dict[str, Any] = dict(parsed.extra_tokens)
                if domain_ctx is not None and domain_ctx.extra_tokens:
                    extra_toks.update(domain_ctx.extra_tokens)
                if len(media_files) > 1:
                    extra_toks.setdefault("Track", idx)
                effective_title = (
                    domain_ctx.title
                    if domain_ctx is not None and domain_ctx.title
                    else parsed.raw_title
                )
                effective_year = (
                    domain_ctx.year
                    if domain_ctx is not None and domain_ctx.year is not None
                    else parsed.year
                )
                tokens = strategy.build_naming_tokens(
                    parsed=parsed,
                    title=effective_title,
                    year=effective_year,
                    extra_tokens=extra_toks,
                )
                if naming.rename_enabled:
                    formatted = NamingTemplateEngine.format_relative_path(
                        naming, tokens, extension=mfile.source_path.suffix
                    )
                    rel_path = formatted.relative_path
                else:
                    rel_path = mfile.source_path.name
                dest_path = root_dir / rel_path

                # Check if upgrading an existing TrackedLibraryFile for the same media_item_id
                replaces_row_id: str | None = None
                replaces_path: Path | None = None
                replaces_rel: str | None = None
                prev_quality: str | None = None
                if effective_media_item_id and len(media_files) == 1:
                    async with self._db.session() as session:
                        existing = (
                            await session.execute(
                                select(TrackedLibraryFile)
                                .where(
                                    TrackedLibraryFile.media_type == media_type,
                                    TrackedLibraryFile.media_item_id == effective_media_item_id,
                                )
                                .limit(1)
                            )
                        ).scalar_one_or_none()
                        if existing is not None:
                            replaces_row_id = existing.file_id
                            replaces_path = Path(existing.absolute_path)
                            replaces_rel = existing.relative_path
                            prev_quality = existing.quality_id

                outcome = await self._transfer.transfer_file(
                    source=mfile.source_path,
                    destination=dest_path,
                    relative_path=rel_path,
                    requested_mode=requested_mode,
                    settings=settings,
                    replaces_path=replaces_path,
                    replaces_relative_path=replaces_rel,
                    cleanup_root=cleanup_root,
                )
                if outcome.recycle_bin_path is not None:
                    recycled_paths.append(str(outcome.recycle_bin_path))

                # Transfer optional companion files (e.g., external subtitles) alongside main file
                companion_rel_paths: list[str] = []
                if domain_ctx is not None and domain_ctx.companion_files and len(media_files) == 1:
                    base_dest_stem = outcome.destination_path.with_suffix("")
                    for comp in domain_ctx.companion_files:
                        comp_dest = Path(f"{base_dest_stem}{comp.suffix_tag}")
                        comp_rel = (
                            str(comp_dest.relative_to(root_dir)).replace("\\", "/")
                            if root_dir in comp_dest.parents
                            else comp_dest.name
                        )
                        try:
                            await self._transfer.transfer_file(
                                source=comp.source_path,
                                destination=comp_dest,
                                relative_path=comp_rel,
                                requested_mode=requested_mode,
                                settings=settings,
                                cleanup_root=cleanup_root,
                            )
                            companion_rel_paths.append(comp_rel)
                        except Exception as comp_exc:
                            logger.warning(
                                "companion_file_transfer_skipped",
                                media_type=media_type,
                                source=str(comp.source_path),
                                error=redact_string(str(comp_exc)),
                            )

                async with self._db.session() as session:
                    if replaces_row_id is not None:
                        old_row = await session.get(TrackedLibraryFile, replaces_row_id)
                        if old_row is not None:
                            await session.delete(old_row)
                            await session.flush()
                        is_upgrade = True

                    now = utcnow()
                    lib_row = TrackedLibraryFile(
                        media_type=media_type,
                        media_item_id=effective_media_item_id,
                        title=effective_title,
                        year=effective_year,
                        relative_path=rel_path,
                        absolute_path=str(outcome.destination_path),
                        quality_id=parsed.quality_id,
                        custom_formats_json="[]",
                        release_group=parsed.release_group,
                        edition=parsed.edition,
                        release_title=tracked.release_title,
                        size_bytes=outcome.size_bytes,
                        transfer_mode=outcome.transfer_mode,
                        source_download_id=tracked.download_id,
                        extra_tokens_json=json.dumps(extra_toks),
                        imported_at=now,
                        updated_at=now,
                    )
                    session.add(lib_row)
                    await session.flush()

                    evt = await self.record_history_event(
                        session,
                        media_type=media_type,
                        event_type="upgraded" if is_upgrade else "imported",
                        release_title=tracked.release_title,
                        media_item_id=effective_media_item_id,
                        file_id=lib_row.file_id,
                        quality_id=parsed.quality_id,
                        indexer_id=tracked.indexer_id,
                        download_client_id=tracked.client_instance_id,
                        source_path=str(outcome.source_path),
                        destination_path=str(outcome.destination_path),
                        transfer_mode=outcome.transfer_mode,
                        details={
                            "previous_quality_id": prev_quality,
                            "companion_files": companion_rel_paths,
                            "recycle_bin_path": (
                                str(outcome.recycle_bin_path)
                                if outcome.recycle_bin_path is not None
                                else None
                            ),
                        },
                    )
                    await session.commit()
                    dto = _library_file_to_dto(lib_row)
                    imported_dtos.append(dto)
                    history_ids.append(evt.event_id)

                for post_listener in self._post_import_listeners.get(media_type, ()):
                    await post_listener(
                        PostImportPayload(
                            media_type=media_type,
                            media_item_id=effective_media_item_id,
                            tracked_file=dto,
                            source_path=str(outcome.source_path),
                            is_upgrade=is_upgrade,
                            companion_relative_paths=companion_rel_paths,
                            domain_metadata=(
                                dict(domain_ctx.domain_metadata)
                                if domain_ctx is not None
                                else {}
                            ),
                        )
                    )
        except ImportBlockedError as exc:
            await self._set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=redact_string(str(exc))
            )
            return ImportResultDTO(status="import_blocked", warnings=[str(exc)])
        except ManualImportRequiredError as exc:
            await self._set_download_blocked_status(
                tracked.download_id,
                status="manual_import_required",
                warning=redact_string(str(exc)),
            )
            return ImportResultDTO(status="manual_import_required", warnings=[str(exc)])

        if self._download_service is not None:
            await self._download_service.mark_imported(tracked.download_id)

        final_status: Literal["imported", "upgraded"] = "upgraded" if is_upgrade else "imported"
        await self._event_bus.publish(
            "import.completed",
            {
                "media_type": media_type,
                "download_id": tracked.download_id,
                "status": final_status,
                "file_ids": [f.file_id for f in imported_dtos],
            },
            media_type=media_type,
        )
        return ImportResultDTO(
            status=final_status,
            imported_files=imported_dtos,
            recycle_bin_paths=recycled_paths,
            warnings=[],
            history_event_ids=history_ids,
        )

    # --- Manual Import (FR-010) ---

    async def scan_manual_import(
        self,
        media_type: MediaType,
        path_str: str,
    ) -> list[ManualImportCandidateDTO]:
        async with self._db.session() as session:
            settings = await self.get_import_settings(session, media_type)

        root = Path(path_str.strip())
        files = await asyncio.to_thread(_walk_files_sync, root)
        strategy = self.get_strategy(media_type)
        parser = self.get_parser(media_type)

        candidates: list[ManualImportCandidateDTO] = []
        for fpath, fsize in files:
            cls = strategy.classify_file(
                fpath,
                size_bytes=fsize,
                allowed_extensions=settings.allowed_extensions,
                ignore_samples=settings.ignore_samples,
            )
            parsed = parser.parse_release(fpath.stem)
            warnings = [cls.reason] if cls.reason else []
            candidates.append(
                ManualImportCandidateDTO(
                    source_path=str(fpath),
                    file_name=fpath.name,
                    size_bytes=fsize,
                    classification=cls.kind,
                    parsed_quality_id=parsed.quality_id,
                    parsed_quality_title=parsed.quality_title,
                    suggested_title=fpath.stem,
                    suggested_year=parsed.year,
                    warnings=warnings,
                )
            )
        return candidates

    async def execute_manual_import(
        self,
        media_type: MediaType,
        items: Sequence[ManualImportExecuteItemDTO],
        *,
        transfer_mode: Literal["auto", "hardlink", "copy", "move"] = "auto",
    ) -> ImportResultDTO:
        async with self._db.session() as session:
            settings = await self.get_import_settings(session, media_type)
            naming = await self.get_naming_config(session, media_type)

        if not settings.root_folder.strip():
            raise ImportBlockedError(
                f"No library root_folder configured in Import Settings for {media_type}.",
                code="ROOT_FOLDER_UNSET",
            )

        root_dir = Path(settings.root_folder)
        strategy = self.get_strategy(media_type)
        parser = self.get_parser(media_type)

        if transfer_mode == "auto":
            req_mode: TransferMode = "manual_hardlink" if settings.use_hardlinks else "manual_copy"
        elif transfer_mode == "hardlink":
            req_mode = "manual_hardlink"
        elif transfer_mode == "copy":
            req_mode = "manual_copy"
        else:
            req_mode = "manual_move"

        imported_dtos: list[TrackedLibraryFileDTO] = []
        recycled_paths: list[str] = []
        history_ids: list[str] = []
        warnings: list[str] = []
        any_upgrade = False

        for item in items:
            src_path = Path(item.source_path)

            def _stat_source(p: Path = src_path) -> int | None:
                if not p.exists():
                    return None
                return p.stat().st_size

            src_size = await asyncio.to_thread(_stat_source)
            if src_size is None:
                raise ImportBlockedError(
                    f"Manual import source does not exist: {src_path}",
                    code="SOURCE_UNREADABLE",
                )
            cls = strategy.classify_file(
                src_path,
                size_bytes=src_size,
                allowed_extensions=settings.allowed_extensions,
                ignore_samples=False,
            )
            if cls.kind in ("suspicious", "archive", "unsupported"):
                raise ImportBlockedError(
                    cls.reason or f"File '{src_path.name}' cannot be imported ({cls.kind}).",
                    code="FILE_REJECTED",
                )

            parsed = parser.parse_release(src_path.stem)
            if item.quality_id:
                parsed.quality_id = item.quality_id
            if item.edition is not None:
                parsed.edition = item.edition
            if item.release_group is not None:
                parsed.release_group = item.release_group

            tokens = strategy.build_naming_tokens(
                parsed=parsed,
                title=item.title,
                year=item.year,
                custom_formats=item.custom_formats,
                extra_tokens=item.extra_tokens,
            )
            if naming.rename_enabled:
                formatted = NamingTemplateEngine.format_relative_path(
                    naming, tokens, extension=src_path.suffix
                )
                rel_path = formatted.relative_path
            else:
                rel_path = src_path.name
            dest_path = root_dir / rel_path

            replaces_row_id: str | None = None
            replaces_path: Path | None = None
            replaces_rel: str | None = None
            prev_quality: str | None = None
            if item.media_item_id:
                async with self._db.session() as session:
                    existing = (
                        await session.execute(
                            select(TrackedLibraryFile)
                            .where(
                                TrackedLibraryFile.media_type == media_type,
                                TrackedLibraryFile.media_item_id == item.media_item_id,
                            )
                            .limit(1)
                        )
                    ).scalar_one_or_none()
                    if existing is not None:
                        replaces_row_id = existing.file_id
                        replaces_path = Path(existing.absolute_path)
                        replaces_rel = existing.relative_path
                        prev_quality = existing.quality_id

            outcome = await self._transfer.transfer_file(
                source=src_path,
                destination=dest_path,
                relative_path=rel_path,
                requested_mode=req_mode,
                settings=settings,
                replaces_path=replaces_path,
                replaces_relative_path=replaces_rel,
            )
            if outcome.recycle_bin_path is not None:
                recycled_paths.append(str(outcome.recycle_bin_path))

            item_upgraded = False
            async with self._db.session() as session:
                if replaces_row_id is not None:
                    old_row = await session.get(TrackedLibraryFile, replaces_row_id)
                    if old_row is not None:
                        await session.delete(old_row)
                        await session.flush()
                    item_upgraded = True
                    any_upgrade = True

                now = utcnow()
                lib_row = TrackedLibraryFile(
                    media_type=media_type,
                    media_item_id=item.media_item_id,
                    title=item.title.strip(),
                    year=item.year if item.year is not None else parsed.year,
                    relative_path=rel_path,
                    absolute_path=str(outcome.destination_path),
                    quality_id=parsed.quality_id,
                    custom_formats_json=json.dumps(list(item.custom_formats)),
                    release_group=parsed.release_group,
                    edition=parsed.edition,
                    release_title=src_path.name,
                    size_bytes=outcome.size_bytes,
                    transfer_mode=outcome.transfer_mode,
                    source_download_id=item.download_id,
                    extra_tokens_json=json.dumps(dict(item.extra_tokens)),
                    imported_at=now,
                    updated_at=now,
                )
                session.add(lib_row)
                await session.flush()
                evt = await self.record_history_event(
                    session,
                    media_type=media_type,
                    event_type="upgraded" if item_upgraded else "imported",
                    release_title=src_path.name,
                    media_item_id=item.media_item_id,
                    file_id=lib_row.file_id,
                    quality_id=parsed.quality_id,
                    custom_formats=item.custom_formats,
                    source_path=str(outcome.source_path),
                    destination_path=str(outcome.destination_path),
                    transfer_mode=outcome.transfer_mode,
                    details={
                        "manual_import": True,
                        "previous_quality_id": prev_quality,
                        "recycle_bin_path": (
                            str(outcome.recycle_bin_path)
                            if outcome.recycle_bin_path is not None
                            else None
                        ),
                    },
                )
                await session.commit()
                imported_dtos.append(_library_file_to_dto(lib_row))
                history_ids.append(evt.event_id)

            if item.download_id and self._download_service is not None:
                await self._download_service.mark_imported(item.download_id)

        return ImportResultDTO(
            status="upgraded" if any_upgrade else "imported",
            imported_files=imported_dtos,
            recycle_bin_paths=recycled_paths,
            warnings=warnings,
            history_event_ids=history_ids,
        )

    # --- Library Rename / Organize (FR-012) ---

    async def preview_library_rename(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        file_ids: Sequence[str] | None = None,
    ) -> list[LibraryRenamePreviewItemDTO]:
        naming = await self.get_naming_config(session, media_type)
        settings = await self.get_import_settings(session, media_type)
        root_dir = Path(settings.root_folder) if settings.root_folder.strip() else Path(".")

        stmt = select(TrackedLibraryFile).where(TrackedLibraryFile.media_type == media_type)
        if file_ids:
            stmt = stmt.where(TrackedLibraryFile.file_id.in_(list(file_ids)))
        stmt = stmt.order_by(TrackedLibraryFile.title.asc())
        rows = (await session.execute(stmt)).scalars().all()

        parser = self.get_parser(media_type)
        strategy = self.get_strategy(media_type)
        previews: list[LibraryRenamePreviewItemDTO] = []

        for row in rows:
            current_path = Path(row.absolute_path)
            parsed = parser.parse_release(row.release_title)
            parsed.quality_id = row.quality_id
            if row.edition is not None:
                parsed.edition = row.edition
            if row.release_group is not None:
                parsed.release_group = row.release_group

            cfs = [str(c) for c in json.loads(row.custom_formats_json or "[]")]
            extra = json.loads(row.extra_tokens_json or "{}")
            tokens = strategy.build_naming_tokens(
                parsed=parsed,
                title=row.title,
                year=row.year,
                custom_formats=cfs,
                extra_tokens=extra if isinstance(extra, dict) else {},
            )
            formatted = NamingTemplateEngine.format_relative_path(
                naming, tokens, extension=current_path.suffix
            )
            target_path = root_dir / formatted.relative_path
            previews.append(
                LibraryRenamePreviewItemDTO(
                    file_id=row.file_id,
                    title=row.title,
                    current_path=str(current_path),
                    target_path=str(target_path),
                    will_change=(str(current_path) != str(target_path)),
                )
            )
        return previews

    async def execute_library_rename(
        self,
        media_type: MediaType,
        *,
        file_ids: Sequence[str],
    ) -> LibraryRenameResultDTO:
        async with self._db.session() as session:
            settings = await self.get_import_settings(session, media_type)
            previews = await self.preview_library_rename(session, media_type, file_ids=file_ids)

        root_dir = Path(settings.root_folder) if settings.root_folder.strip() else Path(".")
        renamed_count = 0
        skipped_count = 0

        for item in previews:
            if not item.will_change:
                skipped_count += 1
                continue
            cur = Path(item.current_path)
            tgt = Path(item.target_path)
            await self._transfer.rename_library_file(
                current_path=cur,
                target_path=tgt,
                settings=settings,
                library_root=root_dir,
            )
            rel_str = (
                str(tgt.relative_to(root_dir)).replace("\\", "/")
                if root_dir in tgt.parents
                else tgt.name
            )
            media_item_for_hook: str | None = None
            async with self._db.session() as session:
                row = await session.get(TrackedLibraryFile, item.file_id)
                if row is not None:
                    media_item_for_hook = row.media_item_id
                    row.absolute_path = str(tgt)
                    row.relative_path = rel_str
                    row.updated_at = utcnow()
                    await self.record_history_event(
                        session,
                        media_type=media_type,
                        event_type="renamed",
                        release_title=row.release_title,
                        media_item_id=row.media_item_id,
                        file_id=row.file_id,
                        quality_id=row.quality_id,
                        source_path=str(cur),
                        destination_path=str(tgt),
                        details={"previous_path": str(cur)},
                    )
                    await session.commit()
            for rename_listener in self._post_rename_listeners.get(media_type, ()):
                await rename_listener(
                    PostRenamePayload(
                        media_type=media_type,
                        file_id=item.file_id,
                        media_item_id=media_item_for_hook,
                        previous_absolute_path=str(cur),
                        new_absolute_path=str(tgt),
                        new_relative_path=rel_str,
                    )
                )
            renamed_count += 1

        return LibraryRenameResultDTO(
            renamed_count=renamed_count,
            skipped_count=skipped_count,
            results=previews,
        )

    # --- Opt-In Recycle Bin Scheduled Cleanup (Clarification Q4) ---

    async def cleanup_recycle_bin(self, media_type: MediaType) -> int:
        async with self._db.session() as session:
            settings = await self.get_import_settings(session, media_type)
        if settings.recycle_bin_cleanup_days <= 0 or not settings.recycle_bin_path.strip():
            return 0
        removed = await asyncio.to_thread(
            _purge_old_recycle_files_sync,
            Path(settings.recycle_bin_path.strip()),
            settings.recycle_bin_cleanup_days,
        )
        if removed > 0:
            logger.info(
                "recycle_bin_purged",
                media_type=media_type,
                removed_files=removed,
                cleanup_days=settings.recycle_bin_cleanup_days,
            )
        return removed
