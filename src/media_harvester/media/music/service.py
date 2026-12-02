"""Music Media Module domain orchestration service (`009-media-music`, Lidarr Parity).

Implements all four Music User Stories strictly within the isolated `music` domain:
- US1: Zero-key MusicBrainz search/details, Cover Art Archive internal-only caching under
  `<data_dir>/cache/music/artwork/`, Metadata Profiles (seeded + Q3 unowned retroactivity),
  Music Root Folders, 4-level Artist -> Album -> Album Release -> Track hierarchy, and
  Album Release edition switching.
- US2: Artist/Album automatic search, Interactive Search, Music RSS candidate evaluation,
  Grab delegation (`harvester-music`), failed-download fallback, strictly read-only `mutagen`
  audio/tag probing, weighted Album Release edition matching, Q1 real-probed quality checks
  (catching fake/transcoded lossy-as-lossless while allowing profile-valid bit-depth variances),
  Q2 `Incomplete Album` blocking + audited Manual Import `Import Partial Album` override,
  byte-identical torrent hardlinks / atomic usenet moves, atomic all-or-nothing album upgrades
  via Music recycle bin (zero hybrid folders), and optional allowlisted companion files.
- US3: Multi-Disc & Various Artists naming (`Q4`), two-step strictly read-only Library Import
  Scanner (Step 1 preview + Step 2 commit supporting MusicBrainz matches and Q5 explicit
  opt-in local tag-derived records skipped by `music.metadata_refresh`), Organize/Rename
  preview & apply, and `music.disk_sync` vanished-track cleanup.
- US4: Music Release Calendar JSON & RFC 5545 `.ics`, Wanted (Missing & Cutoff Unmet) + batch
  search, atomic Bulk Edit (<2s for 100 artists) & Bulk Delete, and isolated Music Settings.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import uuid
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Literal, cast

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import TrackedDownload
from media_harvester.core.decisions.models import DecisionContext
from media_harvester.core.decisions.service import DecisionProfileService
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.events import EventBus
from media_harvester.core.importing.models import (
    ColonReplacementMode,
    ImportResultDTO,
    TrackedLibraryFileDTO,
    TransferMode,
)
from media_harvester.core.importing.service import ImportPipelineService
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.plugins.contracts import (
    PluginContext,
    ReleaseCandidate,
    SearchQuery,
)
from media_harvester.core.plugins.guard import PluginExecutionGuard
from media_harvester.core.plugins.service import PluginInstanceService
from media_harvester.media.music.audio_probe import (
    ProbedAudioTrack,
    UnreadableAudioError,
    probe_audio_file,
)
from media_harvester.media.music.calendar import serialize_music_calendar_ics
from media_harvester.media.music.db_models import (
    MusicAlbum,
    MusicAlbumRelease,
    MusicArtist,
    MusicMetadataProfile,
    MusicRootFolder,
    MusicSettings,
    MusicTrack,
    MusicTrackFile,
)
from media_harvester.media.music.health import MusicHealthCheck
from media_harvester.media.music.matcher import (
    CandidateReleaseEdition,
    CandidateTrackSlot,
    select_best_edition,
    verify_probed_album_quality,
)
from media_harvester.media.music.metadata_providers import (
    CANONICAL_VARIOUS_ARTISTS_MBID,
    MusicBrainzConfig,
    MusicBrainzMetadataProviderPlugin,
)
from media_harvester.media.music.monitoring import (
    STARTER_METADATA_PROFILES,
    album_matches_profile_row,
    apply_artist_monitor_policy,
    discography_group_label,
    parse_json_str_list,
    reevaluate_unowned_albums,
)
from media_harvester.media.music.naming import (
    DEFAULT_ALBUM_FOLDER_FORMAT,
    DEFAULT_ARTIST_FOLDER_FORMAT,
    DEFAULT_COMPANION_EXTENSIONS,
    DEFAULT_MULTI_DISC_TRACK_FORMAT,
    DEFAULT_STANDARD_TRACK_FORMAT,
    DEFAULT_VARIOUS_ARTISTS_TRACK_FORMAT,
    MusicNamingConfig,
    MusicTrackNamingContext,
    build_music_naming_preview,
    render_artist_folder,
    render_music_track_relative_path,
    validate_companion_extensions,
)
from media_harvester.media.music.parser import (
    MusicMediaParser,
)
from media_harvester.media.music.scanner import scan_music_directory_readonly
from media_harvester.media.music.schemas import (
    AlbumStatus,
    MusicAlbumDetailDTO,
    MusicAlbumReleaseDTO,
    MusicAlbumSummaryDTO,
    MusicAlbumUpdate,
    MusicArtistCreate,
    MusicArtistDetailDTO,
    MusicArtistSummaryDTO,
    MusicArtistUpdate,
    MusicAutoSearchResponse,
    MusicBulkDeleteRequest,
    MusicBulkDeleteResponse,
    MusicBulkEditRequest,
    MusicBulkEditResponse,
    MusicCalendarEventDTO,
    MusicGrabRequest,
    MusicGrabResponse,
    MusicInteractiveSearchResponse,
    MusicLibraryCommitRequest,
    MusicLibraryCommitResponse,
    MusicLibraryScanAlbumItem,
    MusicLibraryScanRequest,
    MusicLibraryScanResponse,
    MusicManualImportRequest,
    MusicManualImportResponse,
    MusicMetadataProfileCreate,
    MusicMetadataProfileDTO,
    MusicMetadataProfileUpdate,
    MusicNamingPreviewItem,
    MusicNamingPreviewRequest,
    MusicNamingPreviewResponse,
    MusicOrganizeApplyResponse,
    MusicOrganizeItem,
    MusicOrganizePreviewResponse,
    MusicOrganizeRequest,
    MusicRootFolderCreate,
    MusicRootFolderDTO,
    MusicSearchCandidateDTO,
    MusicSearchResultDTO,
    MusicSettingsDTO,
    MusicSettingsUpdate,
    MusicTrackDTO,
    MusicTrackFileDTO,
    MusicWantedListResponse,
    MusicWantedSearchRequest,
)
from media_harvester.media.music.strategy import (
    MUSIC_AUDIO_EXTENSIONS,
    MusicImportStrategy,
    find_allowlisted_companion_files,
)

logger = structlog.get_logger(__name__)


class MusicNotFoundError(LookupError):
    """Raised when a Music Artist, Album, Release, TrackFile, Profile, or Root Folder is missing."""


class MusicConflictError(ValueError):
    """Raised on duplicate Artist/RootFolder/MetadataProfile or deleting an in-use resource."""


class MusicMetadataUnavailableError(RuntimeError):
    """Raised when no enabled MusicBrainz provider can satisfy a lookup or refresh."""


def _parse_iso_date(raw: Any) -> date | None:
    if isinstance(raw, date):
        return raw
    if not raw:
        return None
    text = str(raw).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _compute_disk_usage_sync(path_str: str) -> tuple[bool, int, int]:
    p = Path(path_str)
    if not p.exists() or not p.is_dir():
        return (False, 0, 0)
    try:
        usage = shutil.disk_usage(p)
        return (True, int(usage.free), int(usage.total))
    except OSError:
        return (False, 0, 0)


def _norm_path_key(raw: str) -> str:
    return raw.replace("\\", "/").rstrip("/")


def _transfer_file_sync(src: Path, dst: Path, mode: TransferMode) -> TransferMode:
    """Transfer a file without modifying source audio bytes (Principles II & VI)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    if mode == "hardlink":
        try:
            os.link(src, dst)
            return "hardlink"
        except OSError:
            shutil.copy2(src, dst)
            return "copy"
    if mode == "move":
        try:
            os.replace(src, dst)
            return "move"
        except OSError:
            tmp_dst = dst.with_suffix(dst.suffix + ".mh_tmp")
            shutil.copy2(src, tmp_dst)
            os.replace(tmp_dst, dst)
            src.unlink(missing_ok=True)
            return "move"
    tmp_dst = dst.with_suffix(dst.suffix + ".mh_tmp")
    shutil.copy2(src, tmp_dst)
    os.replace(tmp_dst, dst)
    return "copy"


def _move_to_recycle_or_unlink_sync(file_path: Path, recycle_bin: str | None) -> str | None:
    if not file_path.exists():
        return None
    if recycle_bin and recycle_bin.strip():
        rec_root = Path(recycle_bin.strip())
        rec_root.mkdir(parents=True, exist_ok=True)
        unique_name = f"{uuid.uuid4().hex[:8]}_{file_path.name}"
        target = rec_root / unique_name
        try:
            shutil.move(str(file_path), str(target))
            return str(target)
        except OSError:
            shutil.copy2(file_path, target)
            file_path.unlink(missing_ok=True)
            return str(target)
    file_path.unlink(missing_ok=True)
    return None


def _safe_artwork_key(kind: str, raw_id: str, ext: str = ".jpg") -> str:
    safe_id = "".join(c for c in raw_id if c.isalnum() or c in "-_")
    return f"{kind}/{safe_id}{ext}"


def _write_bytes_sync(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class MusicService:
    """Self-contained Music Media Module service (`009-media-music`)."""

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
        parser: MusicMediaParser | None = None,
        strategy: MusicImportStrategy | None = None,
        health_check: MusicHealthCheck | None = None,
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
        self._parser = parser or MusicMediaParser()
        self._strategy = strategy or MusicImportStrategy()
        self._health_check = health_check
        self._mb_plugin = MusicBrainzMetadataProviderPlugin()
        self._artwork_cache_dir = Path(config.data_dir) / "cache" / "music" / "artwork"

    # ------------------------------------------------------------------
    # Startup Seeding (Strictly When Music Enabled)
    # ------------------------------------------------------------------

    async def seed_defaults(self, session: AsyncSession) -> None:
        """Idempotently seed starter Metadata Profiles, Music Settings & zero-key MusicBrainz."""
        now = utcnow()
        existing_profiles = (await session.execute(select(MusicMetadataProfile))).scalars().all()
        if not existing_profiles:
            for seed in STARTER_METADATA_PROFILES:
                session.add(
                    MusicMetadataProfile(
                        name=seed.name,
                        primary_types_json=json.dumps(list(seed.primary_types)),
                        allowed_secondary_types_json=json.dumps(list(seed.allowed_secondary_types)),
                        excluded_secondary_types_json=json.dumps(
                            list(seed.excluded_secondary_types)
                        ),
                        is_default=seed.is_default,
                        created_at=now,
                        updated_at=now,
                    )
                )

        existing_settings = await session.get(MusicSettings, "default")
        if existing_settings is None:
            session.add(
                MusicSettings(
                    id="default",
                    artist_folder_format=DEFAULT_ARTIST_FOLDER_FORMAT,
                    album_folder_format=DEFAULT_ALBUM_FOLDER_FORMAT,
                    standard_track_format=DEFAULT_STANDARD_TRACK_FORMAT,
                    multi_disc_track_format=DEFAULT_MULTI_DISC_TRACK_FORMAT,
                    various_artists_track_format=DEFAULT_VARIOUS_ARTISTS_TRACK_FORMAT,
                    colon_replacement="space_dash",
                    companion_file_extensions_json=json.dumps(list(DEFAULT_COMPANION_EXTENSIONS)),
                    updated_at=now,
                )
            )

        await session.flush()

        # Auto-seed zero-key MusicBrainz provider if none exists yet
        resolved = await self._plugin_service.resolve_instances(
            session, category="metadata", media_type="music"
        )
        if not any(r.dto.plugin_id == "musicbrainz" for r in resolved):
            with contextlib.suppress(Exception):
                await self._plugin_service.create_instance(
                    session,
                    plugin_id="musicbrainz",
                    display_name="MusicBrainz",
                    settings={},
                    enabled=True,
                    media_types=["music"],
                )
        await session.commit()

    # ------------------------------------------------------------------
    # Internal Helpers: Provider, Settings, Artwork Cache, Quality
    # ------------------------------------------------------------------

    async def _resolve_musicbrainz(
        self,
        session: AsyncSession,
    ) -> tuple[str, MusicBrainzConfig]:
        resolved = await self._plugin_service.resolve_instances(
            session, category="metadata", media_type="music"
        )
        for inst in resolved:
            if inst.dto.plugin_id == "musicbrainz" and inst.dto.enabled:
                cfg = MusicBrainzConfig.model_validate(inst.validated_config)
                return (inst.dto.instance_id, cfg)
        raise MusicMetadataUnavailableError(
            "No enabled MusicBrainz metadata provider is configured in Music Settings."
        )

    def _artwork_url_for(self, cache_key: str | None) -> str | None:
        if not cache_key:
            return None
        return f"/api/v1/music/artwork/{cache_key}"

    def resolve_cached_artwork_path(self, kind: str, key: str) -> Path | None:
        safe_kind = "".join(c for c in kind if c.isalnum() or c in "-_")
        safe_key = "".join(c for c in key if c.isalnum() or c in "-_.")
        if not safe_kind or not safe_key or ".." in safe_key:
            return None
        candidate = (self._artwork_cache_dir / safe_kind / safe_key).resolve()
        root = self._artwork_cache_dir.resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return None
        return candidate if candidate.is_file() else None

    async def _cache_release_group_cover(
        self,
        cfg: MusicBrainzConfig,
        ctx: PluginContext,
        release_group_mbid: str,
    ) -> str | None:
        if not cfg.fetch_cover_art or not release_group_mbid:
            return None
        result = await self._mb_plugin.fetch_cover_art(cfg, ctx, release_group_mbid)
        if result is None:
            return None
        img_bytes, ext = result
        cache_key = _safe_artwork_key("release-group", release_group_mbid, ext)
        target = self._artwork_cache_dir / cache_key
        await asyncio.to_thread(_write_bytes_sync, target, img_bytes)
        return cache_key

    async def _get_music_settings_row(self, session: AsyncSession) -> MusicSettings:
        row = await session.get(MusicSettings, "default")
        if row is None:
            row = MusicSettings(
                id="default",
                artist_folder_format=DEFAULT_ARTIST_FOLDER_FORMAT,
                album_folder_format=DEFAULT_ALBUM_FOLDER_FORMAT,
                standard_track_format=DEFAULT_STANDARD_TRACK_FORMAT,
                multi_disc_track_format=DEFAULT_MULTI_DISC_TRACK_FORMAT,
                various_artists_track_format=DEFAULT_VARIOUS_ARTISTS_TRACK_FORMAT,
                colon_replacement="space_dash",
                companion_file_extensions_json=json.dumps(list(DEFAULT_COMPANION_EXTENSIONS)),
                updated_at=utcnow(),
            )
            session.add(row)
            await session.flush()
        return row

    def _naming_config_from_row(self, row: MusicSettings) -> MusicNamingConfig:
        colon = cast(ColonReplacementMode, row.colon_replacement)
        return MusicNamingConfig(
            artist_folder_format=row.artist_folder_format,
            album_folder_format=row.album_folder_format,
            standard_track_format=row.standard_track_format,
            multi_disc_track_format=row.multi_disc_track_format,
            various_artists_track_format=row.various_artists_track_format,
            colon_replacement=colon,
        )

    async def _get_default_quality_profile_id(self, session: AsyncSession) -> str:
        profiles = await self._decision_service.list_quality_profiles(session, "music")
        if not profiles:
            await self._decision_service.seed_defaults_for_media_type(session, "music")
            profiles = await self._decision_service.list_quality_profiles(session, "music")
        default = next((p for p in profiles if p.is_default), profiles[0])
        return default.profile_id

    async def _get_default_metadata_profile(self, session: AsyncSession) -> MusicMetadataProfile:
        profiles = (await session.execute(select(MusicMetadataProfile))).scalars().all()
        if not profiles:
            await self.seed_defaults(session)
            profiles = (await session.execute(select(MusicMetadataProfile))).scalars().all()
        return next((p for p in profiles if p.is_default), profiles[0])

    async def _get_default_root_folder(self, session: AsyncSession) -> MusicRootFolder:
        rows = (await session.execute(select(MusicRootFolder))).scalars().all()
        if not rows:
            raise MusicNotFoundError(
                "No Music Root Folder is configured. Add one under Music Settings first."
            )
        return next((r for r in rows if r.is_default), rows[0])

    async def _quality_ranks_and_profile(
        self,
        session: AsyncSession,
        quality_profile_id: str,
    ) -> tuple[dict[str, int], set[str], str]:
        qdefs = await self._decision_service.list_quality_definitions(session, "music")
        ranks = {q.quality_id: q.rank for q in qdefs}
        profiles = await self._decision_service.list_quality_profiles(session, "music")
        profile = next((p for p in profiles if p.profile_id == quality_profile_id), None)
        if profile is None and profiles:
            profile = next((p for p in profiles if p.is_default), profiles[0])
        allowed: set[str] = set()
        cutoff = "flac_16bit"
        if profile is not None:
            cutoff = profile.cutoff_quality_id
            for item in profile.items:
                if item.allowed:
                    allowed.update(item.quality_ids)
        return (ranks, allowed, cutoff)

    # ------------------------------------------------------------------
    # Root Folders CRUD (`FR-009`)
    # ------------------------------------------------------------------

    async def list_root_folders(self) -> list[MusicRootFolderDTO]:
        async with self._db.session() as session:
            rows = (
                (await session.execute(select(MusicRootFolder).order_by(MusicRootFolder.path)))
                .scalars()
                .all()
            )
            counts_rows = (
                await session.execute(
                    select(MusicArtist.root_folder_id, func.count(MusicArtist.id)).group_by(
                        MusicArtist.root_folder_id
                    )
                )
            ).all()
            counts = {str(rf_id): int(cnt) for rf_id, cnt in counts_rows}

        result: list[MusicRootFolderDTO] = []
        for row in rows:
            accessible, free_b, total_b = await asyncio.to_thread(
                _compute_disk_usage_sync, row.path
            )
            result.append(
                MusicRootFolderDTO(
                    id=row.id,
                    path=row.path,
                    label=row.label,
                    is_default=row.is_default,
                    accessible=accessible,
                    free_space_bytes=free_b,
                    total_space_bytes=total_b,
                    artist_count=counts.get(row.id, 0),
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
            )
        return result

    async def create_root_folder(self, req: MusicRootFolderCreate) -> MusicRootFolderDTO:
        raw_path = Path(req.path.strip())
        if not raw_path.is_absolute():
            raise MusicConflictError("Music Root Folder path must be absolute.")
        resolved = await asyncio.to_thread(raw_path.resolve)
        if not await asyncio.to_thread(resolved.exists):
            if req.create_if_missing:
                await asyncio.to_thread(resolved.mkdir, parents=True, exist_ok=True)
            else:
                raise MusicConflictError(f"Music Root Folder path does not exist: {resolved}")
        if not await asyncio.to_thread(resolved.is_dir):
            raise MusicConflictError(f"Music Root Folder path is not a directory: {resolved}")

        norm_path = str(resolved)
        async with self._db.session() as session:
            existing = (await session.execute(select(MusicRootFolder))).scalars().all()
            for rf in existing:
                if rf.path == norm_path:
                    raise MusicConflictError(f"Music Root Folder already exists: {norm_path}")
                try:
                    resolved.relative_to(Path(rf.path))
                    raise MusicConflictError(
                        f"Music Root Folder '{norm_path}' cannot be nested inside '{rf.path}'"
                    )
                except ValueError:
                    pass

            make_default = req.is_default or len(existing) == 0
            if make_default:
                for rf in existing:
                    rf.is_default = False

            now = utcnow()
            row = MusicRootFolder(
                path=norm_path,
                label=req.label.strip(),
                is_default=make_default,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            rf_id = row.id
            created_at = row.created_at
            updated_at = row.updated_at

        accessible, free_b, total_b = await asyncio.to_thread(_compute_disk_usage_sync, norm_path)
        return MusicRootFolderDTO(
            id=rf_id,
            path=norm_path,
            label=req.label.strip(),
            is_default=make_default,
            accessible=accessible,
            free_space_bytes=free_b,
            total_space_bytes=total_b,
            artist_count=0,
            created_at=created_at,
            updated_at=updated_at,
        )

    async def delete_root_folder(self, folder_id: str) -> None:
        async with self._db.session() as session:
            row = await session.get(MusicRootFolder, folder_id)
            if row is None:
                raise MusicNotFoundError(f"Music Root Folder '{folder_id}' not found.")
            in_use = (
                await session.execute(
                    select(func.count(MusicArtist.id)).where(
                        MusicArtist.root_folder_id == folder_id
                    )
                )
            ).scalar_one()
            if in_use > 0:
                raise MusicConflictError(
                    f"Cannot delete Music Root Folder '{row.path}' "
                    f"while {in_use} artist(s) reference it."
                )
            was_default = row.is_default
            await session.delete(row)
            await session.flush()
            if was_default:
                other = (
                    await session.execute(select(MusicRootFolder).limit(1))
                ).scalar_one_or_none()
                if other is not None:
                    other.is_default = True
            await session.commit()

    # ------------------------------------------------------------------
    # Metadata Profiles CRUD + Q3 Retroactivity (`FR-003`)
    # ------------------------------------------------------------------

    async def list_metadata_profiles(self) -> list[MusicMetadataProfileDTO]:
        async with self._db.session() as session:
            rows = (
                (
                    await session.execute(
                        select(MusicMetadataProfile).order_by(
                            MusicMetadataProfile.is_default.desc(),
                            MusicMetadataProfile.name,
                        )
                    )
                )
                .scalars()
                .all()
            )
            counts_rows = (
                await session.execute(
                    select(MusicArtist.metadata_profile_id, func.count(MusicArtist.id)).group_by(
                        MusicArtist.metadata_profile_id
                    )
                )
            ).all()
            counts = {str(pid): int(cnt) for pid, cnt in counts_rows}

        return [
            MusicMetadataProfileDTO(
                id=r.id,
                name=r.name,
                primary_types=parse_json_str_list(r.primary_types_json),
                allowed_secondary_types=parse_json_str_list(r.allowed_secondary_types_json),
                excluded_secondary_types=parse_json_str_list(r.excluded_secondary_types_json),
                is_default=r.is_default,
                artist_count=counts.get(r.id, 0),
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
            for r in rows
        ]

    async def create_metadata_profile(
        self, req: MusicMetadataProfileCreate
    ) -> MusicMetadataProfileDTO:
        async with self._db.session() as session:
            dup = (
                await session.execute(
                    select(MusicMetadataProfile).where(
                        MusicMetadataProfile.name == req.name.strip()
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise MusicConflictError(f"Metadata Profile '{req.name.strip()}' already exists.")
            if req.is_default:
                for other in (await session.execute(select(MusicMetadataProfile))).scalars().all():
                    other.is_default = False
            now = utcnow()
            row = MusicMetadataProfile(
                name=req.name.strip(),
                primary_types_json=json.dumps(list(req.primary_types)),
                allowed_secondary_types_json=json.dumps(list(req.allowed_secondary_types)),
                excluded_secondary_types_json=json.dumps(list(req.excluded_secondary_types)),
                is_default=req.is_default,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return MusicMetadataProfileDTO(
                id=row.id,
                name=row.name,
                primary_types=list(req.primary_types),
                allowed_secondary_types=list(req.allowed_secondary_types),
                excluded_secondary_types=list(req.excluded_secondary_types),
                is_default=row.is_default,
                artist_count=0,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )

    async def _reevaluate_artists_unowned_albums(
        self,
        session: AsyncSession,
        artist_ids: list[str],
        profile: MusicMetadataProfile,
    ) -> int:
        if not artist_ids:
            return 0
        albums = (
            (await session.execute(select(MusicAlbum).where(MusicAlbum.artist_id.in_(artist_ids))))
            .scalars()
            .all()
        )
        if not albums:
            return 0
        album_ids = [a.id for a in albums]
        owned_rows = (
            (
                await session.execute(
                    select(MusicTrackFile.album_id)
                    .where(MusicTrackFile.album_id.in_(album_ids))
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        owned_ids = set(owned_rows)
        return reevaluate_unowned_albums(
            albums=list(albums),
            profile=profile,
            owned_album_ids=owned_ids,
        )

    async def update_metadata_profile(
        self, profile_id: str, req: MusicMetadataProfileUpdate
    ) -> MusicMetadataProfileDTO:
        async with self._db.session() as session:
            row = await session.get(MusicMetadataProfile, profile_id)
            if row is None:
                raise MusicNotFoundError(f"Metadata Profile '{profile_id}' not found.")
            rules_changed = False
            if req.name is not None and req.name.strip() != row.name:
                dup = (
                    await session.execute(
                        select(MusicMetadataProfile).where(
                            MusicMetadataProfile.name == req.name.strip(),
                            MusicMetadataProfile.id != profile_id,
                        )
                    )
                ).scalar_one_or_none()
                if dup is not None:
                    raise MusicConflictError(
                        f"Metadata Profile '{req.name.strip()}' already exists."
                    )
                row.name = req.name.strip()
            if req.primary_types is not None:
                row.primary_types_json = json.dumps(list(req.primary_types))
                rules_changed = True
            if req.allowed_secondary_types is not None:
                row.allowed_secondary_types_json = json.dumps(list(req.allowed_secondary_types))
                rules_changed = True
            if req.excluded_secondary_types is not None:
                row.excluded_secondary_types_json = json.dumps(list(req.excluded_secondary_types))
                rules_changed = True
            if req.is_default is True:
                for other in (await session.execute(select(MusicMetadataProfile))).scalars().all():
                    other.is_default = other.id == profile_id
            row.updated_at = utcnow()
            await session.flush()

            linked_artist_ids = list(
                (
                    await session.execute(
                        select(MusicArtist.id).where(MusicArtist.metadata_profile_id == profile_id)
                    )
                )
                .scalars()
                .all()
            )
            if rules_changed and linked_artist_ids:
                # Clarification Q3: re-evaluate existing unowned albums for all linked artists
                await self._reevaluate_artists_unowned_albums(session, linked_artist_ids, row)
            await session.commit()

            return MusicMetadataProfileDTO(
                id=row.id,
                name=row.name,
                primary_types=parse_json_str_list(row.primary_types_json),
                allowed_secondary_types=parse_json_str_list(row.allowed_secondary_types_json),
                excluded_secondary_types=parse_json_str_list(row.excluded_secondary_types_json),
                is_default=row.is_default,
                artist_count=len(linked_artist_ids),
                created_at=row.created_at,
                updated_at=row.updated_at,
            )

    async def delete_metadata_profile(self, profile_id: str) -> None:
        async with self._db.session() as session:
            row = await session.get(MusicMetadataProfile, profile_id)
            if row is None:
                raise MusicNotFoundError(f"Metadata Profile '{profile_id}' not found.")
            total = (
                await session.execute(select(func.count(MusicMetadataProfile.id)))
            ).scalar_one()
            if total <= 1:
                raise MusicConflictError("Cannot delete the last remaining Music Metadata Profile.")
            in_use = (
                await session.execute(
                    select(func.count(MusicArtist.id)).where(
                        MusicArtist.metadata_profile_id == profile_id
                    )
                )
            ).scalar_one()
            if in_use > 0:
                raise MusicConflictError(
                    f"Cannot delete Metadata Profile '{row.name}' while {in_use} artist(s) use it."
                )
            was_default = row.is_default
            await session.delete(row)
            await session.flush()
            if was_default:
                other = (
                    await session.execute(select(MusicMetadataProfile).limit(1))
                ).scalar_one_or_none()
                if other is not None:
                    other.is_default = True
            await session.commit()

    # ------------------------------------------------------------------
    # Isolated Music Settings & Naming Preview (`FR-008`, Q4)
    # ------------------------------------------------------------------

    async def get_settings(self) -> MusicSettingsDTO:
        async with self._db.session() as session:
            row = await self._get_music_settings_row(session)
            return MusicSettingsDTO(
                artist_folder_format=row.artist_folder_format,
                album_folder_format=row.album_folder_format,
                standard_track_format=row.standard_track_format,
                multi_disc_track_format=row.multi_disc_track_format,
                various_artists_track_format=row.various_artists_track_format,
                colon_replacement=cast(ColonReplacementMode, row.colon_replacement),
                companion_file_extensions=parse_json_str_list(row.companion_file_extensions_json),
                updated_at=row.updated_at,
            )

    async def update_settings(self, req: MusicSettingsUpdate) -> MusicSettingsDTO:
        async with self._db.session() as session:
            row = await self._get_music_settings_row(session)
            if req.artist_folder_format is not None:
                row.artist_folder_format = req.artist_folder_format.strip()
            if req.album_folder_format is not None:
                row.album_folder_format = req.album_folder_format.strip()
            if req.standard_track_format is not None:
                row.standard_track_format = req.standard_track_format.strip()
            if req.multi_disc_track_format is not None:
                row.multi_disc_track_format = req.multi_disc_track_format.strip()
            if req.various_artists_track_format is not None:
                row.various_artists_track_format = req.various_artists_track_format.strip()
            if req.colon_replacement is not None:
                row.colon_replacement = req.colon_replacement
            if req.companion_file_extensions is not None:
                validated = validate_companion_extensions(req.companion_file_extensions)
                row.companion_file_extensions_json = json.dumps(validated)
            row.updated_at = utcnow()
            await session.commit()
            return MusicSettingsDTO(
                artist_folder_format=row.artist_folder_format,
                album_folder_format=row.album_folder_format,
                standard_track_format=row.standard_track_format,
                multi_disc_track_format=row.multi_disc_track_format,
                various_artists_track_format=row.various_artists_track_format,
                colon_replacement=cast(ColonReplacementMode, row.colon_replacement),
                companion_file_extensions=parse_json_str_list(row.companion_file_extensions_json),
                updated_at=row.updated_at,
            )

    async def preview_naming(
        self, req: MusicNamingPreviewRequest | None = None
    ) -> MusicNamingPreviewResponse:
        async with self._db.session() as session:
            row = await self._get_music_settings_row(session)
            base = self._naming_config_from_row(row)
        cfg = MusicNamingConfig(
            artist_folder_format=(
                req.artist_folder_format
                if req and req.artist_folder_format
                else base.artist_folder_format
            ),
            album_folder_format=(
                req.album_folder_format
                if req and req.album_folder_format
                else base.album_folder_format
            ),
            standard_track_format=(
                req.standard_track_format
                if req and req.standard_track_format
                else base.standard_track_format
            ),
            multi_disc_track_format=(
                req.multi_disc_track_format
                if req and req.multi_disc_track_format
                else base.multi_disc_track_format
            ),
            various_artists_track_format=(
                req.various_artists_track_format
                if req and req.various_artists_track_format
                else base.various_artists_track_format
            ),
            colon_replacement=(
                req.colon_replacement if req and req.colon_replacement else base.colon_replacement
            ),
        )
        items = build_music_naming_preview(cfg)
        return MusicNamingPreviewResponse(
            examples=[
                MusicNamingPreviewItem(
                    scenario=item["scenario"],
                    template_used=item["template_used"],
                    relative_path=item["relative_path"],
                )
                for item in items
            ]
        )

    # ------------------------------------------------------------------
    # MusicBrainz Search (`FR-002`, `US1`)
    # ------------------------------------------------------------------

    async def search_metadata(
        self,
        query: str,
        *,
        entity: Literal["artist", "album"] = "artist",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[MusicSearchResultDTO]:
        async with self._db.session() as session:
            instance_id, mb_cfg = await self._resolve_musicbrainz(session)
            existing_artists = {
                a.musicbrainz_artist_id.lower(): a.id
                for a in (await session.execute(select(MusicArtist))).scalars().all()
                if a.musicbrainz_artist_id
            }
            existing_albums = {
                al.musicbrainz_release_group_id.lower(): al.id
                for al in (await session.execute(select(MusicAlbum))).scalars().all()
                if al.musicbrainz_release_group_id
            }

        async with httpx.AsyncClient(transport=transport, timeout=mb_cfg.timeout_seconds) as client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id="musicbrainz",
                http_client=client,
                logger=logger,
            )

            async def _run() -> list[Any]:
                return await self._mb_plugin.search(mb_cfg, ctx, query, "music", entity=entity)

            results: list[Any] = await self._plugin_guard.execute(
                instance_id=instance_id,
                operation=_run,
                media_type="music",
            )

            out: list[MusicSearchResultDTO] = []
            for item in results:
                extra = item.extra
                item_entity = cast(Literal["artist", "album"], extra.get("entity") or entity)
                mbid = item.external_id
                mbid_low = mbid.lower()
                artwork_url: str | None = None
                if item_entity == "album":
                    cache_key = await self._cache_release_group_cover(mb_cfg, ctx, mbid)
                    artwork_url = self._artwork_url_for(cache_key)
                already = (
                    mbid_low in existing_artists
                    if item_entity == "artist"
                    else mbid_low in existing_albums
                )
                out.append(
                    MusicSearchResultDTO(
                        entity=item_entity,
                        musicbrainz_id=mbid,
                        title=item.title,
                        sort_name=str(extra.get("sort_name") or item.title),
                        disambiguation=str(extra.get("disambiguation") or item.overview or ""),
                        artist_name=str(
                            extra.get("artist_name")
                            or (item.title if item_entity == "artist" else "")
                        ),
                        artist_mbid=extra.get("artist_mbid")
                        or (mbid if item_entity == "artist" else None),
                        artist_type=str(extra.get("artist_type") or ""),
                        primary_type=str(extra.get("primary_type") or ""),
                        secondary_types=list(extra.get("secondary_types") or []),
                        release_year=item.year,
                        genres=list(extra.get("genres") or []),
                        artwork_url=artwork_url,
                        already_in_library=already,
                        existing_artist_id=existing_artists.get(mbid_low)
                        if item_entity == "artist"
                        else existing_artists.get(str(extra.get("artist_mbid") or "").lower()),
                        existing_album_id=existing_albums.get(mbid_low)
                        if item_entity == "album"
                        else None,
                        score=int(extra.get("score") or 0),
                    )
                )
            return out

    # ------------------------------------------------------------------
    # Artist Add / List / Detail / Edit / Delete / Refresh (`US1`, `FR-005`)
    # ------------------------------------------------------------------

    async def _sync_album_releases_from_mb(
        self,
        session: AsyncSession,
        album: MusicAlbum,
        mb_cfg: MusicBrainzConfig,
        ctx: PluginContext,
    ) -> None:
        if not album.musicbrainz_release_group_id:
            return
        details = await self._mb_plugin.get_release_group_details(
            mb_cfg, ctx, album.musicbrainz_release_group_id
        )
        if not details:
            return
        if not album.artwork_cache_key:
            album.artwork_cache_key = await self._cache_release_group_cover(
                mb_cfg, ctx, album.musicbrainz_release_group_id
            )

        existing_rels = {
            r.musicbrainz_release_id.lower(): r
            for r in (
                await session.execute(
                    select(MusicAlbumRelease).where(MusicAlbumRelease.album_id == album.id)
                )
            )
            .scalars()
            .all()
            if r.musicbrainz_release_id
        }
        now = utcnow()
        created_releases: list[MusicAlbumRelease] = []
        for rel_data in details.get("releases") or []:
            rel_mbid = str(rel_data.get("musicbrainz_release_id") or "").strip()
            if not rel_mbid:
                continue
            rel_row = existing_rels.get(rel_mbid.lower())
            if rel_row is None:
                rel_row = MusicAlbumRelease(
                    album_id=album.id,
                    musicbrainz_release_id=rel_mbid,
                    title=str(rel_data.get("title") or album.title),
                    status=str(rel_data.get("status") or "Official"),
                    country=str(rel_data.get("country") or ""),
                    media_format=str(rel_data.get("media_format") or "Digital Media"),
                    label=str(rel_data.get("label") or ""),
                    catalog_number=str(rel_data.get("catalog_number") or ""),
                    release_date=_parse_iso_date(rel_data.get("release_date")),
                    medium_count=max(1, int(rel_data.get("medium_count") or 1)),
                    track_count=int(rel_data.get("track_count") or 0),
                    is_selected=False,
                    created_at=now,
                    updated_at=now,
                )
                session.add(rel_row)
                await session.flush()
                existing_rels[rel_mbid.lower()] = rel_row
                created_releases.append(rel_row)

                seen_pos: set[tuple[int, int]] = set()
                for trk in rel_data.get("tracks") or []:
                    med_no = max(1, int(trk.get("medium_number") or 1))
                    trk_no = max(1, int(trk.get("track_number") or 1))
                    if (med_no, trk_no) in seen_pos:
                        continue
                    seen_pos.add((med_no, trk_no))
                    session.add(
                        MusicTrack(
                            album_release_id=rel_row.id,
                            album_id=album.id,
                            musicbrainz_recording_id=trk.get("musicbrainz_recording_id"),
                            musicbrainz_track_id=trk.get("musicbrainz_track_id"),
                            medium_number=med_no,
                            medium_format=str(trk.get("medium_format") or "CD"),
                            medium_title=str(trk.get("medium_title") or ""),
                            track_number=trk_no,
                            title=str(trk.get("title") or f"Track {trk_no}"),
                            track_artist=str(trk.get("track_artist") or ""),
                            duration_ms=max(0, int(trk.get("duration_ms") or 0)),
                            created_at=now,
                            updated_at=now,
                        )
                    )
                rel_row.track_count = len(seen_pos)

        await session.flush()

        # Select an official release with tracks if none is selected yet
        all_rels = list(existing_rels.values())
        if all_rels and not album.selected_release_id:
            preferred = sorted(
                all_rels,
                key=lambda r: (
                    r.status.lower() == "official",
                    r.track_count > 0,
                    r.track_count,
                ),
                reverse=True,
            )[0]
            preferred.is_selected = True
            album.selected_release_id = preferred.id

    async def add_artist(
        self,
        req: MusicArtistCreate,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicArtistDetailDTO:
        mbid = req.musicbrainz_artist_id.strip()
        async with self._db.session() as session:
            existing = (
                await session.execute(
                    select(MusicArtist).where(
                        func.lower(MusicArtist.musicbrainz_artist_id) == mbid.lower()
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                # If adding a specific album for an already-tracked artist, ensure it's monitored
                if req.target_release_group_mbid:
                    target_alb = (
                        await session.execute(
                            select(MusicAlbum).where(
                                MusicAlbum.artist_id == existing.id,
                                func.lower(MusicAlbum.musicbrainz_release_group_id)
                                == req.target_release_group_mbid.strip().lower(),
                            )
                        )
                    ).scalar_one_or_none()
                    if target_alb is not None:
                        target_alb.monitored = True
                        target_alb.updated_at = utcnow()
                        await session.commit()
                        return await self._build_artist_detail(session, existing)
                raise MusicConflictError(
                    f"Artist with MusicBrainz ID '{mbid}' is already in the Music library."
                )

            instance_id, mb_cfg = await self._resolve_musicbrainz(session)
            rf = (
                await session.get(MusicRootFolder, req.root_folder_id)
                if req.root_folder_id
                else await self._get_default_root_folder(session)
            )
            if rf is None:
                raise MusicNotFoundError(f"Music Root Folder '{req.root_folder_id}' not found.")

            mp = (
                await session.get(MusicMetadataProfile, req.metadata_profile_id)
                if req.metadata_profile_id
                else await self._get_default_metadata_profile(session)
            )
            if mp is None:
                raise MusicNotFoundError(
                    f"Music Metadata Profile '{req.metadata_profile_id}' not found."
                )

            qp_id = req.quality_profile_id or await self._get_default_quality_profile_id(session)
            settings_row = await self._get_music_settings_row(session)
            naming_cfg = self._naming_config_from_row(settings_row)

        async with httpx.AsyncClient(transport=transport, timeout=mb_cfg.timeout_seconds) as client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id="musicbrainz",
                http_client=client,
                logger=logger,
            )

            async def _fetch_artist() -> dict[str, Any] | None:
                return await self._mb_plugin.get_by_id(mb_cfg, ctx, mbid, "music")

            artist_data: dict[str, Any] | None = await self._plugin_guard.execute(
                instance_id=instance_id,
                operation=_fetch_artist,
                media_type="music",
            )
            if artist_data is None:
                raise MusicNotFoundError(f"Artist '{mbid}' not found on MusicBrainz.")

            async with self._db.session() as session:
                now = utcnow()
                artist_name = str(artist_data.get("name") or "Unknown Artist")
                artist_folder_rel = render_artist_folder(artist_name, naming_cfg)
                artist = MusicArtist(
                    musicbrainz_artist_id=str(artist_data["musicbrainz_artist_id"]),
                    name=artist_name,
                    sort_name=str(artist_data.get("sort_name") or artist_name),
                    disambiguation=str(artist_data.get("disambiguation") or ""),
                    artist_type=str(artist_data.get("artist_type") or ""),
                    status=str(artist_data.get("status") or "continuing"),
                    overview=str(artist_data.get("overview") or ""),
                    genres_json=json.dumps(list(artist_data.get("genres") or [])),
                    tags_json=json.dumps(sorted({t.strip() for t in req.tags if t.strip()})),
                    is_various_artists=bool(artist_data.get("is_various_artists"))
                    or mbid.lower() == CANONICAL_VARIOUS_ARTISTS_MBID,
                    is_local_unlinked=False,
                    monitored=req.monitored,
                    monitor_policy=req.monitor_policy,
                    quality_profile_id=qp_id,
                    metadata_profile_id=mp.id,
                    root_folder_id=rf.id,
                    folder_path=str(Path(rf.path) / artist_folder_rel),
                    last_metadata_refresh_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(artist)
                await session.flush()

                albums: list[MusicAlbum] = []
                for rg in artist_data.get("release_groups") or []:
                    rg_mbid = str(rg.get("musicbrainz_release_group_id") or "").strip()
                    if not rg_mbid:
                        continue
                    # Avoid duplicate release_group_mbid across artists
                    dup_rg = (
                        await session.execute(
                            select(MusicAlbum).where(
                                func.lower(MusicAlbum.musicbrainz_release_group_id)
                                == rg_mbid.lower()
                            )
                        )
                    ).scalar_one_or_none()
                    if dup_rg is not None:
                        continue
                    cover_key = await self._cache_release_group_cover(mb_cfg, ctx, rg_mbid)
                    alb = MusicAlbum(
                        artist_id=artist.id,
                        musicbrainz_release_group_id=rg_mbid,
                        title=str(rg.get("title") or "Untitled Album"),
                        sort_title=str(rg.get("sort_title") or rg.get("title") or "Untitled Album"),
                        disambiguation=str(rg.get("disambiguation") or ""),
                        primary_type=str(rg.get("primary_type") or "Album"),
                        secondary_types_json=json.dumps(list(rg.get("secondary_types") or [])),
                        release_date=_parse_iso_date(rg.get("release_date")),
                        release_year=rg.get("release_year"),
                        genres_json=json.dumps(list(rg.get("genres") or [])),
                        artwork_cache_key=cover_key,
                        is_local_unlinked=False,
                        monitored=False,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(alb)
                    albums.append(alb)
                await session.flush()

                mp_row = await session.get(MusicMetadataProfile, mp.id)
                assert mp_row is not None
                apply_artist_monitor_policy(
                    albums=albums,
                    profile=mp_row,
                    policy=req.monitor_policy,
                    target_release_group_mbid=req.target_release_group_mbid,
                )
                # Populate releases & tracks for monitored albums (plus artist cover fallback)
                for alb in albums:
                    if alb.monitored or (
                        req.target_release_group_mbid
                        and alb.musicbrainz_release_group_id == req.target_release_group_mbid
                    ):
                        await self._sync_album_releases_from_mb(session, alb, mb_cfg, ctx)
                    if not artist.artwork_cache_key and alb.artwork_cache_key:
                        artist.artwork_cache_key = alb.artwork_cache_key

                await session.commit()
                detail = await self._build_artist_detail(session, artist)
                artist_id = artist.id

        if req.search_for_missing:
            with contextlib.suppress(Exception):
                await self.search_artist_missing(artist_id, transport=transport)
        return detail

    async def _compute_album_summary(
        self,
        session: AsyncSession,
        album: MusicAlbum,
        artist_name: str,
        quality_ranks: dict[str, int],
        cutoff_rank: int,
        downloading_album_ids: set[str],
    ) -> MusicAlbumSummaryDTO:
        sec_types = parse_json_str_list(album.secondary_types_json)
        group_lbl = discography_group_label(album.primary_type, sec_types)

        track_files = (
            (
                await session.execute(
                    select(MusicTrackFile).where(MusicTrackFile.album_id == album.id)
                )
            )
            .scalars()
            .all()
        )
        owned_count = len(track_files)
        size_bytes = sum(tf.size_bytes for tf in track_files)

        expected_tracks = 0
        if album.selected_release_id:
            rel = await session.get(MusicAlbumRelease, album.selected_release_id)
            if rel is not None:
                expected_tracks = rel.track_count
        if expected_tracks == 0 and owned_count > 0:
            expected_tracks = owned_count

        is_partial = 0 < owned_count < expected_tracks
        today = date.today()

        quality_summary: str | None = None
        cutoff_met = False
        if track_files:
            weakest = min(track_files, key=lambda tf: quality_ranks.get(tf.quality_id, 0))
            quality_summary = weakest.quality_title
            cutoff_met = quality_ranks.get(weakest.quality_id, 0) >= cutoff_rank

        status: AlbumStatus
        if album.id in downloading_album_ids:
            status = "downloading"
        elif owned_count > 0 and is_partial:
            status = "partial"
        elif owned_count > 0:
            status = "owned"
        elif album.release_date is not None and album.release_date > today:
            status = "unreleased"
        elif album.monitored:
            status = "missing"
        else:
            status = "unmonitored"

        return MusicAlbumSummaryDTO(
            id=album.id,
            artist_id=album.artist_id,
            artist_name=artist_name,
            musicbrainz_release_group_id=album.musicbrainz_release_group_id,
            title=album.title,
            sort_title=album.sort_title,
            disambiguation=album.disambiguation,
            primary_type=album.primary_type,
            secondary_types=sec_types,
            group_label=group_lbl,
            release_date=album.release_date,
            release_year=album.release_year,
            artwork_url=self._artwork_url_for(album.artwork_cache_key),
            is_local_unlinked=album.is_local_unlinked,
            monitored=album.monitored,
            selected_release_id=album.selected_release_id,
            status=status,
            total_track_count=expected_tracks,
            owned_track_count=owned_count,
            is_partial=is_partial,
            size_on_disk_bytes=size_bytes,
            quality_summary=quality_summary,
            cutoff_met=cutoff_met,
        )

    async def _active_downloading_album_ids(self, session: AsyncSession) -> set[str]:
        rows = (
            (
                await session.execute(
                    select(TrackedDownload.media_item_id).where(
                        TrackedDownload.media_type == "music",
                        TrackedDownload.status.in_(
                            [
                                "queued",
                                "downloading",
                                "paused",
                                "completed_pending_import",
                                "importing",
                            ]
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        return {str(mid) for mid in rows if mid}

    async def _build_artist_summary(
        self,
        session: AsyncSession,
        artist: MusicArtist,
    ) -> MusicArtistSummaryDTO:
        albums = (
            (await session.execute(select(MusicAlbum).where(MusicAlbum.artist_id == artist.id)))
            .scalars()
            .all()
        )
        files = (
            (
                await session.execute(
                    select(MusicTrackFile).where(MusicTrackFile.artist_id == artist.id)
                )
            )
            .scalars()
            .all()
        )

        files_by_album: dict[str, list[MusicTrackFile]] = {}
        for f in files:
            files_by_album.setdefault(f.album_id, []).append(f)

        sel_rel_ids = [a.selected_release_id for a in albums if a.selected_release_id]
        rel_counts: dict[str, int] = {}
        if sel_rel_ids:
            rel_rows = (
                await session.execute(
                    select(MusicAlbumRelease.id, MusicAlbumRelease.track_count).where(
                        MusicAlbumRelease.id.in_(sel_rel_ids)
                    )
                )
            ).all()
            rel_counts = {str(rid): int(tc) for rid, tc in rel_rows}

        total_tracks = sum(
            rel_counts.get(a.selected_release_id or "", len(files_by_album.get(a.id, [])))
            for a in albums
        )
        owned_albums = sum(1 for a in albums if files_by_album.get(a.id))
        return MusicArtistSummaryDTO(
            id=artist.id,
            musicbrainz_artist_id=artist.musicbrainz_artist_id,
            name=artist.name,
            sort_name=artist.sort_name,
            disambiguation=artist.disambiguation,
            artist_type=artist.artist_type,
            status=artist.status,
            genres=parse_json_str_list(artist.genres_json),
            tags=parse_json_str_list(artist.tags_json),
            is_various_artists=artist.is_various_artists,
            is_local_unlinked=artist.is_local_unlinked,
            monitored=artist.monitored,
            monitor_policy=artist.monitor_policy,
            quality_profile_id=artist.quality_profile_id,
            metadata_profile_id=artist.metadata_profile_id,
            root_folder_id=artist.root_folder_id,
            folder_path=artist.folder_path,
            artwork_url=self._artwork_url_for(artist.artwork_cache_key),
            album_count=len(albums),
            monitored_album_count=sum(1 for a in albums if a.monitored),
            owned_album_count=owned_albums,
            total_track_count=total_tracks,
            owned_track_count=len(files),
            size_on_disk_bytes=sum(f.size_bytes for f in files),
            last_metadata_refresh_at=artist.last_metadata_refresh_at,
            created_at=artist.created_at,
            updated_at=artist.updated_at,
        )

    async def _build_artist_detail(
        self,
        session: AsyncSession,
        artist: MusicArtist,
    ) -> MusicArtistDetailDTO:
        summary = await self._build_artist_summary(session, artist)
        albums = (
            (
                await session.execute(
                    select(MusicAlbum)
                    .where(MusicAlbum.artist_id == artist.id)
                    .order_by(MusicAlbum.release_date.desc(), MusicAlbum.title.asc())
                )
            )
            .scalars()
            .all()
        )
        ranks, _, cutoff_id = await self._quality_ranks_and_profile(
            session, artist.quality_profile_id
        )
        cutoff_rank = ranks.get(cutoff_id, 0)
        downloading_ids = await self._active_downloading_album_ids(session)

        album_dtos: list[MusicAlbumSummaryDTO] = []
        groups: dict[str, list[MusicAlbumSummaryDTO]] = {}
        group_order = ("Albums", "EPs", "Singles", "Compilations", "Live", "Soundtracks", "Other")
        for alb in albums:
            dto = await self._compute_album_summary(
                session, alb, artist.name, ranks, cutoff_rank, downloading_ids
            )
            album_dtos.append(dto)
            groups.setdefault(dto.group_label, []).append(dto)

        ordered_groups = {g: groups[g] for g in group_order if g in groups}
        return MusicArtistDetailDTO(
            **summary.model_dump(),
            overview=artist.overview,
            albums=album_dtos,
            discography_groups=ordered_groups,
        )

    async def list_artists(
        self,
        *,
        search: str | None = None,
        monitored: bool | None = None,
        quality_profile_id: str | None = None,
        metadata_profile_id: str | None = None,
        root_folder_id: str | None = None,
        tag: str | None = None,
        sort_by: str = "sort_name",
        sort_dir: Literal["asc", "desc"] = "asc",
    ) -> list[MusicArtistSummaryDTO]:
        async with self._db.session() as session:
            stmt = select(MusicArtist)
            if monitored is not None:
                stmt = stmt.where(MusicArtist.monitored.is_(monitored))
            if quality_profile_id:
                stmt = stmt.where(MusicArtist.quality_profile_id == quality_profile_id)
            if metadata_profile_id:
                stmt = stmt.where(MusicArtist.metadata_profile_id == metadata_profile_id)
            if root_folder_id:
                stmt = stmt.where(MusicArtist.root_folder_id == root_folder_id)
            rows = (await session.execute(stmt)).scalars().all()

            summaries: list[MusicArtistSummaryDTO] = []
            for row in rows:
                if search and search.strip().lower() not in row.name.lower():
                    continue
                tags = parse_json_str_list(row.tags_json)
                if tag and tag.strip().lower() not in {t.lower() for t in tags}:
                    continue
                summaries.append(await self._build_artist_summary(session, row))

        reverse = sort_dir == "desc"
        if sort_by == "size_on_disk_bytes":
            summaries.sort(key=lambda a: a.size_on_disk_bytes, reverse=reverse)
        elif sort_by == "album_count":
            summaries.sort(key=lambda a: a.album_count, reverse=reverse)
        elif sort_by == "created_at":
            summaries.sort(key=lambda a: a.created_at, reverse=reverse)
        else:
            summaries.sort(key=lambda a: a.sort_name.lower(), reverse=reverse)
        return summaries

    async def get_artist_detail(self, artist_id: str) -> MusicArtistDetailDTO:
        async with self._db.session() as session:
            artist = await session.get(MusicArtist, artist_id)
            if artist is None:
                raise MusicNotFoundError(f"Music Artist '{artist_id}' not found.")
            return await self._build_artist_detail(session, artist)

    async def _move_artist_files_to_root(
        self,
        session: AsyncSession,
        artist: MusicArtist,
        new_rf: MusicRootFolder,
    ) -> int:
        old_root = Path(artist.folder_path)
        settings_row = await self._get_music_settings_row(session)
        naming_cfg = self._naming_config_from_row(settings_row)
        artist_rel = render_artist_folder(artist.name, naming_cfg)
        new_artist_dir = Path(new_rf.path) / artist_rel
        track_files = (
            (
                await session.execute(
                    select(MusicTrackFile).where(MusicTrackFile.artist_id == artist.id)
                )
            )
            .scalars()
            .all()
        )
        moved = 0
        for tf in track_files:
            src = Path(tf.absolute_path)
            if not await asyncio.to_thread(src.is_file):
                continue
            try:
                rel_under_artist = src.relative_to(old_root)
            except ValueError:
                rel_under_artist = Path(src.name)
            dst = new_artist_dir / rel_under_artist
            if _norm_path_key(str(dst)) == _norm_path_key(str(src)):
                continue
            await asyncio.to_thread(_transfer_file_sync, src, dst, "move")
            tf.absolute_path = str(dst)
            tf.relative_path = str(dst.relative_to(Path(new_rf.path)))
            tf.updated_at = utcnow()
            moved += 1
        artist.folder_path = str(new_artist_dir)
        return moved

    async def update_artist(self, artist_id: str, req: MusicArtistUpdate) -> MusicArtistDetailDTO:
        async with self._db.session() as session:
            artist = await session.get(MusicArtist, artist_id)
            if artist is None:
                raise MusicNotFoundError(f"Music Artist '{artist_id}' not found.")
            if req.monitored is not None:
                artist.monitored = req.monitored
            if req.monitor_policy is not None:
                artist.monitor_policy = req.monitor_policy
            if req.quality_profile_id is not None:
                artist.quality_profile_id = req.quality_profile_id
            if req.tags is not None:
                artist.tags_json = json.dumps(sorted({t.strip() for t in req.tags if t.strip()}))

            if (
                req.metadata_profile_id is not None
                and req.metadata_profile_id != artist.metadata_profile_id
            ):
                mp = await session.get(MusicMetadataProfile, req.metadata_profile_id)
                if mp is None:
                    raise MusicNotFoundError(
                        f"Music Metadata Profile '{req.metadata_profile_id}' not found."
                    )
                artist.metadata_profile_id = mp.id
                # Clarification Q3: immediately re-evaluate existing unowned albums
                await self._reevaluate_artists_unowned_albums(session, [artist.id], mp)

            if req.root_folder_id is not None and req.root_folder_id != artist.root_folder_id:
                new_rf = await session.get(MusicRootFolder, req.root_folder_id)
                if new_rf is None:
                    raise MusicNotFoundError(f"Music Root Folder '{req.root_folder_id}' not found.")
                if req.move_files:
                    await self._move_artist_files_to_root(session, artist, new_rf)
                else:
                    settings_row = await self._get_music_settings_row(session)
                    artist_rel = render_artist_folder(
                        artist.name, self._naming_config_from_row(settings_row)
                    )
                    artist.folder_path = str(Path(new_rf.path) / artist_rel)
                artist.root_folder_id = new_rf.id

            artist.updated_at = utcnow()
            await session.commit()
            return await self._build_artist_detail(session, artist)

    async def delete_artist(self, artist_id: str, *, delete_files: bool = False) -> int:
        async with self._db.session() as session:
            artist = await session.get(MusicArtist, artist_id)
            if artist is None:
                raise MusicNotFoundError(f"Music Artist '{artist_id}' not found.")
            deleted_files = 0
            if delete_files:
                imp_cfg = await self._import_service.get_import_settings(session, "music")
                tfs = (
                    (
                        await session.execute(
                            select(MusicTrackFile).where(MusicTrackFile.artist_id == artist_id)
                        )
                    )
                    .scalars()
                    .all()
                )
                for tf in tfs:
                    p = Path(tf.absolute_path)
                    if await asyncio.to_thread(p.is_file):
                        await asyncio.to_thread(
                            _move_to_recycle_or_unlink_sync, p, imp_cfg.recycle_bin_path
                        )
                        deleted_files += 1
            await session.delete(artist)
            await session.commit()
            return deleted_files

    async def refresh_artist(
        self,
        artist_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicArtistDetailDTO:
        async with self._db.session() as session:
            artist = await session.get(MusicArtist, artist_id)
            if artist is None:
                raise MusicNotFoundError(f"Music Artist '{artist_id}' not found.")
            # Clarification Q5: skip MusicBrainz refresh for unlinked local tag-derived records
            if artist.is_local_unlinked or not artist.musicbrainz_artist_id:
                return await self._build_artist_detail(session, artist)
            mbid = artist.musicbrainz_artist_id
            instance_id, mb_cfg = await self._resolve_musicbrainz(session)

        async with httpx.AsyncClient(transport=transport, timeout=mb_cfg.timeout_seconds) as client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id="musicbrainz",
                http_client=client,
                logger=logger,
            )

            async def _fetch() -> dict[str, Any] | None:
                return await self._mb_plugin.get_by_id(mb_cfg, ctx, mbid, "music")

            data: dict[str, Any] | None = await self._plugin_guard.execute(
                instance_id=instance_id,
                operation=_fetch,
                media_type="music",
            )

            async with self._db.session() as session:
                artist = await session.get(MusicArtist, artist_id)
                if artist is None:
                    raise MusicNotFoundError(f"Music Artist '{artist_id}' not found.")
                if data is None:
                    return await self._build_artist_detail(session, artist)

                mp = await session.get(MusicMetadataProfile, artist.metadata_profile_id)
                now = utcnow()
                artist.name = str(data.get("name") or artist.name)
                artist.sort_name = str(data.get("sort_name") or artist.sort_name)
                artist.disambiguation = str(data.get("disambiguation") or artist.disambiguation)
                artist.status = str(data.get("status") or artist.status)
                artist.genres_json = json.dumps(list(data.get("genres") or []))
                artist.last_metadata_refresh_at = now
                artist.updated_at = now

                existing_rgs = {
                    a.musicbrainz_release_group_id.lower(): a
                    for a in (
                        await session.execute(
                            select(MusicAlbum).where(MusicAlbum.artist_id == artist.id)
                        )
                    )
                    .scalars()
                    .all()
                    if a.musicbrainz_release_group_id
                }

                for rg in data.get("release_groups") or []:
                    rg_mbid = str(rg.get("musicbrainz_release_group_id") or "").strip()
                    if not rg_mbid:
                        continue
                    alb = existing_rgs.get(rg_mbid.lower())
                    if alb is None:
                        dup_other = (
                            await session.execute(
                                select(MusicAlbum).where(
                                    func.lower(MusicAlbum.musicbrainz_release_group_id)
                                    == rg_mbid.lower()
                                )
                            )
                        ).scalar_one_or_none()
                        if dup_other is not None:
                            continue
                        cover_key = await self._cache_release_group_cover(mb_cfg, ctx, rg_mbid)
                        alb = MusicAlbum(
                            artist_id=artist.id,
                            musicbrainz_release_group_id=rg_mbid,
                            title=str(rg.get("title") or "Untitled Album"),
                            sort_title=str(
                                rg.get("sort_title") or rg.get("title") or "Untitled Album"
                            ),
                            disambiguation=str(rg.get("disambiguation") or ""),
                            primary_type=str(rg.get("primary_type") or "Album"),
                            secondary_types_json=json.dumps(list(rg.get("secondary_types") or [])),
                            release_date=_parse_iso_date(rg.get("release_date")),
                            release_year=rg.get("release_year"),
                            genres_json=json.dumps(list(rg.get("genres") or [])),
                            artwork_cache_key=cover_key,
                            is_local_unlinked=False,
                            monitored=False,
                            created_at=now,
                            updated_at=now,
                        )
                        if mp is not None and artist.monitored and artist.monitor_policy != "none":
                            alb.monitored = album_matches_profile_row(alb, mp)
                        session.add(alb)
                        await session.flush()
                        if alb.monitored:
                            await self._sync_album_releases_from_mb(session, alb, mb_cfg, ctx)
                    else:
                        alb.title = str(rg.get("title") or alb.title)
                        alb.release_date = (
                            _parse_iso_date(rg.get("release_date")) or alb.release_date
                        )
                        alb.release_year = rg.get("release_year") or alb.release_year
                        if alb.monitored and not alb.selected_release_id:
                            await self._sync_album_releases_from_mb(session, alb, mb_cfg, ctx)

                await session.commit()
                return await self._build_artist_detail(session, artist)

    # ------------------------------------------------------------------
    # Album Detail, Edition Switch & TrackFile Deletion (`US1`, `US2`)
    # ------------------------------------------------------------------

    def _track_file_to_dto(self, tf: MusicTrackFile) -> MusicTrackFileDTO:
        tags: dict[str, Any] = {}
        try:
            loaded = json.loads(tf.audio_tags_json)
            if isinstance(loaded, dict):
                tags = loaded
        except ValueError:
            pass
        return MusicTrackFileDTO(
            id=tf.id,
            artist_id=tf.artist_id,
            album_id=tf.album_id,
            disc_number=tf.disc_number,
            track_number=tf.track_number,
            relative_path=tf.relative_path,
            absolute_path=tf.absolute_path,
            size_bytes=tf.size_bytes,
            quality_id=tf.quality_id,
            quality_title=tf.quality_title,
            release_group=tf.release_group,
            source_type=tf.source_type,
            edition_tags=parse_json_str_list(tf.edition_tags_json),
            codec=tf.codec,
            is_lossless=tf.is_lossless,
            bitrate_kbps=tf.bitrate_kbps,
            bitrate_mode=tf.bitrate_mode,
            sample_rate_hz=tf.sample_rate_hz,
            bit_depth=tf.bit_depth,
            channels=tf.channels,
            duration_ms=tf.duration_ms,
            audio_tags=tags,
            companion_files=parse_json_str_list(tf.companion_files_json),
            file_sha256=tf.file_sha256,
            imported_at=tf.imported_at,
        )

    async def get_album_detail(
        self,
        album_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicAlbumDetailDTO:
        async with self._db.session() as session:
            album = await session.get(MusicAlbum, album_id)
            if album is None:
                raise MusicNotFoundError(f"Music Album '{album_id}' not found.")
            artist = await session.get(MusicArtist, album.artist_id)
            assert artist is not None

            releases = (
                (
                    await session.execute(
                        select(MusicAlbumRelease)
                        .where(MusicAlbumRelease.album_id == album.id)
                        .order_by(
                            MusicAlbumRelease.is_selected.desc(), MusicAlbumRelease.title.asc()
                        )
                    )
                )
                .scalars()
                .all()
            )

            # Lazy-hydrate releases from MusicBrainz if none fetched yet for an MB-linked album
            if not releases and album.musicbrainz_release_group_id and not album.is_local_unlinked:
                with contextlib.suppress(Exception):
                    instance_id, mb_cfg = await self._resolve_musicbrainz(session)
                    async with httpx.AsyncClient(
                        transport=transport, timeout=mb_cfg.timeout_seconds
                    ) as client:
                        ctx = PluginContext(
                            instance_id=instance_id,
                            plugin_id="musicbrainz",
                            http_client=client,
                            logger=logger,
                        )
                        await self._sync_album_releases_from_mb(session, album, mb_cfg, ctx)
                        await session.commit()
                    releases = (
                        (
                            await session.execute(
                                select(MusicAlbumRelease)
                                .where(MusicAlbumRelease.album_id == album.id)
                                .order_by(
                                    MusicAlbumRelease.is_selected.desc(),
                                    MusicAlbumRelease.title.asc(),
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )

            ranks, _, cutoff_id = await self._quality_ranks_and_profile(
                session, artist.quality_profile_id
            )
            cutoff_rank = ranks.get(cutoff_id, 0)
            downloading_ids = await self._active_downloading_album_ids(session)
            summary = await self._compute_album_summary(
                session, album, artist.name, ranks, cutoff_rank, downloading_ids
            )

            tf_rows = (
                (
                    await session.execute(
                        select(MusicTrackFile)
                        .where(MusicTrackFile.album_id == album.id)
                        .order_by(
                            MusicTrackFile.disc_number.asc(), MusicTrackFile.track_number.asc()
                        )
                    )
                )
                .scalars()
                .all()
            )
            tf_map = {tf.id: self._track_file_to_dto(tf) for tf in tf_rows}

            rel_dtos = [
                MusicAlbumReleaseDTO(
                    id=r.id,
                    album_id=r.album_id,
                    musicbrainz_release_id=r.musicbrainz_release_id,
                    title=r.title,
                    status=r.status,
                    country=r.country,
                    media_format=r.media_format,
                    label=r.label,
                    catalog_number=r.catalog_number,
                    release_date=r.release_date,
                    medium_count=r.medium_count,
                    track_count=r.track_count,
                    is_selected=r.id == album.selected_release_id,
                )
                for r in releases
            ]
            selected_rel_dto = next(
                (r for r in rel_dtos if r.id == album.selected_release_id),
                rel_dtos[0] if rel_dtos else None,
            )

            tracks: list[MusicTrackDTO] = []
            if selected_rel_dto is not None:
                trk_rows = (
                    (
                        await session.execute(
                            select(MusicTrack)
                            .where(MusicTrack.album_release_id == selected_rel_dto.id)
                            .order_by(MusicTrack.medium_number.asc(), MusicTrack.track_number.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                for trk in trk_rows:
                    tracks.append(
                        MusicTrackDTO(
                            id=trk.id,
                            album_release_id=trk.album_release_id,
                            album_id=trk.album_id,
                            musicbrainz_recording_id=trk.musicbrainz_recording_id,
                            musicbrainz_track_id=trk.musicbrainz_track_id,
                            medium_number=trk.medium_number,
                            medium_format=trk.medium_format,
                            medium_title=trk.medium_title,
                            track_number=trk.track_number,
                            title=trk.title,
                            track_artist=trk.track_artist or artist.name,
                            duration_ms=trk.duration_ms,
                            track_file_id=trk.track_file_id,
                            track_file=tf_map.get(trk.track_file_id) if trk.track_file_id else None,
                        )
                    )

            hist = await self._import_service.list_history(
                session, "music", media_item_id=album.id, limit=50
            )
            return MusicAlbumDetailDTO(
                **summary.model_dump(),
                overview=album.overview,
                genres=parse_json_str_list(album.genres_json),
                releases=rel_dtos,
                selected_release=selected_rel_dto,
                tracks=tracks,
                track_files=list(tf_map.values()),
                history=[h.model_dump(mode="json") for h in hist],
            )

    async def update_album(self, album_id: str, req: MusicAlbumUpdate) -> MusicAlbumDetailDTO:
        async with self._db.session() as session:
            album = await session.get(MusicAlbum, album_id)
            if album is None:
                raise MusicNotFoundError(f"Music Album '{album_id}' not found.")
            if req.monitored is not None:
                album.monitored = req.monitored
            if (
                req.selected_release_id is not None
                and req.selected_release_id != album.selected_release_id
            ):
                target_rel = await session.get(MusicAlbumRelease, req.selected_release_id)
                if target_rel is None or target_rel.album_id != album.id:
                    raise MusicNotFoundError(
                        f"Album Release '{req.selected_release_id}' "
                        f"not found on album '{album_id}'."
                    )
                all_rels = (
                    (
                        await session.execute(
                            select(MusicAlbumRelease).where(MusicAlbumRelease.album_id == album.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                for r in all_rels:
                    r.is_selected = r.id == target_rel.id
                album.selected_release_id = target_rel.id

                # Re-link existing TrackFiles to the newly selected release by (disc, track)
                tfs = (
                    (
                        await session.execute(
                            select(MusicTrackFile).where(MusicTrackFile.album_id == album.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                by_pos = {(tf.disc_number, tf.track_number): tf.id for tf in tfs}
                new_tracks = (
                    (
                        await session.execute(
                            select(MusicTrack).where(MusicTrack.album_release_id == target_rel.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                for trk in new_tracks:
                    trk.track_file_id = by_pos.get((trk.medium_number, trk.track_number))

            album.updated_at = utcnow()
            await session.commit()
        return await self.get_album_detail(album_id)

    async def delete_track_file(
        self, album_id: str, track_file_id: str, *, delete_from_disk: bool = False
    ) -> None:
        async with self._db.session() as session:
            tf = await session.get(MusicTrackFile, track_file_id)
            if tf is None or tf.album_id != album_id:
                raise MusicNotFoundError(
                    f"Track File '{track_file_id}' not found on album '{album_id}'."
                )
            if delete_from_disk:
                imp_cfg = await self._import_service.get_import_settings(session, "music")
                p = Path(tf.absolute_path)
                if await asyncio.to_thread(p.is_file):
                    await asyncio.to_thread(
                        _move_to_recycle_or_unlink_sync, p, imp_cfg.recycle_bin_path
                    )
            linked = (
                (
                    await session.execute(
                        select(MusicTrack).where(MusicTrack.track_file_id == track_file_id)
                    )
                )
                .scalars()
                .all()
            )
            for trk in linked:
                trk.track_file_id = None
            await session.delete(tf)
            await session.commit()

    # ------------------------------------------------------------------
    # Search, Interactive Search, Grab, RSS Sync & Fallback (`US2`, `FR-006`)
    # ------------------------------------------------------------------

    async def interactive_search_album(
        self,
        album_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicInteractiveSearchResponse:
        async with self._db.session() as session:
            album = await session.get(MusicAlbum, album_id)
            if album is None:
                raise MusicNotFoundError(f"Music Album '{album_id}' not found.")
            artist = await session.get(MusicArtist, album.artist_id)
            assert artist is not None
            tfs = (
                (
                    await session.execute(
                        select(MusicTrackFile).where(MusicTrackFile.album_id == album.id)
                    )
                )
                .scalars()
                .all()
            )
            ranks, _, _ = await self._quality_ranks_and_profile(session, artist.quality_profile_id)
            existing_qid = (
                min(tfs, key=lambda f: ranks.get(f.quality_id, 0)).quality_id if tfs else None
            )
            qp_id = artist.quality_profile_id
            artist_name = artist.name
            album_title = album.title
            rel_year = album.release_year
            rg_mbid = album.musicbrainz_release_group_id

        ext_ids: dict[str, str] = {}
        if rg_mbid:
            ext_ids["musicbrainz_release_group"] = rg_mbid
        query = SearchQuery(
            media_type="music",
            query_text=f"{artist_name} {album_title}".strip(),
            artist=artist_name,
            album=album_title,
            year=rel_year,
            external_ids=ext_ids,
        )
        search_res = await self._indexer_service.search(
            "music",
            query,
            mode="interactive",
            transport=transport,
        )
        ctx = DecisionContext(
            media_type="music",
            expected_title=f"{artist_name} {album_title}".strip(),
            expected_year=rel_year,
            existing_quality_id=existing_qid,
        )
        _, evaluated, _ = await self._decision_service.evaluate_candidates(
            "music",
            search_res.candidates,
            quality_profile_id=qp_id,
            context=ctx,
        )

        out_candidates: list[MusicSearchCandidateDTO] = []
        for ev in evaluated:
            parsed = self._parser.parse_release(ev.candidate.title)
            extra = parsed.extra_tokens
            out_candidates.append(
                MusicSearchCandidateDTO(
                    guid=ev.candidate.guid,
                    title=ev.candidate.title,
                    indexer_id=ev.candidate.indexer_id,
                    indexer_name=ev.candidate.indexer_name,
                    protocol=ev.candidate.protocol,
                    download_url=ev.candidate.download_url or ev.candidate.magnet_uri or "",
                    size_bytes=int(ev.candidate.size_bytes or 0),
                    seeders=ev.candidate.seeders,
                    leechers=ev.candidate.leechers,
                    published_at=ev.candidate.published_at,
                    quality_id=parsed.quality_id,
                    quality_title=parsed.quality_title,
                    is_lossless=bool(extra.get("is_lossless")),
                    source_type=str(extra.get("source_type") or ""),
                    bit_depth=extra.get("bit_depth"),
                    sample_rate_hz=extra.get("sample_rate_hz"),
                    edition_tags=list(extra.get("edition_tags") or []),
                    release_group=parsed.release_group or "",
                    approved=ev.decision.approved,
                    score=round(ev.decision.total_score),
                    custom_format_score=round(ev.decision.custom_format_score),
                    rejections=[r.message for r in ev.decision.rejections],
                )
            )
        return MusicInteractiveSearchResponse(
            album_id=album_id,
            candidates=out_candidates,
            warnings=[w.message for w in search_res.warnings],
        )

    async def grab_album_release(
        self,
        album_id: str,
        req: MusicGrabRequest,
        *,
        is_interactive: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicGrabResponse:
        async with self._db.session() as session:
            album = await session.get(MusicAlbum, album_id)
            if album is None:
                raise MusicNotFoundError(f"Music Album '{album_id}' not found.")
            artist = await session.get(MusicArtist, album.artist_id)
            assert artist is not None
            tags = parse_json_str_list(artist.tags_json)

        is_magnet = req.download_url.strip().lower().startswith("magnet:")
        cand = ReleaseCandidate(
            indexer_id=req.indexer_id,
            indexer_name=req.indexer_id,
            guid=req.guid or req.download_url or str(uuid.uuid4()),
            title=req.title,
            protocol=req.protocol,
            download_url=None if is_magnet else req.download_url,
            magnet_uri=req.download_url if is_magnet else None,
            size_bytes=req.size_bytes,
        )
        tracked = await self._download_service.grab_release(
            "music",
            cand,
            media_item_id=album_id,
            is_interactive=is_interactive,
            tags=tags,
            transport=transport,
        )
        parsed = self._parser.parse_release(req.title)
        async with self._db.session() as session:
            await self._import_service.record_history_event(
                session,
                media_type="music",
                event_type="grabbed",
                release_title=req.title,
                media_item_id=album_id,
                quality_id=req.quality_id or parsed.quality_id,
                indexer_id=req.indexer_id or None,
                download_client_id=tracked.client_instance_id,
                details={
                    "protocol": req.protocol,
                    "download_id": tracked.download_id,
                    "release_group": req.release_group or parsed.release_group or "",
                    "advertised_quality_id": req.quality_id or parsed.quality_id,
                },
            )
            await session.commit()
        return MusicGrabResponse(
            grabbed=True,
            album_id=album_id,
            download_id=tracked.download_id,
            title=req.title,
            message=f"Grabbed '{req.title}' under isolated Music category.",
        )

    async def auto_search_album(
        self,
        album_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicGrabResponse:
        interactive = await self.interactive_search_album(album_id, transport=transport)
        approved = [c for c in interactive.candidates if c.approved]
        if not approved:
            return MusicGrabResponse(
                grabbed=False,
                album_id=album_id,
                message="No approved candidates found for album.",
            )
        best = approved[0]
        return await self.grab_album_release(
            album_id,
            MusicGrabRequest(
                guid=best.guid,
                title=best.title,
                indexer_id=best.indexer_id,
                protocol=best.protocol,
                download_url=best.download_url,
                size_bytes=best.size_bytes,
                release_group=best.release_group,
                quality_id=best.quality_id,
            ),
            is_interactive=False,
            transport=transport,
        )

    async def search_artist_missing(
        self,
        artist_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicAutoSearchResponse:
        async with self._db.session() as session:
            artist = await session.get(MusicArtist, artist_id)
            if artist is None:
                raise MusicNotFoundError(f"Music Artist '{artist_id}' not found.")
            albums = (
                (
                    await session.execute(
                        select(MusicAlbum).where(
                            MusicAlbum.artist_id == artist_id,
                            MusicAlbum.monitored.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )
            ranks, _, cutoff_id = await self._quality_ranks_and_profile(
                session, artist.quality_profile_id
            )
            cutoff_rank = ranks.get(cutoff_id, 0)
            downloading = await self._active_downloading_album_ids(session)
            eligible_ids: list[str] = []
            for alb in albums:
                summ = await self._compute_album_summary(
                    session, alb, artist.name, ranks, cutoff_rank, downloading
                )
                if summ.status == "missing" or (summ.owned_track_count > 0 and not summ.cutoff_met):
                    eligible_ids.append(alb.id)

        results: list[MusicGrabResponse] = []
        grabbed = 0
        for aid in eligible_ids:
            res = await self.auto_search_album(aid, transport=transport)
            results.append(res)
            if res.grabbed:
                grabbed += 1
        return MusicAutoSearchResponse(
            searched_albums=len(eligible_ids),
            grabbed_count=grabbed,
            results=results,
        )

    async def process_rss_candidates(
        self,
        candidates: list[ReleaseCandidate],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> int:
        """Evaluate newly polled Music RSS candidates against monitored albums."""
        if not candidates:
            return 0
        async with self._db.session() as session:
            artists = {
                a.id: a
                for a in (
                    await session.execute(
                        select(MusicArtist).where(MusicArtist.monitored.is_(True))
                    )
                )
                .scalars()
                .all()
            }
            if not artists:
                return 0
            albums = (
                (
                    await session.execute(
                        select(MusicAlbum).where(
                            MusicAlbum.artist_id.in_(list(artists.keys())),
                            MusicAlbum.monitored.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )
            downloading = await self._active_downloading_album_ids(session)

            targets: list[tuple[MusicArtist, MusicAlbum, str | None]] = []
            for alb in albums:
                art = artists[alb.artist_id]
                ranks, _, cutoff_id = await self._quality_ranks_and_profile(
                    session, art.quality_profile_id
                )
                summ = await self._compute_album_summary(
                    session, alb, art.name, ranks, ranks.get(cutoff_id, 0), downloading
                )
                if summ.status == "missing" or (summ.owned_track_count > 0 and not summ.cutoff_met):
                    tfs = (
                        (
                            await session.execute(
                                select(MusicTrackFile).where(MusicTrackFile.album_id == alb.id)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    ex_qid = (
                        min(tfs, key=lambda f: ranks.get(f.quality_id, 0)).quality_id
                        if tfs
                        else None
                    )
                    targets.append((art, alb, ex_qid))

        grabbed = 0
        for art, alb, ex_qid in targets:
            ctx = DecisionContext(
                media_type="music",
                expected_title=f"{art.name} {alb.title}".strip(),
                expected_year=alb.release_year,
                existing_quality_id=ex_qid,
            )
            _, evaluated, _ = await self._decision_service.evaluate_candidates(
                "music",
                candidates,
                quality_profile_id=art.quality_profile_id,
                context=ctx,
            )
            approved = [e for e in evaluated if e.decision.approved]
            if not approved:
                continue
            best = approved[0]
            try:
                res = await self.grab_album_release(
                    alb.id,
                    MusicGrabRequest(
                        guid=best.candidate.guid,
                        title=best.candidate.title,
                        indexer_id=best.candidate.indexer_id,
                        protocol=best.candidate.protocol,
                        download_url=best.candidate.download_url
                        or best.candidate.magnet_uri
                        or "",
                        size_bytes=best.candidate.size_bytes,
                    ),
                    is_interactive=False,
                    transport=transport,
                )
                if res.grabbed:
                    grabbed += 1
            except Exception as exc:
                logger.warning("music_rss_grab_failed", album_id=alb.id, error=str(exc))
        return grabbed

    async def handle_failed_download_fallback(
        self,
        media_type: MediaType,
        failed: TrackedDownloadDTO,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if media_type != "music" or not failed.media_item_id:
            return
        with contextlib.suppress(Exception):
            await self.auto_search_album(failed.media_item_id, transport=transport)

    # ------------------------------------------------------------------
    # Read-Only Tag-Verified Atomic Album Import & Manual Import (`US2`, Q1 & Q2)
    # ------------------------------------------------------------------

    async def _collect_audio_files_in_path(
        self, source_path: Path, allowed_extensions: list[str]
    ) -> tuple[list[Path], list[str]]:
        if not await asyncio.to_thread(source_path.exists):
            return ([], [f"Download path does not exist: {source_path}"])
        candidates: list[Path] = []
        if await asyncio.to_thread(source_path.is_file):
            candidates = [source_path]
        else:
            candidates = await asyncio.to_thread(
                lambda: [p for p in sorted(source_path.rglob("*")) if p.is_file()]
            )

        audio_files: list[Path] = []
        warnings: list[str] = []
        for path in candidates:
            size = (await asyncio.to_thread(path.stat)).st_size
            cls = self._strategy.classify_file(
                path,
                size_bytes=size,
                allowed_extensions=allowed_extensions,
                ignore_samples=True,
            )
            if cls.kind == "media":
                audio_files.append(path)
            elif cls.kind in {"suspicious", "archive"} and cls.reason:
                warnings.append(cls.reason)
        return (audio_files, warnings)

    async def _build_candidate_editions(
        self, session: AsyncSession, album_id: str
    ) -> list[CandidateReleaseEdition]:
        rels = (
            (
                await session.execute(
                    select(MusicAlbumRelease).where(MusicAlbumRelease.album_id == album_id)
                )
            )
            .scalars()
            .all()
        )
        editions: list[CandidateReleaseEdition] = []
        for r in rels:
            trks = (
                (
                    await session.execute(
                        select(MusicTrack)
                        .where(MusicTrack.album_release_id == r.id)
                        .order_by(MusicTrack.medium_number.asc(), MusicTrack.track_number.asc())
                    )
                )
                .scalars()
                .all()
            )
            if not trks:
                continue
            slots = tuple(
                CandidateTrackSlot(
                    track_id=t.id,
                    medium_number=t.medium_number,
                    track_number=t.track_number,
                    title=t.title,
                    track_artist=t.track_artist,
                    duration_ms=t.duration_ms,
                    musicbrainz_recording_id=t.musicbrainz_recording_id,
                )
                for t in trks
            )
            editions.append(
                CandidateReleaseEdition(
                    album_release_id=r.id,
                    musicbrainz_release_id=r.musicbrainz_release_id,
                    title=r.title,
                    medium_count=r.medium_count,
                    track_count=r.track_count or len(slots),
                    tracks=slots,
                )
            )
        return editions

    async def _execute_atomic_album_import(
        self,
        *,
        source_path: Path,
        artist_id: str,
        album_id: str,
        release_title: str,
        transfer_mode: TransferMode,
        advertised_quality_id: str | None = None,
        preferred_release_id: str | None = None,
        allow_partial_import: bool = False,
        allow_quality_override: bool = False,
        download_id: str | None = None,
        indexer_id: str | None = None,
        client_instance_id: str | None = None,
    ) -> tuple[
        bool,
        str | None,
        str,
        list[TrackedLibraryFileDTO],
        MusicManualImportResponse | None,
    ]:
        """Core atomic album import & upgrade engine enforcing Q1, Q2, Q4, Principle II & VI."""
        async with self._db.session() as session:
            artist = await session.get(MusicArtist, artist_id)
            album = await session.get(MusicAlbum, album_id)
            if artist is None or album is None or album.artist_id != artist.id:
                return (False, "NOT_FOUND", "Target Artist or Album not found.", [], None)

            rf = await session.get(MusicRootFolder, artist.root_folder_id)
            if rf is None:
                return (False, "ROOT_FOLDER_MISSING", "Artist Music Root Folder missing.", [], None)

            imp_cfg = await self._import_service.get_import_settings(session, "music")
            music_cfg_row = await self._get_music_settings_row(session)
            naming_cfg = self._naming_config_from_row(music_cfg_row)
            companion_exts = parse_json_str_list(music_cfg_row.companion_file_extensions_json)
            ranks, allowed_qids, _ = await self._quality_ranks_and_profile(
                session, artist.quality_profile_id
            )
            existing_tfs = (
                (
                    await session.execute(
                        select(MusicTrackFile).where(MusicTrackFile.album_id == album.id)
                    )
                )
                .scalars()
                .all()
            )
            existing_qid = (
                min(existing_tfs, key=lambda f: ranks.get(f.quality_id, 0)).quality_id
                if existing_tfs
                else None
            )
            editions = await self._build_candidate_editions(session, album.id)
            rf_path = Path(rf.path)
            recycle_bin = imp_cfg.recycle_bin_path
            allowed_exts = list(imp_cfg.allowed_extensions) or list(MUSIC_AUDIO_EXTENSIONS)

        audio_paths, scan_warnings = await self._collect_audio_files_in_path(
            source_path, allowed_exts
        )
        if not audio_paths:
            reason = "; ".join(scan_warnings) or "No valid audio tracks found in download."
            return (False, "NO_AUDIO_FILES", reason, [], None)

        # Strictly read-only mutagen inspection
        probed_tracks: list[ProbedAudioTrack] = []
        for ap in audio_paths:
            try:
                probed_tracks.append(await probe_audio_file(ap))
            except UnreadableAudioError as exc:
                return (False, "UNREADABLE_AUDIO", f"Unreadable Audio File: {exc}", [], None)

        # Clarification Q1: verify real probed audio quality (catches fake/transcoded lossy)
        parsed = self._parser.parse_release(release_title)
        adv_qid = advertised_quality_id or parsed.quality_id
        q_check = verify_probed_album_quality(
            probed_tracks=probed_tracks,
            advertised_quality_id=adv_qid,
            allowed_quality_ids=allowed_qids,
            quality_ranks=ranks,
            existing_quality_id=existing_qid,
            allow_quality_override=allow_quality_override,
        )
        if not q_check.ok:
            return (False, q_check.block_code or "QUALITY_MISMATCH", q_check.reason, [], None)

        # Weighted Album Release edition matching
        match_res = select_best_edition(
            probed_tracks,
            editions,
            preferred_release_id=preferred_release_id,
        )
        if match_res is None:
            return (
                False,
                "NO_RELEASE_EDITION",
                "Album has no candidate Album Release editions with tracklists to match.",
                [],
                None,
            )

        # Clarification Q2: Incomplete Album block unless Manual Import explicitly confirms override
        if not match_res.is_complete and not allow_partial_import:
            missing_cnt = len(match_res.unmatched_slots)
            reason = (
                f"Incomplete Album: matched {len(match_res.matched_pairs)} of "
                f"{len(match_res.edition.tracks)} expected tracks "
                f"({missing_cnt} missing on edition '{match_res.edition.title}'). "
                "Use Manual Import to switch edition or confirm Import Partial Album."
            )
            return (False, "INCOMPLETE_ALBUM", reason, [], None)

        if not match_res.matched_pairs:
            return (
                False,
                "INCOMPLETE_ALBUM",
                "No downloaded audio tracks could be mapped to the selected Album Release.",
                [],
                None,
            )

        # Stage ALL new audio tracks & allowlisted companions BEFORE superseding any old files!
        staged_destinations: list[Path] = []
        staged_records: list[
            tuple[ProbedAudioTrack, CandidateTrackSlot, Path, str, TransferMode]
        ] = []
        staged_companions: list[str] = []
        album_dest_dir: Path | None = None

        try:
            for pair in match_res.matched_pairs:
                p_track = pair.probed
                slot = pair.slot
                naming_ctx = MusicTrackNamingContext(
                    artist_name=artist.name,
                    album_title=album.title,
                    release_year=album.release_year,
                    album_type=album.primary_type,
                    medium_number=slot.medium_number,
                    medium_count=match_res.edition.medium_count,
                    medium_format="Disc",
                    track_number=slot.track_number,
                    track_title=slot.title,
                    track_artist=slot.track_artist or p_track.artist or artist.name,
                    is_various_artists=artist.is_various_artists,
                    extension=p_track.path.suffix.lower(),
                    quality_full=q_check.effective_quality_title,
                    audio_codec=p_track.codec.upper(),
                    bit_depth=p_track.bit_depth,
                    sample_rate_hz=p_track.sample_rate_hz,
                    release_group=parsed.release_group or "",
                )
                _, rel_posix = render_music_track_relative_path(naming_ctx, naming_cfg)
                dst_path = rf_path / rel_posix
                if album_dest_dir is None:
                    # Parent folder of album tracks (or parent of Disc XX subfolder)
                    album_dest_dir = (
                        dst_path.parent.parent
                        if match_res.edition.medium_count > 1
                        and "/" in naming_cfg.multi_disc_track_format
                        else dst_path.parent
                    )
                # Use temporary staging filename first so atomic swap never collides with old tracks
                stage_path = dst_path.with_name(f".mh_stage_{uuid.uuid4().hex[:8]}_{dst_path.name}")
                actual_mode = await asyncio.to_thread(
                    _transfer_file_sync, p_track.path, stage_path, transfer_mode
                )
                staged_destinations.append(stage_path)
                staged_records.append((p_track, slot, dst_path, rel_posix, actual_mode))

            # Optional pre-existing allowlisted companion release files (.lrc, .cue, .log)
            comp_sources = await asyncio.to_thread(
                find_allowlisted_companion_files,
                source_path,
                allowed_extensions=companion_exts,
            )
            companion_stage_pairs: list[tuple[Path, Path]] = []
            if comp_sources and album_dest_dir is not None:
                for comp_src in comp_sources:
                    comp_dst = album_dest_dir / comp_src.name
                    comp_stage = comp_dst.with_name(
                        f".mh_stage_{uuid.uuid4().hex[:8]}_{comp_dst.name}"
                    )
                    await asyncio.to_thread(
                        _transfer_file_sync, comp_src, comp_stage, transfer_mode
                    )
                    staged_destinations.append(comp_stage)
                    companion_stage_pairs.append((comp_stage, comp_dst))
                    staged_companions.append(str(comp_dst.relative_to(rf_path)))

        except Exception as exc:
            # Roll back ALL staged files on any failure — zero hybrid folders!
            for sp in staged_destinations:
                await asyncio.to_thread(sp.unlink, True)
            return (False, "STAGING_FAILED", f"Atomic album staging failed: {exc}", [], None)

        # Commit Phase: retire old TrackFiles to recycle bin, then promote staged files!
        now = utcnow()
        is_upgrade = len(existing_tfs) > 0
        imported_dtos: list[TrackedLibraryFileDTO] = []

        async with self._db.session() as session:
            album_row = await session.get(MusicAlbum, album_id)
            assert album_row is not None

            # 1. Retire old TrackFiles cleanly via recycle bin
            old_tfs = (
                (
                    await session.execute(
                        select(MusicTrackFile).where(MusicTrackFile.album_id == album_id)
                    )
                )
                .scalars()
                .all()
            )
            for old_tf in old_tfs:
                old_p = Path(old_tf.absolute_path)
                if await asyncio.to_thread(old_p.is_file):
                    await asyncio.to_thread(_move_to_recycle_or_unlink_sync, old_p, recycle_bin)
                for old_comp_rel in parse_json_str_list(old_tf.companion_files_json):
                    cp = rf_path / old_comp_rel
                    if await asyncio.to_thread(cp.is_file):
                        await asyncio.to_thread(_move_to_recycle_or_unlink_sync, cp, recycle_bin)
                await session.delete(old_tf)
            await session.flush()

            # 2. Switch active AlbumRelease to matched edition
            all_rels = (
                (
                    await session.execute(
                        select(MusicAlbumRelease).where(MusicAlbumRelease.album_id == album_id)
                    )
                )
                .scalars()
                .all()
            )
            for r in all_rels:
                r.is_selected = r.id == match_res.edition.album_release_id
            album_row.selected_release_id = match_res.edition.album_release_id
            album_row.updated_at = now

            # Clear old track_file_id links on matched edition
            edition_tracks = {
                t.id: t
                for t in (
                    await session.execute(
                        select(MusicTrack).where(
                            MusicTrack.album_release_id == match_res.edition.album_release_id
                        )
                    )
                )
                .scalars()
                .all()
            }
            for t in edition_tracks.values():
                t.track_file_id = None

            # 3. Atomically promote staged files to final destinations & persist MusicTrackFile rows
            for idx, (p_track, slot, dst_path, rel_posix, actual_mode) in enumerate(staged_records):
                stage_path = staged_destinations[idx]
                await asyncio.to_thread(dst_path.parent.mkdir, parents=True, exist_ok=True)
                await asyncio.to_thread(os.replace, stage_path, dst_path)

                tf_row = MusicTrackFile(
                    artist_id=artist_id,
                    album_id=album_id,
                    disc_number=slot.medium_number,
                    track_number=slot.track_number,
                    relative_path=rel_posix,
                    absolute_path=str(dst_path),
                    size_bytes=p_track.size_bytes,
                    quality_id=q_check.effective_quality_id,
                    quality_title=q_check.effective_quality_title,
                    release_group=parsed.release_group or "",
                    source_type=str(parsed.extra_tokens.get("source_type") or ""),
                    edition_tags_json=json.dumps(
                        list(parsed.extra_tokens.get("edition_tags") or [])
                    ),
                    codec=p_track.codec,
                    is_lossless=p_track.is_lossless,
                    bitrate_kbps=p_track.bitrate_kbps,
                    bitrate_mode=p_track.bitrate_mode,
                    sample_rate_hz=p_track.sample_rate_hz,
                    bit_depth=p_track.bit_depth,
                    channels=p_track.channels,
                    duration_ms=p_track.duration_ms,
                    audio_tags_json=json.dumps(p_track.raw_tags),
                    companion_files_json=json.dumps(staged_companions if idx == 0 else []),
                    file_sha256=p_track.file_sha256,
                    imported_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(tf_row)
                await session.flush()

                trk_row = edition_tracks.get(slot.track_id)
                if trk_row is not None:
                    trk_row.track_file_id = tf_row.id

                imported_dtos.append(
                    TrackedLibraryFileDTO(
                        file_id=tf_row.id,
                        media_type="music",
                        media_item_id=album_id,
                        title=slot.title,
                        release_title=release_title,
                        relative_path=rel_posix,
                        absolute_path=str(dst_path),
                        size_bytes=p_track.size_bytes,
                        quality_id=q_check.effective_quality_id,
                        quality_title=q_check.effective_quality_title,
                        release_group=parsed.release_group or None,
                        transfer_mode=actual_mode,
                        source_download_id=download_id,
                        extra_tokens={
                            "codec": p_track.codec,
                            "bit_depth": p_track.bit_depth,
                            "sample_rate_hz": p_track.sample_rate_hz,
                        },
                        imported_at=now,
                        updated_at=now,
                    )
                )

            # Promote staged companion files
            for comp_stage, comp_dst in companion_stage_pairs:
                await asyncio.to_thread(comp_dst.parent.mkdir, parents=True, exist_ok=True)
                await asyncio.to_thread(os.replace, comp_stage, comp_dst)

            # 4. Record immutable History event (including partial override note per Q2)
            is_partial = not match_res.is_complete
            history_details: dict[str, Any] = {
                "album_release_id": match_res.edition.album_release_id,
                "edition_title": match_res.edition.title,
                "edition_score": match_res.score,
                "imported_tracks": len(staged_records),
                "expected_tracks": len(match_res.edition.tracks),
                "is_partial": is_partial,
                "partial_import_override": bool(is_partial and allow_partial_import),
                "quality_override": bool(allow_quality_override),
                "companion_files": staged_companions,
                "warnings": list(q_check.warnings),
            }
            await self._import_service.record_history_event(
                session,
                media_type="music",
                event_type="upgraded" if is_upgrade else "imported",
                release_title=release_title,
                media_item_id=album_id,
                quality_id=q_check.effective_quality_id,
                indexer_id=indexer_id,
                download_client_id=client_instance_id,
                source_path=str(source_path),
                destination_path=str(album_dest_dir) if album_dest_dir else str(rf_path),
                transfer_mode=transfer_mode,
                details=history_details,
            )
            await session.commit()

        resp = MusicManualImportResponse(
            imported=True,
            artist_id=artist_id,
            album_id=album_id,
            album_release_id=match_res.edition.album_release_id,
            imported_track_count=len(staged_records),
            expected_track_count=len(match_res.edition.tracks),
            is_partial=not match_res.is_complete,
            effective_quality_id=q_check.effective_quality_id,
            effective_quality_title=q_check.effective_quality_title,
            companion_files=staged_companions,
            warnings=list(q_check.warnings),
        )
        return (True, None, "Imported successfully.", imported_dtos, resp)

    async def import_completed_download(self, tracked: TrackedDownloadDTO) -> ImportResultDTO:
        """Domain importer registered via `register_domain_importer('music', ...)`."""
        local_raw = tracked.mapped_local_path or tracked.remote_output_path or ""
        if not local_raw.strip():
            msg = "Completed Music download has no local or mapped output path."
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        source_path = Path(local_raw)
        album_id = tracked.media_item_id
        if not album_id:
            msg = (
                "Completed Music download is not linked to a tracked Album; "
                "resolve via Manual Import."
            )
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        async with self._db.session() as session:
            album = await session.get(MusicAlbum, album_id)
            if album is None:
                msg = f"Linked Music Album '{album_id}' no longer exists."
                await self._import_service.set_download_blocked_status(
                    tracked.download_id, status="import_blocked", warning=msg
                )
                return ImportResultDTO(status="import_blocked", warnings=[msg])
            artist_id = album.artist_id
            imp_cfg = await self._import_service.get_import_settings(session, "music")

        transfer_mode: TransferMode = (
            ("hardlink" if imp_cfg.use_hardlinks else "copy")
            if tracked.protocol == "torrent"
            else "move"
        )

        ok, _block_code, message, imported_files, _resp = await self._execute_atomic_album_import(
            source_path=source_path,
            artist_id=artist_id,
            album_id=album_id,
            release_title=tracked.release_title,
            transfer_mode=transfer_mode,
            download_id=tracked.download_id,
            indexer_id=tracked.indexer_id,
            client_instance_id=tracked.client_instance_id,
        )
        if not ok:
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=message
            )
            return ImportResultDTO(status="import_blocked", warnings=[message])

        await self._download_service.mark_imported(tracked.download_id)
        return ImportResultDTO(
            status="imported",
            imported_files=imported_files,
            warnings=[],
        )

    async def manual_import(self, req: MusicManualImportRequest) -> MusicManualImportResponse:
        """Resolve a blocked download or local folder via Manual Import (Q1, Q2, Q5)."""
        source_path = Path(req.source_path.strip())
        if not await asyncio.to_thread(source_path.exists):
            raise MusicNotFoundError(f"Manual Import source path does not exist: {source_path}")

        artist_id = req.artist_id
        album_id = req.album_id

        # Clarification Q5: explicit opt-in local tag-derived album import without MusicBrainz
        if req.import_as_local and (not artist_id or not album_id):
            async with self._db.session() as session:
                rf = (
                    await session.get(MusicRootFolder, req.root_folder_id)
                    if req.root_folder_id
                    else await self._get_default_root_folder(session)
                )
                if rf is None:
                    raise MusicNotFoundError("Music Root Folder not found for local import.")
                mp = (
                    await session.get(MusicMetadataProfile, req.metadata_profile_id)
                    if req.metadata_profile_id
                    else await self._get_default_metadata_profile(session)
                )
                if mp is None:
                    raise MusicNotFoundError("Music Metadata Profile not found.")
                qp_id = req.quality_profile_id or await self._get_default_quality_profile_id(
                    session
                )
                settings_row = await self._get_music_settings_row(session)
                naming_cfg = self._naming_config_from_row(settings_row)
                imp_cfg = await self._import_service.get_import_settings(session, "music")
                allowed_exts = list(imp_cfg.allowed_extensions) or list(MUSIC_AUDIO_EXTENSIONS)

            audio_paths, _ = await self._collect_audio_files_in_path(source_path, allowed_exts)
            if not audio_paths:
                raise MusicConflictError(
                    "No valid audio tracks found for local tag-derived import."
                )
            probed: list[ProbedAudioTrack] = [await probe_audio_file(p) for p in audio_paths]
            artist_id, album_id, created_rel_id = await self._create_local_unlinked_album_from_tags(
                probed=probed,
                folder_path=source_path,
                root_folder_id=rf.id,
                root_folder_path=rf.path,
                quality_profile_id=qp_id,
                metadata_profile_id=mp.id,
                naming_cfg=naming_cfg,
                monitored=False,
            )
            req_rel_id: str | None = req.album_release_id or created_rel_id
        else:
            if not album_id:
                raise MusicConflictError(
                    "Provide album_id (and artist_id) or set import_as_local=True."
                )
            if not artist_id:
                async with self._db.session() as session:
                    alb = await session.get(MusicAlbum, album_id)
                    if alb is None:
                        raise MusicNotFoundError(f"Music Album '{album_id}' not found.")
                    artist_id = alb.artist_id
            req_rel_id = req.album_release_id

        ok, _block_code, message, _files, resp = await self._execute_atomic_album_import(
            source_path=source_path,
            artist_id=artist_id,
            album_id=album_id,
            release_title=source_path.name,
            transfer_mode=req.transfer_mode,
            preferred_release_id=req_rel_id,
            allow_partial_import=req.allow_partial_import,
            allow_quality_override=req.allow_quality_override,
            download_id=req.download_id,
        )
        if not ok or resp is None:
            raise MusicConflictError(message)
        if req.download_id:
            with contextlib.suppress(Exception):
                await self._download_service.mark_imported(req.download_id)
        return resp

    # ------------------------------------------------------------------
    # Two-Step Read-Only Library Import Scanner & Organize/Rename (`US3`, Q5)
    # ------------------------------------------------------------------

    async def _create_local_unlinked_album_from_tags(
        self,
        *,
        probed: list[ProbedAudioTrack],
        folder_path: Path,
        root_folder_id: str,
        root_folder_path: str,
        quality_profile_id: str,
        metadata_profile_id: str,
        naming_cfg: MusicNamingConfig,
        monitored: bool,
        artist_name_override: str | None = None,
        album_title_override: str | None = None,
        is_various_artists_override: bool = False,
    ) -> tuple[str, str, str]:
        """Create local tag-derived Artist/Album/Release/Tracks (nullable MBIDs, Q5)."""
        now = utcnow()
        first = probed[0]
        is_va = is_various_artists_override or any(t.is_compilation for t in probed)
        inferred_artist = (
            "Various Artists"
            if is_va
            else (
                artist_name_override
                or first.album_artist
                or first.artist
                or folder_path.parent.name
                or "Unknown Artist"
            )
        )
        inferred_album = album_title_override or first.album or folder_path.name or "Untitled Album"
        inferred_year = first.year

        async with self._db.session() as session:
            artist = (
                await session.execute(
                    select(MusicArtist).where(
                        func.lower(MusicArtist.name) == inferred_artist.lower()
                    )
                )
            ).scalar_one_or_none()
            if artist is None:
                artist_rel = render_artist_folder(inferred_artist, naming_cfg)
                artist = MusicArtist(
                    musicbrainz_artist_id=CANONICAL_VARIOUS_ARTISTS_MBID if is_va else None,
                    name=inferred_artist,
                    sort_name=inferred_artist,
                    is_various_artists=is_va,
                    is_local_unlinked=not is_va,
                    monitored=monitored,
                    monitor_policy="none",
                    quality_profile_id=quality_profile_id,
                    metadata_profile_id=metadata_profile_id,
                    root_folder_id=root_folder_id,
                    folder_path=str(Path(root_folder_path) / artist_rel),
                    created_at=now,
                    updated_at=now,
                )
                session.add(artist)
                await session.flush()

            album = MusicAlbum(
                artist_id=artist.id,
                musicbrainz_release_group_id=None,
                title=inferred_album,
                sort_title=inferred_album,
                primary_type="Album",
                secondary_types_json=json.dumps(["Compilation"] if is_va else []),
                release_date=date(inferred_year, 1, 1) if inferred_year else None,
                release_year=inferred_year,
                is_local_unlinked=True,
                monitored=monitored,
                created_at=now,
                updated_at=now,
            )
            session.add(album)
            await session.flush()

            discs = {max(1, t.disc_number) for t in probed}
            rel = MusicAlbumRelease(
                album_id=album.id,
                musicbrainz_release_id=None,
                title=f"{inferred_album} (Local)",
                status="Official",
                media_format="Digital Media",
                medium_count=max(1, len(discs)),
                track_count=len(probed),
                is_selected=True,
                created_at=now,
                updated_at=now,
            )
            session.add(rel)
            await session.flush()
            album.selected_release_id = rel.id

            sorted_probed = sorted(
                probed,
                key=lambda t: (t.disc_number, t.track_number or 999, t.path.name),
            )
            seen_pos: set[tuple[int, int]] = set()
            for idx, p in enumerate(sorted_probed, start=1):
                disc = max(1, p.disc_number)
                trk_no = p.track_number or idx
                while (disc, trk_no) in seen_pos:
                    trk_no += 1
                seen_pos.add((disc, trk_no))
                session.add(
                    MusicTrack(
                        album_release_id=rel.id,
                        album_id=album.id,
                        medium_number=disc,
                        medium_format="Digital Media",
                        track_number=trk_no,
                        title=p.title or p.path.stem,
                        track_artist=p.artist or inferred_artist,
                        duration_ms=p.duration_ms,
                        created_at=now,
                        updated_at=now,
                    )
                )
            await session.commit()
            return (artist.id, album.id, rel.id)

    async def scan_library_import(
        self,
        req: MusicLibraryScanRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicLibraryScanResponse:
        """Step 1 (Strictly Read-Only): inspect folders via embedded tags + propose MB matches."""
        async with self._db.session() as session:
            rf: MusicRootFolder | None = None
            if req.root_folder_id:
                rf = await session.get(MusicRootFolder, req.root_folder_id)
                if rf is None:
                    raise MusicNotFoundError(f"Music Root Folder '{req.root_folder_id}' not found.")
                scan_path = Path(req.path.strip()) if req.path else Path(rf.path)
            elif req.path:
                scan_path = Path(req.path.strip())
            else:
                rf = await self._get_default_root_folder(session)
                scan_path = Path(rf.path)

            tracked_paths = set(
                (await session.execute(select(MusicTrackFile.absolute_path))).scalars().all()
            )
            mb_cfg: MusicBrainzConfig | None = None
            instance_id = "musicbrainz"
            with contextlib.suppress(MusicMetadataUnavailableError):
                instance_id, mb_cfg = await self._resolve_musicbrainz(session)

        groups = await scan_music_directory_readonly(scan_path)
        items: list[MusicLibraryScanAlbumItem] = []

        async with httpx.AsyncClient(
            transport=transport,
            timeout=mb_cfg.timeout_seconds if mb_cfg else 15.0,
        ) as client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id="musicbrainz",
                http_client=client,
                logger=logger,
            )
            for grp in groups:
                if not grp.probed_tracks:
                    items.append(
                        MusicLibraryScanAlbumItem(
                            folder_path=str(grp.folder_path),
                            inferred_artist=grp.inferred_artist,
                            inferred_album=grp.inferred_album,
                            inferred_year=grp.inferred_year,
                            is_various_artists=grp.is_various_artists,
                            disc_count=grp.disc_count,
                            track_count=0,
                            status="unreadable",
                            warnings=grp.unreadable_files or ["No readable audio files found."],
                        )
                    )
                    continue

                first = grp.probed_tracks[0]
                already = all(str(t.path) in tracked_paths for t in grp.probed_tracks)
                proposed_artist_mbid = grp.embedded_artist_mbid
                proposed_artist_name: str | None = None
                proposed_rg_mbid = grp.embedded_release_group_mbid
                proposed_album_title: str | None = None
                confidence = 0.0

                if not already and mb_cfg is not None:
                    with contextlib.suppress(Exception):
                        search_q = (
                            grp.embedded_release_group_mbid
                            if grp.embedded_release_group_mbid
                            else f"{grp.inferred_artist} {grp.inferred_album}".strip()
                        )
                        hits = await self._mb_plugin.search_albums(mb_cfg, ctx, search_q)
                        if hits:
                            best_hit = hits[0]
                            hit_title = best_hit.title
                            hit_artist = str(best_hit.extra.get("artist_name") or "")
                            t_sim = SequenceMatcher(
                                None, grp.inferred_album.lower(), hit_title.lower()
                            ).ratio()
                            a_sim = (
                                1.0
                                if grp.is_various_artists
                                else SequenceMatcher(
                                    None, grp.inferred_artist.lower(), hit_artist.lower()
                                ).ratio()
                            )
                            conf = round((0.6 * t_sim + 0.4 * a_sim), 2)
                            if grp.embedded_release_group_mbid or conf >= 0.65:
                                proposed_rg_mbid = best_hit.external_id
                                proposed_album_title = hit_title
                                proposed_artist_mbid = (
                                    CANONICAL_VARIOUS_ARTISTS_MBID
                                    if grp.is_various_artists
                                    else str(best_hit.extra.get("artist_mbid") or "")
                                    or proposed_artist_mbid
                                )
                                proposed_artist_name = (
                                    "Various Artists"
                                    if grp.is_various_artists
                                    else hit_artist or grp.inferred_artist
                                )
                                confidence = 1.0 if grp.embedded_release_group_mbid else conf

                status: Literal["matched", "unmatched", "already_tracked", "unreadable"]
                if already:
                    status = "already_tracked"
                elif proposed_rg_mbid and proposed_artist_mbid:
                    status = "matched"
                else:
                    status = "unmatched"

                items.append(
                    MusicLibraryScanAlbumItem(
                        folder_path=str(grp.folder_path),
                        inferred_artist=grp.inferred_artist,
                        inferred_album=grp.inferred_album,
                        inferred_year=grp.inferred_year,
                        is_various_artists=grp.is_various_artists,
                        disc_count=grp.disc_count,
                        track_count=len(grp.probed_tracks),
                        probed_quality_id=first.quality_id,
                        probed_quality_title=first.quality_title,
                        probed_codec=first.codec,
                        status=status,
                        proposed_artist_mbid=proposed_artist_mbid,
                        proposed_artist_name=proposed_artist_name,
                        proposed_release_group_mbid=proposed_rg_mbid,
                        proposed_album_title=proposed_album_title,
                        confidence=confidence,
                        sample_tracks=[t.title or t.path.name for t in grp.probed_tracks[:5]],
                        warnings=grp.unreadable_files,
                    )
                )

        return MusicLibraryScanResponse(
            root_folder_id=rf.id if rf else req.root_folder_id,
            scan_path=str(scan_path),
            total_folders_scanned=len(items),
            matched_count=sum(1 for i in items if i.status == "matched"),
            unmatched_count=sum(1 for i in items if i.status == "unmatched"),
            already_tracked_count=sum(1 for i in items if i.status == "already_tracked"),
            items=items,
        )

    async def commit_library_import(
        self,
        req: MusicLibraryCommitRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicLibraryCommitResponse:
        """Step 2: Register confirmed Library Import matches WITHOUT moving/modifying disk files."""
        async with self._db.session() as session:
            rf = await session.get(MusicRootFolder, req.root_folder_id)
            if rf is None:
                raise MusicNotFoundError(f"Music Root Folder '{req.root_folder_id}' not found.")
            mp = (
                await session.get(MusicMetadataProfile, req.metadata_profile_id)
                if req.metadata_profile_id
                else await self._get_default_metadata_profile(session)
            )
            if mp is None:
                raise MusicNotFoundError("Music Metadata Profile not found.")
            qp_id = req.quality_profile_id or await self._get_default_quality_profile_id(session)
            settings_row = await self._get_music_settings_row(session)
            naming_cfg = self._naming_config_from_row(settings_row)
            rf_path = Path(rf.path)

        imported_artists = 0
        imported_albums = 0
        imported_files = 0
        local_unlinked = 0
        errors: list[str] = []

        for sel in req.selections:
            folder = Path(sel.folder_path)
            groups = await scan_music_directory_readonly(folder)
            if not groups or not groups[0].probed_tracks:
                errors.append(f"No readable audio files found under '{sel.folder_path}'.")
                continue
            probed = groups[0].probed_tracks

            try:
                if sel.import_as_local:
                    # Clarification Q5: explicit opt-in local tag-derived record (nullable MBIDs)
                    artist_id, album_id, rel_id = await self._create_local_unlinked_album_from_tags(
                        probed=probed,
                        folder_path=folder,
                        root_folder_id=rf.id,
                        root_folder_path=rf.path,
                        quality_profile_id=qp_id,
                        metadata_profile_id=mp.id,
                        naming_cfg=naming_cfg,
                        monitored=req.monitored,
                        artist_name_override=sel.artist_name,
                        album_title_override=sel.album_title,
                        is_various_artists_override=sel.is_various_artists
                        or groups[0].is_various_artists,
                    )
                    imported_artists += 1
                    imported_albums += 1
                    local_unlinked += 1
                else:
                    if not sel.musicbrainz_artist_id or not sel.musicbrainz_release_group_id:
                        errors.append(
                            f"Selection '{sel.folder_path}' requires MusicBrainz IDs "
                            "or import_as_local=True."
                        )
                        continue

                    async with self._db.session() as session:
                        existing_art = (
                            await session.execute(
                                select(MusicArtist).where(
                                    func.lower(MusicArtist.musicbrainz_artist_id)
                                    == sel.musicbrainz_artist_id.strip().lower()
                                )
                            )
                        ).scalar_one_or_none()
                    if existing_art is None:
                        art_detail = await self.add_artist(
                            MusicArtistCreate(
                                musicbrainz_artist_id=sel.musicbrainz_artist_id,
                                quality_profile_id=qp_id,
                                metadata_profile_id=mp.id,
                                root_folder_id=rf.id,
                                monitored=req.monitored,
                                monitor_policy="existing",
                                target_release_group_mbid=sel.musicbrainz_release_group_id,
                            ),
                            transport=transport,
                        )
                        artist_id = art_detail.id
                        imported_artists += 1
                    else:
                        artist_id = existing_art.id

                    async with self._db.session() as session:
                        alb = (
                            await session.execute(
                                select(MusicAlbum).where(
                                    MusicAlbum.artist_id == artist_id,
                                    func.lower(MusicAlbum.musicbrainz_release_group_id)
                                    == sel.musicbrainz_release_group_id.strip().lower(),
                                )
                            )
                        ).scalar_one_or_none()
                        if alb is None:
                            errors.append(
                                f"Album '{sel.musicbrainz_release_group_id}' not found on artist."
                            )
                            continue
                        album_id = alb.id
                        editions = await self._build_candidate_editions(session, album_id)
                        best = select_best_edition(probed, editions)
                        rel_id = (
                            best.edition.album_release_id
                            if best is not None
                            else (alb.selected_release_id or "")
                        )
                        imported_albums += 1

                # Register existing files in-place WITHOUT touching disk!
                now = utcnow()
                async with self._db.session() as session:
                    tracks = (
                        (
                            await session.execute(
                                select(MusicTrack)
                                .where(MusicTrack.album_release_id == rel_id)
                                .order_by(
                                    MusicTrack.medium_number.asc(), MusicTrack.track_number.asc()
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    by_pos = {(t.medium_number, t.track_number): t for t in tracks}
                    for idx, p in enumerate(probed, start=1):
                        abs_str = str(p.path)
                        dup_tf = (
                            await session.execute(
                                select(MusicTrackFile).where(
                                    MusicTrackFile.absolute_path == abs_str
                                )
                            )
                        ).scalar_one_or_none()
                        if dup_tf is not None:
                            continue
                        try:
                            rel_str = str(p.path.relative_to(rf_path))
                        except ValueError:
                            rel_str = p.path.name
                        disc = max(1, p.disc_number)
                        trk_no = p.track_number or idx
                        tf = MusicTrackFile(
                            artist_id=artist_id,
                            album_id=album_id,
                            disc_number=disc,
                            track_number=trk_no,
                            relative_path=rel_str,
                            absolute_path=abs_str,
                            size_bytes=p.size_bytes,
                            quality_id=p.quality_id,
                            quality_title=p.quality_title,
                            codec=p.codec,
                            is_lossless=p.is_lossless,
                            bitrate_kbps=p.bitrate_kbps,
                            bitrate_mode=p.bitrate_mode,
                            sample_rate_hz=p.sample_rate_hz,
                            bit_depth=p.bit_depth,
                            channels=p.channels,
                            duration_ms=p.duration_ms,
                            audio_tags_json=json.dumps(p.raw_tags),
                            file_sha256=p.file_sha256,
                            imported_at=now,
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(tf)
                        await session.flush()
                        trk_row = by_pos.get((disc, trk_no))
                        if trk_row is not None:
                            trk_row.track_file_id = tf.id
                        imported_files += 1
                    await session.commit()
            except Exception as exc:
                errors.append(f"Failed importing '{sel.folder_path}': {exc}")

        return MusicLibraryCommitResponse(
            imported_artists=imported_artists,
            imported_albums=imported_albums,
            imported_track_files=imported_files,
            local_unlinked_albums=local_unlinked,
            errors=errors,
        )

    async def preview_organize(self, req: MusicOrganizeRequest) -> MusicOrganizePreviewResponse:
        async with self._db.session() as session:
            settings_row = await self._get_music_settings_row(session)
            naming_cfg = self._naming_config_from_row(settings_row)

            stmt = select(MusicTrackFile)
            if req.album_id:
                stmt = stmt.where(MusicTrackFile.album_id == req.album_id)
            elif req.artist_id:
                stmt = stmt.where(MusicTrackFile.artist_id == req.artist_id)
            tfs = (
                (
                    await session.execute(
                        stmt.order_by(
                            MusicTrackFile.album_id,
                            MusicTrackFile.disc_number,
                            MusicTrackFile.track_number,
                        )
                    )
                )
                .scalars()
                .all()
            )

            items: list[MusicOrganizeItem] = []
            for tf in tfs:
                artist = await session.get(MusicArtist, tf.artist_id)
                album = await session.get(MusicAlbum, tf.album_id)
                if artist is None or album is None:
                    continue
                rf = await session.get(MusicRootFolder, artist.root_folder_id)
                if rf is None:
                    continue
                rel = (
                    await session.get(MusicAlbumRelease, album.selected_release_id)
                    if album.selected_release_id
                    else None
                )
                trk = (
                    await session.execute(
                        select(MusicTrack).where(MusicTrack.track_file_id == tf.id).limit(1)
                    )
                ).scalar_one_or_none()
                med_count = rel.medium_count if rel is not None else max(1, tf.disc_number)
                tags: dict[str, Any] = {}
                with contextlib.suppress(ValueError):
                    tags = json.loads(tf.audio_tags_json)

                ctx = MusicTrackNamingContext(
                    artist_name=artist.name,
                    album_title=album.title,
                    release_year=album.release_year,
                    album_type=album.primary_type,
                    medium_number=tf.disc_number,
                    medium_count=med_count,
                    medium_format="Disc",
                    track_number=tf.track_number,
                    track_title=(
                        trk.title if trk else str(tags.get("title") or Path(tf.absolute_path).stem)
                    ),
                    track_artist=(
                        trk.track_artist
                        if trk and trk.track_artist
                        else str(tags.get("artist") or artist.name)
                    ),
                    is_various_artists=artist.is_various_artists,
                    extension=Path(tf.absolute_path).suffix.lower(),
                    quality_full=tf.quality_title,
                    audio_codec=tf.codec.upper(),
                    bit_depth=tf.bit_depth,
                    sample_rate_hz=tf.sample_rate_hz,
                    release_group=tf.release_group,
                )
                _, rel_posix = render_music_track_relative_path(ctx, naming_cfg)
                target_abs = str(Path(rf.path) / rel_posix)
                items.append(
                    MusicOrganizeItem(
                        track_file_id=tf.id,
                        album_id=tf.album_id,
                        current_path=tf.absolute_path,
                        target_path=target_abs,
                        changed=(
                            _norm_path_key(tf.absolute_path) != _norm_path_key(target_abs)
                        ),
                    )
                )

        return MusicOrganizePreviewResponse(
            total_files=len(items),
            changed_count=sum(1 for i in items if i.changed),
            items=items,
        )

    async def apply_organize(self, req: MusicOrganizeRequest) -> MusicOrganizeApplyResponse:
        preview = await self.preview_organize(req)
        renamed = 0
        unchanged = 0
        errors: list[str] = []

        async with self._db.session() as session:
            for item in preview.items:
                if not item.changed:
                    unchanged += 1
                    continue
                src = Path(item.current_path)
                dst = Path(item.target_path)
                if not await asyncio.to_thread(src.is_file):
                    errors.append(f"Source track file missing on disk: {src}")
                    continue
                try:
                    await asyncio.to_thread(_transfer_file_sync, src, dst, "move")
                    tf = await session.get(MusicTrackFile, item.track_file_id)
                    if tf is not None:
                        artist = await session.get(MusicArtist, tf.artist_id)
                        rf = (
                            await session.get(MusicRootFolder, artist.root_folder_id)
                            if artist
                            else None
                        )
                        tf.absolute_path = str(dst)
                        if rf is not None:
                            try:
                                tf.relative_path = str(dst.relative_to(Path(rf.path)))
                            except ValueError:
                                tf.relative_path = dst.name
                        tf.updated_at = utcnow()
                        await self._import_service.record_history_event(
                            session,
                            media_type="music",
                            event_type="renamed",
                            release_title=dst.name,
                            media_item_id=tf.album_id,
                            source_path=str(src),
                            destination_path=str(dst),
                        )
                    renamed += 1
                except Exception as exc:
                    errors.append(f"Failed renaming '{src.name}': {exc}")
            await session.commit()

        return MusicOrganizeApplyResponse(
            renamed_count=renamed,
            unchanged_count=unchanged,
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Calendar, Wanted, Atomic Bulk Edit & Bulk Delete (`US4`, `SC-005`)
    # ------------------------------------------------------------------

    async def get_calendar(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        monitored_only: bool = True,
        primary_types: list[str] | None = None,
    ) -> list[MusicCalendarEventDTO]:
        start_d = start or (date.today() - timedelta(days=14))
        end_d = end or (date.today() + timedelta(days=60))
        pt_filter = (
            {p.strip().lower() for p in primary_types if p.strip()} if primary_types else None
        )

        async with self._db.session() as session:
            stmt = select(MusicAlbum).where(
                MusicAlbum.release_date.is_not(None),
                MusicAlbum.release_date >= start_d,
                MusicAlbum.release_date <= end_d,
            )
            if monitored_only:
                stmt = stmt.where(MusicAlbum.monitored.is_(True))
            albums = (
                (
                    await session.execute(
                        stmt.order_by(MusicAlbum.release_date.asc(), MusicAlbum.title.asc())
                    )
                )
                .scalars()
                .all()
            )
            if not albums:
                return []
            artist_ids = list({a.artist_id for a in albums})
            artists = {
                a.id: a
                for a in (
                    await session.execute(select(MusicArtist).where(MusicArtist.id.in_(artist_ids)))
                )
                .scalars()
                .all()
            }
            downloading = await self._active_downloading_album_ids(session)
            events: list[MusicCalendarEventDTO] = []
            for alb in albums:
                if pt_filter and alb.primary_type.lower() not in pt_filter:
                    continue
                art = artists.get(alb.artist_id)
                if art is None:
                    continue
                if monitored_only and not art.monitored:
                    continue
                ranks, _, cutoff_id = await self._quality_ranks_and_profile(
                    session, art.quality_profile_id
                )
                summ = await self._compute_album_summary(
                    session, alb, art.name, ranks, ranks.get(cutoff_id, 0), downloading
                )
                assert alb.release_date is not None
                events.append(
                    MusicCalendarEventDTO(
                        album_id=alb.id,
                        artist_id=art.id,
                        artist_name=art.name,
                        album_title=alb.title,
                        primary_type=alb.primary_type,
                        secondary_types=summ.secondary_types,
                        release_date=alb.release_date,
                        artwork_url=summ.artwork_url,
                        monitored=alb.monitored,
                        status=summ.status,
                    )
                )
            return events

    async def get_calendar_ics(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        monitored_only: bool = True,
        primary_types: list[str] | None = None,
    ) -> str:
        events = await self.get_calendar(
            start=start,
            end=end,
            monitored_only=monitored_only,
            primary_types=primary_types,
        )
        return serialize_music_calendar_ics(events)

    async def list_wanted(
        self,
        *,
        mode: Literal["missing", "cutoff_unmet"],
        page: int = 1,
        page_size: int = 50,
    ) -> MusicWantedListResponse:
        async with self._db.session() as session:
            artists = {
                a.id: a
                for a in (
                    await session.execute(
                        select(MusicArtist).where(MusicArtist.monitored.is_(True))
                    )
                )
                .scalars()
                .all()
            }
            if not artists:
                return MusicWantedListResponse(items=[], total=0, page=page, page_size=page_size)
            albums = (
                (
                    await session.execute(
                        select(MusicAlbum)
                        .where(
                            MusicAlbum.artist_id.in_(list(artists.keys())),
                            MusicAlbum.monitored.is_(True),
                        )
                        .order_by(MusicAlbum.release_date.desc(), MusicAlbum.title.asc())
                    )
                )
                .scalars()
                .all()
            )
            downloading = await self._active_downloading_album_ids(session)

            # Preload ranks/cutoffs once per profile
            qdefs = await self._decision_service.list_quality_definitions(session, "music")
            ranks = {q.quality_id: q.rank for q in qdefs}
            profiles = {
                p.profile_id: p
                for p in await self._decision_service.list_quality_profiles(session, "music")
            }

            matched: list[MusicAlbumSummaryDTO] = []
            for alb in albums:
                art = artists[alb.artist_id]
                prof = profiles.get(art.quality_profile_id)
                cutoff_rank = ranks.get(prof.cutoff_quality_id, 0) if prof else 0
                summ = await self._compute_album_summary(
                    session, alb, art.name, ranks, cutoff_rank, downloading
                )
                if (mode == "missing" and summ.status == "missing") or (
                    mode == "cutoff_unmet" and summ.owned_track_count > 0 and not summ.cutoff_met
                ):
                    matched.append(summ)

        total = len(matched)
        offset = max(0, (page - 1) * page_size)
        return MusicWantedListResponse(
            items=matched[offset : offset + page_size],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def wanted_batch_search(
        self,
        req: MusicWantedSearchRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MusicAutoSearchResponse:
        album_ids = list(req.album_ids or [])
        if req.search_all or not album_ids:
            wanted = await self.list_wanted(mode=req.mode, page=1, page_size=req.limit)
            album_ids = [item.id for item in wanted.items]

        results: list[MusicGrabResponse] = []
        grabbed = 0
        for aid in album_ids[: req.limit]:
            res = await self.auto_search_album(aid, transport=transport)
            results.append(res)
            if res.grabbed:
                grabbed += 1
        return MusicAutoSearchResponse(
            searched_albums=len(results),
            grabbed_count=grabbed,
            results=results,
        )

    async def bulk_edit_artists(self, req: MusicBulkEditRequest) -> MusicBulkEditResponse:
        """Atomic Bulk Edit across selected artists (< 2s for 100 artists, SC-005)."""
        async with self._db.session() as session:
            artists = (
                (
                    await session.execute(
                        select(MusicArtist).where(MusicArtist.id.in_(req.artist_ids))
                    )
                )
                .scalars()
                .all()
            )
            if not artists:
                return MusicBulkEditResponse(updated_count=0, artist_ids=[])

            new_mp: MusicMetadataProfile | None = None
            if req.metadata_profile_id is not None:
                new_mp = await session.get(MusicMetadataProfile, req.metadata_profile_id)
                if new_mp is None:
                    raise MusicNotFoundError(
                        f"Music Metadata Profile '{req.metadata_profile_id}' not found."
                    )

            new_rf: MusicRootFolder | None = None
            naming_cfg: MusicNamingConfig | None = None
            if req.root_folder_id is not None:
                new_rf = await session.get(MusicRootFolder, req.root_folder_id)
                if new_rf is None:
                    raise MusicNotFoundError(f"Music Root Folder '{req.root_folder_id}' not found.")
                settings_row = await self._get_music_settings_row(session)
                naming_cfg = self._naming_config_from_row(settings_row)

            now = utcnow()
            moved_files = 0
            mp_changed_ids: list[str] = []

            for artist in artists:
                if req.monitored is not None:
                    artist.monitored = req.monitored
                if req.quality_profile_id is not None:
                    artist.quality_profile_id = req.quality_profile_id
                if new_mp is not None and artist.metadata_profile_id != new_mp.id:
                    artist.metadata_profile_id = new_mp.id
                    mp_changed_ids.append(artist.id)
                if new_rf is not None and artist.root_folder_id != new_rf.id:
                    if req.move_files:
                        moved_files += await self._move_artist_files_to_root(
                            session, artist, new_rf
                        )
                    else:
                        assert naming_cfg is not None
                        artist_rel = render_artist_folder(artist.name, naming_cfg)
                        artist.folder_path = str(Path(new_rf.path) / artist_rel)
                    artist.root_folder_id = new_rf.id

                tags = set(parse_json_str_list(artist.tags_json))
                if req.tags_replace is not None:
                    tags = {t.strip() for t in req.tags_replace if t.strip()}
                else:
                    if req.tags_add:
                        tags.update(t.strip() for t in req.tags_add if t.strip())
                    if req.tags_remove:
                        rem = {t.strip().lower() for t in req.tags_remove}
                        tags = {t for t in tags if t.lower() not in rem}
                artist.tags_json = json.dumps(sorted(tags))
                artist.updated_at = now

            reevaluated = 0
            if new_mp is not None and mp_changed_ids:
                reevaluated = await self._reevaluate_artists_unowned_albums(
                    session, mp_changed_ids, new_mp
                )
            await session.commit()
            return MusicBulkEditResponse(
                updated_count=len(artists),
                moved_file_count=moved_files,
                reevaluated_album_count=reevaluated,
                artist_ids=[a.id for a in artists],
            )

    async def bulk_delete_artists(self, req: MusicBulkDeleteRequest) -> MusicBulkDeleteResponse:
        deleted_artists = 0
        deleted_files = 0
        for aid in req.artist_ids:
            with contextlib.suppress(MusicNotFoundError):
                deleted_files += await self.delete_artist(aid, delete_files=req.delete_files)
                deleted_artists += 1
        return MusicBulkDeleteResponse(
            deleted_count=deleted_artists,
            deleted_file_count=deleted_files,
        )

    # ------------------------------------------------------------------
    # Scheduled Background Jobs (`FR-011`)
    # ------------------------------------------------------------------

    async def run_metadata_refresh(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> int:
        """Refresh all MusicBrainz-linked artists (skipping Q5 unlinked local records)."""
        async with self._db.session() as session:
            artist_ids = list(
                (
                    await session.execute(
                        select(MusicArtist.id).where(
                            MusicArtist.is_local_unlinked.is_(False),
                            MusicArtist.musicbrainz_artist_id.is_not(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
        refreshed = 0
        for aid in artist_ids:
            try:
                await self.refresh_artist(aid, transport=transport)
                refreshed += 1
            except Exception as exc:
                logger.warning("music_metadata_refresh_failed", artist_id=aid, error=str(exc))
                if self._health_check is not None:
                    self._health_check.set_metadata_warning(str(exc))
        return refreshed

    async def run_disk_sync(self) -> int:
        """Scan tracked `MusicTrackFile` rows and remove records whose files vanished from disk."""
        removed = 0
        async with self._db.session() as session:
            tfs = (await session.execute(select(MusicTrackFile))).scalars().all()
            for tf in tfs:
                exists = await asyncio.to_thread(Path(tf.absolute_path).is_file)
                if not exists:
                    linked = (
                        (
                            await session.execute(
                                select(MusicTrack).where(MusicTrack.track_file_id == tf.id)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for trk in linked:
                        trk.track_file_id = None
                    await session.delete(tf)
                    removed += 1
            await session.commit()
        return removed
