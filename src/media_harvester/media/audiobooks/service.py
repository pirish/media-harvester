"""Audiobooks domain orchestration service (`007-media-audiobooks`).

Coordinates:
- US1: Zero-key Audnexus/Audible/OpenLibrary metadata lookup & caching, internal cover
  artwork cache under `<data_dir>/media_cover/audiobooks/`, Author -> Audiobook -> Edition
  CRUD, and selectable monitor modes (`selected_book`, `all_books`, `future_releases`, `none`).
- US2: Automatic/RSS/Interactive Search (`cat 3030`), Grab Delegation (`harvester-audiobooks`),
  failed-download fallback search, cohesive single-file & multi-file atomic import with
  read-only duration/chapter validation (`±15%` default), Manual Import `Override Duration
  Mismatch` (+ optional Edition switch) with History audit trail, and atomic stage-and-recycle-all
  upgrade replacement (zero hybrid leftovers, zero sidecars, zero tag mutations).
- US3: Multiple Audiobooks Root Folders (live free space, in-use delete protection), isolated
  AudiobooksPreferences, live single/multi-file/author naming preview, 2-step read-only Library
  Import Scanner & Commit (zero disk mutations), and atomic Organize/Rename preview & apply.
- US4: Series continuity & listening hours owned, Calendar JSON & `.ics`, Wanted Missing &
  Cutoff Unmet + batch search, atomic Bulk Edit / Bulk Delete, and metadata refresh & disk sync.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import TrackedDownload, TrackedLibraryFile
from media_harvester.core.decisions.models import DecisionContext
from media_harvester.core.decisions.service import DecisionProfileService
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.events import EventBus
from media_harvester.core.importing.models import (
    ImportBlockedError,
    ImportResultDTO,
    ImportSettingsDTO,
    ManualImportRequiredError,
    NamingConfigDTO,
    TransferMode,
)
from media_harvester.core.importing.naming import NamingTemplateEngine, sanitize_segment
from media_harvester.core.importing.service import ImportPipelineService
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    PluginContext,
    ReleaseCandidate,
    SearchQuery,
)
from media_harvester.core.plugins.guard import PluginExecutionGuard
from media_harvester.core.plugins.service import PluginInstanceService
from media_harvester.media.audiobooks.audioinfo import (
    AudioInspector,
    AudioProbeError,
    AudioSetProbe,
)
from media_harvester.media.audiobooks.calendar import build_audiobooks_ical
from media_harvester.media.audiobooks.db_models import (
    Audiobook,
    AudiobookAsset,
    AudiobookAuthor,
    AudiobookEdition,
    AudiobooksMetadataCache,
    AudiobooksPreferences,
    AudiobooksRootFolder,
)
from media_harvester.media.audiobooks.health import AudiobooksHealthCheck
from media_harvester.media.audiobooks.metadata_provider import (
    AudnexusConfig,
    AudnexusMetadataProviderPlugin,
    parse_release_date,
)
from media_harvester.media.audiobooks.ordering import (
    natural_sort_audio_paths,
    widen_part_number_template,
)
from media_harvester.media.audiobooks.parser import AudiobooksMediaParser
from media_harvester.media.audiobooks.scanner import AudiobooksLibraryScanner
from media_harvester.media.audiobooks.schemas import (
    AudiobookAssetDTO,
    AudiobookAuthorCreateRequest,
    AudiobookAuthorDetail,
    AudiobookAuthorSummary,
    AudiobookAuthorUpdateRequest,
    AudiobookAutoSearchResult,
    AudiobookBulkActionResponse,
    AudiobookBulkDeleteRequest,
    AudiobookBulkEditRequest,
    AudiobookCalendarEvent,
    AudiobookCreateRequest,
    AudiobookDetail,
    AudiobookEditionDTO,
    AudiobookGrabRequest,
    AudiobookInteractiveSearchResponse,
    AudiobookLibraryCommitRequest,
    AudiobookLibraryCommitResponse,
    AudiobookLibraryScanItem,
    AudiobookLibraryScanResponse,
    AudiobookLookupItem,
    AudiobookManifestFileDTO,
    AudiobookManualImportRequest,
    AudiobookManualImportResponse,
    AudiobookRenameApplyResponse,
    AudiobookRenamePreviewItem,
    AudiobookSeriesSummary,
    AudiobooksNamingPreviewRequest,
    AudiobooksNamingPreviewResponse,
    AudiobooksPreferencesResponse,
    AudiobooksPreferencesUpdateRequest,
    AudiobooksRootFolderCreateRequest,
    AudiobooksRootFolderResponse,
    AudiobookStatus,
    AudiobookSummary,
    AudiobookUpdateRequest,
    AudiobookWantedBatchSearchRequest,
    AudiobookWantedBatchSearchResponse,
    AuthorMonitorPolicy,
    MetadataSource,
    MonitorMode,
)
from media_harvester.media.audiobooks.strategy import AudiobooksImportStrategy

logger = structlog.get_logger(__name__)

_LEADING_ARTICLE_RE = re.compile(r"^(?:the|an|a)\s+", re.IGNORECASE)
_NUM_POS_RE = re.compile(r"(\d+(?:\.\d+)?)")


class AudiobookAlreadyExistsError(ValueError):
    """Raised when adding an audiobook or author that is already tracked."""


class AudiobookNotFoundError(KeyError):
    """Raised when an audiobook, author, edition, or root folder is not found."""


class RootFolderInUseError(ValueError):
    """Raised when deleting an Audiobooks root folder still referenced by records."""


class MetadataProviderUnavailableError(RuntimeError):
    """Raised when Audnexus/Audible/OpenLibrary metadata lookup fails completely."""


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _sort_title(title: str) -> str:
    return _LEADING_ARTICLE_RE.sub("", title.strip()).casefold()


def _sort_author_name(name: str) -> str:
    parts = name.strip().split()
    if len(parts) >= 2:
        return f"{parts[-1]}, {' '.join(parts[:-1])}".casefold()
    return name.strip().casefold()


def _parse_series_num(raw: str | None) -> float | None:
    if not raw:
        return None
    m = _NUM_POS_RE.search(raw.strip())
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _compute_status(
    *,
    has_asset: bool,
    is_upgraded: bool,
    release_date: date | None,
) -> AudiobookStatus:
    if has_asset:
        return "upgraded" if is_upgraded else "downloaded"
    if release_date is not None and release_date > date.today():
        return "upcoming"
    return "missing"


def _resolve_path_sync(raw: str) -> str:
    return str(Path(raw.strip()).expanduser().resolve())


def _root_folder_stats_sync(path_str: str) -> tuple[bool, int | None, int | None]:
    p = Path(path_str)
    if not p.exists() or not p.is_dir():
        return False, None, None
    try:
        usage = shutil.disk_usage(p)
        return True, int(usage.free), int(usage.total)
    except OSError:
        return True, None, None


def _walk_download_files_sync(root: Path) -> list[tuple[Path, int]]:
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


def _delete_or_recycle_files_sync(
    file_paths: Sequence[Path],
    *,
    root_folder: Path | None,
    recycle_bin_path: str,
) -> list[str]:
    """Safely remove or recycle an entire audiobook file set atomically (Principle VI)."""
    recycled: list[str] = []
    recycle_root = Path(recycle_bin_path.strip()) if recycle_bin_path.strip() else None
    parent_dirs: set[Path] = set()

    for fpath in file_paths:
        if not fpath.exists():
            continue
        parent_dirs.add(fpath.parent)
        if recycle_root is not None:
            if root_folder is not None:
                try:
                    rel = fpath.relative_to(root_folder)
                except ValueError:
                    rel = Path(fpath.name)
            else:
                rel = Path(fpath.name)
            dest = recycle_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                dest = dest.with_name(f"{dest.stem}.{uuid.uuid4().hex[:8]}{dest.suffix}")
            shutil.move(str(fpath), str(dest))
            recycled.append(str(dest))
        else:
            fpath.unlink(missing_ok=True)

    # Prune now-empty parent directories up to (but never including) root_folder
    for pdir in sorted(parent_dirs, key=lambda d: len(d.parts), reverse=True):
        cur = pdir
        while cur.exists() and cur.is_dir():
            if root_folder is not None and cur.resolve() == root_folder.resolve():
                break
            try:
                if any(cur.iterdir()):
                    break
                cur.rmdir()
            except OSError:
                break
            cur = cur.parent
    return recycled


def _move_file_set_sync(
    moves: Sequence[tuple[Path, Path]],
    *,
    prune_root: Path | None = None,
) -> int:
    """Move a set of files safely, pruning vacated directories."""
    changed = 0
    old_dirs: set[Path] = set()
    # Stage via temp names first to prevent case-only or overlapping-name collisions
    temp_pairs: list[tuple[Path, Path]] = []
    for src, dst in moves:
        if not src.exists():
            continue
        if src.resolve() == dst.resolve():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(f".harvester-rename-{uuid.uuid4().hex[:8]}{dst.suffix}")
        shutil.move(str(src), str(tmp))
        temp_pairs.append((tmp, dst))
        old_dirs.add(src.parent)
        changed += 1

    for tmp, dst in temp_pairs:
        shutil.move(str(tmp), str(dst))

    for pdir in sorted(old_dirs, key=lambda d: len(d.parts), reverse=True):
        cur = pdir
        while cur.exists() and cur.is_dir():
            if prune_root is not None and cur.resolve() == prune_root.resolve():
                break
            try:
                if any(cur.iterdir()):
                    break
                cur.rmdir()
            except OSError:
                break
            cur = cur.parent
    return changed


def _infer_quality_from_probe(probe: AudioSetProbe) -> tuple[str, str]:
    fmt = probe.format.upper()
    br = probe.avg_bitrate_kbps
    if fmt == "FLAC":
        return ("flac_audiobook", "FLAC-Lossless")
    if fmt == "M4B":
        if probe.has_chapters:
            return ("m4b_chaptered", "M4B-Chaptered")
        return ("m4b_hq", "M4B")
    if fmt == "OPUS":
        return ("opus", "OPUS")
    if fmt in ("M4A", "AAC"):
        return ("aac_m4a", "AAC-M4A")
    if fmt == "OGG":
        return ("ogg_vorbis", "OGG-Vorbis")
    if br >= 256:
        return ("mp3_320", "MP3-320")
    if br >= 160:
        return ("mp3_192", "MP3-192")
    if br >= 96:
        return ("mp3_128", "MP3-128")
    return ("mp3_64", "MP3-64")


class AudiobooksArtworkCache:
    """Caches audiobook covers strictly under <data_dir>/media_cover/audiobooks/."""

    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir / "media_cover" / "audiobooks"

    def resolve_cached_path(self, rel_name: str | None) -> Path | None:
        if not rel_name:
            return None
        candidate = (self._dir / Path(rel_name).name).resolve()
        try:
            candidate.relative_to(self._dir.resolve())
        except ValueError:
            return None
        return candidate if candidate.exists() and candidate.is_file() else None

    async def cache_image(
        self,
        url: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> str | None:
        if not url or not url.strip().startswith(("http://", "https://")):
            return None
        clean_url = url.strip()
        digest = hashlib.sha256(clean_url.encode("utf-8")).hexdigest()[:24]
        ext = ".jpg"
        low = clean_url.lower().split("?", 1)[0]
        for candidate_ext in (".png", ".webp", ".jpeg", ".jpg"):
            if low.endswith(candidate_ext):
                ext = ".jpg" if candidate_ext == ".jpeg" else candidate_ext
                break
        filename = f"{digest}{ext}"
        target = self._dir / filename
        if await asyncio.to_thread(target.exists):
            return filename
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
                resp = await client.get(clean_url)
                if resp.status_code != 200 or not resp.content:
                    return None
                data = resp.content[: 8 * 1024 * 1024]

            def _write_sync() -> None:
                self._dir.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

            await asyncio.to_thread(_write_sync)
            return filename
        except Exception as exc:
            logger.debug("audiobooks_artwork_cache_failed", url=clean_url, error=str(exc))
            return None


class AudiobooksService:
    """Full vertical-slice service for `media_type="audiobooks"`."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        plugin_service: PluginInstanceService,
        plugin_guard: PluginExecutionGuard,
        indexer_service: IndexerOrchestrationService,
        download_service: DownloadOrchestrationService,
        decision_service: DecisionProfileService,
        import_service: ImportPipelineService,
        event_bus: EventBus,
        parser: AudiobooksMediaParser | None = None,
        strategy: AudiobooksImportStrategy | None = None,
        inspector: AudioInspector | None = None,
        scanner: AudiobooksLibraryScanner | None = None,
        health_check: AudiobooksHealthCheck | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._plugin_service = plugin_service
        self._plugin_guard = plugin_guard
        self._indexer_service = indexer_service
        self._download_service = download_service
        self._decision_service = decision_service
        self._import_service = import_service
        self._event_bus = event_bus
        self.parser = parser or AudiobooksMediaParser()
        self.strategy = strategy or AudiobooksImportStrategy()
        self.inspector = inspector or AudioInspector()
        self.scanner = scanner or AudiobooksLibraryScanner(self.inspector)
        self._health_check = health_check
        self.artwork_cache = AudiobooksArtworkCache(config.data_dir)

    # --- Preferences & Root Folders (US3) ---

    async def _ensure_preferences(self, session: AsyncSession) -> AudiobooksPreferences:
        row = await session.get(AudiobooksPreferences, "default")
        if row is None:
            row = AudiobooksPreferences(id="default", updated_at=utcnow())
            session.add(row)
            await session.flush()
        return row

    async def get_preferences(self, session: AsyncSession) -> AudiobooksPreferencesResponse:
        row = await self._ensure_preferences(session)
        await session.commit()
        return AudiobooksPreferencesResponse(
            duration_tolerance_percent=row.duration_tolerance_percent,
            multi_file_format=row.multi_file_format,
            author_folder_format=row.author_folder_format,
            default_monitor_mode=cast(MonitorMode, row.default_monitor_mode),
            prefer_unabridged=row.prefer_unabridged,
        )

    async def update_preferences(
        self,
        session: AsyncSession,
        req: AudiobooksPreferencesUpdateRequest,
    ) -> AudiobooksPreferencesResponse:
        row = await self._ensure_preferences(session)
        if req.duration_tolerance_percent is not None:
            row.duration_tolerance_percent = req.duration_tolerance_percent
        if req.multi_file_format is not None:
            row.multi_file_format = req.multi_file_format.strip()
        if req.author_folder_format is not None:
            row.author_folder_format = req.author_folder_format.strip()
        if req.default_monitor_mode is not None:
            row.default_monitor_mode = req.default_monitor_mode
        if req.prefer_unabridged is not None:
            row.prefer_unabridged = req.prefer_unabridged
        row.updated_at = utcnow()
        await session.commit()
        return AudiobooksPreferencesResponse(
            duration_tolerance_percent=row.duration_tolerance_percent,
            multi_file_format=row.multi_file_format,
            author_folder_format=row.author_folder_format,
            default_monitor_mode=cast(MonitorMode, row.default_monitor_mode),
            prefer_unabridged=row.prefer_unabridged,
        )

    async def preview_naming(
        self,
        session: AsyncSession,
        req: AudiobooksNamingPreviewRequest,
    ) -> AudiobooksNamingPreviewResponse:
        naming = await self._import_service.get_naming_config(session, "audiobooks")
        prefs = await self.get_preferences(session)
        folder_fmt = req.folder_format or naming.folder_format
        file_fmt = req.file_format or naming.file_format
        multi_fmt = req.multi_file_format or prefs.multi_file_format
        author_fmt = req.author_folder_format or prefs.author_folder_format

        sample_parsed = self.parser.parse_release(
            "Brandon Sanderson - The Way of Kings (2010) [M4B] [Chaptered] [Unabridged]"
        )
        base_extra: dict[str, Any] = {
            "Author Name": "Brandon Sanderson",
            "Series": "The Stormlight Archive" if req.include_series else "",
            "Series Position": "1" if req.include_series else "",
            "Narrator": "Michael Kramer, Kate Reading",
            "ASIN": "B003ZWFO7E",
            "Format": "M4B",
        }
        base_tokens = self.strategy.build_naming_tokens(
            parsed=sample_parsed,
            title="The Way of Kings",
            year=2010,
            extra_tokens=base_extra,
        )
        author_cfg = NamingConfigDTO(
            media_type="audiobooks",
            rename_enabled=True,
            replace_illegal_characters=naming.replace_illegal_characters,
            colon_replacement=naming.colon_replacement,
            folder_format=author_fmt,
            file_format="placeholder",
            updated_at=naming.updated_at,
        )
        author_folder = NamingTemplateEngine.format_relative_path(
            author_cfg, base_tokens, extension=".m4b"
        ).folder_name

        single_cfg = NamingConfigDTO(
            media_type="audiobooks",
            rename_enabled=True,
            replace_illegal_characters=naming.replace_illegal_characters,
            colon_replacement=naming.colon_replacement,
            folder_format=folder_fmt,
            file_format=file_fmt,
            updated_at=naming.updated_at,
        )
        single_res = NamingTemplateEngine.format_relative_path(
            single_cfg, base_tokens, extension=".m4b"
        )

        widened_multi = widen_part_number_template(multi_fmt, req.part_count)
        multi_cfg = NamingConfigDTO(
            media_type="audiobooks",
            rename_enabled=True,
            replace_illegal_characters=naming.replace_illegal_characters,
            colon_replacement=naming.colon_replacement,
            folder_format=folder_fmt,
            file_format=widened_multi,
            updated_at=naming.updated_at,
        )
        sample_indices = (
            [1, 2, req.part_count] if req.part_count > 2 else list(range(1, req.part_count + 1))
        )
        multi_samples: list[str] = []
        for idx in sample_indices:
            toks = dict(base_tokens)
            toks["PartNumber"] = idx
            toks["Format"] = "MP3"
            multi_samples.append(
                NamingTemplateEngine.format_relative_path(
                    multi_cfg, toks, extension=".mp3"
                ).relative_path
            )

        return AudiobooksNamingPreviewResponse(
            author_folder=author_folder,
            book_folder=single_res.folder_name,
            single_file_path=single_res.relative_path,
            multi_file_sample_paths=multi_samples,
        )

    async def list_root_folders(
        self,
        session: AsyncSession,
    ) -> list[AudiobooksRootFolderResponse]:
        rows = (
            (
                await session.execute(
                    select(AudiobooksRootFolder).order_by(
                        AudiobooksRootFolder.is_default.desc(), AudiobooksRootFolder.path.asc()
                    )
                )
            )
            .scalars()
            .all()
        )
        out: list[AudiobooksRootFolderResponse] = []
        for row in rows:
            accessible, free_b, total_b = await asyncio.to_thread(_root_folder_stats_sync, row.path)
            out.append(
                AudiobooksRootFolderResponse(
                    id=row.id,
                    path=row.path,
                    label=row.label,
                    is_default=row.is_default,
                    accessible=accessible,
                    free_space_bytes=free_b,
                    total_space_bytes=total_b,
                )
            )
        return out

    async def create_root_folder(
        self,
        session: AsyncSession,
        req: AudiobooksRootFolderCreateRequest,
    ) -> AudiobooksRootFolderResponse:
        norm_path = await asyncio.to_thread(_resolve_path_sync, req.path)
        existing = (
            await session.execute(
                select(AudiobooksRootFolder).where(AudiobooksRootFolder.path == norm_path)
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise AudiobookAlreadyExistsError(
                f"Audiobooks root folder '{norm_path}' already exists."
            )
        all_existing = (await session.execute(select(AudiobooksRootFolder))).scalars().all()
        make_default = req.is_default or len(all_existing) == 0
        if make_default:
            for other in all_existing:
                other.is_default = False
        now = utcnow()
        row = AudiobooksRootFolder(
            path=norm_path,
            label=req.label.strip(),
            is_default=make_default,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()
        accessible, free_b, total_b = await asyncio.to_thread(_root_folder_stats_sync, row.path)
        return AudiobooksRootFolderResponse(
            id=row.id,
            path=row.path,
            label=row.label,
            is_default=row.is_default,
            accessible=accessible,
            free_space_bytes=free_b,
            total_space_bytes=total_b,
        )

    async def delete_root_folder(self, session: AsyncSession, root_folder_id: str) -> None:
        row = await session.get(AudiobooksRootFolder, root_folder_id)
        if row is None:
            raise AudiobookNotFoundError(f"Audiobooks root folder '{root_folder_id}' not found.")
        in_books = (
            await session.execute(
                select(Audiobook.id).where(Audiobook.root_folder_id == root_folder_id).limit(1)
            )
        ).scalar_one_or_none()
        in_authors = (
            await session.execute(
                select(AudiobookAuthor.id)
                .where(AudiobookAuthor.root_folder_id == root_folder_id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if in_books is not None or in_authors is not None:
            raise RootFolderInUseError(
                "Root folder is still assigned to tracked authors or audiobooks."
            )
        await session.delete(row)
        await session.commit()

    async def _resolve_effective_root_folder(
        self,
        session: AsyncSession,
        root_folder_id: str | None,
    ) -> tuple[str | None, Path | None]:
        if root_folder_id:
            rf = await session.get(AudiobooksRootFolder, root_folder_id)
            if rf is not None:
                return rf.id, Path(rf.path)
        default_rf = (
            await session.execute(
                select(AudiobooksRootFolder)
                .order_by(
                    AudiobooksRootFolder.is_default.desc(), AudiobooksRootFolder.created_at.asc()
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if default_rf is not None:
            return default_rf.id, Path(default_rf.path)
        settings = await self._import_service.get_import_settings(session, "audiobooks")
        if settings.root_folder.strip():
            return None, Path(settings.root_folder.strip())
        return None, None

    # --- Metadata Provider Resolution & TTL Cache (US1, Q5) ---

    async def _resolve_metadata_plugin(
        self,
        session: AsyncSession,
    ) -> tuple[str | None, AudnexusMetadataProviderPlugin, AudnexusConfig]:
        resolved = await self._plugin_service.resolve_instances(
            session,
            category="metadata",
            media_type="audiobooks",
            include_open_circuits=False,
        )
        for item in resolved:
            if item.dto.plugin_id == "builtin.metadata.audnexus":
                plugin_obj = item.plugin_cls()
                if isinstance(plugin_obj, AudnexusMetadataProviderPlugin):
                    return (
                        item.dto.instance_id,
                        plugin_obj,
                        cast(AudnexusConfig, item.validated_config),
                    )
        # Zero-key default plugin instance works out-of-the-box without mandatory config
        return None, AudnexusMetadataProviderPlugin(), AudnexusConfig()

    async def _cache_get(self, session: AsyncSession, cache_key: str) -> Any | None:
        row = await session.get(AudiobooksMetadataCache, cache_key)
        if row is None:
            return None
        if _ensure_utc(row.expires_at) <= utcnow():
            return None
        try:
            return json.loads(row.payload_json)
        except json.JSONDecodeError:
            return None

    async def _cache_put(
        self,
        session: AsyncSession,
        cache_key: str,
        provider: str,
        payload: Any,
        *,
        ttl_hours: int = 24,
    ) -> None:
        now = utcnow()
        exp = now + timedelta(hours=max(1, ttl_hours))
        existing = await session.get(AudiobooksMetadataCache, cache_key)
        serialized = json.dumps(payload)
        if existing is not None:
            existing.provider = provider
            existing.payload_json = serialized
            existing.expires_at = exp
        else:
            session.add(
                AudiobooksMetadataCache(
                    cache_key=cache_key,
                    provider=provider,
                    payload_json=serialized,
                    expires_at=exp,
                    created_at=now,
                )
            )
        await session.commit()

    async def _run_provider_op(
        self,
        instance_id: str | None,
        plugin: AudnexusMetadataProviderPlugin,
        op: Any,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> Any:
        async with httpx.AsyncClient(
            timeout=self._config.plugin_default_timeout_seconds,
            transport=transport,
        ) as client:
            ctx = PluginContext(
                instance_id=instance_id or "builtin.metadata.audnexus.default",
                plugin_id=plugin.metadata.plugin_id,
                http_client=client,
                logger=logger,
            )
            if instance_id is not None:
                return await self._plugin_guard.execute(
                    instance_id=instance_id,
                    operation=lambda: op(ctx),
                    media_type="audiobooks",
                )
            return await op(ctx)

    async def lookup(
        self,
        session: AsyncSession,
        query: str,
        *,
        kind: Literal["audiobook", "author"] = "audiobook",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[AudiobookLookupItem]:
        cleaned = query.strip()
        if not cleaned:
            return []

        instance_id, plugin, cfg = await self._resolve_metadata_plugin(session)
        cache_key = f"lookup:{kind}:{cfg.audible_region}:{cleaned.casefold()}"
        cached = await self._cache_get(session, cache_key)

        raw_items: list[dict[str, Any]]
        if isinstance(cached, list):
            raw_items = cached
        else:
            try:
                if kind == "author":
                    raw_items = await self._run_provider_op(
                        instance_id,
                        plugin,
                        lambda ctx: plugin.search_authors(cfg, ctx, cleaned),
                        transport=transport,
                    )
                    provider_name = (
                        str(raw_items[0].get("source", "audnexus")) if raw_items else "audnexus"
                    )
                else:
                    results = await self._run_provider_op(
                        instance_id,
                        plugin,
                        lambda ctx: plugin.search(cfg, ctx, cleaned, "audiobooks"),
                        transport=transport,
                    )
                    raw_items = [dict(r.extra) for r in results]
                    provider_name = (
                        str(raw_items[0].get("source", "audnexus")) if raw_items else "audnexus"
                    )
                    if self._health_check is not None:
                        if any(item.get("fallback_used") for item in raw_items):
                            self._health_check.last_metadata_fallback_warning = (
                                "Audnexus/Audible search fell back to OpenLibrary."
                            )
                        elif raw_items:
                            self._health_check.last_metadata_fallback_warning = None
            except Exception as exc:
                raise MetadataProviderUnavailableError(
                    f"Audiobooks metadata lookup failed: {redact_string(str(exc))}"
                ) from exc

            if raw_items:
                await self._cache_put(
                    session, cache_key, provider_name, raw_items, ttl_hours=cfg.cache_ttl_hours
                )

        # Cross-check against existing library items
        existing_asins = {
            row[0].upper(): row[1]
            for row in (
                await session.execute(
                    select(AudiobookEdition.asin, AudiobookEdition.audiobook_id).where(
                        AudiobookEdition.asin.is_not(None)
                    )
                )
            ).all()
            if row[0]
        }
        existing_authors = {
            row[0].casefold(): row[1]
            for row in (
                await session.execute(select(AudiobookAuthor.name, AudiobookAuthor.id))
            ).all()
        }

        out: list[AudiobookLookupItem] = []
        for entry in raw_items:
            if kind == "author":
                name = str(entry.get("name") or "").strip()
                if not name:
                    continue
                existing_id = existing_authors.get(name.casefold())
                out.append(
                    AudiobookLookupItem(
                        external_id=str(entry.get("external_id") or name),
                        asin=entry.get("asin"),
                        openlibrary_key=entry.get("openlibrary_key"),
                        source=cast(MetadataSource, entry.get("source") or "audnexus"),
                        kind="author",
                        title=name,
                        authors=[name],
                        narrators=[],
                        overview=str(entry.get("overview") or ""),
                        cover_url=entry.get("image_url"),
                        in_library=existing_id is not None,
                        existing_id=existing_id,
                    )
                )
            else:
                asin = entry.get("asin")
                rel_date, rel_year = parse_release_date(entry.get("release_date"))
                if rel_year is None and isinstance(entry.get("release_year"), int):
                    rel_year = entry["release_year"]
                existing_id = existing_asins.get(str(asin).upper()) if asin else None
                out.append(
                    AudiobookLookupItem(
                        external_id=str(entry.get("external_id") or asin or entry.get("title")),
                        asin=asin,
                        isbn=entry.get("isbn"),
                        openlibrary_key=entry.get("openlibrary_key"),
                        source=cast(MetadataSource, entry.get("source") or "audnexus"),
                        kind="audiobook",
                        title=str(entry.get("title") or "Unknown Audiobook"),
                        subtitle=str(entry.get("subtitle") or ""),
                        authors=list(entry.get("authors") or ["Unknown Author"]),
                        narrators=list(entry.get("narrators") or []),
                        series_name=entry.get("series_name"),
                        series_position=entry.get("series_position"),
                        release_date=rel_date,
                        release_year=rel_year,
                        duration_minutes=entry.get("duration_minutes"),
                        is_abridged=bool(entry.get("is_abridged", False)),
                        language=str(entry.get("language") or "English"),
                        publisher=str(entry.get("publisher") or ""),
                        overview=str(entry.get("overview") or ""),
                        cover_url=entry.get("cover_url"),
                        in_library=existing_id is not None,
                        existing_id=existing_id,
                    )
                )
        return out

    # --- DTO Serialization Helpers ---

    def _edition_to_dto(self, row: AudiobookEdition) -> AudiobookEditionDTO:
        narrators = json.loads(row.narrators_json or "[]")
        return AudiobookEditionDTO(
            id=row.id,
            audiobook_id=row.audiobook_id,
            asin=row.asin,
            isbn=row.isbn,
            openlibrary_key=row.openlibrary_key,
            title=row.title,
            narrators=[str(n) for n in narrators] if isinstance(narrators, list) else [],
            duration_minutes=row.duration_minutes,
            is_abridged=row.is_abridged,
            language=row.language,
            publisher=row.publisher,
            release_date=row.release_date,
            cover_url=row.cover_url,
        )

    def _asset_to_dto(self, row: AudiobookAsset) -> AudiobookAssetDTO:
        raw_files = json.loads(row.files_manifest_json or "[]")
        files: list[AudiobookManifestFileDTO] = []
        if isinstance(raw_files, list):
            for entry in raw_files:
                if isinstance(entry, dict):
                    files.append(AudiobookManifestFileDTO.model_validate(entry))
        return AudiobookAssetDTO(
            id=row.id,
            audiobook_id=row.audiobook_id,
            edition_id=row.edition_id,
            folder_path=row.folder_path,
            relative_folder_path=row.relative_folder_path,
            format=row.format,
            codec=row.codec,
            total_size_bytes=row.total_size_bytes,
            total_duration_seconds=row.total_duration_seconds,
            avg_bitrate_kbps=row.avg_bitrate_kbps,
            file_count=row.file_count,
            has_chapters=row.has_chapters,
            chapter_count=row.chapter_count,
            quality_id=row.quality_id,
            quality_title=row.quality_title,
            release_group=row.release_group,
            release_title=row.release_title,
            custom_format_score=row.custom_format_score,
            duration_mismatch_overridden=row.duration_mismatch_overridden,
            files=files,
            imported_at=_ensure_utc(row.imported_at),
        )

    def _build_cover_endpoint(self, book: Audiobook) -> str | None:
        if book.cover_cache_path:
            return f"/api/v1/audiobooks/artwork/cover/{book.id}"
        return book.cover_url

    def _build_author_image_endpoint(self, author: AudiobookAuthor) -> str | None:
        if author.image_cache_path:
            return f"/api/v1/audiobooks/artwork/author/{author.id}"
        return author.image_url

    def _book_to_summary(
        self,
        book: Audiobook,
        author: AudiobookAuthor,
        selected_edition: AudiobookEdition | None,
        asset: AudiobookAsset | None,
    ) -> AudiobookSummary:
        narrators = (
            [str(n) for n in json.loads(selected_edition.narrators_json or "[]")]
            if selected_edition is not None
            else []
        )
        return AudiobookSummary(
            id=book.id,
            author_id=book.author_id,
            author_name=author.name,
            title=book.title,
            sort_title=book.sort_title,
            series_name=book.series_name,
            series_position=book.series_position,
            release_date=book.release_date,
            release_year=book.release_year,
            status=cast(AudiobookStatus, book.status),
            monitored=book.monitored,
            selected_edition_id=book.selected_edition_id,
            asin=selected_edition.asin if selected_edition is not None else None,
            narrators=narrators,
            duration_minutes=(
                selected_edition.duration_minutes if selected_edition is not None else None
            ),
            is_abridged=(selected_edition.is_abridged if selected_edition is not None else False),
            cover_url=self._build_cover_endpoint(book),
            quality_profile_id=book.quality_profile_id,
            root_folder_id=book.root_folder_id,
            folder_path=book.folder_path,
            tags=[str(t) for t in json.loads(book.tags_json or "[]")],
            has_asset=asset is not None,
            asset_format=asset.format if asset is not None else None,
            asset_file_count=asset.file_count if asset is not None else None,
            asset_has_chapters=asset.has_chapters if asset is not None else None,
            asset_quality_title=asset.quality_title if asset is not None else None,
            asset_total_size_bytes=asset.total_size_bytes if asset is not None else 0,
            asset_total_duration_seconds=(
                asset.total_duration_seconds if asset is not None else 0.0
            ),
            added_at=_ensure_utc(book.added_at),
        )

    async def _load_book_detail(
        self,
        session: AsyncSession,
        audiobook_id: str,
    ) -> AudiobookDetail:
        book = await session.get(Audiobook, audiobook_id)
        if book is None:
            raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
        author = await session.get(AudiobookAuthor, book.author_id)
        assert author is not None
        editions = (
            (
                await session.execute(
                    select(AudiobookEdition)
                    .where(AudiobookEdition.audiobook_id == book.id)
                    .order_by(AudiobookEdition.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        selected = next((e for e in editions if e.id == book.selected_edition_id), None)
        if selected is None and editions:
            selected = editions[0]
        asset = (
            await session.execute(
                select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
            )
        ).scalar_one_or_none()
        summary = self._book_to_summary(book, author, selected, asset)
        return AudiobookDetail(
            **summary.model_dump(),
            subtitle=book.subtitle,
            overview=book.overview,
            genres=[str(g) for g in json.loads(book.genres_json or "[]")],
            editions=[self._edition_to_dto(e) for e in editions],
            asset=self._asset_to_dto(asset) if asset is not None else None,
        )

    async def _compute_book_folder_path(
        self,
        session: AsyncSession,
        *,
        author_name: str,
        title: str,
        series_name: str | None,
        series_position: str | None,
        release_year: int | None,
        narrator: str | None,
        asin: str | None,
        root_folder_id: str | None,
    ) -> str:
        _, root_path = await self._resolve_effective_root_folder(session, root_folder_id)
        naming = await self._import_service.get_naming_config(session, "audiobooks")
        parsed = self.parser.parse_release(title)
        tokens = self.strategy.build_naming_tokens(
            parsed=parsed,
            title=title,
            year=release_year,
            extra_tokens={
                "Author Name": author_name,
                "Series": series_name or "",
                "Series Position": series_position or "",
                "Narrator": narrator or "",
                "ASIN": asin or "",
                "Format": "M4B",
            },
        )
        formatted = NamingTemplateEngine.format_relative_path(naming, tokens, extension=".m4b")
        if root_path is not None:
            return str(root_path / formatted.folder_name)
        return formatted.folder_name

    async def _get_or_create_author(
        self,
        session: AsyncSession,
        *,
        name: str,
        external_ids: dict[str, str] | None = None,
        overview: str = "",
        image_url: str | None = None,
        monitored: bool = False,
        monitor_new_books: AuthorMonitorPolicy = "none",
        quality_profile_id: str | None = None,
        root_folder_id: str | None = None,
        tags: Sequence[str] = (),
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookAuthor:
        cleaned_name = name.strip() or "Unknown Author"
        existing = (
            await session.execute(
                select(AudiobookAuthor).where(AudiobookAuthor.name.ilike(cleaned_name)).limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            if monitor_new_books != "none" and existing.monitor_new_books == "none":
                existing.monitor_new_books = monitor_new_books
                existing.monitored = True
            return existing

        rf_id, rf_path = await self._resolve_effective_root_folder(session, root_folder_id)
        folder_seg = sanitize_segment(cleaned_name)
        folder_path = str(rf_path / folder_seg) if rf_path is not None else folder_seg
        cached_img = await self.artwork_cache.cache_image(image_url, transport=transport)
        now = utcnow()
        author = AudiobookAuthor(
            external_ids_json=json.dumps(external_ids or {}),
            name=cleaned_name,
            sort_name=_sort_author_name(cleaned_name),
            overview=overview,
            image_url=image_url,
            image_cache_path=cached_img,
            monitored=monitored,
            monitor_new_books=monitor_new_books,
            quality_profile_id=quality_profile_id,
            root_folder_id=rf_id,
            folder_path=folder_path,
            tags_json=json.dumps(sorted({t.strip() for t in tags if t.strip()})),
            added_at=now,
            updated_at=now,
        )
        session.add(author)
        await session.flush()
        return author

    # --- Authors CRUD (US1) ---

    async def list_authors(
        self,
        session: AsyncSession,
        *,
        search: str | None = None,
        monitored: bool | None = None,
        tag: str | None = None,
    ) -> list[AudiobookAuthorSummary]:
        stmt = select(AudiobookAuthor).order_by(AudiobookAuthor.sort_name.asc())
        if monitored is not None:
            stmt = stmt.where(AudiobookAuthor.monitored.is_(monitored))
        authors = (await session.execute(stmt)).scalars().all()
        books = (await session.execute(select(Audiobook))).scalars().all()
        assets = {
            a.audiobook_id: a
            for a in (await session.execute(select(AudiobookAsset))).scalars().all()
        }
        books_by_author: dict[str, list[Audiobook]] = {}
        for b in books:
            books_by_author.setdefault(b.author_id, []).append(b)

        out: list[AudiobookAuthorSummary] = []
        for author in authors:
            if search and search.strip().lower() not in author.name.lower():
                continue
            tags_list = [str(t) for t in json.loads(author.tags_json or "[]")]
            if tag and tag.strip().lower() not in {t.lower() for t in tags_list}:
                continue
            a_books = books_by_author.get(author.id, [])
            dl_count = sum(1 for b in a_books if b.id in assets)
            miss_count = sum(1 for b in a_books if b.id not in assets and b.status == "missing")
            tot_dur = sum(assets[b.id].total_duration_seconds for b in a_books if b.id in assets)
            tot_sz = sum(assets[b.id].total_size_bytes for b in a_books if b.id in assets)
            out.append(
                AudiobookAuthorSummary(
                    id=author.id,
                    name=author.name,
                    sort_name=author.sort_name,
                    monitored=author.monitored,
                    monitor_new_books=cast(AuthorMonitorPolicy, author.monitor_new_books),
                    image_url=self._build_author_image_endpoint(author),
                    quality_profile_id=author.quality_profile_id,
                    root_folder_id=author.root_folder_id,
                    tags=tags_list,
                    total_books=len(a_books),
                    downloaded_books=dl_count,
                    missing_books=miss_count,
                    total_duration_seconds=tot_dur,
                    total_size_bytes=tot_sz,
                )
            )
        return out

    async def get_author_detail(
        self,
        session: AsyncSession,
        author_id: str,
    ) -> AudiobookAuthorDetail:
        author = await session.get(AudiobookAuthor, author_id)
        if author is None:
            raise AudiobookNotFoundError(f"Audiobook author '{author_id}' not found.")
        books = (
            (
                await session.execute(
                    select(Audiobook)
                    .where(Audiobook.author_id == author.id)
                    .order_by(
                        Audiobook.series_name.asc(),
                        Audiobook.series_position_num.asc(),
                        Audiobook.sort_title.asc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        editions_map: dict[str, AudiobookEdition] = {}
        if books:
            book_ids = [b.id for b in books]
            for ed in (
                (
                    await session.execute(
                        select(AudiobookEdition).where(AudiobookEdition.audiobook_id.in_(book_ids))
                    )
                )
                .scalars()
                .all()
            ):
                editions_map[ed.id] = ed
        assets_map = {
            a.audiobook_id: a
            for a in (await session.execute(select(AudiobookAsset))).scalars().all()
        }
        book_summaries = [
            self._book_to_summary(
                b,
                author,
                editions_map.get(b.selected_edition_id or ""),
                assets_map.get(b.id),
            )
            for b in books
        ]
        dl_count = sum(1 for b in books if b.id in assets_map)
        miss_count = sum(1 for b in books if b.id not in assets_map and b.status == "missing")
        tot_dur = sum(assets_map[b.id].total_duration_seconds for b in books if b.id in assets_map)
        tot_sz = sum(assets_map[b.id].total_size_bytes for b in books if b.id in assets_map)
        ext_ids = json.loads(author.external_ids_json or "{}")
        return AudiobookAuthorDetail(
            id=author.id,
            name=author.name,
            sort_name=author.sort_name,
            monitored=author.monitored,
            monitor_new_books=cast(AuthorMonitorPolicy, author.monitor_new_books),
            image_url=self._build_author_image_endpoint(author),
            quality_profile_id=author.quality_profile_id,
            root_folder_id=author.root_folder_id,
            tags=[str(t) for t in json.loads(author.tags_json or "[]")],
            total_books=len(books),
            downloaded_books=dl_count,
            missing_books=miss_count,
            total_duration_seconds=tot_dur,
            total_size_bytes=tot_sz,
            overview=author.overview,
            external_ids=ext_ids if isinstance(ext_ids, dict) else {},
            folder_path=author.folder_path,
            audiobooks=book_summaries,
        )

    async def add_author(
        self,
        session: AsyncSession,
        req: AudiobookAuthorCreateRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookAuthorDetail:
        existing = (
            await session.execute(
                select(AudiobookAuthor).where(AudiobookAuthor.name.ilike(req.name.strip()))
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise AudiobookAlreadyExistsError(f"Author '{req.name}' is already in the library.")

        policy: AuthorMonitorPolicy
        if req.monitor_mode == "all_books":
            policy = "all"
        elif req.monitor_mode == "future_releases":
            policy = "future"
        else:
            policy = "none"

        # Best-effort catalog lookup before creating author
        catalog_items: list[AudiobookLookupItem] = []
        author_overview = ""
        author_image: str | None = None
        ext_ids: dict[str, str] = {}
        if req.external_id:
            ext_ids["external_id"] = req.external_id
        try:
            author_hits = await self.lookup(session, req.name, kind="author", transport=transport)
            if author_hits:
                first_hit = author_hits[0]
                author_overview = first_hit.overview
                author_image = first_hit.cover_url
                if first_hit.asin:
                    ext_ids["audnexus_asin"] = first_hit.asin
            if policy in ("all", "future"):
                catalog_items = await self.lookup(
                    session, req.name, kind="audiobook", transport=transport
                )
        except MetadataProviderUnavailableError:
            pass

        author = await self._get_or_create_author(
            session,
            name=req.name,
            external_ids=ext_ids,
            overview=author_overview,
            image_url=author_image,
            monitored=policy != "none",
            monitor_new_books=policy,
            quality_profile_id=req.quality_profile_id,
            root_folder_id=req.root_folder_id,
            tags=req.tags,
            transport=transport,
        )
        await session.commit()

        # Populate catalog books according to monitor policy (Clarification Q1)
        created_book_ids: list[str] = []
        today = date.today()
        for item in catalog_items:
            if not any(a.casefold() == author.name.casefold() for a in item.authors):
                continue
            is_future = item.release_date is not None and item.release_date > today
            book_monitored = (
                True if policy == "all" else (is_future if policy == "future" else False)
            )
            try:
                detail = await self._create_audiobook_record(
                    session,
                    author=author,
                    title=item.title,
                    subtitle=item.subtitle,
                    series_name=item.series_name,
                    series_position=item.series_position,
                    release_date=item.release_date,
                    release_year=item.release_year,
                    overview=item.overview,
                    genres=[],
                    cover_url=item.cover_url,
                    asin=item.asin,
                    isbn=item.isbn,
                    openlibrary_key=item.openlibrary_key,
                    narrators=item.narrators,
                    duration_minutes=item.duration_minutes,
                    is_abridged=item.is_abridged,
                    language=item.language,
                    publisher=item.publisher,
                    monitored=book_monitored,
                    quality_profile_id=req.quality_profile_id,
                    root_folder_id=author.root_folder_id,
                    tags=req.tags,
                    transport=transport,
                )
                created_book_ids.append(detail.id)
            except AudiobookAlreadyExistsError:
                continue

        if req.search_on_add and created_book_ids:
            for bid in created_book_ids[:5]:
                with contextlib.suppress(Exception):
                    await self.auto_search_audiobook(bid, transport=transport)

        return await self.get_author_detail(session, author.id)

    async def update_author(
        self,
        session: AsyncSession,
        author_id: str,
        req: AudiobookAuthorUpdateRequest,
    ) -> AudiobookAuthorDetail:
        author = await session.get(AudiobookAuthor, author_id)
        if author is None:
            raise AudiobookNotFoundError(f"Audiobook author '{author_id}' not found.")
        if req.monitored is not None:
            author.monitored = req.monitored
        if req.monitor_new_books is not None:
            author.monitor_new_books = req.monitor_new_books
            if req.monitor_new_books != "none":
                author.monitored = True
        if req.quality_profile_id is not None:
            author.quality_profile_id = req.quality_profile_id
        if req.root_folder_id is not None:
            rf = await session.get(AudiobooksRootFolder, req.root_folder_id)
            if rf is None:
                raise AudiobookNotFoundError(f"Root folder '{req.root_folder_id}' not found.")
            author.root_folder_id = rf.id
            author.folder_path = str(Path(rf.path) / sanitize_segment(author.name))
        if req.tags is not None:
            author.tags_json = json.dumps(sorted({t.strip() for t in req.tags if t.strip()}))
        author.updated_at = utcnow()
        await session.commit()
        return await self.get_author_detail(session, author.id)

    async def delete_author(
        self,
        session: AsyncSession,
        author_id: str,
        *,
        delete_files: bool = False,
    ) -> None:
        author = await session.get(AudiobookAuthor, author_id)
        if author is None:
            raise AudiobookNotFoundError(f"Audiobook author '{author_id}' not found.")
        books = (
            (await session.execute(select(Audiobook).where(Audiobook.author_id == author.id)))
            .scalars()
            .all()
        )
        if delete_files:
            settings = await self._import_service.get_import_settings(session, "audiobooks")
            for book in books:
                await self._delete_audiobook_files(session, book, settings)
        for book in books:
            await self._cleanup_tracked_library_files(session, book.id)
        await session.delete(author)
        await session.commit()

    async def refresh_author(
        self,
        session: AsyncSession,
        author_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookAuthorDetail:
        author = await session.get(AudiobookAuthor, author_id)
        if author is None:
            raise AudiobookNotFoundError(f"Audiobook author '{author_id}' not found.")
        author_name = author.name
        policy = cast(AuthorMonitorPolicy, author.monitor_new_books)
        qp_id = author.quality_profile_id
        rf_id = author.root_folder_id
        tags = [str(t) for t in json.loads(author.tags_json or "[]")]

        items: list[AudiobookLookupItem] = []
        with contextlib.suppress(MetadataProviderUnavailableError):
            items = await self.lookup(session, author_name, kind="audiobook", transport=transport)

        author = await session.get(AudiobookAuthor, author_id)
        assert author is not None
        today = date.today()
        if policy in ("all", "future"):
            for item in items:
                if not any(a.casefold() == author.name.casefold() for a in item.authors):
                    continue
                is_future = item.release_date is not None and item.release_date > today
                if policy == "future" and not is_future:
                    continue
                try:
                    await self._create_audiobook_record(
                        session,
                        author=author,
                        title=item.title,
                        subtitle=item.subtitle,
                        series_name=item.series_name,
                        series_position=item.series_position,
                        release_date=item.release_date,
                        release_year=item.release_year,
                        overview=item.overview,
                        genres=[],
                        cover_url=item.cover_url,
                        asin=item.asin,
                        isbn=item.isbn,
                        openlibrary_key=item.openlibrary_key,
                        narrators=item.narrators,
                        duration_minutes=item.duration_minutes,
                        is_abridged=item.is_abridged,
                        language=item.language,
                        publisher=item.publisher,
                        monitored=True,
                        quality_profile_id=qp_id,
                        root_folder_id=rf_id,
                        tags=tags,
                        transport=transport,
                    )
                except AudiobookAlreadyExistsError:
                    continue

        author.refreshed_at = utcnow()
        author.updated_at = utcnow()
        await session.commit()
        return await self.get_author_detail(session, author.id)

    # --- Audiobooks CRUD & Editions (US1) ---

    async def _create_audiobook_record(
        self,
        session: AsyncSession,
        *,
        author: AudiobookAuthor,
        title: str,
        subtitle: str = "",
        series_name: str | None = None,
        series_position: str | None = None,
        release_date: date | None = None,
        release_year: int | None = None,
        overview: str = "",
        genres: Sequence[str] = (),
        cover_url: str | None = None,
        asin: str | None = None,
        isbn: str | None = None,
        openlibrary_key: str | None = None,
        narrators: Sequence[str] = (),
        duration_minutes: int | None = None,
        is_abridged: bool = False,
        language: str = "English",
        publisher: str = "",
        monitored: bool = True,
        quality_profile_id: str | None = None,
        root_folder_id: str | None = None,
        tags: Sequence[str] = (),
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookDetail:
        # Check duplicate by ASIN or (author_id + normalized title)
        if asin:
            existing_ed = (
                await session.execute(
                    select(AudiobookEdition).where(AudiobookEdition.asin == asin.strip())
                )
            ).scalar_one_or_none()
            if existing_ed is not None:
                raise AudiobookAlreadyExistsError(
                    f"Audiobook with ASIN '{asin}' is already in the library."
                )

        existing_book = (
            await session.execute(
                select(Audiobook).where(
                    Audiobook.author_id == author.id,
                    Audiobook.title.ilike(title.strip()),
                )
            )
        ).scalar_one_or_none()
        if existing_book is not None:
            raise AudiobookAlreadyExistsError(
                f"Audiobook '{title}' by '{author.name}' is already in the library."
            )

        rf_id, _ = await self._resolve_effective_root_folder(session, root_folder_id)
        eff_qp = quality_profile_id or author.quality_profile_id
        if eff_qp is None:
            profiles = await self._decision_service.list_quality_profiles(session, "audiobooks")
            default_prof = next(
                (p for p in profiles if p.is_default), profiles[0] if profiles else None
            )
            eff_qp = default_prof.profile_id if default_prof is not None else None

        eff_year = release_year or (release_date.year if release_date else None)
        folder_path = await self._compute_book_folder_path(
            session,
            author_name=author.name,
            title=title,
            series_name=series_name,
            series_position=series_position,
            release_year=eff_year,
            narrator=", ".join(narrators) if narrators else None,
            asin=asin,
            root_folder_id=rf_id,
        )
        cached_cover = await self.artwork_cache.cache_image(cover_url, transport=transport)
        now = utcnow()
        book = Audiobook(
            author_id=author.id,
            title=title.strip(),
            sort_title=_sort_title(title),
            subtitle=subtitle.strip(),
            series_name=series_name.strip() if series_name and series_name.strip() else None,
            series_position=(
                series_position.strip() if series_position and series_position.strip() else None
            ),
            series_position_num=_parse_series_num(series_position),
            release_date=release_date,
            release_year=eff_year,
            overview=overview.strip(),
            genres_json=json.dumps(list(genres)),
            cover_url=cover_url,
            cover_cache_path=cached_cover,
            status=_compute_status(has_asset=False, is_upgraded=False, release_date=release_date),
            monitored=monitored,
            quality_profile_id=eff_qp,
            root_folder_id=rf_id,
            folder_path=folder_path,
            tags_json=json.dumps(sorted({t.strip() for t in tags if t.strip()})),
            added_at=now,
            updated_at=now,
        )
        session.add(book)
        await session.flush()

        edition = AudiobookEdition(
            audiobook_id=book.id,
            asin=asin.strip() if asin and asin.strip() else None,
            isbn=isbn.strip() if isbn and isbn.strip() else None,
            openlibrary_key=openlibrary_key,
            title=title.strip(),
            narrators_json=json.dumps([n.strip() for n in narrators if n.strip()]),
            duration_minutes=duration_minutes,
            is_abridged=is_abridged,
            language=language or "English",
            publisher=publisher or "",
            release_date=release_date,
            cover_url=cover_url,
            is_manual=not bool(asin or openlibrary_key),
            created_at=now,
            updated_at=now,
        )
        session.add(edition)
        await session.flush()
        book.selected_edition_id = edition.id
        await session.commit()
        return await self._load_book_detail(session, book.id)

    async def add_audiobook(
        self,
        session: AsyncSession,
        req: AudiobookCreateRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookDetail:
        meta: dict[str, Any] = {}
        if req.asin:
            instance_id, plugin, cfg = await self._resolve_metadata_plugin(session)
            cache_key = f"asin:{cfg.audible_region}:{req.asin.strip().upper()}"
            cached = await self._cache_get(session, cache_key)
            if isinstance(cached, dict):
                meta = cached
            else:
                try:
                    fetched = await self._run_provider_op(
                        instance_id,
                        plugin,
                        lambda ctx: plugin.get_by_id(
                            cfg, ctx, req.asin.strip().upper(), "audiobooks"
                        ),
                        transport=transport,
                    )
                    if isinstance(fetched, dict):
                        meta = fetched
                        await self._cache_put(
                            session,
                            cache_key,
                            str(meta.get("source") or "audnexus"),
                            meta,
                            ttl_hours=cfg.cache_ttl_hours,
                        )
                except Exception as exc:
                    logger.warning("audiobooks_asin_enrich_failed", asin=req.asin, error=str(exc))

        title = req.title or str(meta.get("title") or "").strip()
        if not title:
            raise ValueError("Either 'title' or a resolvable 'asin' must be provided.")

        authors = list(meta.get("authors") or [])
        author_name = req.author_name or (authors[0] if authors else "Unknown Author")
        narrators = req.narrators or list(meta.get("narrators") or [])
        series_name = req.series_name if req.series_name is not None else meta.get("series_name")
        series_pos = (
            req.series_position if req.series_position is not None else meta.get("series_position")
        )
        rel_date = req.release_date
        rel_year: int | None = meta.get("release_year")
        if rel_date is None and meta.get("release_date"):
            parsed_d, parsed_y = parse_release_date(meta.get("release_date"))
            rel_date = parsed_d
            rel_year = rel_year or parsed_y
        if rel_date is not None and rel_year is None:
            rel_year = rel_date.year

        duration_min = (
            req.duration_minutes
            if req.duration_minutes is not None
            else meta.get("duration_minutes")
        )
        is_abridged = (
            req.is_abridged if req.title else bool(meta.get("is_abridged", req.is_abridged))
        )

        # Apply Q1 selectable monitor mode
        author_policy: AuthorMonitorPolicy = (
            "all"
            if req.monitor_mode == "all_books"
            else ("future" if req.monitor_mode == "future_releases" else "none")
        )
        author_monitored = author_policy != "none"
        book_monitored = req.monitored if req.monitor_mode != "none" else False

        author = await self._get_or_create_author(
            session,
            name=author_name,
            external_ids=(
                {"audnexus_asin": str(meta["author_asins"][author_name])}
                if isinstance(meta.get("author_asins"), dict)
                and author_name in meta["author_asins"]
                else {}
            ),
            monitored=author_monitored,
            monitor_new_books=author_policy,
            quality_profile_id=req.quality_profile_id,
            root_folder_id=req.root_folder_id,
            tags=req.tags,
            transport=transport,
        )

        detail = await self._create_audiobook_record(
            session,
            author=author,
            title=title,
            subtitle=str(meta.get("subtitle") or ""),
            series_name=series_name,
            series_position=series_pos,
            release_date=rel_date,
            release_year=rel_year,
            overview=str(meta.get("overview") or ""),
            genres=list(meta.get("genres") or []),
            cover_url=meta.get("cover_url"),
            asin=req.asin or meta.get("asin"),
            isbn=req.isbn or meta.get("isbn"),
            openlibrary_key=req.openlibrary_key or meta.get("openlibrary_key"),
            narrators=narrators,
            duration_minutes=duration_min,
            is_abridged=is_abridged,
            language=str(meta.get("language") or "English"),
            publisher=str(meta.get("publisher") or ""),
            monitored=book_monitored,
            quality_profile_id=req.quality_profile_id,
            root_folder_id=req.root_folder_id,
            tags=req.tags,
            transport=transport,
        )

        # If author monitor_mode was `all_books`, also refresh author catalog
        if req.monitor_mode == "all_books":
            with contextlib.suppress(Exception):
                await self.refresh_author(session, author.id, transport=transport)

        if req.search_on_add and detail.monitored and detail.status == "missing":
            with contextlib.suppress(Exception):
                await self.auto_search_audiobook(detail.id, transport=transport)

        return detail

    async def list_audiobooks(
        self,
        session: AsyncSession,
        *,
        search: str | None = None,
        status: AudiobookStatus | None = None,
        monitored: bool | None = None,
        author_id: str | None = None,
        series_name: str | None = None,
        narrator: str | None = None,
        format_filter: str | None = None,
        quality_profile_id: str | None = None,
        root_folder_id: str | None = None,
        tag: str | None = None,
        sort_by: str = "sort_title",
        sort_dir: Literal["asc", "desc"] = "asc",
    ) -> list[AudiobookSummary]:
        stmt = select(Audiobook)
        if status is not None:
            stmt = stmt.where(Audiobook.status == status)
        if monitored is not None:
            stmt = stmt.where(Audiobook.monitored.is_(monitored))
        if author_id is not None:
            stmt = stmt.where(Audiobook.author_id == author_id)
        if series_name is not None:
            stmt = stmt.where(Audiobook.series_name.ilike(series_name.strip()))
        if quality_profile_id is not None:
            stmt = stmt.where(Audiobook.quality_profile_id == quality_profile_id)
        if root_folder_id is not None:
            stmt = stmt.where(Audiobook.root_folder_id == root_folder_id)

        books = (await session.execute(stmt)).scalars().all()
        authors = {
            a.id: a for a in (await session.execute(select(AudiobookAuthor))).scalars().all()
        }
        editions = {
            e.id: e for e in (await session.execute(select(AudiobookEdition))).scalars().all()
        }
        assets = {
            a.audiobook_id: a
            for a in (await session.execute(select(AudiobookAsset))).scalars().all()
        }

        results: list[AudiobookSummary] = []
        q_low = search.strip().lower() if search and search.strip() else None
        n_low = narrator.strip().lower() if narrator and narrator.strip() else None
        f_up = format_filter.strip().upper() if format_filter and format_filter.strip() else None
        t_low = tag.strip().lower() if tag and tag.strip() else None

        for book in books:
            author = authors.get(book.author_id)
            if author is None:
                continue
            ed = editions.get(book.selected_edition_id or "")
            asset = assets.get(book.id)
            summary = self._book_to_summary(book, author, ed, asset)

            if q_low and not (
                q_low in summary.title.lower()
                or q_low in summary.author_name.lower()
                or (summary.series_name and q_low in summary.series_name.lower())
                or any(q_low in n.lower() for n in summary.narrators)
                or (summary.asin and q_low in summary.asin.lower())
            ):
                continue
            if n_low and not any(n_low in n.lower() for n in summary.narrators):
                continue
            if f_up and (not summary.asset_format or summary.asset_format.upper() != f_up):
                continue
            if t_low and t_low not in {t.lower() for t in summary.tags}:
                continue
            results.append(summary)

        reverse = sort_dir == "desc"

        def _key(item: AudiobookSummary) -> Any:
            if sort_by == "author_name":
                return (item.author_name.casefold(), item.sort_title)
            if sort_by == "release_date":
                return (item.release_date or date.min, item.sort_title)
            if sort_by == "series_position":
                return (
                    (item.series_name or "").casefold(),
                    _parse_series_num(item.series_position) or 999999.0,
                    item.sort_title,
                )
            if sort_by == "added_at":
                return item.added_at
            if sort_by == "status":
                return (item.status, item.sort_title)
            if sort_by == "duration_minutes":
                return (item.duration_minutes or 0, item.sort_title)
            if sort_by == "total_size_bytes":
                return (item.asset_total_size_bytes, item.sort_title)
            return item.sort_title

        results.sort(key=_key, reverse=reverse)
        return results

    async def get_audiobook(
        self,
        session: AsyncSession,
        audiobook_id: str,
    ) -> AudiobookDetail:
        return await self._load_book_detail(session, audiobook_id)

    async def select_edition(
        self,
        session: AsyncSession,
        audiobook_id: str,
        edition_id: str,
    ) -> AudiobookDetail:
        book = await session.get(Audiobook, audiobook_id)
        if book is None:
            raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
        edition = await session.get(AudiobookEdition, edition_id)
        if edition is None or edition.audiobook_id != audiobook_id:
            raise AudiobookNotFoundError(
                f"Edition '{edition_id}' not found for audiobook '{audiobook_id}'."
            )
        book.selected_edition_id = edition.id
        book.updated_at = utcnow()
        await session.commit()
        return await self._load_book_detail(session, audiobook_id)

    async def add_edition(
        self,
        session: AsyncSession,
        audiobook_id: str,
        *,
        title: str,
        narrators: Sequence[str],
        duration_minutes: int | None = None,
        is_abridged: bool = False,
        asin: str | None = None,
        isbn: str | None = None,
        publisher: str = "",
        language: str = "English",
        release_date: date | None = None,
        cover_url: str | None = None,
    ) -> AudiobookEditionDTO:
        book = await session.get(Audiobook, audiobook_id)
        if book is None:
            raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
        now = utcnow()
        ed = AudiobookEdition(
            audiobook_id=book.id,
            asin=asin,
            isbn=isbn,
            title=title,
            narrators_json=json.dumps([n.strip() for n in narrators if n.strip()]),
            duration_minutes=duration_minutes,
            is_abridged=is_abridged,
            language=language,
            publisher=publisher,
            release_date=release_date,
            cover_url=cover_url,
            is_manual=not bool(asin),
            created_at=now,
            updated_at=now,
        )
        session.add(ed)
        await session.commit()
        return self._edition_to_dto(ed)

    async def update_audiobook(
        self,
        session: AsyncSession,
        audiobook_id: str,
        req: AudiobookUpdateRequest,
    ) -> AudiobookDetail:
        book = await session.get(Audiobook, audiobook_id)
        if book is None:
            raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
        author = await session.get(AudiobookAuthor, book.author_id)
        assert author is not None

        if req.monitored is not None:
            book.monitored = req.monitored
        if req.selected_edition_id is not None:
            ed = await session.get(AudiobookEdition, req.selected_edition_id)
            if ed is None or ed.audiobook_id != book.id:
                raise AudiobookNotFoundError(f"Edition '{req.selected_edition_id}' not found.")
            book.selected_edition_id = ed.id
        if req.quality_profile_id is not None:
            book.quality_profile_id = req.quality_profile_id
        if req.series_name is not None:
            book.series_name = req.series_name.strip() or None
        if req.series_position is not None:
            book.series_position = req.series_position.strip() or None
            book.series_position_num = _parse_series_num(book.series_position)
        if req.tags is not None:
            book.tags_json = json.dumps(sorted({t.strip() for t in req.tags if t.strip()}))

        if req.root_folder_id is not None and req.root_folder_id != book.root_folder_id:
            rf = await session.get(AudiobooksRootFolder, req.root_folder_id)
            if rf is None:
                raise AudiobookNotFoundError(f"Root folder '{req.root_folder_id}' not found.")
            old_rf_row = (
                await session.get(AudiobooksRootFolder, book.root_folder_id)
                if book.root_folder_id
                else None
            )
            old_rf_path = Path(old_rf_row.path) if old_rf_row is not None else None
            book.root_folder_id = rf.id
            sel_ed = (
                await session.get(AudiobookEdition, book.selected_edition_id)
                if book.selected_edition_id
                else None
            )
            narr = ", ".join(json.loads(sel_ed.narrators_json or "[]")) if sel_ed else None
            new_folder = await self._compute_book_folder_path(
                session,
                author_name=author.name,
                title=book.title,
                series_name=book.series_name,
                series_position=book.series_position,
                release_year=book.release_year,
                narrator=narr,
                asin=sel_ed.asin if sel_ed else None,
                root_folder_id=rf.id,
            )
            book.folder_path = new_folder
            if req.move_files:
                await self._move_asset_to_root(session, book, Path(rf.path), old_rf_path)

        book.updated_at = utcnow()
        await session.commit()
        return await self._load_book_detail(session, book.id)

    async def _move_asset_to_root(
        self,
        session: AsyncSession,
        book: Audiobook,
        new_root: Path,
        old_root: Path | None,
    ) -> None:
        asset = (
            await session.execute(
                select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
            )
        ).scalar_one_or_none()
        if asset is None:
            return
        manifest = json.loads(asset.files_manifest_json or "[]")
        target_dir = Path(book.folder_path)
        moves: list[tuple[Path, Path]] = []
        updated_manifest: list[dict[str, Any]] = []
        for entry in manifest:
            src = Path(entry["absolute_path"])
            dst = target_dir / Path(entry["relative_path"]).name
            moves.append((src, dst))
            new_entry = dict(entry)
            new_entry["absolute_path"] = str(dst)
            try:
                new_entry["relative_path"] = str(dst.relative_to(new_root)).replace("\\", "/")
            except ValueError:
                new_entry["relative_path"] = dst.name
            updated_manifest.append(new_entry)

        await asyncio.to_thread(_move_file_set_sync, moves, prune_root=old_root)
        asset.folder_path = str(target_dir)
        try:
            asset.relative_folder_path = str(target_dir.relative_to(new_root)).replace("\\", "/")
        except ValueError:
            asset.relative_folder_path = target_dir.name
        asset.files_manifest_json = json.dumps(updated_manifest)
        asset.updated_at = utcnow()
        if asset.tracked_file_id and updated_manifest:
            tf = await session.get(TrackedLibraryFile, asset.tracked_file_id)
            if tf is not None:
                tf.absolute_path = updated_manifest[0]["absolute_path"]
                tf.relative_path = updated_manifest[0]["relative_path"]
                tf.updated_at = utcnow()

    async def _delete_audiobook_files(
        self,
        session: AsyncSession,
        book: Audiobook,
        settings: ImportSettingsDTO,
    ) -> list[str]:
        asset = (
            await session.execute(
                select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
            )
        ).scalar_one_or_none()
        if asset is None:
            return []
        _, rf_path = await self._resolve_effective_root_folder(session, book.root_folder_id)
        manifest = json.loads(asset.files_manifest_json or "[]")
        paths = [Path(item["absolute_path"]) for item in manifest if item.get("absolute_path")]
        return await asyncio.to_thread(
            _delete_or_recycle_files_sync,
            paths,
            root_folder=rf_path,
            recycle_bin_path=settings.recycle_bin_path,
        )

    async def _cleanup_tracked_library_files(self, session: AsyncSession, book_id: str) -> None:
        rows = (
            (
                await session.execute(
                    select(TrackedLibraryFile).where(
                        TrackedLibraryFile.media_type == "audiobooks",
                        TrackedLibraryFile.media_item_id == book_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            await session.delete(row)

    async def delete_audiobook(
        self,
        session: AsyncSession,
        audiobook_id: str,
        *,
        delete_files: bool = False,
    ) -> None:
        book = await session.get(Audiobook, audiobook_id)
        if book is None:
            raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
        if delete_files:
            settings = await self._import_service.get_import_settings(session, "audiobooks")
            await self._delete_audiobook_files(session, book, settings)
        await self._cleanup_tracked_library_files(session, book.id)
        await session.delete(book)
        await session.commit()

    async def refresh_audiobook(
        self,
        session: AsyncSession,
        audiobook_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookDetail:
        book = await session.get(Audiobook, audiobook_id)
        if book is None:
            raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
        ed = (
            await session.get(AudiobookEdition, book.selected_edition_id)
            if book.selected_edition_id
            else None
        )
        asin = ed.asin if ed is not None else None
        meta: dict[str, Any] | None = None
        if asin:
            instance_id, plugin, cfg = await self._resolve_metadata_plugin(session)
            try:
                fetched = await self._run_provider_op(
                    instance_id,
                    plugin,
                    lambda ctx: plugin.get_by_id(cfg, ctx, asin, "audiobooks"),
                    transport=transport,
                )
                if isinstance(fetched, dict):
                    meta = fetched
                    await self._cache_put(
                        session,
                        f"asin:{cfg.audible_region}:{asin}",
                        str(meta.get("source") or "audnexus"),
                        meta,
                        ttl_hours=cfg.cache_ttl_hours,
                    )
            except Exception as exc:
                logger.warning(
                    "audiobook_refresh_failed", audiobook_id=audiobook_id, error=str(exc)
                )

        book = await session.get(Audiobook, audiobook_id)
        assert book is not None
        if meta:
            if meta.get("overview"):
                book.overview = str(meta["overview"])
            if meta.get("series_name"):
                book.series_name = str(meta["series_name"])
            if meta.get("series_position"):
                book.series_position = str(meta["series_position"])
                book.series_position_num = _parse_series_num(book.series_position)
            if meta.get("cover_url"):
                book.cover_url = str(meta["cover_url"])
                cached = await self.artwork_cache.cache_image(book.cover_url, transport=transport)
                if cached:
                    book.cover_cache_path = cached
            if ed is not None:
                ed = await session.get(AudiobookEdition, ed.id)
                if ed is not None:
                    if meta.get("narrators"):
                        ed.narrators_json = json.dumps(list(meta["narrators"]))
                    if meta.get("duration_minutes"):
                        ed.duration_minutes = int(meta["duration_minutes"])
                    if meta.get("publisher"):
                        ed.publisher = str(meta["publisher"])
                    ed.updated_at = utcnow()
        elif book.cover_url and not book.cover_cache_path:
            cached = await self.artwork_cache.cache_image(book.cover_url, transport=transport)
            if cached:
                book.cover_cache_path = cached

        asset = (
            await session.execute(
                select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
            )
        ).scalar_one_or_none()
        book.status = _compute_status(
            has_asset=asset is not None,
            is_upgraded=book.status == "upgraded",
            release_date=book.release_date,
        )
        book.refreshed_at = utcnow()
        book.updated_at = utcnow()
        await session.commit()
        return await self._load_book_detail(session, book.id)

    # --- Search, Grab, RSS & Failed-Download Fallback (US2) ---

    def _build_decision_context(
        self,
        book: Audiobook,
        edition: AudiobookEdition | None,
        asset: AudiobookAsset | None,
        *,
        enforce_client_availability: bool = False,
    ) -> DecisionContext:
        ext_ids: dict[str, str] = {}
        if edition is not None and edition.asin:
            ext_ids["asin"] = edition.asin
        duration = float(edition.duration_minutes) if edition and edition.duration_minutes else None
        return DecisionContext(
            media_type="audiobooks",
            expected_title=book.title,
            expected_year=book.release_year,
            expected_external_ids=ext_ids,
            existing_quality_id=asset.quality_id if asset is not None else None,
            existing_custom_format_score=asset.custom_format_score if asset is not None else 0,
            duration_minutes=duration,
            tags=[str(t) for t in json.loads(book.tags_json or "[]")],
            enforce_client_availability=enforce_client_availability,
        )

    async def _search_indexers(
        self,
        book: Audiobook,
        author: AudiobookAuthor,
        edition: AudiobookEdition | None,
        *,
        mode: Literal["interactive", "automatic"],
        bypass_cache: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[ReleaseCandidate]:
        ext_ids: dict[str, str] = {}
        if edition is not None and edition.asin:
            ext_ids["asin"] = edition.asin
        q_text = f"{author.name} {book.title}".strip()
        query = SearchQuery(
            media_type="audiobooks",
            mode=mode,
            query_text=q_text,
            author=author.name,
            title=book.title,
            external_ids=ext_ids,
            categories=["3030"],
            bypass_cache=bypass_cache,
            limit=100,
        )
        res = await self._indexer_service.search(
            "audiobooks", query, mode=mode, transport=transport
        )
        return list(res.candidates)

    async def interactive_search(
        self,
        audiobook_id: str,
        *,
        bypass_cache: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookInteractiveSearchResponse:
        async with self._db.session() as session:
            book = await session.get(Audiobook, audiobook_id)
            if book is None:
                raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
            author = await session.get(AudiobookAuthor, book.author_id)
            assert author is not None
            ed = (
                await session.get(AudiobookEdition, book.selected_edition_id)
                if book.selected_edition_id
                else None
            )
            asset = (
                await session.execute(
                    select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
                )
            ).scalar_one_or_none()

        candidates = await self._search_indexers(
            book, author, ed, mode="interactive", bypass_cache=bypass_cache, transport=transport
        )
        ctx = self._build_decision_context(book, ed, asset)
        _prof, evaluated, _ms = await self._decision_service.evaluate_candidates(
            "audiobooks",
            candidates,
            quality_profile_id=book.quality_profile_id,
            context=ctx,
        )
        out_list: list[dict[str, Any]] = []
        for ev in evaluated:
            parsed = self.parser.parse_release(
                ev.candidate.title, categories=ev.candidate.categories
            )
            item = ev.candidate.model_dump(mode="json")
            item["decision"] = ev.decision.model_dump(mode="json")
            item["parsed"] = {
                "format": parsed.extra_tokens.get("Format"),
                "bitrate_tier": parsed.quality_modifier,
                "chaptered": bool(parsed.extra_tokens.get("Chaptered", False)),
                "abridged": bool(parsed.extra_tokens.get("Abridged", False)),
                "unabridged": bool(parsed.extra_tokens.get("Unabridged", False)),
                "narrator": parsed.extra_tokens.get("Narrator"),
                "asin": parsed.extra_tokens.get("ASIN"),
            }
            out_list.append(item)

        return AudiobookInteractiveSearchResponse(
            audiobook_id=book.id,
            total_candidates=len(out_list),
            candidates=out_list,
        )

    async def auto_search_audiobook(
        self,
        audiobook_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookAutoSearchResult:
        async with self._db.session() as session:
            book = await session.get(Audiobook, audiobook_id)
            if book is None:
                raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
            author = await session.get(AudiobookAuthor, book.author_id)
            assert author is not None
            ed = (
                await session.get(AudiobookEdition, book.selected_edition_id)
                if book.selected_edition_id
                else None
            )
            asset = (
                await session.execute(
                    select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
                )
            ).scalar_one_or_none()

        candidates = await self._search_indexers(
            book, author, ed, mode="automatic", transport=transport
        )
        if not candidates:
            return AudiobookAutoSearchResult(
                audiobook_id=book.id,
                candidates_evaluated=0,
                grabbed=False,
                message="No candidates returned by enabled Audiobooks indexers.",
            )

        ctx = self._build_decision_context(book, ed, asset, enforce_client_availability=True)
        _prof, evaluated, _ms = await self._decision_service.evaluate_candidates(
            "audiobooks",
            candidates,
            quality_profile_id=book.quality_profile_id,
            context=ctx,
        )
        approved = [ev for ev in evaluated if ev.decision.approved]
        if not approved:
            return AudiobookAutoSearchResult(
                audiobook_id=book.id,
                candidates_evaluated=len(evaluated),
                grabbed=False,
                message="No approved audiobook candidates matched quality/rules.",
            )

        best = approved[0]
        tracked = await self._download_service.grab_release(
            "audiobooks",
            best.candidate,
            media_item_id=book.id,
            is_interactive=False,
            tags=[str(t) for t in json.loads(book.tags_json or "[]")],
            transport=transport,
        )
        async with self._db.session() as session:
            await self._import_service.record_history_event(
                session,
                media_type="audiobooks",
                event_type="grabbed",
                release_title=best.candidate.title,
                media_item_id=book.id,
                quality_id=best.decision.quality_id,
                custom_formats=best.decision.matched_custom_formats,
                indexer_id=best.candidate.indexer_id or None,
                download_client_id=tracked.client_instance_id,
                details={
                    "download_id": tracked.download_id,
                    "protocol": best.candidate.protocol,
                    "automatic": True,
                },
            )
            await session.commit()

        return AudiobookAutoSearchResult(
            audiobook_id=book.id,
            candidates_evaluated=len(evaluated),
            grabbed=True,
            grabbed_title=best.candidate.title,
            download_id=tracked.download_id,
            message=f"Grabbed '{best.candidate.title}' ({best.decision.quality_title}).",
        )

    async def grab_release(
        self,
        audiobook_id: str,
        req: AudiobookGrabRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TrackedDownloadDTO:
        async with self._db.session() as session:
            book = await session.get(Audiobook, audiobook_id)
            if book is None:
                raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
            tags = [str(t) for t in json.loads(book.tags_json or "[]")]

        cand = ReleaseCandidate(
            guid=req.guid,
            title=req.title,
            indexer_id=req.indexer_id,
            protocol=req.protocol,
            download_url=req.download_url,
            magnet_uri=req.magnet_uri,
            info_hash=req.info_hash,
            size_bytes=req.size_bytes,
            categories=["3030"],
        )
        parsed = self.parser.parse_release(req.title, categories=["3030"])
        tracked = await self._download_service.grab_release(
            "audiobooks",
            cand,
            media_item_id=book.id,
            is_interactive=True,
            force_bypass_blocklist=req.force,
            tags=tags,
            transport=transport,
        )
        async with self._db.session() as session:
            await self._import_service.record_history_event(
                session,
                media_type="audiobooks",
                event_type="grabbed",
                release_title=req.title,
                media_item_id=book.id,
                quality_id=parsed.quality_id,
                indexer_id=req.indexer_id,
                download_client_id=tracked.client_instance_id,
                details={
                    "download_id": tracked.download_id,
                    "protocol": req.protocol,
                    "interactive": True,
                    "force": req.force,
                },
            )
            await session.commit()
        return tracked

    async def process_rss_candidates(
        self,
        candidates: Sequence[ReleaseCandidate],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> int:
        if not candidates:
            return 0
        async with self._db.session() as session:
            monitored_books = (
                (
                    await session.execute(
                        select(Audiobook).where(
                            Audiobook.monitored.is_(True),
                            Audiobook.status != "upcoming",
                        )
                    )
                )
                .scalars()
                .all()
            )
            editions = {
                e.id: e for e in (await session.execute(select(AudiobookEdition))).scalars().all()
            }
            assets = {
                a.audiobook_id: a
                for a in (await session.execute(select(AudiobookAsset))).scalars().all()
            }

        grabbed = 0
        for book in monitored_books:
            ed = editions.get(book.selected_edition_id or "")
            asset = assets.get(book.id)
            ctx = self._build_decision_context(book, ed, asset, enforce_client_availability=True)
            _prof, evaluated, _ms = await self._decision_service.evaluate_candidates(
                "audiobooks",
                candidates,
                quality_profile_id=book.quality_profile_id,
                context=ctx,
            )
            approved = [ev for ev in evaluated if ev.decision.approved]
            if not approved:
                continue
            best = approved[0]
            try:
                tracked = await self._download_service.grab_release(
                    "audiobooks",
                    best.candidate,
                    media_item_id=book.id,
                    is_interactive=False,
                    tags=[str(t) for t in json.loads(book.tags_json or "[]")],
                    transport=transport,
                )
                async with self._db.session() as session:
                    await self._import_service.record_history_event(
                        session,
                        media_type="audiobooks",
                        event_type="grabbed",
                        release_title=best.candidate.title,
                        media_item_id=book.id,
                        quality_id=best.decision.quality_id,
                        indexer_id=best.candidate.indexer_id or None,
                        download_client_id=tracked.client_instance_id,
                        details={"download_id": tracked.download_id, "rss": True},
                    )
                    await session.commit()
                grabbed += 1
            except Exception as exc:
                logger.warning("audiobooks_rss_grab_failed", audiobook_id=book.id, error=str(exc))
        return grabbed

    async def handle_failed_download_fallback(
        self,
        media_type: MediaType,
        failed: TrackedDownloadDTO,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if media_type != "audiobooks" or not failed.media_item_id:
            return
        with contextlib.suppress(Exception):
            await self.auto_search_audiobook(failed.media_item_id, transport=transport)

    # --- Cohesive Single/Multi-File Atomic Import, Duration Validation & Upgrade (US2) ---

    async def import_completed_download(
        self,
        tracked: TrackedDownloadDTO,
    ) -> ImportResultDTO:
        """Cohesive Audiobooks importer registered via `register_domain_importer`."""
        local_raw = tracked.mapped_local_path or tracked.remote_output_path or ""
        if not local_raw.strip():
            msg = "Completed audiobook download has no local or mapped output path."
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        source_root = Path(local_raw)
        return await self._execute_audiobook_import(
            source_root=source_root,
            audiobook_id=tracked.media_item_id,
            edition_id=None,
            release_title=tracked.release_title,
            protocol=tracked.protocol,
            download_id=tracked.download_id,
            indexer_id=tracked.indexer_id,
            client_instance_id=tracked.client_instance_id,
            override_duration_mismatch=False,
            requested_mode_override=None,
        )

    async def manual_import(
        self,
        req: AudiobookManualImportRequest,
    ) -> AudiobookManualImportResponse:
        """Manual Import supporting one-time `Override Duration Mismatch` & Edition switch (Q4)."""
        download_row: TrackedDownload | None = None
        source_raw = req.source_path or ""
        release_title = ""
        protocol: Literal["torrent", "usenet"] = "torrent"
        indexer_id: str | None = None
        client_id: str | None = None

        if req.download_id:
            async with self._db.session() as session:
                download_row = await session.get(TrackedDownload, req.download_id)
                if download_row is not None:
                    source_raw = (
                        source_raw
                        or download_row.mapped_local_path
                        or download_row.remote_output_path
                        or ""
                    )
                    release_title = download_row.release_title
                    protocol = cast(Literal["torrent", "usenet"], download_row.protocol)
                    indexer_id = download_row.indexer_id
                    client_id = download_row.client_instance_id

        if not source_raw.strip():
            raise ImportBlockedError(
                "Manual import requires either 'source_path' or a valid 'download_id'."
            )

        # Optionally switch selected edition in the same Manual Import step (Clarification Q4)
        if req.edition_id:
            async with self._db.session() as session:
                await self.select_edition(session, req.audiobook_id, req.edition_id)

        source_root = Path(source_raw)
        if not release_title:
            release_title = source_root.name

        res = await self._execute_audiobook_import(
            source_root=source_root,
            audiobook_id=req.audiobook_id,
            edition_id=req.edition_id,
            release_title=release_title,
            protocol=protocol,
            download_id=req.download_id,
            indexer_id=indexer_id,
            client_instance_id=client_id,
            override_duration_mismatch=req.override_duration_mismatch,
            requested_mode_override=req.transfer_mode,
        )

        # Fetch resulting asset stats if imported
        file_count = len(res.imported_files)
        total_dur = 0.0
        overridden = False
        async with self._db.session() as session:
            asset = (
                await session.execute(
                    select(AudiobookAsset).where(AudiobookAsset.audiobook_id == req.audiobook_id)
                )
            ).scalar_one_or_none()
            if asset is not None and res.status in ("imported", "upgraded"):
                file_count = asset.file_count
                total_dur = asset.total_duration_seconds
                overridden = asset.duration_mismatch_overridden

        return AudiobookManualImportResponse(
            status=res.status,
            audiobook_id=req.audiobook_id,
            file_count=file_count,
            total_duration_seconds=total_dur,
            duration_mismatch_overridden=overridden,
            warnings=res.warnings,
        )

    async def _execute_audiobook_import(
        self,
        *,
        source_root: Path,
        audiobook_id: str | None,
        edition_id: str | None,
        release_title: str,
        protocol: Literal["torrent", "usenet"],
        download_id: str | None,
        indexer_id: str | None,
        client_instance_id: str | None,
        override_duration_mismatch: bool,
        requested_mode_override: TransferMode | None,
    ) -> ImportResultDTO:
        async with self._db.session() as session:
            settings = await self._import_service.get_import_settings(session, "audiobooks")
            naming = await self._import_service.get_naming_config(session, "audiobooks")
            prefs = await self.get_preferences(session)

            book: Audiobook | None = None
            if audiobook_id:
                book = await session.get(Audiobook, audiobook_id)
            if book is None:
                parsed_rel = self.parser.parse_release(release_title)
                all_books = (await session.execute(select(Audiobook))).scalars().all()
                for cand_b in all_books:
                    ok, _ = self.parser.matches_target(parsed_rel, expected_title=cand_b.title)
                    if ok:
                        book = cand_b
                        break

            if book is None:
                msg = (
                    f"No matching Audiobook record found for '{release_title}'; use Manual Import."
                )
                if download_id:
                    await self._import_service.set_download_blocked_status(
                        download_id, status="manual_import_required", warning=msg
                    )
                return ImportResultDTO(status="manual_import_required", warnings=[msg])

            author = await session.get(AudiobookAuthor, book.author_id)
            assert author is not None
            eff_ed_id = edition_id or book.selected_edition_id
            edition = await session.get(AudiobookEdition, eff_ed_id) if eff_ed_id else None
            existing_asset = (
                await session.execute(
                    select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
                )
            ).scalar_one_or_none()
            _, root_path = await self._resolve_effective_root_folder(session, book.root_folder_id)

        if root_path is None:
            msg = "No Audiobooks root folder configured."
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        files = await asyncio.to_thread(_walk_download_files_sync, source_root)
        if not files:
            msg = f"Completed download path contains no readable files: {source_root}"
            if download_id:
                await self._import_service.set_download_blocked_status(
                    download_id, status="import_blocked", warning=msg
                )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        classifications = [
            self.strategy.classify_file(
                fpath,
                size_bytes=fsize,
                allowed_extensions=settings.allowed_extensions,
                ignore_samples=False,
            )
            for fpath, fsize in files
        ]
        media_files = [c for c in classifications if c.kind == "media"]
        archives = [c for c in classifications if c.kind == "archive"]
        suspicious = [c for c in classifications if c.kind == "suspicious"]

        if suspicious and not media_files:
            msg = suspicious[0].reason or "Download contains suspicious executable files."
            if download_id:
                await self._import_service.set_download_blocked_status(
                    download_id, status="manual_import_required", warning=msg
                )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        if archives and not media_files:
            msg = archives[0].reason or "Download contains packed archives; unpack required."
            if download_id:
                await self._import_service.set_download_blocked_status(
                    download_id, status="manual_import_required", warning=msg
                )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        if not media_files:
            msg = "No valid audio files found (non-audio clutter ignored)."
            if download_id:
                await self._import_service.set_download_blocked_status(
                    download_id, status="manual_import_required", warning=msg
                )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        # Natural numeric + disc+track ordering (FR-006, Clarification Q2)
        source_is_dir = await asyncio.to_thread(source_root.is_dir)
        ordered_paths = natural_sort_audio_paths(
            [m.source_path for m in media_files],
            root=source_root if source_is_dir else source_root.parent,
        )

        # Strictly read-only audio probing (FR-007, Constitution Principle II)
        try:
            probe = await self.inspector.probe_set(ordered_paths)
        except AudioProbeError as exc:
            msg = f"Corrupt or unreadable audio file: {exc}"
            if download_id:
                await self._import_service.set_download_blocked_status(
                    download_id, status="manual_import_required", warning=msg
                )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        # Expected-versus-probed duration validation (FR-008, Clarification Q4)
        warnings: list[str] = []
        duration_override_details: dict[str, Any] | None = None
        expected_minutes = edition.duration_minutes if edition is not None else None
        if expected_minutes is None or expected_minutes <= 0:
            warnings.append(
                "Expected edition runtime unavailable; duration check degraded to informational."
            )
        elif prefs.duration_tolerance_percent > 0.0:
            expected_seconds = float(expected_minutes) * 60.0
            deviation_pct = (
                abs(probe.total_duration_seconds - expected_seconds) / expected_seconds
            ) * 100.0
            if deviation_pct > prefs.duration_tolerance_percent:
                probed_min = probe.total_duration_seconds / 60.0
                if not override_duration_mismatch:
                    msg = (
                        f"Duration Mismatch / Possibly Abridged or Incomplete "
                        f"(probed {probed_min:.1f}m vs expected {expected_minutes}m, "
                        f"deviation {deviation_pct:.1f}% > "
                        f"±{prefs.duration_tolerance_percent:.1f}%)."
                    )
                    if download_id:
                        await self._import_service.set_download_blocked_status(
                            download_id, status="manual_import_required", warning=msg
                        )
                    return ImportResultDTO(status="manual_import_required", warnings=[msg])
                duration_override_details = {
                    "expected_seconds": round(expected_seconds, 2),
                    "probed_seconds": round(probe.total_duration_seconds, 2),
                    "deviation_percent": round(deviation_pct, 2),
                    "tolerance_percent": prefs.duration_tolerance_percent,
                }
                warnings.append(
                    f"Duration mismatch overridden by user "
                    f"(probed {probed_min:.1f}m vs expected {expected_minutes}m)."
                )

        if download_id is not None:
            await self._download_service.mark_importing(download_id)

        requested_mode: TransferMode = requested_mode_override or (
            "hardlink" if protocol == "torrent" else "move"
        )
        parsed = self.parser.parse_release(release_title)
        probed_qid, probed_qtitle = _infer_quality_from_probe(probe)
        eff_qid = probed_qid if probed_qid != "unknown" else parsed.quality_id
        eff_qtitle = probed_qtitle if probed_qid != "unknown" else parsed.quality_title

        narrators_list = (
            [str(n) for n in json.loads(edition.narrators_json or "[]")]
            if edition is not None
            else []
        )
        narrator_str = ", ".join(narrators_list)
        total_parts = len(probe.files)
        is_multi = total_parts > 1
        effective_file_tpl = (
            widen_part_number_template(prefs.multi_file_format, total_parts)
            if is_multi
            else naming.file_format
        )
        eff_naming = NamingConfigDTO(
            media_type="audiobooks",
            rename_enabled=naming.rename_enabled,
            replace_illegal_characters=naming.replace_illegal_characters,
            colon_replacement=naming.colon_replacement,
            folder_format=naming.folder_format,
            file_format=effective_file_tpl,
            updated_at=naming.updated_at,
        )

        # Plan exact destination relative paths for all parts (flattened sequentially)
        planned_items: list[tuple[int, Any, str, Path]] = []
        target_rel_folder = ""
        for part_num, fprobe in enumerate(probe.files, start=1):
            extra_toks: dict[str, Any] = {
                "Author Name": author.name,
                "Series": book.series_name or "",
                "Series Position": book.series_position or "",
                "Narrator": narrator_str,
                "ASIN": edition.asin if edition and edition.asin else "",
                "Format": fprobe.format,
                "PartNumber": part_num,
            }
            tokens = self.strategy.build_naming_tokens(
                parsed=parsed,
                title=book.title,
                year=book.release_year,
                extra_tokens=extra_toks,
            )
            if eff_naming.rename_enabled:
                fmt_res = NamingTemplateEngine.format_relative_path(
                    eff_naming, tokens, extension=fprobe.path.suffix
                )
                rel_path = fmt_res.relative_path
                target_rel_folder = fmt_res.folder_name
            else:
                rel_path = fprobe.path.name
                target_rel_folder = ""
            planned_items.append((part_num, fprobe, rel_path, root_path / rel_path))

        # Stage all new files first for atomic all-or-nothing import/upgrade (FR-006, R-03)
        staging_dir = root_path / f".harvester-staging-{uuid.uuid4().hex[:10]}"
        staged_transfers: list[tuple[int, Any, str, Path, Path, TransferMode]] = []
        source_is_dir = await asyncio.to_thread(source_root.is_dir)
        cleanup_root = source_root if source_is_dir else source_root.parent

        try:
            for part_num, fprobe, rel_path, final_dest in planned_items:
                stage_dest = staging_dir / f"part-{part_num:04d}{fprobe.path.suffix.lower()}"
                outcome = await self._import_service.transfer_engine.transfer_file(
                    source=fprobe.path,
                    destination=stage_dest,
                    relative_path=stage_dest.name,
                    requested_mode=requested_mode,
                    settings=settings,
                    cleanup_root=cleanup_root,
                )
                staged_transfers.append(
                    (
                        part_num,
                        fprobe,
                        rel_path,
                        outcome.destination_path,
                        final_dest,
                        outcome.transfer_mode,
                    )
                )

            # Atomic upgrade: recycle ALL prior manifest files before moving staged files
            is_upgrade = existing_asset is not None
            recycled_paths: list[str] = []
            prev_quality: str | None = None
            if existing_asset is not None:
                prev_quality = existing_asset.quality_id
                old_manifest = json.loads(existing_asset.files_manifest_json or "[]")
                old_paths = [
                    Path(item["absolute_path"])
                    for item in old_manifest
                    if isinstance(item, dict) and item.get("absolute_path")
                ]
                recycled_paths = await asyncio.to_thread(
                    _delete_or_recycle_files_sync,
                    old_paths,
                    root_folder=root_path,
                    recycle_bin_path=settings.recycle_bin_path,
                )

            def _commit_staged_sync() -> None:
                for _pn, _fp, _rp, staged_p, final_p, _tm in staged_transfers:
                    final_p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(staged_p), str(final_p))
                if staging_dir.exists():
                    shutil.rmtree(staging_dir, ignore_errors=True)

            await asyncio.to_thread(_commit_staged_sync)

        except (ImportBlockedError, ManualImportRequiredError) as exc:
            await asyncio.to_thread(shutil.rmtree, staging_dir, True)
            status_val: Literal["import_blocked", "manual_import_required"] = (
                "import_blocked"
                if isinstance(exc, ImportBlockedError)
                else "manual_import_required"
            )
            if download_id:
                await self._import_service.set_download_blocked_status(
                    download_id, status=status_val, warning=redact_string(str(exc))
                )
            return ImportResultDTO(status=status_val, warnings=[str(exc)])
        except Exception as exc:
            await asyncio.to_thread(shutil.rmtree, staging_dir, True)
            msg = f"Audiobook import transfer failed: {redact_string(str(exc))}"
            if download_id:
                await self._import_service.set_download_blocked_status(
                    download_id, status="import_blocked", warning=msg
                )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        # Persist AudiobookAsset + TrackedLibraryFile + MediaHistoryEvent atomically
        manifest_entries: list[dict[str, Any]] = []
        for part_num, fprobe, rel_path, _staged_p, final_p, _tm in staged_transfers:
            manifest_entries.append(
                AudiobookManifestFileDTO(
                    part_number=part_num,
                    relative_path=rel_path,
                    absolute_path=str(final_p),
                    size_bytes=fprobe.size_bytes,
                    duration_seconds=round(fprobe.duration_seconds, 2),
                    codec=fprobe.codec,
                    bitrate_kbps=fprobe.bitrate_kbps,
                    sample_rate_hz=fprobe.sample_rate_hz,
                    channels=fprobe.channels,
                ).model_dump()
            )

        target_folder_abs = str(staged_transfers[0][4].parent)
        used_transfer_mode = staged_transfers[0][5]
        now = utcnow()
        history_ids: list[str] = []

        async with self._db.session() as session:
            await self._cleanup_tracked_library_files(session, book.id)
            old_asset_row = (
                await session.execute(
                    select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
                )
            ).scalar_one_or_none()
            if old_asset_row is not None:
                await session.delete(old_asset_row)
                await session.flush()

            lib_row = TrackedLibraryFile(
                media_type="audiobooks",
                media_item_id=book.id,
                title=book.title,
                year=book.release_year,
                relative_path=manifest_entries[0]["relative_path"],
                absolute_path=manifest_entries[0]["absolute_path"],
                quality_id=eff_qid,
                custom_formats_json="[]",
                release_group=parsed.release_group,
                edition=parsed.edition,
                release_title=release_title,
                size_bytes=probe.total_size_bytes,
                transfer_mode=used_transfer_mode,
                source_download_id=download_id,
                extra_tokens_json=json.dumps({"file_count": probe.file_count}),
                imported_at=now,
                updated_at=now,
            )
            session.add(lib_row)
            await session.flush()

            asset_row = AudiobookAsset(
                audiobook_id=book.id,
                edition_id=edition.id if edition is not None else None,
                tracked_file_id=lib_row.file_id,
                folder_path=target_folder_abs,
                relative_folder_path=target_rel_folder,
                format=probe.format,
                codec=probe.codec,
                total_size_bytes=probe.total_size_bytes,
                total_duration_seconds=round(probe.total_duration_seconds, 2),
                avg_bitrate_kbps=probe.avg_bitrate_kbps,
                file_count=probe.file_count,
                has_chapters=probe.has_chapters,
                chapter_count=probe.chapter_count,
                quality_id=eff_qid,
                quality_title=eff_qtitle,
                release_group=parsed.release_group,
                release_title=release_title,
                custom_format_score=0,
                duration_mismatch_overridden=duration_override_details is not None,
                files_manifest_json=json.dumps(manifest_entries),
                imported_at=now,
                updated_at=now,
            )
            session.add(asset_row)

            book_row = await session.get(Audiobook, book.id)
            assert book_row is not None
            book_row.status = "upgraded" if is_upgrade else "downloaded"
            book_row.folder_path = target_folder_abs
            book_row.updated_at = now

            evt = await self._import_service.record_history_event(
                session,
                media_type="audiobooks",
                event_type="upgraded" if is_upgrade else "imported",
                release_title=release_title,
                media_item_id=book.id,
                file_id=lib_row.file_id,
                quality_id=eff_qid,
                indexer_id=indexer_id,
                download_client_id=client_instance_id,
                source_path=str(source_root),
                destination_path=target_folder_abs,
                transfer_mode=used_transfer_mode,
                details={
                    "previous_quality_id": prev_quality,
                    "file_count": probe.file_count,
                    "format": probe.format,
                    "total_duration_seconds": round(probe.total_duration_seconds, 2),
                    "has_chapters": probe.has_chapters,
                    "chapter_count": probe.chapter_count,
                    "recycle_bin_paths": recycled_paths,
                    "duration_override": duration_override_details,
                },
            )
            history_ids.append(evt.event_id)
            await session.commit()

        if download_id is not None:
            await self._download_service.mark_imported(download_id)

        final_status: Literal["imported", "upgraded"] = "upgraded" if is_upgrade else "imported"
        await self._event_bus.publish(
            "import.completed",
            {
                "media_type": "audiobooks",
                "download_id": download_id,
                "audiobook_id": book.id,
                "status": final_status,
                "file_count": probe.file_count,
            },
            media_type="audiobooks",
        )
        return ImportResultDTO(
            status=final_status,
            recycle_bin_paths=recycled_paths,
            history_event_ids=history_ids,
            warnings=warnings,
        )

    # --- Existing Library Scanner & Organize/Rename (US3) ---

    async def scan_library_folder(
        self,
        session: AsyncSession,
        root_folder_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookLibraryScanResponse:
        rf = await session.get(AudiobooksRootFolder, root_folder_id)
        if rf is None:
            raise AudiobookNotFoundError(f"Audiobooks root folder '{root_folder_id}' not found.")

        # Collect already-tracked file paths so we only preview untracked books
        tracked_paths: set[str] = set()
        for asset in (await session.execute(select(AudiobookAsset))).scalars().all():
            for entry in json.loads(asset.files_manifest_json or "[]"):
                if isinstance(entry, dict) and entry.get("absolute_path"):
                    tracked_paths.add(entry["absolute_path"])

        groups = await self.scanner.scan_root_folder(Path(rf.path), tracked_paths=tracked_paths)

        candidates: list[AudiobookLibraryScanItem] = []
        for grp in groups:
            probe = grp.probe
            proposed: AudiobookLookupItem | None = None
            confidence: Literal["high", "medium", "low"] = "low"
            search_q = " ".join(
                p for p in (grp.inferred_author, grp.inferred_title) if p and p.strip()
            ).strip()
            if search_q:
                try:
                    hits = await self.lookup(
                        session, search_q, kind="audiobook", transport=transport
                    )
                    if hits:
                        proposed = hits[0]
                        if (
                            grp.inferred_title
                            and grp.inferred_title.casefold() in proposed.title.casefold()
                        ):
                            confidence = "high"
                        else:
                            confidence = "medium"
                except MetadataProviderUnavailableError:
                    grp.warnings.append(
                        "Metadata provider unavailable during scan; manual match needed."
                    )

            manifest_dtos: list[AudiobookManifestFileDTO] = []
            if probe is not None:
                for idx, fp in enumerate(probe.files, start=1):
                    try:
                        rel_p = str(fp.path.relative_to(Path(rf.path))).replace("\\", "/")
                    except ValueError:
                        rel_p = fp.path.name
                    manifest_dtos.append(
                        AudiobookManifestFileDTO(
                            part_number=idx,
                            relative_path=rel_p,
                            absolute_path=str(fp.path),
                            size_bytes=fp.size_bytes,
                            duration_seconds=round(fp.duration_seconds, 2),
                            codec=fp.codec,
                            bitrate_kbps=fp.bitrate_kbps,
                            sample_rate_hz=fp.sample_rate_hz,
                            channels=fp.channels,
                        )
                    )
            else:
                for idx, fpath in enumerate(grp.ordered_files, start=1):
                    manifest_dtos.append(
                        AudiobookManifestFileDTO(
                            part_number=idx,
                            relative_path=fpath.name,
                            absolute_path=str(fpath),
                            size_bytes=0,
                            duration_seconds=0.0,
                            codec="",
                            bitrate_kbps=0,
                        )
                    )

            candidates.append(
                AudiobookLibraryScanItem(
                    scan_key=grp.scan_key,
                    folder_path=str(grp.folder_path),
                    relative_folder_path=grp.relative_folder_path,
                    inferred_author=grp.inferred_author,
                    inferred_title=grp.inferred_title,
                    inferred_series=grp.inferred_series,
                    inferred_narrator=grp.inferred_narrator,
                    file_count=probe.file_count if probe else len(grp.ordered_files),
                    format=probe.format if probe else "AUDIO",
                    codec=probe.codec if probe else "",
                    total_size_bytes=probe.total_size_bytes if probe else 0,
                    total_duration_seconds=round(probe.total_duration_seconds, 2) if probe else 0.0,
                    avg_bitrate_kbps=probe.avg_bitrate_kbps if probe else 0,
                    has_chapters=probe.has_chapters if probe else False,
                    chapter_count=probe.chapter_count if probe else 0,
                    confidence=confidence,
                    warnings=list(grp.warnings),
                    proposed_match=proposed,
                    files=manifest_dtos,
                )
            )

        return AudiobookLibraryScanResponse(
            root_folder_id=rf.id,
            root_folder_path=rf.path,
            candidates=candidates,
        )

    async def commit_library_scan(
        self,
        session: AsyncSession,
        req: AudiobookLibraryCommitRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookLibraryCommitResponse:
        rf = await session.get(AudiobooksRootFolder, req.root_folder_id)
        if rf is None:
            raise AudiobookNotFoundError(
                f"Audiobooks root folder '{req.root_folder_id}' not found."
            )
        rf_path = Path(rf.path)

        imported_ids: list[str] = []
        skipped = 0
        warnings: list[str] = []

        for item in req.items:
            ordered = natural_sort_audio_paths(
                [Path(p) for p in item.file_paths], root=Path(item.folder_path)
            )
            try:
                probe = await self.inspector.probe_set(ordered)
            except AudioProbeError as exc:
                warnings.append(f"Skipped '{item.folder_path}': {exc}")
                skipped += 1
                continue

            title = item.title or probe.tag_hints.get("album") or Path(item.folder_path).name
            author_name = item.author_name or probe.tag_hints.get("artist") or "Unknown Author"
            narrators = item.narrators or (
                [probe.tag_hints["narrator"]] if probe.tag_hints.get("narrator") else []
            )
            dur_min = item.duration_minutes or (
                round(probe.total_duration_seconds / 60.0)
                if probe.total_duration_seconds > 0
                else None
            )

            author = await self._get_or_create_author(
                session,
                name=author_name,
                monitored=False,
                monitor_new_books="none",
                quality_profile_id=req.quality_profile_id,
                root_folder_id=rf.id,
                transport=transport,
            )
            try:
                detail = await self._create_audiobook_record(
                    session,
                    author=author,
                    title=title,
                    series_name=item.series_name,
                    series_position=item.series_position,
                    asin=item.asin,
                    narrators=narrators,
                    duration_minutes=dur_min,
                    is_abridged=item.is_abridged,
                    monitored=req.monitored,
                    quality_profile_id=req.quality_profile_id,
                    root_folder_id=rf.id,
                    transport=transport,
                )
            except AudiobookAlreadyExistsError as exc:
                warnings.append(str(exc))
                skipped += 1
                continue

            # Attach cohesive AudiobookAsset WITHOUT moving or modifying any file on disk (US3)
            qid, qtitle = _infer_quality_from_probe(probe)
            manifest: list[dict[str, Any]] = []
            for idx, fp in enumerate(probe.files, start=1):
                try:
                    rel_p = str(fp.path.relative_to(rf_path)).replace("\\", "/")
                except ValueError:
                    rel_p = fp.path.name
                manifest.append(
                    AudiobookManifestFileDTO(
                        part_number=idx,
                        relative_path=rel_p,
                        absolute_path=str(fp.path),
                        size_bytes=fp.size_bytes,
                        duration_seconds=round(fp.duration_seconds, 2),
                        codec=fp.codec,
                        bitrate_kbps=fp.bitrate_kbps,
                        sample_rate_hz=fp.sample_rate_hz,
                        channels=fp.channels,
                    ).model_dump()
                )
            try:
                rel_folder = str(Path(item.folder_path).relative_to(rf_path)).replace("\\", "/")
            except ValueError:
                rel_folder = Path(item.folder_path).name

            now = utcnow()
            lib_row = TrackedLibraryFile(
                media_type="audiobooks",
                media_item_id=detail.id,
                title=detail.title,
                year=detail.release_year,
                relative_path=manifest[0]["relative_path"],
                absolute_path=manifest[0]["absolute_path"],
                quality_id=qid,
                custom_formats_json="[]",
                release_title=Path(item.folder_path).name,
                size_bytes=probe.total_size_bytes,
                transfer_mode="copy",
                extra_tokens_json=json.dumps({"file_count": probe.file_count, "scanned": True}),
                imported_at=now,
                updated_at=now,
            )
            session.add(lib_row)
            await session.flush()

            asset_row = AudiobookAsset(
                audiobook_id=detail.id,
                edition_id=detail.selected_edition_id,
                tracked_file_id=lib_row.file_id,
                folder_path=item.folder_path,
                relative_folder_path=rel_folder,
                format=probe.format,
                codec=probe.codec,
                total_size_bytes=probe.total_size_bytes,
                total_duration_seconds=round(probe.total_duration_seconds, 2),
                avg_bitrate_kbps=probe.avg_bitrate_kbps,
                file_count=probe.file_count,
                has_chapters=probe.has_chapters,
                chapter_count=probe.chapter_count,
                quality_id=qid,
                quality_title=qtitle,
                release_title=Path(item.folder_path).name,
                files_manifest_json=json.dumps(manifest),
                imported_at=now,
                updated_at=now,
            )
            session.add(asset_row)

            book_row = await session.get(Audiobook, detail.id)
            assert book_row is not None
            book_row.status = "downloaded"
            book_row.folder_path = item.folder_path
            book_row.updated_at = now
            await session.commit()
            imported_ids.append(detail.id)

        return AudiobookLibraryCommitResponse(
            imported_count=len(imported_ids),
            skipped_count=skipped,
            audiobook_ids=imported_ids,
            warnings=warnings,
        )

    async def rename_preview(
        self,
        session: AsyncSession,
        audiobook_id: str,
    ) -> list[AudiobookRenamePreviewItem]:
        book = await session.get(Audiobook, audiobook_id)
        if book is None:
            raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
        author = await session.get(AudiobookAuthor, book.author_id)
        assert author is not None
        asset = (
            await session.execute(
                select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
            )
        ).scalar_one_or_none()
        if asset is None:
            return []
        ed = (
            await session.get(AudiobookEdition, book.selected_edition_id)
            if book.selected_edition_id
            else None
        )
        naming = await self._import_service.get_naming_config(session, "audiobooks")
        prefs = await self.get_preferences(session)

        manifest = json.loads(asset.files_manifest_json or "[]")
        total_parts = len(manifest)
        is_multi = total_parts > 1
        file_tpl = (
            widen_part_number_template(prefs.multi_file_format, total_parts)
            if is_multi
            else naming.file_format
        )
        eff_naming = NamingConfigDTO(
            media_type="audiobooks",
            rename_enabled=True,
            replace_illegal_characters=naming.replace_illegal_characters,
            colon_replacement=naming.colon_replacement,
            folder_format=naming.folder_format,
            file_format=file_tpl,
            updated_at=naming.updated_at,
        )
        parsed = self.parser.parse_release(asset.release_title or book.title)
        narr = ", ".join(json.loads(ed.narrators_json or "[]")) if ed else ""

        items: list[AudiobookRenamePreviewItem] = []
        for idx, entry in enumerate(manifest, start=1):
            src_path = Path(entry["absolute_path"])
            tokens = self.strategy.build_naming_tokens(
                parsed=parsed,
                title=book.title,
                year=book.release_year,
                extra_tokens={
                    "Author Name": author.name,
                    "Series": book.series_name or "",
                    "Series Position": book.series_position or "",
                    "Narrator": narr,
                    "ASIN": ed.asin if ed and ed.asin else "",
                    "Format": asset.format,
                    "PartNumber": idx,
                },
            )
            proposed_rel = NamingTemplateEngine.format_relative_path(
                eff_naming, tokens, extension=src_path.suffix
            ).relative_path
            cur_rel = str(entry.get("relative_path") or src_path.name)
            items.append(
                AudiobookRenamePreviewItem(
                    part_number=idx,
                    current_relative_path=cur_rel,
                    proposed_relative_path=proposed_rel,
                    changed=cur_rel != proposed_rel,
                )
            )
        return items

    async def apply_rename(
        self,
        session: AsyncSession,
        audiobook_id: str,
    ) -> AudiobookRenameApplyResponse:
        book = await session.get(Audiobook, audiobook_id)
        if book is None:
            raise AudiobookNotFoundError(f"Audiobook '{audiobook_id}' not found.")
        asset = (
            await session.execute(
                select(AudiobookAsset).where(AudiobookAsset.audiobook_id == book.id)
            )
        ).scalar_one_or_none()
        if asset is None:
            return AudiobookRenameApplyResponse(
                audiobook_id=book.id, files_renamed=0, new_folder_path=book.folder_path
            )
        _, root_path = await self._resolve_effective_root_folder(session, book.root_folder_id)
        if root_path is None:
            raise ImportBlockedError("No Audiobooks root folder configured for Organize/Rename.")

        preview = await self.rename_preview(session, audiobook_id)
        manifest = json.loads(asset.files_manifest_json or "[]")
        moves: list[tuple[Path, Path]] = []
        updated_manifest: list[dict[str, Any]] = []
        for entry, prev_item in zip(manifest, preview, strict=True):
            src = Path(entry["absolute_path"])
            dst = root_path / prev_item.proposed_relative_path
            moves.append((src, dst))
            new_entry = dict(entry)
            new_entry["relative_path"] = prev_item.proposed_relative_path
            new_entry["absolute_path"] = str(dst)
            updated_manifest.append(new_entry)

        changed = await asyncio.to_thread(_move_file_set_sync, moves, prune_root=root_path)
        new_folder = (
            str(Path(updated_manifest[0]["absolute_path"]).parent)
            if updated_manifest
            else book.folder_path
        )
        try:
            rel_folder = str(Path(new_folder).relative_to(root_path)).replace("\\", "/")
        except ValueError:
            rel_folder = Path(new_folder).name

        now = utcnow()
        asset.folder_path = new_folder
        asset.relative_folder_path = rel_folder
        asset.files_manifest_json = json.dumps(updated_manifest)
        asset.updated_at = now
        book.folder_path = new_folder
        book.updated_at = now
        if asset.tracked_file_id and updated_manifest:
            tf = await session.get(TrackedLibraryFile, asset.tracked_file_id)
            if tf is not None:
                tf.relative_path = updated_manifest[0]["relative_path"]
                tf.absolute_path = updated_manifest[0]["absolute_path"]
                tf.updated_at = now
        if changed > 0:
            await self._import_service.record_history_event(
                session,
                media_type="audiobooks",
                event_type="renamed",
                release_title=book.title,
                media_item_id=book.id,
                file_id=asset.tracked_file_id,
                destination_path=new_folder,
                details={"files_renamed": changed},
            )
        await session.commit()
        return AudiobookRenameApplyResponse(
            audiobook_id=book.id, files_renamed=changed, new_folder_path=new_folder
        )

    # --- Series, Wanted, Calendar & Bulk Management (US4) ---

    async def list_series(
        self,
        session: AsyncSession,
        *,
        author_id: str | None = None,
        search: str | None = None,
    ) -> list[AudiobookSeriesSummary]:
        books = await self.list_audiobooks(
            session, author_id=author_id, sort_by="series_position", sort_dir="asc"
        )
        grouped: dict[tuple[str, str], list[AudiobookSummary]] = {}
        for b in books:
            if not b.series_name:
                continue
            if (
                search
                and search.strip().lower() not in b.series_name.lower()
                and search.strip().lower() not in b.author_name.lower()
            ):
                continue
            grouped.setdefault((b.author_id, b.series_name), []).append(b)

        out: list[AudiobookSeriesSummary] = []
        for (aid, sname), sbooks in sorted(grouped.items(), key=lambda kv: kv[0][1].casefold()):
            sbooks.sort(
                key=lambda x: (_parse_series_num(x.series_position) or 999999.0, x.sort_title)
            )
            dl_cnt = sum(1 for b in sbooks if b.has_asset)
            up_cnt = sum(1 for b in sbooks if not b.has_asset and b.status == "upcoming")
            miss_cnt = sum(1 for b in sbooks if not b.has_asset and b.status == "missing")
            owned_dur = sum(b.asset_total_duration_seconds for b in sbooks if b.has_asset)
            narrators = sorted({n for b in sbooks for n in b.narrators if n})
            out.append(
                AudiobookSeriesSummary(
                    series_name=sname,
                    author_id=aid,
                    author_name=sbooks[0].author_name,
                    total_books=len(sbooks),
                    downloaded_books=dl_cnt,
                    missing_books=miss_cnt,
                    upcoming_books=up_cnt,
                    total_owned_duration_seconds=round(owned_dur, 2),
                    narrators=narrators,
                    books=sbooks,
                )
            )
        return out

    async def list_wanted_missing(self, session: AsyncSession) -> list[AudiobookSummary]:
        return await self.list_audiobooks(
            session, status="missing", monitored=True, sort_by="sort_title"
        )

    async def list_wanted_cutoff_unmet(self, session: AsyncSession) -> list[AudiobookSummary]:
        all_monitored = await self.list_audiobooks(session, monitored=True)
        profiles = {
            p.profile_id: p
            for p in await self._decision_service.list_quality_profiles(session, "audiobooks")
        }
        assets = {
            a.audiobook_id: a
            for a in (await session.execute(select(AudiobookAsset))).scalars().all()
        }
        unmet: list[AudiobookSummary] = []
        for summary in all_monitored:
            asset = assets.get(summary.id)
            if asset is None:
                continue
            prof = profiles.get(summary.quality_profile_id or "")
            if prof is None or not prof.upgrade_allowed:
                continue
            rank_map: dict[str, int] = {}
            cutoff_rank = 0
            for idx, item in enumerate(prof.items, start=1):
                for qid in item.quality_ids:
                    rank_map[qid] = idx
                if item.id == prof.cutoff_quality_id or prof.cutoff_quality_id in item.quality_ids:
                    cutoff_rank = idx
            cur_rank = rank_map.get(asset.quality_id, 0)
            if cutoff_rank > 0 and cur_rank < cutoff_rank:
                unmet.append(summary)
        return unmet

    async def wanted_batch_search(
        self,
        session: AsyncSession,
        req: AudiobookWantedBatchSearchRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AudiobookWantedBatchSearchResponse:
        if req.audiobook_ids:
            target_ids = list(req.audiobook_ids)
        elif req.mode == "cutoff_unmet":
            target_ids = [b.id for b in await self.list_wanted_cutoff_unmet(session)]
        else:
            target_ids = [b.id for b in await self.list_wanted_missing(session)]

        results: list[AudiobookAutoSearchResult] = []
        grabbed = 0
        for bid in target_ids:
            try:
                res = await self.auto_search_audiobook(bid, transport=transport)
                results.append(res)
                if res.grabbed:
                    grabbed += 1
            except Exception as exc:
                results.append(
                    AudiobookAutoSearchResult(
                        audiobook_id=bid,
                        candidates_evaluated=0,
                        grabbed=False,
                        message=redact_string(str(exc)),
                    )
                )
        return AudiobookWantedBatchSearchResponse(
            searched_count=len(results),
            grabbed_count=grabbed,
            results=results,
        )

    async def list_calendar_events(
        self,
        session: AsyncSession,
        *,
        start: date | None = None,
        end: date | None = None,
        include_unmonitored: bool = False,
    ) -> list[AudiobookCalendarEvent]:
        eff_start = start or (date.today() - timedelta(days=7))
        eff_end = end or (date.today() + timedelta(days=90))
        books = await self.list_audiobooks(
            session,
            monitored=None if include_unmonitored else True,
            sort_by="release_date",
        )
        events: list[AudiobookCalendarEvent] = []
        for b in books:
            if b.release_date is None:
                continue
            if eff_start <= b.release_date <= eff_end:
                events.append(
                    AudiobookCalendarEvent(
                        audiobook_id=b.id,
                        title=b.title,
                        author_name=b.author_name,
                        series_name=b.series_name,
                        series_position=b.series_position,
                        narrators=b.narrators,
                        duration_minutes=b.duration_minutes,
                        release_date=b.release_date,
                        status=b.status,
                        monitored=b.monitored,
                        cover_url=b.cover_url,
                    )
                )
        return events

    async def render_calendar_ics(
        self,
        session: AsyncSession,
        *,
        past_days: int = 7,
        future_days: int = 90,
        include_unmonitored: bool = False,
    ) -> str:
        today = date.today()
        events = await self.list_calendar_events(
            session,
            start=today - timedelta(days=past_days),
            end=today + timedelta(days=future_days),
            include_unmonitored=include_unmonitored,
        )
        return build_audiobooks_ical(events)

    async def bulk_edit(
        self,
        session: AsyncSession,
        req: AudiobookBulkEditRequest,
    ) -> AudiobookBulkActionResponse:
        rows = (
            (await session.execute(select(Audiobook).where(Audiobook.id.in_(req.audiobook_ids))))
            .scalars()
            .all()
        )
        new_rf: AudiobooksRootFolder | None = None
        if req.root_folder_id is not None:
            new_rf = await session.get(AudiobooksRootFolder, req.root_folder_id)
            if new_rf is None:
                raise AudiobookNotFoundError(f"Root folder '{req.root_folder_id}' not found.")

        authors = {
            a.id: a for a in (await session.execute(select(AudiobookAuthor))).scalars().all()
        }
        now = utcnow()
        affected: list[str] = []
        for book in rows:
            if req.monitored is not None:
                book.monitored = req.monitored
            if req.quality_profile_id is not None:
                book.quality_profile_id = req.quality_profile_id
            if req.tags is not None:
                existing_tags = set(json.loads(book.tags_json or "[]"))
                incoming = {t.strip() for t in req.tags if t.strip()}
                if req.tag_mode == "add":
                    merged = existing_tags | incoming
                elif req.tag_mode == "remove":
                    merged = existing_tags - incoming
                else:
                    merged = incoming
                book.tags_json = json.dumps(sorted(merged))
            if new_rf is not None and book.root_folder_id != new_rf.id:
                old_rf = (
                    await session.get(AudiobooksRootFolder, book.root_folder_id)
                    if book.root_folder_id
                    else None
                )
                book.root_folder_id = new_rf.id
                author = authors.get(book.author_id)
                book.folder_path = await self._compute_book_folder_path(
                    session,
                    author_name=author.name if author else "Unknown Author",
                    title=book.title,
                    series_name=book.series_name,
                    series_position=book.series_position,
                    release_year=book.release_year,
                    narrator=None,
                    asin=None,
                    root_folder_id=new_rf.id,
                )
                if req.move_files:
                    await self._move_asset_to_root(
                        session, book, Path(new_rf.path), Path(old_rf.path) if old_rf else None
                    )
            book.updated_at = now
            affected.append(book.id)

        await session.commit()
        return AudiobookBulkActionResponse(affected_count=len(affected), audiobook_ids=affected)

    async def bulk_delete(
        self,
        session: AsyncSession,
        req: AudiobookBulkDeleteRequest,
    ) -> AudiobookBulkActionResponse:
        rows = (
            (await session.execute(select(Audiobook).where(Audiobook.id.in_(req.audiobook_ids))))
            .scalars()
            .all()
        )
        settings = (
            await self._import_service.get_import_settings(session, "audiobooks")
            if req.delete_files
            else None
        )
        affected: list[str] = []
        for book in rows:
            if settings is not None:
                await self._delete_audiobook_files(session, book, settings)
            await self._cleanup_tracked_library_files(session, book.id)
            affected.append(book.id)
            await session.delete(book)
        await session.commit()
        return AudiobookBulkActionResponse(affected_count=len(affected), audiobook_ids=affected)

    # --- Background Jobs (US4) ---

    async def run_metadata_refresh(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> int:
        async with self._db.session() as session:
            author_ids = [
                row[0]
                for row in (
                    await session.execute(
                        select(AudiobookAuthor.id).where(AudiobookAuthor.monitored.is_(True))
                    )
                ).all()
            ]
            book_ids = [row[0] for row in (await session.execute(select(Audiobook.id))).all()]

        refreshed = 0
        for aid in author_ids:
            async with self._db.session() as session:
                with contextlib.suppress(Exception):
                    await self.refresh_author(session, aid, transport=transport)
                    refreshed += 1
        for bid in book_ids:
            async with self._db.session() as session:
                with contextlib.suppress(Exception):
                    await self.refresh_audiobook(session, bid, transport=transport)
                    refreshed += 1
        return refreshed

    async def run_disk_sync(self) -> int:
        """Read-only verification of tracked AudiobookAsset manifests & status rollovers."""
        async with self._db.session() as session:
            books = (await session.execute(select(Audiobook))).scalars().all()
            assets = {
                a.audiobook_id: a
                for a in (await session.execute(select(AudiobookAsset))).scalars().all()
            }
            updated = 0
            for book in books:
                asset = assets.get(book.id)
                if asset is not None:
                    manifest = json.loads(asset.files_manifest_json or "[]")
                    paths = [
                        Path(e["absolute_path"])
                        for e in manifest
                        if isinstance(e, dict) and e.get("absolute_path")
                    ]
                    def _all_exist_sync(ps: list[Path]) -> bool:
                        return bool(ps) and all(p.exists() for p in ps)

                    all_exist = await asyncio.to_thread(_all_exist_sync, paths)
                    if not all_exist:
                        await session.delete(asset)
                        book.status = _compute_status(
                            has_asset=False,
                            is_upgraded=False,
                            release_date=book.release_date,
                        )
                        book.updated_at = utcnow()
                        updated += 1
                else:
                    new_status = _compute_status(
                        has_asset=False, is_upgraded=False, release_date=book.release_date
                    )
                    if book.status != new_status:
                        book.status = new_status
                        book.updated_at = utcnow()
                        updated += 1
            await session.commit()
            return updated
