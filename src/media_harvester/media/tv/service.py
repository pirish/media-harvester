"""TV Series domain orchestration service (`008-media-tv-series`).

Implements all four TV Series User Stories strictly within the isolated `tv` domain:
- US1: Priority-ordered TMDB TV + TVDB v4 lookup with automatic failover, cross-ID
  deduplication (`tvdb_id`/`tmdb_id`/`imdb_id`), Series -> Season -> Episode hierarchy,
  all 8 Add-time Monitoring Policies + `monitor_new_seasons` (Season 0 Specials guard),
  Scene Numbering Mappings, and internal artwork caching under `<data_dir>/media_cover/tv/`.
- US2: Series/Season/Episode Automatic Search, RSS Sync candidate evaluation, Interactive
  Search (split TV `5000` & Anime `5070` categories, Anime dual absolute + `SxxExx` matching,
  runtime-scaled Season Pack `mb_per_minute` sizing & configurable eligibility safeguard),
  Grab delegation (`harvester-tv`), failed-download fallback, per-episode atomic import
  (partial-pack `Manual Import Required` queueing for remaining unmatched video files,
  reference-counted multi-episode `EpisodeFile` retention on partial upgrades, optional
  companion subtitles, zero `.nfo`/artwork sidecars), and Manual Import.
- US3: TV Calendar JSON & `.ics`, Wanted (Missing & Cutoff Unmet + batch search), atomic
  Bulk Edit (opt-in disk move) & Bulk Delete, TV Root Folders CRUD, isolated TV Preferences,
  and live multi-series-type Naming Preview.
- US4: Two-step read-only Library Import Scanner & Commit (zero disk mutations), Series/Season
  Organize/Rename preview & apply, and scheduled `tv.metadata_refresh` & `tv.disk_sync`
  (honoring `unmonitor_deleted_episodes`).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import httpx
import structlog
from sqlalchemy import func, or_, select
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
    ImportResultDTO,
    TrackedLibraryFileDTO,
    TransferMode,
)
from media_harvester.core.importing.service import ImportPipelineService
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    MetadataSearchResult,
    PluginContext,
    ReleaseCandidate,
    SearchQuery,
)
from media_harvester.core.plugins.guard import PluginExecutionGuard
from media_harvester.core.plugins.service import PluginInstanceService
from media_harvester.media.tv.calendar import serialize_tv_calendar_ics
from media_harvester.media.tv.db_models import (
    TvEpisode,
    TvEpisodeFile,
    TvMetadataCache,
    TvPreferences,
    TvRootFolder,
    TvSceneMapping,
    TvSeason,
    TvSeries,
)
from media_harvester.media.tv.health import TvHealthCheck
from media_harvester.media.tv.mediainfo import TvVideoMediaInfoProber
from media_harvester.media.tv.metadata_providers import (
    TmdbTvConfig,
    TmdbTvMetadataProviderPlugin,
    TvdbV4Config,
    TvdbV4MetadataProviderPlugin,
)
from media_harvester.media.tv.monitoring import (
    EpisodeMonitorCandidate,
    compute_initial_monitoring,
    default_monitor_new_seasons,
    should_monitor_newly_discovered_season,
)
from media_harvester.media.tv.naming import (
    TvEpisodeNamingContext,
    TvNamingOptions,
    build_naming_preview,
    compute_sort_title,
    format_episode_filename,
    format_season_folder,
    format_series_folder,
)
from media_harvester.media.tv.parser import SceneMappingRule, TvMediaParser, apply_scene_mappings
from media_harvester.media.tv.scanner import TvLibraryScanner
from media_harvester.media.tv.schemas import (
    EpisodeDTO,
    EpisodeFileDTO,
    MonitorNewSeasonsPolicy,
    MultiEpisodeStyle,
    SceneMappingCreateRequest,
    SceneMappingDTO,
    SeasonDTO,
    SeriesBulkActionResponse,
    SeriesBulkDeleteRequest,
    SeriesBulkEditRequest,
    SeriesCreateRequest,
    SeriesDetail,
    SeriesStatus,
    SeriesSummary,
    SeriesType,
    SeriesUpdateRequest,
    TvAutoSearchResult,
    TvCalendarEvent,
    TvCalendarStatus,
    TvGrabRequest,
    TvInteractiveCandidate,
    TvInteractiveSearchResponse,
    TvLibraryCommitRequest,
    TvLibraryCommitResponse,
    TvLibraryScanRequest,
    TvLibraryScanResponse,
    TvLookupItem,
    TvManualImportRequest,
    TvManualImportResponse,
    TvNamingPreviewRequest,
    TvNamingPreviewResponse,
    TvPreferencesResponse,
    TvPreferencesUpdateRequest,
    TvRenameApplyResponse,
    TvRenamePreviewItem,
    TvRootFolderCreateRequest,
    TvRootFolderResponse,
    TvScannedSeriesItem,
    TvVideoMediaInfo,
    TvWantedBatchSearchRequest,
    TvWantedBatchSearchResponse,
    WantedEpisodeItem,
)
from media_harvester.media.tv.strategy import (
    TV_VIDEO_EXTENSIONS,
    TvImportStrategy,
    find_companion_subtitles,
)

logger = structlog.get_logger(__name__)


class TvNotFoundError(LookupError):
    """Raised when a TV Series, Season, Episode, Root Folder, or Scene Mapping does not exist."""


class TvConflictError(ValueError):
    """Raised on duplicate Series (by TVDB/TMDB/IMDB ID) or deleting an in-use TV Root Folder."""


class TvMetadataUnavailableError(RuntimeError):
    """Raised when no enabled TV metadata provider can satisfy a lookup or refresh."""


def _norm_path_key(raw: str) -> str:
    return raw.replace("\\", "/").rstrip("/")


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _parse_iso_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _ensure_utc(value)
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return _ensure_utc(datetime.fromisoformat(text.replace("Z", "+00:00")))
    except ValueError:
        return None


def _json_list(raw: str | None) -> list[str]:
    try:
        parsed = json.loads(raw or "[]")
        if isinstance(parsed, list):
            return [str(x) for x in parsed if str(x).strip()]
    except Exception:
        pass
    return []


def _parse_media_info(raw: str | None) -> TvVideoMediaInfo:
    try:
        parsed = json.loads(raw or "{}")
        if isinstance(parsed, dict) and parsed:
            return TvVideoMediaInfo.model_validate(parsed)
    except Exception:
        pass
    return TvVideoMediaInfo()


def _disk_space_sync(path: Path) -> tuple[bool, int | None, int | None]:
    if not path.is_dir():
        return False, None, None
    try:
        usage = shutil.disk_usage(path)
        return True, int(usage.free), int(usage.total)
    except OSError:
        return False, None, None


class TvService:
    """Isolated orchestration service for the TV Series Media Module (`media_type='tv'`)."""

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
        parser: TvMediaParser | None = None,
        strategy: TvImportStrategy | None = None,
        prober: TvVideoMediaInfoProber | None = None,
        health_check: TvHealthCheck | None = None,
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
        self._parser = parser or TvMediaParser()
        self._strategy = strategy or TvImportStrategy()
        self._prober = prober or TvVideoMediaInfoProber()
        self._scanner = TvLibraryScanner(parser=self._parser, prober=self._prober)
        self._health_check = health_check
        self._artwork_dir = config.data_dir / "media_cover" / "tv"
        self._artwork_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Preferences & Naming Options
    # ------------------------------------------------------------------

    async def _get_or_create_preferences_row(self, session: AsyncSession) -> TvPreferences:
        row = await session.get(TvPreferences, "default")
        if row is None:
            row = TvPreferences(id="default", updated_at=utcnow())
            session.add(row)
            await session.flush()
        return row

    @staticmethod
    def _prefs_to_dto(row: TvPreferences) -> TvPreferencesResponse:
        return TvPreferencesResponse(
            standard_episode_format=row.standard_episode_format,
            daily_episode_format=row.daily_episode_format,
            anime_episode_format=row.anime_episode_format,
            series_folder_format=row.series_folder_format,
            season_folder_format=row.season_folder_format,
            specials_folder_format=row.specials_folder_format,
            multi_episode_style=cast(MultiEpisodeStyle, row.multi_episode_style),
            import_unmonitored_in_season_pack=row.import_unmonitored_in_season_pack,
            season_pack_min_eligibility_percent=row.season_pack_min_eligibility_percent,
            unmonitor_deleted_episodes=row.unmonitor_deleted_episodes,
            import_extra_subtitles=row.import_extra_subtitles,
            extra_subtitle_extensions=_json_list(row.extra_subtitle_extensions_json)
            or [".srt", ".ass", ".sub", ".idx"],
            tv_indexer_categories=_json_list(row.tv_indexer_categories_json) or ["5000"],
            anime_indexer_categories=_json_list(row.anime_indexer_categories_json) or ["5070"],
            updated_at=_ensure_utc(row.updated_at) or utcnow(),
        )

    @staticmethod
    def _prefs_to_naming_options(prefs: TvPreferencesResponse) -> TvNamingOptions:
        return TvNamingOptions(
            standard_episode_format=prefs.standard_episode_format,
            daily_episode_format=prefs.daily_episode_format,
            anime_episode_format=prefs.anime_episode_format,
            series_folder_format=prefs.series_folder_format,
            season_folder_format=prefs.season_folder_format,
            specials_folder_format=prefs.specials_folder_format,
            multi_episode_style=prefs.multi_episode_style,
        )

    async def get_preferences(self, session: AsyncSession) -> TvPreferencesResponse:
        row = await self._get_or_create_preferences_row(session)
        await session.commit()
        return self._prefs_to_dto(row)

    async def update_preferences(
        self, session: AsyncSession, req: TvPreferencesUpdateRequest
    ) -> TvPreferencesResponse:
        row = await self._get_or_create_preferences_row(session)
        if req.standard_episode_format is not None:
            row.standard_episode_format = req.standard_episode_format
        if req.daily_episode_format is not None:
            row.daily_episode_format = req.daily_episode_format
        if req.anime_episode_format is not None:
            row.anime_episode_format = req.anime_episode_format
        if req.series_folder_format is not None:
            row.series_folder_format = req.series_folder_format
        if req.season_folder_format is not None:
            row.season_folder_format = req.season_folder_format
        if req.specials_folder_format is not None:
            row.specials_folder_format = req.specials_folder_format
        if req.multi_episode_style is not None:
            row.multi_episode_style = req.multi_episode_style
        if req.import_unmonitored_in_season_pack is not None:
            row.import_unmonitored_in_season_pack = req.import_unmonitored_in_season_pack
        if req.season_pack_min_eligibility_percent is not None:
            row.season_pack_min_eligibility_percent = req.season_pack_min_eligibility_percent
        if req.unmonitor_deleted_episodes is not None:
            row.unmonitor_deleted_episodes = req.unmonitor_deleted_episodes
        if req.import_extra_subtitles is not None:
            row.import_extra_subtitles = req.import_extra_subtitles
        if req.extra_subtitle_extensions is not None:
            cleaned = [
                e.strip().lower() if e.strip().startswith(".") else f".{e.strip().lower()}"
                for e in req.extra_subtitle_extensions
                if e.strip()
            ]
            row.extra_subtitle_extensions_json = json.dumps(cleaned)
        if req.tv_indexer_categories is not None:
            row.tv_indexer_categories_json = json.dumps(
                [c.strip() for c in req.tv_indexer_categories if c.strip()] or ["5000"]
            )
        if req.anime_indexer_categories is not None:
            row.anime_indexer_categories_json = json.dumps(
                [c.strip() for c in req.anime_indexer_categories if c.strip()] or ["5070"]
            )
        row.updated_at = utcnow()
        await session.commit()
        return self._prefs_to_dto(row)

    async def preview_naming(
        self, session: AsyncSession, req: TvNamingPreviewRequest
    ) -> TvNamingPreviewResponse:
        current = await self.get_preferences(session)
        opts = TvNamingOptions(
            standard_episode_format=req.standard_episode_format or current.standard_episode_format,
            daily_episode_format=req.daily_episode_format or current.daily_episode_format,
            anime_episode_format=req.anime_episode_format or current.anime_episode_format,
            series_folder_format=req.series_folder_format or current.series_folder_format,
            season_folder_format=req.season_folder_format or current.season_folder_format,
            specials_folder_format=req.specials_folder_format or current.specials_folder_format,
            multi_episode_style=req.multi_episode_style or current.multi_episode_style,
        )
        return build_naming_preview(opts)

    # ------------------------------------------------------------------
    # TV Root Folders CRUD
    # ------------------------------------------------------------------

    async def list_root_folders(self, session: AsyncSession) -> list[TvRootFolderResponse]:
        rows = (
            (await session.execute(select(TvRootFolder).order_by(TvRootFolder.created_at.asc())))
            .scalars()
            .all()
        )
        counts_rows = (
            await session.execute(
                select(TvSeries.root_folder_id, func.count(TvSeries.id)).group_by(
                    TvSeries.root_folder_id
                )
            )
        ).all()
        counts: dict[str, int] = {str(r[0]): int(r[1]) for r in counts_rows if r[0] is not None}

        out: list[TvRootFolderResponse] = []
        for rf in rows:
            accessible, free_b, total_b = await asyncio.to_thread(_disk_space_sync, Path(rf.path))
            out.append(
                TvRootFolderResponse(
                    id=rf.id,
                    path=rf.path,
                    label=rf.label,
                    is_default=rf.is_default,
                    accessible=accessible,
                    free_space_bytes=free_b,
                    total_space_bytes=total_b,
                    series_count=counts.get(rf.id, 0),
                    created_at=_ensure_utc(rf.created_at) or utcnow(),
                )
            )
        return out

    async def create_root_folder(
        self, session: AsyncSession, req: TvRootFolderCreateRequest
    ) -> TvRootFolderResponse:
        normalized = await asyncio.to_thread(lambda: str(Path(req.path).expanduser().resolve()))
        existing = (
            await session.execute(select(TvRootFolder).where(TvRootFolder.path == normalized))
        ).scalar_one_or_none()
        if existing is not None:
            raise TvConflictError(f"TV Root Folder already exists: {normalized}")

        existing_all = (await session.execute(select(TvRootFolder))).scalars().all()
        make_default = req.is_default or len(existing_all) == 0
        if make_default:
            for other in existing_all:
                other.is_default = False

        now = utcnow()
        rf = TvRootFolder(
            path=normalized,
            label=req.label.strip() or Path(normalized).name,
            is_default=make_default,
            created_at=now,
            updated_at=now,
        )
        session.add(rf)
        await session.commit()
        accessible, free_b, total_b = await asyncio.to_thread(_disk_space_sync, Path(rf.path))
        return TvRootFolderResponse(
            id=rf.id,
            path=rf.path,
            label=rf.label,
            is_default=rf.is_default,
            accessible=accessible,
            free_space_bytes=free_b,
            total_space_bytes=total_b,
            series_count=0,
            created_at=_ensure_utc(rf.created_at) or now,
        )

    async def delete_root_folder(self, session: AsyncSession, root_folder_id: str) -> None:
        rf = await session.get(TvRootFolder, root_folder_id)
        if rf is None:
            raise TvNotFoundError("TV Root Folder not found")
        in_use = (
            await session.execute(
                select(func.count(TvSeries.id)).where(TvSeries.root_folder_id == root_folder_id)
            )
        ).scalar_one()
        if int(in_use or 0) > 0:
            raise TvConflictError("TV Root Folder is currently assigned to one or more series")
        await session.delete(rf)
        await session.commit()

    async def _resolve_root_folder(
        self, session: AsyncSession, requested_id: str | None
    ) -> tuple[str | None, str]:
        if requested_id:
            rf = await session.get(TvRootFolder, requested_id)
            if rf is None:
                raise TvNotFoundError("Requested TV Root Folder not found")
            return rf.id, rf.path
        default_rf = (
            (
                await session.execute(
                    select(TvRootFolder).order_by(
                        TvRootFolder.is_default.desc(), TvRootFolder.created_at.asc()
                    )
                )
            )
            .scalars()
            .first()
        )
        if default_rf is not None:
            return default_rf.id, default_rf.path
        imp_settings = await self._import_service.get_import_settings(session, "tv")
        if imp_settings.root_folder:
            return None, imp_settings.root_folder
        return None, str(self._config.data_dir / "library" / "tv")

    # ------------------------------------------------------------------
    # Priority-Ordered Metadata Providers (TMDB TV & TVDB v4) + Cache + Artwork
    # ------------------------------------------------------------------

    async def _cache_get(self, session: AsyncSession, key: str) -> Any | None:
        row = await session.get(TvMetadataCache, key)
        if row is None:
            return None
        exp = _ensure_utc(row.expires_at)
        if exp is None or exp <= utcnow():
            return None
        try:
            return json.loads(row.payload_json)
        except Exception:
            return None

    async def _cache_put(
        self,
        session: AsyncSession,
        key: str,
        provider: str,
        payload: Any,
        *,
        ttl_hours: int = 24,
    ) -> None:
        now = utcnow()
        exp = now + timedelta(hours=ttl_hours)
        row = await session.get(TvMetadataCache, key)
        serialized = json.dumps(payload, default=str)
        if row is None:
            session.add(
                TvMetadataCache(
                    cache_key=key,
                    provider=provider,
                    payload_json=serialized,
                    expires_at=exp,
                    created_at=now,
                )
            )
        else:
            row.provider = provider
            row.payload_json = serialized
            row.expires_at = exp
        await session.commit()

    async def _resolve_enabled_metadata_providers(
        self,
    ) -> list[
        tuple[
            str,
            TmdbTvMetadataProviderPlugin | TvdbV4MetadataProviderPlugin,
            TmdbTvConfig | TvdbV4Config,
            str,
        ]
    ]:
        """Resolve all enabled `tv` metadata provider instances ordered by priority ascending."""
        async with self._db.session() as session:
            instances = await self._plugin_service.resolve_instances(
                session, category="metadata", media_type="tv"
            )
        resolved: list[
            tuple[
                str,
                TmdbTvMetadataProviderPlugin | TvdbV4MetadataProviderPlugin,
                TmdbTvConfig | TvdbV4Config,
                str,
            ]
        ] = []
        for inst in instances:
            if inst.dto.plugin_id == "builtin.metadata.tmdb_tv" and isinstance(
                inst.validated_config, TmdbTvConfig
            ):
                resolved.append(
                    (
                        inst.dto.instance_id,
                        TmdbTvMetadataProviderPlugin(),
                        inst.validated_config,
                        "tmdb_tv",
                    )
                )
            elif inst.dto.plugin_id == "builtin.metadata.tvdb_v4" and isinstance(
                inst.validated_config, TvdbV4Config
            ):
                resolved.append(
                    (
                        inst.dto.instance_id,
                        TvdbV4MetadataProviderPlugin(),
                        inst.validated_config,
                        "tvdb_v4",
                    )
                )
        return resolved

    async def _run_provider_op(
        self,
        instance_id: str,
        plugin_id: str,
        op: Callable[[PluginContext], Awaitable[Any]],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> Any:
        async with httpx.AsyncClient(
            timeout=self._config.plugin_default_timeout_seconds,
            transport=transport,
        ) as client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id=plugin_id,
                media_type="tv",
                http_client=client,
                logger=logger,
                timeout_seconds=self._config.plugin_default_timeout_seconds,
            )
            return await self._plugin_guard.execute(
                instance_id=instance_id,
                operation=lambda: op(ctx),
                media_type="tv",
            )

    async def _fetch_series_metadata_with_failover(
        self,
        *,
        tvdb_id: int | None = None,
        tmdb_id: int | None = None,
        imdb_id: str | None = None,
        title_fallback: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        bypass_cache: bool = False,
    ) -> dict[str, Any] | None:
        """Fetch full series + seasons + episodes trying highest-priority provider first (Q1)."""
        providers = await self._resolve_enabled_metadata_providers()
        if not providers:
            return None

        cache_id = (
            f"tvdb:{tvdb_id}"
            if tvdb_id is not None
            else (
                f"tmdb:{tmdb_id}"
                if tmdb_id is not None
                else (f"imdb:{imdb_id}" if imdb_id else None)
            )
        )
        if cache_id and not bypass_cache:
            async with self._db.session() as session:
                cached = await self._cache_get(session, f"series:{cache_id}")
                if isinstance(cached, dict):
                    return cached

        errors: list[str] = []
        for idx, (inst_id, plugin, cfg, pname) in enumerate(providers):
            try:
                ext_id: str | None = None
                if pname == "tvdb_v4":
                    if tvdb_id is not None:
                        ext_id = str(tvdb_id)
                    elif title_fallback:
                        q_tvdb = title_fallback

                        async def _tvdb_search(
                            ctx: PluginContext,
                            p: Any = plugin,
                            c: Any = cfg,
                            q: str = q_tvdb,
                        ) -> list[MetadataSearchResult]:
                            return cast(
                                list[MetadataSearchResult],
                                await p.search(c, ctx, query=q, media_type="tv"),
                            )

                        hits = cast(
                            list[MetadataSearchResult],
                            await self._run_provider_op(
                                inst_id,
                                plugin.metadata.plugin_id,
                                _tvdb_search,
                                transport=transport,
                            ),
                        )
                        if hits:
                            ext_id = hits[0].external_id
                else:
                    if tmdb_id is not None:
                        ext_id = str(tmdb_id)
                    elif tvdb_id is not None:
                        ext_id = f"tvdb:{tvdb_id}"
                    elif imdb_id:
                        ext_id = imdb_id
                    elif title_fallback:
                        q_tmdb = title_fallback

                        async def _tmdb_search(
                            ctx: PluginContext,
                            p: Any = plugin,
                            c: Any = cfg,
                            q: str = q_tmdb,
                        ) -> list[MetadataSearchResult]:
                            return cast(
                                list[MetadataSearchResult],
                                await p.search(c, ctx, query=q, media_type="tv"),
                            )

                        hits = cast(
                            list[MetadataSearchResult],
                            await self._run_provider_op(
                                inst_id,
                                plugin.metadata.plugin_id,
                                _tmdb_search,
                                transport=transport,
                            ),
                        )
                        if hits:
                            ext_id = hits[0].external_id

                if not ext_id:
                    continue
                resolved_ext_id = ext_id

                async def _get_detail(
                    ctx: PluginContext,
                    p: Any = plugin,
                    c: Any = cfg,
                    eid: str = resolved_ext_id,
                ) -> dict[str, Any] | None:
                    return cast(
                        dict[str, Any] | None,
                        await p.get_by_id(c, ctx, external_id=eid, media_type="tv"),
                    )

                payload = await self._run_provider_op(
                    inst_id,
                    plugin.metadata.plugin_id,
                    _get_detail,
                    transport=transport,
                )
                if isinstance(payload, dict):
                    if self._health_check is not None:
                        self._health_check.set_metadata_warning(
                            f"Primary TV metadata provider failed; fell back to {pname}"
                            if idx > 0
                            else None
                        )
                    if cache_id:
                        async with self._db.session() as session:
                            await self._cache_put(
                                session,
                                f"series:{cache_id}",
                                pname,
                                payload,
                                ttl_hours=cfg.cache_ttl_hours,
                            )
                    return payload
            except Exception as exc:
                errors.append(f"{pname}: {redact_string(str(exc))}")
                logger.warning(
                    "tv_metadata_provider_failed", provider=pname, error=redact_string(str(exc))
                )

        if errors and self._health_check is not None:
            self._health_check.set_metadata_warning("; ".join(errors))
        return None

    async def lookup(
        self,
        query: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[TvLookupItem]:
        cleaned = query.strip()
        if not cleaned:
            return []

        providers = await self._resolve_enabled_metadata_providers()
        if not providers:
            raise TvMetadataUnavailableError(
                "No enabled TV metadata provider configured. "
                "Configure TMDB TV or TheTVDB v4 in TV Settings."
            )

        raw_results: list[MetadataSearchResult] = []
        used_provider = ""
        errors: list[str] = []
        for idx, (inst_id, plugin, cfg, pname) in enumerate(providers):
            try:

                async def _lookup_search(
                    ctx: PluginContext,
                    p: Any = plugin,
                    c: Any = cfg,
                ) -> list[MetadataSearchResult]:
                    return cast(
                        list[MetadataSearchResult],
                        await p.search(c, ctx, query=cleaned, media_type="tv"),
                    )

                hits = cast(
                    list[MetadataSearchResult],
                    await self._run_provider_op(
                        inst_id,
                        plugin.metadata.plugin_id,
                        _lookup_search,
                        transport=transport,
                    ),
                )
                raw_results = hits
                used_provider = pname
                if self._health_check is not None:
                    self._health_check.set_metadata_warning(
                        f"Primary TV metadata provider failed; fell back to {pname}"
                        if idx > 0
                        else None
                    )
                break
            except Exception as exc:
                errors.append(f"{pname}: {redact_string(str(exc))}")
                logger.warning(
                    "tv_lookup_provider_failed", provider=pname, error=redact_string(str(exc))
                )

        if not used_provider:
            msg = "; ".join(errors) or "All TV metadata providers failed"
            if self._health_check is not None:
                self._health_check.set_metadata_warning(msg)
            raise TvMetadataUnavailableError(f"TV metadata lookup failed: {msg}")

        # Cross-check against existing library by tvdb_id, tmdb_id, imdb_id
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(TvSeries.id, TvSeries.tvdb_id, TvSeries.tmdb_id, TvSeries.imdb_id)
                )
            ).all()
        by_tvdb = {int(r[1]): str(r[0]) for r in rows if r[1] is not None}
        by_tmdb = {int(r[2]): str(r[0]) for r in rows if r[2] is not None}
        by_imdb = {str(r[3]).lower(): str(r[0]) for r in rows if r[3]}

        out: list[TvLookupItem] = []
        for res in raw_results:
            ex = res.extra or {}
            tvdb_id = ex.get("tvdb_id") if isinstance(ex.get("tvdb_id"), int) else None
            tmdb_id = ex.get("tmdb_id") if isinstance(ex.get("tmdb_id"), int) else None
            imdb_id = str(ex.get("imdb_id") or "").strip() or None
            existing_id = (
                (by_tvdb.get(tvdb_id) if tvdb_id is not None else None)
                or (by_tmdb.get(tmdb_id) if tmdb_id is not None else None)
                or (by_imdb.get(imdb_id.lower()) if imdb_id else None)
            )
            out.append(
                TvLookupItem(
                    provider=str(ex.get("provider") or used_provider),
                    tvdb_id=tvdb_id,
                    tmdb_id=tmdb_id,
                    imdb_id=imdb_id,
                    title=res.title,
                    year=res.year,
                    status=cast(SeriesStatus, ex.get("status") or "continuing"),
                    network=str(ex.get("network") or ""),
                    runtime_minutes=(
                        int(ex["runtime_minutes"])
                        if isinstance(ex.get("runtime_minutes"), int)
                        else None
                    ),
                    season_count=int(ex.get("season_count") or 0),
                    overview=res.overview,
                    genres=[str(g) for g in (ex.get("genres") or []) if str(g).strip()],
                    poster_url=str(ex["poster_url"]) if ex.get("poster_url") else None,
                    banner_url=str(ex["banner_url"]) if ex.get("banner_url") else None,
                    fanart_url=str(ex["fanart_url"]) if ex.get("fanart_url") else None,
                    in_library=existing_id is not None,
                    existing_series_id=existing_id,
                )
            )
        return out

    async def _cache_artwork_url(
        self,
        url: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> str | None:
        """Cache artwork strictly under `<data_dir>/media_cover/tv/` (Principle II)."""
        if not url or not url.startswith(("http://", "https://")):
            return None
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        ext = ".jpg"
        lower_url = url.lower().split("?")[0]
        for cand in (".png", ".webp", ".jpeg", ".jpg"):
            if lower_url.endswith(cand):
                ext = ".jpg" if cand == ".jpeg" else cand
                break
        filename = f"{digest}{ext}"
        dest = self._artwork_dir / filename
        if await asyncio.to_thread(dest.is_file):
            return filename
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
                resp = await client.get(url)
                if resp.status_code == 200 and resp.content:
                    await asyncio.to_thread(dest.write_bytes, resp.content)
                    return filename
        except Exception:
            return None
        return None

    async def get_cached_artwork_path(
        self, session: AsyncSession, kind: Literal["poster", "banner", "fanart"], series_id: str
    ) -> Path | None:
        series = await session.get(TvSeries, series_id)
        if series is None:
            return None
        rel = (
            series.poster_cache_path
            if kind == "poster"
            else (series.banner_cache_path if kind == "banner" else series.fanart_cache_path)
        )
        if not rel:
            return None

        def _check_art() -> Path | None:
            cand = (self._artwork_dir / rel).resolve()
            root = self._artwork_dir.resolve()
            if not str(cand).startswith(str(root)) or not cand.is_file():
                return None
            return cand

        path = await asyncio.to_thread(_check_art)
        if path is None:
            return None
        return path

    # ------------------------------------------------------------------
    # Serialization Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _episode_status(
        ep: TvEpisode,
        *,
        now_utc: datetime,
        downloading_episode_ids: set[str],
    ) -> TvCalendarStatus:
        if ep.episode_file_id is not None:
            return "downloaded"
        if ep.id in downloading_episode_ids:
            return "downloading"
        air = _ensure_utc(ep.air_date_utc)
        if air is None or air > now_utc:
            return "unaired"
        return "missing"

    def _build_series_summary(
        self,
        series: TvSeries,
        seasons: Sequence[TvSeason],
        episodes: Sequence[TvEpisode],
        files: Sequence[TvEpisodeFile],
        *,
        now_utc: datetime,
    ) -> SeriesSummary:
        regular_seasons = [s for s in seasons if s.season_number > 0]
        regular_eps = [e for e in episodes if e.season_number > 0]
        monitored_eps = [e for e in regular_eps if e.monitored]
        downloaded_monitored = [e for e in monitored_eps if e.episode_file_id is not None]
        downloaded_all = [e for e in regular_eps if e.episode_file_id is not None]

        denom = len(monitored_eps) if monitored_eps else len(regular_eps)
        numer = len(downloaded_monitored) if monitored_eps else len(downloaded_all)
        pct = round((numer / denom) * 100.0, 1) if denom > 0 else 0.0

        upcoming_airs = [
            air
            for e in regular_eps
            if (air := _ensure_utc(e.air_date_utc)) is not None and air > now_utc
        ]
        next_airing = min(upcoming_airs) if upcoming_airs else None
        total_size = sum(f.size_bytes for f in files)

        poster = (
            f"/api/v1/tv/artwork/poster/{series.id}"
            if series.poster_cache_path
            else series.poster_url
        )
        banner = (
            f"/api/v1/tv/artwork/banner/{series.id}"
            if series.banner_cache_path
            else series.banner_url
        )
        fanart = (
            f"/api/v1/tv/artwork/fanart/{series.id}"
            if series.fanart_cache_path
            else series.fanart_url
        )

        return SeriesSummary(
            id=series.id,
            tvdb_id=series.tvdb_id,
            tmdb_id=series.tmdb_id,
            imdb_id=series.imdb_id,
            title=series.title,
            sort_title=series.sort_title,
            year=series.year,
            series_type=cast(SeriesType, series.series_type),
            status=cast(SeriesStatus, series.status),
            network=series.network,
            runtime_minutes=series.runtime_minutes,
            overview=series.overview,
            genres=_json_list(series.genres_json),
            poster_url=poster,
            banner_url=banner,
            fanart_url=fanart,
            monitored=series.monitored,
            monitor_new_seasons=cast(MonitorNewSeasonsPolicy, series.monitor_new_seasons),
            season_folder=series.season_folder,
            quality_profile_id=series.quality_profile_id,
            root_folder_id=series.root_folder_id,
            folder_path=series.folder_path,
            tags=_json_list(series.tags_json),
            season_count=len(regular_seasons),
            total_episodes=len(regular_eps),
            monitored_episodes=len(monitored_eps),
            downloaded_episodes=len(downloaded_all),
            percent_complete=pct,
            size_bytes=total_size,
            next_airing=next_airing,
            added_at=_ensure_utc(series.added_at) or now_utc,
            refreshed_at=_ensure_utc(series.refreshed_at),
        )

    async def _load_series_detail(self, session: AsyncSession, series_id: str) -> SeriesDetail:
        series = await session.get(TvSeries, series_id)
        if series is None:
            raise TvNotFoundError(f"TV Series '{series_id}' not found")

        seasons = (
            (
                await session.execute(
                    select(TvSeason)
                    .where(TvSeason.series_id == series_id)
                    .order_by(TvSeason.season_number.asc())
                )
            )
            .scalars()
            .all()
        )
        episodes = (
            (
                await session.execute(
                    select(TvEpisode)
                    .where(TvEpisode.series_id == series_id)
                    .order_by(TvEpisode.season_number.asc(), TvEpisode.episode_number.asc())
                )
            )
            .scalars()
            .all()
        )
        files = (
            (
                await session.execute(
                    select(TvEpisodeFile)
                    .where(TvEpisodeFile.series_id == series_id)
                    .order_by(TvEpisodeFile.season_number.asc(), TvEpisodeFile.relative_path.asc())
                )
            )
            .scalars()
            .all()
        )
        mappings = (
            (
                await session.execute(
                    select(TvSceneMapping)
                    .where(TvSceneMapping.series_id == series_id)
                    .order_by(TvSceneMapping.created_at.asc())
                )
            )
            .scalars()
            .all()
        )

        now = utcnow()
        linked_eps_by_file: dict[str, list[str]] = {}
        for ep in episodes:
            if ep.episode_file_id:
                linked_eps_by_file.setdefault(ep.episode_file_id, []).append(ep.id)

        file_dtos: dict[str, EpisodeFileDTO] = {}
        for f in files:
            file_dtos[f.id] = EpisodeFileDTO(
                id=f.id,
                series_id=f.series_id,
                season_number=f.season_number,
                tracked_file_id=f.tracked_file_id,
                relative_path=f.relative_path,
                absolute_path=f.absolute_path,
                size_bytes=f.size_bytes,
                quality_id=f.quality_id,
                quality_title=f.quality_title,
                release_group=f.release_group,
                release_title=f.release_title,
                edition=f.edition,
                custom_format_score=f.custom_format_score,
                media_info=_parse_media_info(f.media_info_json),
                companion_subtitles=_json_list(f.companion_subtitles_json),
                linked_episode_ids=linked_eps_by_file.get(f.id, []),
                imported_at=_ensure_utc(f.imported_at) or now,
            )

        eps_by_season: dict[int, list[EpisodeDTO]] = {}
        for ep in episodes:
            f_dto = file_dtos.get(ep.episode_file_id) if ep.episode_file_id else None
            eps_by_season.setdefault(ep.season_number, []).append(
                EpisodeDTO(
                    id=ep.id,
                    series_id=ep.series_id,
                    season_id=ep.season_id,
                    season_number=ep.season_number,
                    episode_number=ep.episode_number,
                    absolute_episode_number=ep.absolute_episode_number,
                    title=ep.title,
                    overview=ep.overview,
                    air_date_utc=_ensure_utc(ep.air_date_utc),
                    runtime_minutes=ep.runtime_minutes,
                    monitored=ep.monitored,
                    has_file=ep.episode_file_id is not None,
                    episode_file_id=ep.episode_file_id,
                    episode_file=f_dto,
                    status=self._episode_status(ep, now_utc=now, downloading_episode_ids=set()),
                )
            )

        season_dtos: list[SeasonDTO] = []
        for s in seasons:
            s_eps = eps_by_season.get(s.season_number, [])
            mon_eps = [e for e in s_eps if e.monitored]
            dl_mon = [e for e in mon_eps if e.has_file]
            dl_all = [e for e in s_eps if e.has_file]
            denom = len(mon_eps) if mon_eps else len(s_eps)
            numer = len(dl_mon) if mon_eps else len(dl_all)
            pct = round((numer / denom) * 100.0, 1) if denom > 0 else 0.0
            s_size = sum(f.size_bytes for f in files if f.season_number == s.season_number)
            season_dtos.append(
                SeasonDTO(
                    id=s.id,
                    series_id=s.series_id,
                    season_number=s.season_number,
                    title=s.title
                    or ("Specials" if s.season_number == 0 else f"Season {s.season_number}"),
                    overview=s.overview,
                    poster_url=s.poster_url,
                    monitored=s.monitored,
                    total_episodes=len(s_eps),
                    monitored_episodes=len(mon_eps),
                    downloaded_episodes=len(dl_all),
                    percent_complete=pct,
                    size_bytes=s_size,
                    episodes=s_eps,
                )
            )

        summary = self._build_series_summary(series, seasons, episodes, files, now_utc=now)
        mapping_dtos = [
            SceneMappingDTO(
                id=m.id,
                series_id=m.series_id,
                scene_title=m.scene_title,
                scene_season=m.scene_season,
                target_season=m.target_season,
                episode_offset=m.episode_offset,
                absolute_offset=m.absolute_offset,
                note=m.note,
                created_at=_ensure_utc(m.created_at) or now,
            )
            for m in mappings
        ]
        return SeriesDetail(
            **summary.model_dump(),
            alternate_titles=_json_list(series.alternate_titles_json),
            seasons=season_dtos,
            episode_files=list(file_dtos.values()),
            scene_mappings=mapping_dtos,
        )

    # ------------------------------------------------------------------
    # US1: Series, Season, Episode & Scene Mapping CRUD
    # ------------------------------------------------------------------

    async def list_series(
        self,
        session: AsyncSession,
        *,
        search: str | None = None,
        status: SeriesStatus | None = None,
        series_type: SeriesType | None = None,
        monitored: bool | None = None,
        network: str | None = None,
        quality_profile_id: str | None = None,
        root_folder_id: str | None = None,
        tag: str | None = None,
        sort_by: str = "sort_title",
        sort_dir: str = "asc",
    ) -> list[SeriesSummary]:
        stmt = select(TvSeries)
        if status is not None:
            stmt = stmt.where(TvSeries.status == status)
        if series_type is not None:
            stmt = stmt.where(TvSeries.series_type == series_type)
        if monitored is not None:
            stmt = stmt.where(TvSeries.monitored.is_(monitored))
        if quality_profile_id is not None:
            stmt = stmt.where(TvSeries.quality_profile_id == quality_profile_id)
        if root_folder_id is not None:
            stmt = stmt.where(TvSeries.root_folder_id == root_folder_id)

        series_rows = (await session.execute(stmt)).scalars().all()
        all_seasons = (await session.execute(select(TvSeason))).scalars().all()
        all_episodes = (await session.execute(select(TvEpisode))).scalars().all()
        all_files = (await session.execute(select(TvEpisodeFile))).scalars().all()

        seasons_by_s: dict[str, list[TvSeason]] = {}
        for s in all_seasons:
            seasons_by_s.setdefault(s.series_id, []).append(s)
        eps_by_s: dict[str, list[TvEpisode]] = {}
        for e in all_episodes:
            eps_by_s.setdefault(e.series_id, []).append(e)
        files_by_s: dict[str, list[TvEpisodeFile]] = {}
        for f in all_files:
            files_by_s.setdefault(f.series_id, []).append(f)

        now = utcnow()
        q_low = search.strip().lower() if search else ""
        net_low = network.strip().lower() if network else ""
        tag_low = tag.strip().lower() if tag else ""

        summaries: list[SeriesSummary] = []
        for row in series_rows:
            if q_low and q_low not in row.title.lower() and q_low not in row.network.lower():
                continue
            if net_low and net_low not in row.network.lower():
                continue
            if tag_low and tag_low not in [t.lower() for t in _json_list(row.tags_json)]:
                continue
            summaries.append(
                self._build_series_summary(
                    row,
                    seasons_by_s.get(row.id, []),
                    eps_by_s.get(row.id, []),
                    files_by_s.get(row.id, []),
                    now_utc=now,
                )
            )

        reverse = sort_dir.lower() == "desc"
        key_map: dict[str, Callable[[SeriesSummary], Any]] = {
            "sort_title": lambda x: x.sort_title,
            "year": lambda x: x.year or 0,
            "added_at": lambda x: x.added_at,
            "status": lambda x: x.status,
            "size_bytes": lambda x: x.size_bytes,
            "percent_complete": lambda x: x.percent_complete,
        }
        summaries.sort(key=key_map.get(sort_by, key_map["sort_title"]), reverse=reverse)
        return summaries

    async def get_series(self, session: AsyncSession, series_id: str) -> SeriesDetail:
        return await self._load_series_detail(session, series_id)

    async def _find_duplicate_series(
        self,
        session: AsyncSession,
        *,
        tvdb_id: int | None,
        tmdb_id: int | None,
        imdb_id: str | None,
    ) -> TvSeries | None:
        clauses: list[Any] = []
        if tvdb_id is not None:
            clauses.append(TvSeries.tvdb_id == tvdb_id)
        if tmdb_id is not None:
            clauses.append(TvSeries.tmdb_id == tmdb_id)
        if imdb_id:
            clauses.append(TvSeries.imdb_id == imdb_id)
        if not clauses:
            return None
        return (await session.execute(select(TvSeries).where(or_(*clauses)))).scalars().first()

    async def add_series(
        self,
        req: SeriesCreateRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> SeriesDetail:
        """Add a TV Series with cross-ID dedup, Monitoring Policy & optional Search on Add."""
        # Fetch metadata BEFORE opening any DB write transaction (SQLite lock rule)
        meta: dict[str, Any] = {}
        if req.tvdb_id is not None or req.tmdb_id is not None or req.imdb_id or req.title:
            fetched = await self._fetch_series_metadata_with_failover(
                tvdb_id=req.tvdb_id,
                tmdb_id=req.tmdb_id,
                imdb_id=req.imdb_id,
                title_fallback=req.title,
                transport=transport,
            )
            if isinstance(fetched, dict):
                meta = fetched

        tvdb_id = req.tvdb_id if req.tvdb_id is not None else meta.get("tvdb_id")
        tmdb_id = req.tmdb_id if req.tmdb_id is not None else meta.get("tmdb_id")
        imdb_id = (req.imdb_id or meta.get("imdb_id") or "").strip() or None
        title = (req.title or str(meta.get("title") or "")).strip()
        if not title:
            raise ValueError("Either 'title' or a resolvable TVDB/TMDB/IMDB ID must be provided")

        year = req.year if req.year is not None else meta.get("year")

        # Cache poster/banner/fanart strictly inside `<data_dir>/media_cover/tv/` before DB commit
        poster_url = str(meta["poster_url"]) if meta.get("poster_url") else None
        banner_url = str(meta["banner_url"]) if meta.get("banner_url") else None
        fanart_url = str(meta["fanart_url"]) if meta.get("fanart_url") else None
        poster_cache = await self._cache_artwork_url(poster_url, transport=transport)
        banner_cache = await self._cache_artwork_url(banner_url, transport=transport)
        fanart_cache = await self._cache_artwork_url(fanart_url, transport=transport)

        async with self._db.session() as session:
            dup = await self._find_duplicate_series(
                session, tvdb_id=tvdb_id, tmdb_id=tmdb_id, imdb_id=imdb_id
            )
            if dup is not None:
                raise TvConflictError(f"Series '{dup.title}' is already tracked (id={dup.id})")

            prefs = await self.get_preferences(session)
            naming_opts = self._prefs_to_naming_options(prefs)
            rf_id, rf_path = await self._resolve_root_folder(session, req.root_folder_id)

            qp_id = req.quality_profile_id
            if not qp_id:
                profiles = await self._decision_service.list_quality_profiles(session, "tv")
                default_p = next((p for p in profiles if p.is_default), None) or (
                    profiles[0] if profiles else None
                )
                qp_id = default_p.profile_id if default_p is not None else None

            series_folder_name = format_series_folder(
                series_title=title,
                series_year=year,
                tvdb_id=tvdb_id,
                tmdb_id=tmdb_id,
                options=naming_opts,
            )
            folder_path = str(Path(rf_path) / series_folder_name)
            now = utcnow()
            mon_new = req.monitor_new_seasons or default_monitor_new_seasons(req.monitoring_policy)
            series_monitored = req.monitoring_policy != "none"

            series = TvSeries(
                tvdb_id=tvdb_id,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                title=title,
                sort_title=compute_sort_title(title),
                alternate_titles_json=json.dumps(list(meta.get("alternate_titles") or [])),
                year=year,
                series_type=req.series_type,
                status=str(meta.get("status") or "continuing"),
                network=str(meta.get("network") or ""),
                runtime_minutes=(
                    int(meta["runtime_minutes"])
                    if isinstance(meta.get("runtime_minutes"), int)
                    else 45
                ),
                overview=str(meta.get("overview") or ""),
                genres_json=json.dumps(list(meta.get("genres") or [])),
                poster_url=poster_url,
                poster_cache_path=poster_cache,
                banner_url=banner_url,
                banner_cache_path=banner_cache,
                fanart_url=fanart_url,
                fanart_cache_path=fanart_cache,
                monitored=series_monitored,
                monitor_new_seasons=mon_new,
                season_folder=req.season_folder,
                quality_profile_id=qp_id,
                root_folder_id=rf_id,
                folder_path=folder_path,
                tags_json=json.dumps(sorted({t.strip() for t in req.tags if t.strip()})),
                added_at=now,
                refreshed_at=now if meta else None,
                updated_at=now,
            )
            session.add(series)
            await session.flush()

            # Build seasons & episodes according to Add-time Monitoring Policy
            raw_seasons: list[dict[str, Any]] = list(meta.get("seasons") or [])
            ep_candidates: list[EpisodeMonitorCandidate] = []
            for s_data in raw_seasons:
                s_num = int(s_data.get("season_number", 0))
                for e_data in s_data.get("episodes") or []:
                    ep_candidates.append(
                        EpisodeMonitorCandidate(
                            season_number=s_num,
                            episode_number=int(e_data.get("episode_number", 0)),
                            air_date_utc=_parse_iso_dt(e_data.get("air_date_utc")),
                            has_file=False,
                        )
                    )

            season_mon_map, ep_mon_map = compute_initial_monitoring(
                ep_candidates, policy=req.monitoring_policy, now_utc=now
            )

            for s_data in raw_seasons:
                s_num = int(s_data.get("season_number", 0))
                s_row = TvSeason(
                    series_id=series.id,
                    season_number=s_num,
                    title=str(
                        s_data.get("title") or ("Specials" if s_num == 0 else f"Season {s_num}")
                    ),
                    overview=str(s_data.get("overview") or ""),
                    poster_url=str(s_data["poster_url"]) if s_data.get("poster_url") else None,
                    monitored=season_mon_map.get(s_num, False),
                    created_at=now,
                    updated_at=now,
                )
                session.add(s_row)
                await session.flush()

                for e_data in s_data.get("episodes") or []:
                    ep_num = int(e_data.get("episode_number", 0))
                    if ep_num <= 0:
                        continue
                    session.add(
                        TvEpisode(
                            series_id=series.id,
                            season_id=s_row.id,
                            season_number=s_num,
                            episode_number=ep_num,
                            absolute_episode_number=(
                                int(e_data["absolute_episode_number"])
                                if isinstance(e_data.get("absolute_episode_number"), int)
                                else None
                            ),
                            title=str(e_data.get("title") or "TBA"),
                            overview=str(e_data.get("overview") or ""),
                            air_date_utc=_parse_iso_dt(e_data.get("air_date_utc")),
                            runtime_minutes=(
                                int(e_data["runtime_minutes"])
                                if isinstance(e_data.get("runtime_minutes"), int)
                                else series.runtime_minutes
                            ),
                            monitored=ep_mon_map.get((s_num, ep_num), False),
                            created_at=now,
                            updated_at=now,
                        )
                    )

            await session.commit()
            series_id = series.id

        if req.search_on_add:
            with contextlib.suppress(Exception):
                await self.auto_search_series(series_id, transport=transport)

        async with self._db.session() as session:
            return await self._load_series_detail(session, series_id)

    async def update_series(
        self, session: AsyncSession, series_id: str, req: SeriesUpdateRequest
    ) -> SeriesDetail:
        series = await session.get(TvSeries, series_id)
        if series is None:
            raise TvNotFoundError(f"TV Series '{series_id}' not found")

        prefs = await self.get_preferences(session)
        naming_opts = self._prefs_to_naming_options(prefs)

        if req.monitored is not None:
            series.monitored = req.monitored
        if req.monitor_new_seasons is not None:
            series.monitor_new_seasons = req.monitor_new_seasons
        if req.series_type is not None:
            series.series_type = req.series_type
        if req.season_folder is not None:
            series.season_folder = req.season_folder
        if req.quality_profile_id is not None:
            series.quality_profile_id = req.quality_profile_id
        if req.tags is not None:
            series.tags_json = json.dumps(sorted({t.strip() for t in req.tags if t.strip()}))

        if req.root_folder_id is not None and req.root_folder_id != series.root_folder_id:
            rf = await session.get(TvRootFolder, req.root_folder_id)
            if rf is None:
                raise TvNotFoundError("Target TV Root Folder not found")
            old_folder = Path(series.folder_path) if series.folder_path else None
            series_folder_name = format_series_folder(
                series_title=series.title,
                series_year=series.year,
                tvdb_id=series.tvdb_id,
                tmdb_id=series.tmdb_id,
                options=naming_opts,
            )
            new_folder = Path(rf.path) / series_folder_name
            series.root_folder_id = rf.id
            series.folder_path = str(new_folder)

            # Opt-in disk file move ONLY when `move_files=True` (FR-010, Principle VI)
            if req.move_files:
                await self._move_series_files_to_folder(
                    session, series, old_folder, new_folder, Path(rf.path)
                )

        series.updated_at = utcnow()
        await session.commit()
        return await self._load_series_detail(session, series_id)

    async def _move_series_files_to_folder(
        self,
        session: AsyncSession,
        series: TvSeries,
        old_folder: Path | None,
        new_folder: Path,
        new_root: Path,
    ) -> int:
        files = (
            (
                await session.execute(
                    select(TvEpisodeFile).where(TvEpisodeFile.series_id == series.id)
                )
            )
            .scalars()
            .all()
        )
        moved = 0
        for ef in files:
            src = Path(ef.absolute_path)
            if not await asyncio.to_thread(src.is_file):
                continue
            rel_inside = (
                src.relative_to(old_folder)
                if old_folder and str(src).startswith(str(old_folder))
                else Path(src.name)
            )
            dst = new_folder / rel_inside
            await asyncio.to_thread(dst.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.move, str(src), str(dst))
            ef.absolute_path = str(dst)
            try:
                ef.relative_path = str(dst.relative_to(new_root))
            except ValueError:
                ef.relative_path = dst.name
            ef.updated_at = utcnow()
            moved += 1
        return moved

    async def _recycle_or_remove_file(self, session: AsyncSession, path: Path) -> str | None:
        if not await asyncio.to_thread(path.is_file):
            return None
        imp_settings = await self._import_service.get_import_settings(session, "tv")
        if imp_settings.recycle_bin_path:
            rec_root = Path(imp_settings.recycle_bin_path)
            await asyncio.to_thread(rec_root.mkdir, parents=True, exist_ok=True)
            rec_dest = rec_root / f"{uuid.uuid4().hex[:8]}_{path.name}"
            await asyncio.to_thread(shutil.move, str(path), str(rec_dest))
            return str(rec_dest)
        await asyncio.to_thread(path.unlink, missing_ok=True)
        return None

    async def delete_series(
        self, session: AsyncSession, series_id: str, *, delete_files: bool = False
    ) -> int:
        series = await session.get(TvSeries, series_id)
        if series is None:
            raise TvNotFoundError(f"TV Series '{series_id}' not found")
        deleted_files = 0
        if delete_files:
            files = (
                (
                    await session.execute(
                        select(TvEpisodeFile).where(TvEpisodeFile.series_id == series_id)
                    )
                )
                .scalars()
                .all()
            )
            for ef in files:
                p = Path(ef.absolute_path)
                if await asyncio.to_thread(p.is_file):
                    await self._recycle_or_remove_file(session, p)
                    deleted_files += 1
                for sub_rel in _json_list(ef.companion_subtitles_json):
                    sp = Path(sub_rel) if os.path.isabs(sub_rel) else p.parent / Path(sub_rel).name
                    if await asyncio.to_thread(sp.is_file):
                        await self._recycle_or_remove_file(session, sp)
        await session.delete(series)
        await session.commit()
        return deleted_files

    async def refresh_series(
        self,
        series_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> SeriesDetail:
        async with self._db.session() as session:
            series = await session.get(TvSeries, series_id)
            if series is None:
                raise TvNotFoundError(f"TV Series '{series_id}' not found")
            tvdb_id = series.tvdb_id
            tmdb_id = series.tmdb_id
            imdb_id = series.imdb_id
            title = series.title

        meta = await self._fetch_series_metadata_with_failover(
            tvdb_id=tvdb_id,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            title_fallback=title,
            transport=transport,
            bypass_cache=True,
        )
        if not isinstance(meta, dict):
            raise TvMetadataUnavailableError("Unable to refresh TV series metadata from providers")

        poster_url = str(meta["poster_url"]) if meta.get("poster_url") else None
        banner_url = str(meta["banner_url"]) if meta.get("banner_url") else None
        fanart_url = str(meta["fanart_url"]) if meta.get("fanart_url") else None
        poster_cache = await self._cache_artwork_url(poster_url, transport=transport)
        banner_cache = await self._cache_artwork_url(banner_url, transport=transport)
        fanart_cache = await self._cache_artwork_url(fanart_url, transport=transport)

        async with self._db.session() as session:
            series = await session.get(TvSeries, series_id)
            if series is None:
                raise TvNotFoundError(f"TV Series '{series_id}' not found")
            now = utcnow()
            if meta.get("tvdb_id") and series.tvdb_id is None:
                series.tvdb_id = int(meta["tvdb_id"])
            if meta.get("tmdb_id") and series.tmdb_id is None:
                series.tmdb_id = int(meta["tmdb_id"])
            if meta.get("imdb_id") and series.imdb_id is None:
                series.imdb_id = str(meta["imdb_id"])
            if meta.get("title"):
                series.title = str(meta["title"])
                series.sort_title = compute_sort_title(series.title)
            if meta.get("status"):
                series.status = str(meta["status"])
            if meta.get("network"):
                series.network = str(meta["network"])
            if isinstance(meta.get("runtime_minutes"), int):
                series.runtime_minutes = int(meta["runtime_minutes"])
            if meta.get("overview"):
                series.overview = str(meta["overview"])
            if meta.get("genres"):
                series.genres_json = json.dumps(list(meta["genres"]))
            if meta.get("alternate_titles"):
                series.alternate_titles_json = json.dumps(list(meta["alternate_titles"]))
            if poster_url:
                series.poster_url = poster_url
            if poster_cache:
                series.poster_cache_path = poster_cache
            if banner_url:
                series.banner_url = banner_url
            if banner_cache:
                series.banner_cache_path = banner_cache
            if fanart_url:
                series.fanart_url = fanart_url
            if fanart_cache:
                series.fanart_cache_path = fanart_cache

            existing_seasons = {
                s.season_number: s
                for s in (
                    await session.execute(select(TvSeason).where(TvSeason.series_id == series_id))
                )
                .scalars()
                .all()
            }
            existing_eps = {
                (e.season_number, e.episode_number): e
                for e in (
                    await session.execute(select(TvEpisode).where(TvEpisode.series_id == series_id))
                )
                .scalars()
                .all()
            }

            mon_new_policy = cast(MonitorNewSeasonsPolicy, series.monitor_new_seasons)
            for s_data in meta.get("seasons") or []:
                s_num = int(s_data.get("season_number", 0))
                s_row = existing_seasons.get(s_num)
                is_new_season = s_row is None
                if s_row is None:
                    new_mon = should_monitor_newly_discovered_season(
                        s_num,
                        series_monitored=series.monitored,
                        monitor_new_seasons=mon_new_policy,
                    )
                    s_row = TvSeason(
                        series_id=series.id,
                        season_number=s_num,
                        title=str(
                            s_data.get("title") or ("Specials" if s_num == 0 else f"Season {s_num}")
                        ),
                        overview=str(s_data.get("overview") or ""),
                        poster_url=str(s_data["poster_url"]) if s_data.get("poster_url") else None,
                        monitored=new_mon,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(s_row)
                    await session.flush()
                    existing_seasons[s_num] = s_row
                else:
                    if s_data.get("title"):
                        s_row.title = str(s_data["title"])
                    if s_data.get("overview"):
                        s_row.overview = str(s_data["overview"])
                    s_row.updated_at = now

                for e_data in s_data.get("episodes") or []:
                    ep_num = int(e_data.get("episode_number", 0))
                    if ep_num <= 0:
                        continue
                    ep_row = existing_eps.get((s_num, ep_num))
                    air_dt = _parse_iso_dt(e_data.get("air_date_utc"))
                    abs_num = (
                        int(e_data["absolute_episode_number"])
                        if isinstance(e_data.get("absolute_episode_number"), int)
                        else None
                    )
                    if ep_row is None:
                        ep_mon = (
                            s_row.monitored
                            if is_new_season
                            else (False if s_num == 0 else s_row.monitored)
                        )
                        ep_row = TvEpisode(
                            series_id=series.id,
                            season_id=s_row.id,
                            season_number=s_num,
                            episode_number=ep_num,
                            absolute_episode_number=abs_num,
                            title=str(e_data.get("title") or "TBA"),
                            overview=str(e_data.get("overview") or ""),
                            air_date_utc=air_dt,
                            runtime_minutes=(
                                int(e_data["runtime_minutes"])
                                if isinstance(e_data.get("runtime_minutes"), int)
                                else series.runtime_minutes
                            ),
                            monitored=ep_mon,
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(ep_row)
                        existing_eps[(s_num, ep_num)] = ep_row
                    else:
                        if e_data.get("title"):
                            ep_row.title = str(e_data["title"])
                        if e_data.get("overview"):
                            ep_row.overview = str(e_data["overview"])
                        if air_dt is not None:
                            ep_row.air_date_utc = air_dt
                        if abs_num is not None:
                            ep_row.absolute_episode_number = abs_num
                        ep_row.updated_at = now

            series.refreshed_at = now
            series.updated_at = now
            await session.commit()
            return await self._load_series_detail(session, series_id)

    async def toggle_season_monitor(
        self, session: AsyncSession, series_id: str, season_number: int, monitored: bool
    ) -> SeriesDetail:
        season = (
            await session.execute(
                select(TvSeason).where(
                    TvSeason.series_id == series_id,
                    TvSeason.season_number == season_number,
                )
            )
        ).scalar_one_or_none()
        if season is None:
            raise TvNotFoundError(f"Season {season_number} not found for series '{series_id}'")
        season.monitored = monitored
        season.updated_at = utcnow()
        eps = (
            (
                await session.execute(
                    select(TvEpisode).where(
                        TvEpisode.series_id == series_id,
                        TvEpisode.season_number == season_number,
                    )
                )
            )
            .scalars()
            .all()
        )
        for ep in eps:
            ep.monitored = monitored
            ep.updated_at = utcnow()
        await session.commit()
        return await self._load_series_detail(session, series_id)

    async def toggle_episode_monitor(
        self, session: AsyncSession, episode_id: str, monitored: bool
    ) -> EpisodeDTO:
        ep = await session.get(TvEpisode, episode_id)
        if ep is None:
            raise TvNotFoundError(f"Episode '{episode_id}' not found")
        ep.monitored = monitored
        ep.updated_at = utcnow()
        await session.commit()
        now = utcnow()
        return EpisodeDTO(
            id=ep.id,
            series_id=ep.series_id,
            season_id=ep.season_id,
            season_number=ep.season_number,
            episode_number=ep.episode_number,
            absolute_episode_number=ep.absolute_episode_number,
            title=ep.title,
            overview=ep.overview,
            air_date_utc=_ensure_utc(ep.air_date_utc),
            runtime_minutes=ep.runtime_minutes,
            monitored=ep.monitored,
            has_file=ep.episode_file_id is not None,
            episode_file_id=ep.episode_file_id,
            status=self._episode_status(ep, now_utc=now, downloading_episode_ids=set()),
        )

    async def list_scene_mappings(
        self, session: AsyncSession, series_id: str
    ) -> list[SceneMappingDTO]:
        if await session.get(TvSeries, series_id) is None:
            raise TvNotFoundError(f"TV Series '{series_id}' not found")
        rows = (
            (
                await session.execute(
                    select(TvSceneMapping)
                    .where(TvSceneMapping.series_id == series_id)
                    .order_by(TvSceneMapping.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        return [
            SceneMappingDTO(
                id=m.id,
                series_id=m.series_id,
                scene_title=m.scene_title,
                scene_season=m.scene_season,
                target_season=m.target_season,
                episode_offset=m.episode_offset,
                absolute_offset=m.absolute_offset,
                note=m.note,
                created_at=_ensure_utc(m.created_at) or utcnow(),
            )
            for m in rows
        ]

    async def create_scene_mapping(
        self, session: AsyncSession, series_id: str, req: SceneMappingCreateRequest
    ) -> SceneMappingDTO:
        if await session.get(TvSeries, series_id) is None:
            raise TvNotFoundError(f"TV Series '{series_id}' not found")
        now = utcnow()
        row = TvSceneMapping(
            series_id=series_id,
            scene_title=req.scene_title.strip() if req.scene_title else None,
            scene_season=req.scene_season,
            target_season=req.target_season,
            episode_offset=req.episode_offset,
            absolute_offset=req.absolute_offset,
            note=req.note.strip(),
            created_at=now,
        )
        session.add(row)
        await session.commit()
        return SceneMappingDTO(
            id=row.id,
            series_id=row.series_id,
            scene_title=row.scene_title,
            scene_season=row.scene_season,
            target_season=row.target_season,
            episode_offset=row.episode_offset,
            absolute_offset=row.absolute_offset,
            note=row.note,
            created_at=now,
        )

    async def delete_scene_mapping(
        self, session: AsyncSession, series_id: str, mapping_id: str
    ) -> None:
        row = await session.get(TvSceneMapping, mapping_id)
        if row is None or row.series_id != series_id:
            raise TvNotFoundError("Scene Numbering Mapping not found")
        await session.delete(row)
        await session.commit()

    async def delete_episode_file(
        self, session: AsyncSession, episode_file_id: str, *, delete_file: bool = False
    ) -> None:
        ef = await session.get(TvEpisodeFile, episode_file_id)
        if ef is None:
            raise TvNotFoundError("Episode File not found")
        linked = (
            (
                await session.execute(
                    select(TvEpisode).where(TvEpisode.episode_file_id == episode_file_id)
                )
            )
            .scalars()
            .all()
        )
        for ep in linked:
            ep.episode_file_id = None
            ep.updated_at = utcnow()
        if delete_file:
            p = Path(ef.absolute_path)
            if await asyncio.to_thread(p.is_file):
                await self._recycle_or_remove_file(session, p)
            for sub_rel in _json_list(ef.companion_subtitles_json):
                sp = Path(sub_rel) if os.path.isabs(sub_rel) else p.parent / Path(sub_rel).name
                if await asyncio.to_thread(sp.is_file):
                    await self._recycle_or_remove_file(session, sp)
        await session.delete(ef)
        await session.commit()

    # ------------------------------------------------------------------
    # US2: Search, Season Pack Evaluation, Grab, RSS Sync, Per-Episode Atomic Import
    # ------------------------------------------------------------------

    @staticmethod
    def _categories_for_series(series: TvSeries, prefs: TvPreferencesResponse) -> list[str]:
        if series.series_type == "anime":
            return list(prefs.anime_indexer_categories or ["5070"])
        return list(prefs.tv_indexer_categories or ["5000"])

    @staticmethod
    def _scene_rules(mappings: Sequence[TvSceneMapping]) -> list[SceneMappingRule]:
        return [
            SceneMappingRule(
                scene_title=m.scene_title,
                scene_season=m.scene_season,
                target_season=m.target_season,
                episode_offset=m.episode_offset,
                absolute_offset=m.absolute_offset,
            )
            for m in mappings
        ]

    def _match_episodes_for_parsed(
        self,
        series: TvSeries,
        episodes: Sequence[TvEpisode],
        parsed_extra: dict[str, Any],
        *,
        mapped_season: int | None,
        mapped_episodes: list[int],
        mapped_abs: list[int],
    ) -> list[TvEpisode]:
        """Resolve which `TvEpisode` rows a parsed candidate/file targets."""
        # 1. Daily air-date matching
        air_date_str = parsed_extra.get("air_date")
        if series.series_type == "daily" and air_date_str:
            return [
                ep
                for ep in episodes
                if ep.air_date_utc is not None
                and _ensure_utc(ep.air_date_utc) is not None
                and cast(datetime, _ensure_utc(ep.air_date_utc)).date().isoformat()
                == str(air_date_str)
            ]

        # 2. Anime: match absolute episode numbers FIRST, then standard SxxExx (Clarification Q5)
        if series.series_type == "anime":
            if mapped_abs:
                by_abs = {
                    ep.absolute_episode_number: ep
                    for ep in episodes
                    if ep.absolute_episode_number is not None
                }
                matched = [by_abs[a] for a in mapped_abs if a in by_abs]
                if matched:
                    return matched
            if mapped_season is not None and mapped_episodes:
                by_se = {(ep.season_number, ep.episode_number): ep for ep in episodes}
                return [
                    by_se[(mapped_season, e)]
                    for e in mapped_episodes
                    if (mapped_season, e) in by_se
                ]
            return []

        # 3. Standard matching
        if mapped_season is not None and mapped_episodes:
            by_se = {(ep.season_number, ep.episode_number): ep for ep in episodes}
            return [
                by_se[(mapped_season, e)] for e in mapped_episodes if (mapped_season, e) in by_se
            ]

        # Fallback to air_date if standard show has date release
        if air_date_str:
            return [
                ep
                for ep in episodes
                if ep.air_date_utc is not None
                and _ensure_utc(ep.air_date_utc) is not None
                and cast(datetime, _ensure_utc(ep.air_date_utc)).date().isoformat()
                == str(air_date_str)
            ]
        return []

    def _evaluate_season_pack_eligibility(
        self,
        season_episodes: Sequence[TvEpisode],
        files_by_id: dict[str, TvEpisodeFile],
        *,
        cutoff_rank: int,
        quality_ranks: dict[str, int],
        min_eligibility_percent: int,
        now_utc: datetime,
    ) -> tuple[bool, float, str | None]:
        """Verify aggregate Season Pack eligibility (`FR-007`) and compute total season runtime."""
        aired_monitored = [
            ep
            for ep in season_episodes
            if ep.monitored
            and (
                ep.air_date_utc is None or (cast(datetime, _ensure_utc(ep.air_date_utc)) <= now_utc)
            )
        ]
        if not aired_monitored:
            return False, 0.0, "Season has no aired monitored episodes"

        eligible_count = 0
        for ep in aired_monitored:
            if ep.episode_file_id is None:
                eligible_count += 1
            else:
                ef = files_by_id.get(ep.episode_file_id)
                cur_rank = quality_ranks.get(ef.quality_id, 0) if ef else 0
                if cur_rank < cutoff_rank:
                    eligible_count += 1

        pct = (eligible_count / len(aired_monitored)) * 100.0
        total_runtime = float(sum(ep.runtime_minutes or 45 for ep in season_episodes))
        if pct < float(min_eligibility_percent):
            return (
                False,
                total_runtime,
                (
                    f"Season pack ineligible: {pct:.0f}% ({eligible_count}/{len(aired_monitored)}) "
                    f"missing/below cutoff (min {min_eligibility_percent}%)"
                ),
            )
        return True, total_runtime, None

    async def interactive_search(
        self,
        series_id: str,
        *,
        season_number: int | None = None,
        episode_id: str | None = None,
        bypass_cache: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TvInteractiveSearchResponse:
        async with self._db.session() as session:
            series = await session.get(TvSeries, series_id)
            if series is None:
                raise TvNotFoundError(f"TV Series '{series_id}' not found")
            prefs = await self.get_preferences(session)
            episodes = (
                (await session.execute(select(TvEpisode).where(TvEpisode.series_id == series_id)))
                .scalars()
                .all()
            )
            files_by_id = {
                f.id: f
                for f in (
                    await session.execute(
                        select(TvEpisodeFile).where(TvEpisodeFile.series_id == series_id)
                    )
                )
                .scalars()
                .all()
            }
            mappings = (
                (
                    await session.execute(
                        select(TvSceneMapping).where(TvSceneMapping.series_id == series_id)
                    )
                )
                .scalars()
                .all()
            )
            qdefs = await self._decision_service.list_quality_definitions(session, "tv")
            quality_ranks = {qd.quality_id: qd.rank for qd in qdefs}
            profiles = await self._decision_service.list_quality_profiles(session, "tv")
            profile = next(
                (p for p in profiles if p.profile_id == series.quality_profile_id),
                next((p for p in profiles if p.is_default), profiles[0] if profiles else None),
            )
            cutoff_rank = quality_ranks.get(profile.cutoff_quality_id, 0) if profile else 0

        target_ep: TvEpisode | None = None
        if episode_id is not None:
            target_ep = next((e for e in episodes if e.id == episode_id), None)
            if target_ep is None:
                raise TvNotFoundError(f"Episode '{episode_id}' not found")
            season_number = target_ep.season_number

        categories = self._categories_for_series(series, prefs)
        external_ids: dict[str, str] = {}
        if series.tvdb_id is not None:
            external_ids["tvdbid"] = str(series.tvdb_id)
        if series.tmdb_id is not None:
            external_ids["tmdbid"] = str(series.tmdb_id)
        if series.imdb_id:
            external_ids["imdbid"] = series.imdb_id

        query_text = series.title
        if target_ep is not None:
            if series.series_type == "daily" and target_ep.air_date_utc is not None:
                air_iso = cast(datetime, _ensure_utc(target_ep.air_date_utc)).date().isoformat()
                query_text = f"{series.title} {air_iso}"
            elif series.series_type == "anime" and target_ep.absolute_episode_number is not None:
                query_text = f"{series.title} {target_ep.absolute_episode_number:02d}"
            else:
                query_text = (
                    f"{series.title} S{target_ep.season_number:02d}E{target_ep.episode_number:02d}"
                )
        elif season_number is not None:
            query_text = f"{series.title} S{season_number:02d}"

        search_query = SearchQuery(
            media_type="tv",
            query=query_text,
            categories=categories,
            external_ids=external_ids,
            season=season_number,
            episode=target_ep.episode_number if target_ep is not None else None,
        )
        _ = bypass_cache
        search_res = await self._indexer_service.search(
            "tv",
            search_query,
            mode="interactive",
            transport=transport,
        )

        rules = self._scene_rules(mappings)
        now = utcnow()
        out_candidates: list[TvInteractiveCandidate] = []
        warnings: list[str] = [f"{w.indexer_name}: {w.message}" for w in search_res.warnings]

        for cand in search_res.candidates:
            parsed = self._parser.parse_release(cand.title, categories=cand.categories)
            extra = parsed.extra_tokens
            mapped_season, mapped_eps, mapped_abs = apply_scene_mappings(parsed, rules)
            is_pack = bool(extra.get("is_season_pack"))
            is_full_pack = bool(extra.get("is_full_series_pack"))

            extra_rejections: list[str] = []
            eff_runtime = float(series.runtime_minutes or 45)
            existing_qid: str | None = None
            existing_cf = 0

            if is_pack:
                pack_season = mapped_season if mapped_season is not None else season_number
                if pack_season is not None:
                    s_eps = [e for e in episodes if e.season_number == pack_season]
                    ok_pack, total_rt, pack_reason = self._evaluate_season_pack_eligibility(
                        s_eps,
                        files_by_id,
                        cutoff_rank=cutoff_rank,
                        quality_ranks=quality_ranks,
                        min_eligibility_percent=prefs.season_pack_min_eligibility_percent,
                        now_utc=now,
                    )
                    eff_runtime = max(eff_runtime, total_rt)
                    if not ok_pack and pack_reason:
                        extra_rejections.append(pack_reason)
                elif is_full_pack:
                    reg_eps = [e for e in episodes if e.season_number > 0]
                    eff_runtime = float(sum(e.runtime_minutes or 45 for e in reg_eps) or 450)
            else:
                matched_eps = self._match_episodes_for_parsed(
                    series,
                    episodes,
                    extra,
                    mapped_season=mapped_season,
                    mapped_episodes=mapped_eps,
                    mapped_abs=mapped_abs,
                )
                if target_ep is not None and target_ep.id not in {e.id for e in matched_eps}:
                    ep_code = f"S{target_ep.season_number:02d}E{target_ep.episode_number:02d}"
                    extra_rejections.append(f"Release does not match {ep_code}")
                elif (
                    season_number is not None
                    and mapped_season is not None
                    and mapped_season != season_number
                ):
                    extra_rejections.append(
                        f"Release targets Season {mapped_season}, not Season {season_number}"
                    )
                if matched_eps:
                    eff_runtime = float(
                        sum(e.runtime_minutes or series.runtime_minutes or 45 for e in matched_eps)
                    )
                    first_ef = files_by_id.get(matched_eps[0].episode_file_id or "")
                    if first_ef is not None:
                        existing_qid = first_ef.quality_id
                        existing_cf = first_ef.custom_format_score

            # Accept alternate scene titles cleanly during EntityMatch
            expected_title = series.title
            if (
                series.title.lower()
                not in str(
                    parsed.extra_tokens.get("parsed_title") or parsed.normalized_title
                ).lower()
            ):
                for alt in _json_list(series.alternate_titles_json) + [
                    m.scene_title for m in mappings if m.scene_title
                ]:
                    if (
                        alt
                        and alt.lower()
                        in str(
                            parsed.extra_tokens.get("parsed_title") or parsed.normalized_title
                        ).lower()
                    ):
                        expected_title = alt
                        break

            ctx = DecisionContext(
                media_type="tv",
                expected_title=expected_title,
                expected_year=series.year,
                expected_external_ids=external_ids,
                duration_minutes=eff_runtime,
                existing_quality_id=existing_qid,
                existing_custom_format_score=existing_cf,
                enforce_client_availability=False,
            )
            _prof, evaluated, _ms = await self._decision_service.evaluate_candidates(
                "tv",
                [cand],
                quality_profile_id=series.quality_profile_id,
                context=ctx,
            )
            ev = evaluated[0]
            reasons = [r.message for r in ev.decision.rejections] + extra_rejections
            approved = ev.decision.approved and not extra_rejections

            out_candidates.append(
                TvInteractiveCandidate(
                    indexer_id=cand.indexer_id,
                    indexer_name=cand.indexer_name,
                    title=cand.title,
                    protocol=cand.protocol,
                    download_url=cand.download_url,
                    size_bytes=cand.size_bytes,
                    seeders=cand.seeders,
                    leechers=cand.leechers,
                    publish_date=cand.published_at,
                    quality_id=parsed.quality_id,
                    quality_title=parsed.quality_title,
                    numbering_kind=str(extra.get("numbering_kind") or "unknown"),
                    season_number=mapped_season,
                    season_numbers=[int(s) for s in (extra.get("season_numbers") or [])],
                    episode_numbers=mapped_eps,
                    absolute_episode_numbers=mapped_abs,
                    air_date=str(extra["air_date"]) if extra.get("air_date") else None,
                    is_season_pack=is_pack,
                    is_full_series_pack=is_full_pack,
                    subgroup=str(extra["subgroup"]) if extra.get("subgroup") else None,
                    dual_audio=bool(extra.get("dual_audio", False)),
                    dynamic_range=str(extra["dynamic_range"])
                    if extra.get("dynamic_range")
                    else None,
                    release_group=parsed.release_group,
                    custom_format_score=ev.decision.custom_format_score,
                    matched_custom_formats=list(ev.decision.matched_custom_formats),
                    approved=approved,
                    rejection_reasons=reasons,
                )
            )

        out_candidates.sort(
            key=lambda c: (
                c.approved,
                quality_ranks.get(c.quality_id, 0),
                c.custom_format_score,
                c.is_season_pack,
                c.seeders or 0,
            ),
            reverse=True,
        )
        return TvInteractiveSearchResponse(
            series_id=series_id,
            season_number=season_number,
            episode_id=episode_id,
            categories_queried=categories,
            total_candidates=len(out_candidates),
            candidates=out_candidates,
            warnings=warnings,
        )

    async def grab_release(
        self,
        series_id: str,
        req: TvGrabRequest,
        *,
        is_interactive: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TrackedDownloadDTO:
        async with self._db.session() as session:
            series = await session.get(TvSeries, series_id)
            if series is None:
                raise TvNotFoundError(f"TV Series '{series_id}' not found")
            tags = _json_list(series.tags_json)

        cand = ReleaseCandidate(
            indexer_id=req.indexer_id,
            indexer_name=req.indexer_id,
            guid=req.download_url or str(uuid.uuid4()),
            title=req.title,
            protocol=req.protocol,
            download_url=req.download_url,
            size_bytes=req.size_bytes,
        )
        tracked = await self._download_service.grab_release(
            "tv",
            cand,
            media_item_id=series_id,
            is_interactive=is_interactive,
            tags=tags,
            transport=transport,
        )
        parsed = self._parser.parse_release(req.title)
        async with self._db.session() as session:
            await self._import_service.record_history_event(
                session,
                media_type="tv",
                event_type="grabbed",
                release_title=req.title,
                media_item_id=series_id,
                quality_id=parsed.quality_id,
                indexer_id=req.indexer_id or None,
                download_client_id=tracked.client_instance_id,
                details={
                    "download_id": tracked.download_id,
                    "season_number": req.season_number,
                    "episode_id": req.episode_id,
                    "interactive": is_interactive,
                },
            )
            await session.commit()
        return tracked

    async def auto_search_series(
        self,
        series_id: str,
        *,
        season_number: int | None = None,
        episode_id: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TvAutoSearchResult:
        resp = await self.interactive_search(
            series_id,
            season_number=season_number,
            episode_id=episode_id,
            bypass_cache=True,
            transport=transport,
        )
        approved = [c for c in resp.candidates if c.approved]
        if not approved:
            return TvAutoSearchResult(
                series_id=series_id,
                season_number=season_number,
                episode_id=episode_id,
                searched=True,
                grabbed=False,
                grabbed_count=0,
                reason="No approved TV release candidates matched policy",
                candidates_evaluated=resp.total_candidates,
            )

        best = approved[0]
        tracked = await self.grab_release(
            series_id,
            TvGrabRequest(
                indexer_id=best.indexer_id,
                title=best.title,
                protocol=best.protocol,
                download_url=best.download_url,
                size_bytes=best.size_bytes,
                season_number=best.season_number
                if best.season_number is not None
                else season_number,
                episode_id=episode_id,
            ),
            is_interactive=False,
            transport=transport,
        )
        return TvAutoSearchResult(
            series_id=series_id,
            season_number=season_number,
            episode_id=episode_id,
            searched=True,
            grabbed=True,
            grabbed_count=1,
            grabbed_titles=[best.title],
            tracked_download_ids=[tracked.download_id],
            reason=f"Grabbed {best.title}",
            candidates_evaluated=resp.total_candidates,
        )

    async def auto_search_episode(
        self,
        episode_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TvAutoSearchResult:
        async with self._db.session() as session:
            ep = await session.get(TvEpisode, episode_id)
            if ep is None:
                raise TvNotFoundError(f"Episode '{episode_id}' not found")
            series_id = ep.series_id
            season_number = ep.season_number
        return await self.auto_search_series(
            series_id,
            season_number=season_number,
            episode_id=episode_id,
            transport=transport,
        )

    async def process_rss_candidates(
        self,
        candidates: Sequence[ReleaseCandidate],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> int:
        """Evaluate newly arrived TV RSS candidates against monitored tracked series."""
        if not candidates:
            return 0
        async with self._db.session() as session:
            monitored_series = (
                (await session.execute(select(TvSeries).where(TvSeries.monitored.is_(True))))
                .scalars()
                .all()
            )
            all_eps = (await session.execute(select(TvEpisode))).scalars().all()
            all_files = {
                f.id: f for f in (await session.execute(select(TvEpisodeFile))).scalars().all()
            }
            all_maps = (await session.execute(select(TvSceneMapping))).scalars().all()
            prefs = await self.get_preferences(session)
            qdefs = await self._decision_service.list_quality_definitions(session, "tv")
            quality_ranks = {qd.quality_id: qd.rank for qd in qdefs}
            profiles = {
                p.profile_id: p
                for p in await self._decision_service.list_quality_profiles(session, "tv")
            }

        eps_by_s: dict[str, list[TvEpisode]] = {}
        for e in all_eps:
            eps_by_s.setdefault(e.series_id, []).append(e)
        maps_by_s: dict[str, list[TvSceneMapping]] = {}
        for m in all_maps:
            maps_by_s.setdefault(m.series_id, []).append(m)

        grabbed = 0
        now = utcnow()
        for series in monitored_series:
            s_eps = eps_by_s.get(series.id, [])
            rules = self._scene_rules(maps_by_s.get(series.id, []))
            prof = profiles.get(series.quality_profile_id or "")
            cutoff_rank = quality_ranks.get(prof.cutoff_quality_id, 0) if prof else 0

            for cand in candidates:
                parsed = self._parser.parse_release(cand.title, categories=cand.categories)
                ok_title, _ = self._parser.matches_target(
                    parsed, expected_title=series.title, expected_year=series.year
                )
                if not ok_title:
                    continue
                extra = parsed.extra_tokens
                mapped_s, mapped_eps, mapped_abs = apply_scene_mappings(parsed, rules)
                is_pack = bool(extra.get("is_season_pack"))

                eff_rt = float(series.runtime_minutes or 45)
                existing_qid: str | None = None
                if is_pack and mapped_s is not None:
                    season_eps = [e for e in s_eps if e.season_number == mapped_s]
                    ok_p, total_rt, _ = self._evaluate_season_pack_eligibility(
                        season_eps,
                        all_files,
                        cutoff_rank=cutoff_rank,
                        quality_ranks=quality_ranks,
                        min_eligibility_percent=prefs.season_pack_min_eligibility_percent,
                        now_utc=now,
                    )
                    if not ok_p:
                        continue
                    eff_rt = max(eff_rt, total_rt)
                else:
                    matched = self._match_episodes_for_parsed(
                        series,
                        s_eps,
                        extra,
                        mapped_season=mapped_s,
                        mapped_episodes=mapped_eps,
                        mapped_abs=mapped_abs,
                    )
                    if not matched or not any(e.monitored for e in matched):
                        continue
                    eff_rt = float(
                        sum(e.runtime_minutes or series.runtime_minutes or 45 for e in matched)
                    )
                    first_ef = all_files.get(matched[0].episode_file_id or "")
                    if first_ef is not None:
                        existing_qid = first_ef.quality_id

                ctx = DecisionContext(
                    media_type="tv",
                    expected_title=series.title,
                    expected_year=series.year,
                    duration_minutes=eff_rt,
                    existing_quality_id=existing_qid,
                    enforce_client_availability=True,
                )
                _p, evaluated, _ms = await self._decision_service.evaluate_candidates(
                    "tv",
                    [cand],
                    quality_profile_id=series.quality_profile_id,
                    context=ctx,
                )
                if not evaluated or not evaluated[0].decision.approved:
                    continue
                try:
                    await self.grab_release(
                        series.id,
                        TvGrabRequest(
                            indexer_id=cand.indexer_id,
                            title=cand.title,
                            protocol=cand.protocol,
                            download_url=cand.download_url,
                            size_bytes=cand.size_bytes,
                            season_number=mapped_s,
                        ),
                        is_interactive=False,
                        transport=transport,
                    )
                    grabbed += 1
                    break
                except Exception as exc:
                    logger.warning("tv_rss_grab_failed", series_id=series.id, error=str(exc))
        return grabbed

    async def handle_failed_download_fallback(
        self,
        media_type: MediaType,
        failed: TrackedDownloadDTO,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if media_type != "tv" or not failed.media_item_id:
            return
        parsed = self._parser.parse_release(failed.release_title)
        s_num = parsed.extra_tokens.get("season_number")
        with contextlib.suppress(Exception):
            await self.auto_search_series(
                failed.media_item_id,
                season_number=int(s_num) if isinstance(s_num, int) else None,
                transport=transport,
            )

    # ------------------------------------------------------------------
    # US2: Per-Episode Atomic Import, Multi-Episode Ref-Counted Upgrade & Manual Import
    # ------------------------------------------------------------------

    async def _transfer_file(
        self,
        src: Path,
        dst: Path,
        *,
        protocol: Literal["torrent", "usenet"],
        use_hardlinks: bool,
    ) -> TransferMode:
        await asyncio.to_thread(dst.parent.mkdir, parents=True, exist_ok=True)
        if protocol == "torrent" and use_hardlinks:
            try:
                if await asyncio.to_thread(dst.exists):
                    await asyncio.to_thread(dst.unlink)
                await asyncio.to_thread(os.link, src, dst)
                return "hardlink"
            except OSError:
                await asyncio.to_thread(shutil.copy2, src, dst)
                return "copy"
        if protocol == "usenet":
            try:
                await asyncio.to_thread(shutil.move, str(src), str(dst))
                return "move"
            except OSError:
                await asyncio.to_thread(shutil.copy2, src, dst)
                await asyncio.to_thread(src.unlink, missing_ok=True)
                return "move"
        await asyncio.to_thread(shutil.copy2, src, dst)
        return "copy"

    async def _import_single_episode_file(
        self,
        session: AsyncSession,
        *,
        series: TvSeries,
        target_episodes: list[TvEpisode],
        source_video: Path,
        release_title: str,
        quality_id: str,
        quality_title: str,
        release_group: str | None,
        edition: str | None,
        protocol: Literal["torrent", "usenet"],
        prefs: TvPreferencesResponse,
        use_hardlinks: bool,
        root_folder_path: Path,
        download_id: str | None = None,
        indexer_id: str | None = None,
        client_instance_id: str | None = None,
        custom_format_score: int = 0,
    ) -> tuple[TvEpisodeFile, TrackedLibraryFileDTO, list[str], TransferMode, bool]:
        """Atomically import one video covering 1..N episodes with ref-counted retention (Q3)."""
        naming_opts = self._prefs_to_naming_options(prefs)
        media_info = await self._prober.probe(source_video)

        target_episodes.sort(key=lambda e: (e.season_number, e.episode_number))
        season_num = target_episodes[0].season_number
        ep_nums = [e.episode_number for e in target_episodes]
        abs_nums = [
            e.absolute_episode_number
            for e in target_episodes
            if e.absolute_episode_number is not None
        ]
        air_dt = _ensure_utc(target_episodes[0].air_date_utc)
        air_str = air_dt.date().isoformat() if air_dt else None

        series_dir = (
            Path(series.folder_path)
            if series.folder_path
            else root_folder_path
            / format_series_folder(
                series_title=series.title,
                series_year=series.year,
                tvdb_id=series.tvdb_id,
                tmdb_id=series.tmdb_id,
                options=naming_opts,
            )
        )
        dest_dir = (
            series_dir / format_season_folder(season_num, options=naming_opts)
            if series.season_folder
            else series_dir
        )
        filename = format_episode_filename(
            TvEpisodeNamingContext(
                series_title=series.title,
                series_year=series.year,
                series_type=cast(SeriesType, series.series_type),
                season_number=season_num,
                episode_numbers=ep_nums,
                episode_title=target_episodes[0].title,
                absolute_episode_numbers=abs_nums or None,
                air_date=air_str,
                quality_full=quality_title,
                video_codec=media_info.video_codec,
                audio_codec=media_info.audio_codec,
                dynamic_range=media_info.dynamic_range,
                release_group=release_group,
                tvdb_id=series.tvdb_id,
                tmdb_id=series.tmdb_id,
                extension=source_video.suffix.lower() or ".mkv",
            ),
            options=naming_opts,
        )
        dest_path = dest_dir / filename

        # Collect previously linked EpisodeFile IDs BEFORE re-pointing
        old_file_ids: set[str] = {
            ep.episode_file_id for ep in target_episodes if ep.episode_file_id is not None
        }
        is_upgrade = bool(old_file_ids)

        # Avoid overwriting an active shared file in-place when dest_path equals an old file
        if await asyncio.to_thread(dest_path.exists):
            old_paths: set[str] = set()
            for oid in old_file_ids:
                old_obj = await session.get(TvEpisodeFile, oid)
                if old_obj is not None:
                    old_paths.add(old_obj.absolute_path)
            if str(dest_path) in old_paths:
                # Write to unique stem first if same exact path, or replace if unshared
                dest_path = (
                    dest_dir / f"{dest_path.stem} [{uuid.uuid4().hex[:6]}]{dest_path.suffix}"
                )

        mode = await self._transfer_file(
            source_video, dest_path, protocol=protocol, use_hardlinks=use_hardlinks
        )

        # Optional companion external subtitles (FR-008)
        imported_sub_rels: list[str] = []
        if prefs.import_extra_subtitles:
            for sub_src, sub_suffix in find_companion_subtitles(
                source_video, allowed_extensions=prefs.extra_subtitle_extensions
            ):
                sub_dst = dest_dir / f"{dest_path.stem}{sub_suffix}"
                await self._transfer_file(
                    sub_src, sub_dst, protocol=protocol, use_hardlinks=use_hardlinks
                )
                try:
                    imported_sub_rels.append(str(sub_dst.relative_to(root_folder_path)))
                except ValueError:
                    imported_sub_rels.append(sub_dst.name)

        size_bytes = await asyncio.to_thread(
            lambda: dest_path.stat().st_size if dest_path.is_file() else 0
        )
        try:
            rel_path = str(dest_path.relative_to(root_folder_path))
        except ValueError:
            rel_path = str(dest_path.name)

        now = utcnow()
        tracked_lib = TrackedLibraryFile(
            media_type="tv",
            media_item_id=series.id,
            title=series.title,
            year=series.year,
            relative_path=rel_path,
            absolute_path=str(dest_path),
            size_bytes=size_bytes,
            quality_id=quality_id,
            release_title=release_title,
            release_group=release_group,
            edition=edition,
            transfer_mode=mode,
            source_download_id=download_id,
            imported_at=now,
            updated_at=now,
        )
        session.add(tracked_lib)
        await session.flush()

        ep_file = TvEpisodeFile(
            series_id=series.id,
            season_number=season_num,
            tracked_file_id=tracked_lib.file_id,
            relative_path=rel_path,
            absolute_path=str(dest_path),
            size_bytes=size_bytes,
            quality_id=quality_id,
            quality_title=quality_title,
            release_group=release_group,
            release_title=release_title,
            edition=edition,
            custom_format_score=custom_format_score,
            media_info_json=media_info.model_dump_json(),
            companion_subtitles_json=json.dumps(imported_sub_rels),
            imported_at=now,
            updated_at=now,
        )
        session.add(ep_file)
        await session.flush()

        # Re-point all covered episodes to the new EpisodeFile
        for ep in target_episodes:
            ep.episode_file_id = ep_file.id
            ep.updated_at = now
        await session.flush()

        # Reference-counted multi-episode retention (Clarification Q3, Principle VI):
        # ONLY recycle/delete an old EpisodeFile once ZERO episodes still reference it!
        recycled_paths: list[str] = []
        for old_id in old_file_ids:
            remaining_refs = (
                await session.execute(
                    select(func.count(TvEpisode.id)).where(TvEpisode.episode_file_id == old_id)
                )
            ).scalar_one()
            if int(remaining_refs or 0) == 0:
                old_row = await session.get(TvEpisodeFile, old_id)
                if old_row is not None:
                    rec_p = await self._recycle_or_remove_file(session, Path(old_row.absolute_path))
                    if rec_p:
                        recycled_paths.append(rec_p)
                    for sub_rel in _json_list(old_row.companion_subtitles_json):
                        sp = (
                            Path(sub_rel)
                            if os.path.isabs(sub_rel)
                            else Path(old_row.absolute_path).parent / Path(sub_rel).name
                        )
                        if await asyncio.to_thread(sp.is_file):
                            sub_rec = await self._recycle_or_remove_file(session, sp)
                            if sub_rec:
                                recycled_paths.append(sub_rec)
                    await session.delete(old_row)

        await self._import_service.record_history_event(
            session,
            media_type="tv",
            event_type="upgraded" if is_upgrade else "imported",
            release_title=release_title,
            media_item_id=series.id,
            quality_id=quality_id,
            indexer_id=indexer_id,
            download_client_id=client_instance_id,
            source_path=str(source_video),
            destination_path=str(dest_path),
            details={
                "download_id": download_id,
                "season_number": season_num,
                "episode_numbers": ep_nums,
                "episode_file_id": ep_file.id,
                "transfer_mode": mode,
                "companion_subtitles": imported_sub_rels,
                "recycled_paths": recycled_paths,
            },
        )
        tracked_dto = TrackedLibraryFileDTO(
            file_id=tracked_lib.file_id,
            media_type="tv",
            media_item_id=series.id,
            title=series.title,
            year=series.year,
            relative_path=rel_path,
            absolute_path=str(dest_path),
            quality_id=quality_id,
            custom_formats=[],
            release_group=release_group,
            edition=edition,
            release_title=release_title,
            size_bytes=size_bytes,
            transfer_mode=mode,
            source_download_id=download_id,
            extra_tokens={},
            imported_at=now,
            updated_at=now,
        )
        return ep_file, tracked_dto, recycled_paths, mode, is_upgrade

    async def import_completed_download(self, tracked: TrackedDownloadDTO) -> ImportResultDTO:
        """Per-episode atomic TV importer registered via `register_domain_importer('tv', ...)`."""
        local_raw = tracked.mapped_local_path or tracked.remote_output_path or ""
        if not local_raw.strip():
            msg = "Completed TV download has no local or mapped output path."
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        source_root = Path(local_raw)
        if not await asyncio.to_thread(source_root.exists):
            msg = f"Completed TV download path does not exist: {source_root}"
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        # Discover non-sample video files read-only
        raw_files: list[Path]
        if await asyncio.to_thread(source_root.is_file):
            raw_files = [source_root]
        else:
            raw_files = await asyncio.to_thread(
                lambda: sorted(p for p in source_root.rglob("*") if p.is_file())
            )

        def _file_size_sync(fp: Path) -> int:
            return fp.stat().st_size if fp.is_file() else 0

        video_files: list[Path] = []
        for p in raw_files:
            cls = self._strategy.classify_file(
                p,
                size_bytes=await asyncio.to_thread(_file_size_sync, p),
                allowed_extensions=tuple(TV_VIDEO_EXTENSIONS),
                ignore_samples=True,
            )
            if cls.kind == "media":
                video_files.append(p)

        if not video_files:
            msg = f"No eligible TV video files found in {source_root}"
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="manual_import_required", warning=msg
            )
            return ImportResultDTO(status="manual_import_required", warnings=[msg])

        release_parsed = self._parser.parse_release(tracked.release_title)
        is_pack_download = len(video_files) > 1 or bool(
            release_parsed.extra_tokens.get("is_season_pack")
        )

        async with self._db.session() as session:
            series: TvSeries | None = None
            if tracked.media_item_id:
                series = await session.get(TvSeries, tracked.media_item_id)
            if series is None:
                all_series = (await session.execute(select(TvSeries))).scalars().all()
                for cand_s in all_series:
                    ok_m, _ = self._parser.matches_target(
                        release_parsed, expected_title=cand_s.title, expected_year=cand_s.year
                    )
                    if ok_m:
                        series = cand_s
                        break
            if series is None:
                msg = (
                    f"Could not match completed download '{tracked.release_title}' "
                    "to any tracked TV series"
                )
                await self._import_service.set_download_blocked_status(
                    tracked.download_id, status="manual_import_required", warning=msg
                )
                return ImportResultDTO(status="manual_import_required", warnings=[msg])

            prefs = await self.get_preferences(session)
            imp_settings = await self._import_service.get_import_settings(session, "tv")
            _rf_id, rf_path_str = await self._resolve_root_folder(session, series.root_folder_id)
            rf_path = Path(rf_path_str)

            episodes = (
                (await session.execute(select(TvEpisode).where(TvEpisode.series_id == series.id)))
                .scalars()
                .all()
            )
            mappings = (
                (
                    await session.execute(
                        select(TvSceneMapping).where(TvSceneMapping.series_id == series.id)
                    )
                )
                .scalars()
                .all()
            )
            rules = self._scene_rules(mappings)

            imported_dtos: list[TrackedLibraryFileDTO] = []
            recycled_all: list[str] = []
            unmatched_files: list[str] = []
            skipped_unmonitored: list[str] = []

            for vpath in video_files:
                file_parsed = self._parser.parse_release(vpath.name)
                # Fall back to release_title quality/group/numbering if filename is generic
                use_parsed = file_parsed
                if (
                    file_parsed.extra_tokens.get("numbering_kind") == "unknown"
                    and len(video_files) == 1
                ):
                    use_parsed = release_parsed

                mapped_s, mapped_eps, mapped_abs = apply_scene_mappings(use_parsed, rules)
                # If file had no season number, inherit from parent folder or release pack
                if mapped_s is None and isinstance(
                    release_parsed.extra_tokens.get("season_number"), int
                ):
                    mapped_s = int(release_parsed.extra_tokens["season_number"])

                matched_eps = self._match_episodes_for_parsed(
                    series,
                    episodes,
                    use_parsed.extra_tokens,
                    mapped_season=mapped_s,
                    mapped_episodes=mapped_eps,
                    mapped_abs=mapped_abs,
                )
                if not matched_eps:
                    unmatched_files.append(str(vpath))
                    continue

                # Honor `import_unmonitored_in_season_pack` for season packs (Clarification Q2)
                if is_pack_download and not prefs.import_unmonitored_in_season_pack:
                    monitored_targets = [e for e in matched_eps if e.monitored]
                    if not monitored_targets:
                        skipped_unmonitored.append(vpath.name)
                        continue
                    matched_eps = monitored_targets

                # Prefer parsed quality from file, else release title
                qid = file_parsed.quality_id
                qtitle = file_parsed.quality_title
                if qid == "sdtv" and release_parsed.quality_id != "sdtv":
                    qid = release_parsed.quality_id
                    qtitle = release_parsed.quality_title
                rgroup = file_parsed.release_group or release_parsed.release_group
                edition = file_parsed.edition or release_parsed.edition

                _ep_file, tracked_dto, rec_paths, _mode, _is_upg = (
                    await self._import_single_episode_file(
                        session,
                        series=series,
                        target_episodes=matched_eps,
                        source_video=vpath,
                        release_title=tracked.release_title or vpath.name,
                        quality_id=qid,
                        quality_title=qtitle,
                        release_group=rgroup,
                        edition=edition,
                        protocol=tracked.protocol,
                        prefs=prefs,
                        use_hardlinks=imp_settings.use_hardlinks,
                        root_folder_path=rf_path,
                        download_id=tracked.download_id,
                        indexer_id=tracked.indexer_id,
                        client_instance_id=tracked.client_instance_id,
                    )
                )
                imported_dtos.append(tracked_dto)
                recycled_all.extend(rec_paths)
                await session.commit()

        # Clarification Q2: if any non-sample video files remain unmatched, keep download in Queue
        # as `manual_import_required` listing ONLY the remaining unmatched file(s)!
        if unmatched_files:
            warning = (
                f"Imported {len(imported_dtos)} episode file(s); "
                f"{len(unmatched_files)} unmatched video file(s) require Manual Import: "
                + ", ".join(unmatched_files)
            )
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="manual_import_required", warning=warning
            )
            return ImportResultDTO(
                status="manual_import_required",
                imported_files=imported_dtos,
                recycle_bin_paths=recycled_all,
                warnings=[warning],
            )

        await self._download_service.mark_imported(tracked.download_id)
        warnings_ok = (
            [f"Skipped {len(skipped_unmonitored)} unmonitored episode(s) in season pack"]
            if skipped_unmonitored
            else []
        )
        return ImportResultDTO(
            status="imported",
            imported_files=imported_dtos,
            recycle_bin_paths=recycled_all,
            warnings=warnings_ok,
        )

    async def manual_import(self, req: TvManualImportRequest) -> TvManualImportResponse:
        """Manually map and import unmatched TV video file(s) from a paused download or folder."""
        protocol: Literal["torrent", "usenet"] = "torrent"
        release_title = ""
        indexer_id: str | None = None
        client_id: str | None = None
        remaining_before: list[str] = []

        if req.tracked_download_id:
            async with self._db.session() as session:
                td = await session.get(TrackedDownload, req.tracked_download_id)
                if td is not None:
                    protocol = cast(Literal["torrent", "usenet"], td.protocol)
                    release_title = td.release_title
                    indexer_id = td.indexer_id
                    client_id = td.client_instance_id
                    # Extract remaining unmatched paths from warnings if present
                    for w in _json_list(td.warnings_json):
                        if "require Manual Import:" in w:
                            tail = w.split("require Manual Import:", 1)[1].strip()
                            remaining_before = [p.strip() for p in tail.split(",") if p.strip()]

        imported_files = 0
        imported_ep_ids: list[str] = []
        recycled_all: list[str] = []
        warnings: list[str] = []
        mapped_sources: set[str] = set()

        async with self._db.session() as session:
            prefs = await self.get_preferences(session)
            imp_settings = await self._import_service.get_import_settings(session, "tv")
            qdefs = {
                qd.quality_id: qd.title
                for qd in await self._decision_service.list_quality_definitions(session, "tv")
            }

            for item in req.mappings:
                src = Path(item.source_path)
                if not await asyncio.to_thread(src.is_file):
                    warnings.append(f"Source file not found: {item.source_path}")
                    continue
                series = await session.get(TvSeries, item.series_id)
                if series is None:
                    warnings.append(f"Series '{item.series_id}' not found")
                    continue
                target_eps = (
                    (
                        await session.execute(
                            select(TvEpisode).where(
                                TvEpisode.series_id == series.id,
                                TvEpisode.season_number == item.season_number,
                                TvEpisode.episode_number.in_(item.episode_numbers),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if not target_eps:
                    warnings.append(
                        f"No matching episodes for S{item.season_number:02d} {item.episode_numbers}"
                    )
                    continue

                parsed = self._parser.parse_release(src.name)
                qid = item.quality_id or parsed.quality_id
                qtitle = qdefs.get(qid, parsed.quality_title)
                _rf_id, rf_path_str = await self._resolve_root_folder(
                    session, series.root_folder_id
                )

                _ef, _tdto, rec_paths, _mode, _upg = await self._import_single_episode_file(
                    session,
                    series=series,
                    target_episodes=list(target_eps),
                    source_video=src,
                    release_title=release_title or src.name,
                    quality_id=qid,
                    quality_title=qtitle,
                    release_group=item.release_group or parsed.release_group,
                    edition=parsed.edition,
                    protocol=protocol,
                    prefs=prefs,
                    use_hardlinks=imp_settings.use_hardlinks,
                    root_folder_path=Path(rf_path_str),
                    download_id=req.tracked_download_id,
                    indexer_id=indexer_id,
                    client_instance_id=client_id,
                )
                imported_files += 1
                imported_ep_ids.extend(e.id for e in target_eps)
                recycled_all.extend(rec_paths)
                mapped_sources.add(str(src))
                await session.commit()

        remaining = [p for p in remaining_before if p not in mapped_sources]
        if req.tracked_download_id:
            if not remaining and imported_files > 0:
                await self._download_service.mark_imported(req.tracked_download_id)
            elif remaining:
                await self._import_service.set_download_blocked_status(
                    req.tracked_download_id,
                    status="manual_import_required",
                    warning=(
                        f"{len(remaining)} unmatched video file(s) require Manual Import: "
                        + ", ".join(remaining)
                    ),
                )

        return TvManualImportResponse(
            imported_files=imported_files,
            imported_episode_ids=imported_ep_ids,
            remaining_unmatched=remaining,
            recycle_bin_paths=recycled_all,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # US3: Calendar (.ics), Wanted, Bulk Edit & Bulk Delete
    # ------------------------------------------------------------------

    async def get_calendar(
        self,
        session: AsyncSession,
        *,
        start: date | None = None,
        end: date | None = None,
        include_unmonitored: bool = False,
        premieres_only: bool = False,
        finales_only: bool = False,
    ) -> list[TvCalendarEvent]:
        now = utcnow()
        start_dt = (
            datetime(start.year, start.month, start.day, tzinfo=UTC)
            if start is not None
            else now - timedelta(days=7)
        )
        end_dt = (
            datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=UTC)
            if end is not None
            else now + timedelta(days=30)
        )

        series_map = {s.id: s for s in (await session.execute(select(TvSeries))).scalars().all()}
        all_eps = (
            (
                await session.execute(
                    select(TvEpisode)
                    .where(TvEpisode.air_date_utc.is_not(None))
                    .order_by(TvEpisode.air_date_utc.asc())
                )
            )
            .scalars()
            .all()
        )

        # Precompute highest episode number per (series_id, season_number) for finale detection
        max_ep_by_season: dict[tuple[str, int], int] = {}
        for ep in all_eps:
            if ep.season_number <= 0:
                continue
            key = (ep.series_id, ep.season_number)
            if ep.episode_number > max_ep_by_season.get(key, 0):
                max_ep_by_season[key] = ep.episode_number

        # Active TV downloads for status indicator
        active_dl_series = {
            td.media_item_id
            for td in (
                await session.execute(
                    select(TrackedDownload).where(
                        TrackedDownload.media_type == "tv",
                        TrackedDownload.status.in_(
                            ["queued", "downloading", "paused", "importing"]
                        ),
                    )
                )
            )
            .scalars()
            .all()
            if td.media_item_id
        }

        events: list[TvCalendarEvent] = []
        for ep in all_eps:
            air = _ensure_utc(ep.air_date_utc)
            if air is None or air < start_dt or air > end_dt:
                continue
            series = series_map.get(ep.series_id)
            if series is None:
                continue
            if not include_unmonitored and (not series.monitored or not ep.monitored):
                continue

            is_premiere = ep.season_number > 0 and ep.episode_number == 1
            max_ep = max_ep_by_season.get((ep.series_id, ep.season_number), 0)
            is_finale = ep.season_number > 0 and max_ep > 1 and ep.episode_number == max_ep

            if premieres_only and not is_premiere:
                continue
            if finales_only and not is_finale:
                continue

            dl_ids = (
                {ep.id} if (ep.episode_file_id is None and series.id in active_dl_series) else set()
            )
            status = self._episode_status(ep, now_utc=now, downloading_episode_ids=dl_ids)
            events.append(
                TvCalendarEvent(
                    episode_id=ep.id,
                    series_id=series.id,
                    series_title=series.title,
                    series_type=cast(SeriesType, series.series_type),
                    network=series.network,
                    season_number=ep.season_number,
                    episode_number=ep.episode_number,
                    absolute_episode_number=ep.absolute_episode_number,
                    episode_code=f"S{ep.season_number:02d}E{ep.episode_number:02d}",
                    episode_title=ep.title,
                    air_date_utc=air,
                    runtime_minutes=ep.runtime_minutes or series.runtime_minutes,
                    monitored=ep.monitored,
                    has_file=ep.episode_file_id is not None,
                    is_premiere=is_premiere,
                    is_finale=is_finale,
                    status=status,
                )
            )
        return events

    async def get_calendar_ics(
        self,
        session: AsyncSession,
        *,
        past_days: int = 7,
        future_days: int = 30,
        include_unmonitored: bool = False,
        premieres_only: bool = False,
        finales_only: bool = False,
    ) -> str:
        today = utcnow().date()
        events = await self.get_calendar(
            session,
            start=today - timedelta(days=past_days),
            end=today + timedelta(days=future_days),
            include_unmonitored=include_unmonitored,
            premieres_only=premieres_only,
            finales_only=finales_only,
        )
        return serialize_tv_calendar_ics(events)

    async def list_wanted_missing(self, session: AsyncSession) -> list[WantedEpisodeItem]:
        now = utcnow()
        series_map = {
            s.id: s
            for s in (await session.execute(select(TvSeries).where(TvSeries.monitored.is_(True))))
            .scalars()
            .all()
        }
        eps = (
            (
                await session.execute(
                    select(TvEpisode)
                    .where(
                        TvEpisode.monitored.is_(True),
                        TvEpisode.episode_file_id.is_(None),
                    )
                    .order_by(TvEpisode.air_date_utc.desc())
                )
            )
            .scalars()
            .all()
        )

        out: list[WantedEpisodeItem] = []
        for ep in eps:
            series = series_map.get(ep.series_id)
            if series is None:
                continue
            air = _ensure_utc(ep.air_date_utc)
            if air is not None and air > now:
                continue
            out.append(
                WantedEpisodeItem(
                    episode_id=ep.id,
                    series_id=series.id,
                    series_title=series.title,
                    series_type=cast(SeriesType, series.series_type),
                    season_number=ep.season_number,
                    episode_number=ep.episode_number,
                    absolute_episode_number=ep.absolute_episode_number,
                    episode_title=ep.title,
                    air_date_utc=air,
                )
            )
        return out

    async def list_wanted_cutoff_unmet(self, session: AsyncSession) -> list[WantedEpisodeItem]:
        series_map = {
            s.id: s
            for s in (await session.execute(select(TvSeries).where(TvSeries.monitored.is_(True))))
            .scalars()
            .all()
        }
        qdefs = await self._decision_service.list_quality_definitions(session, "tv")
        ranks = {qd.quality_id: qd.rank for qd in qdefs}
        profiles = {
            p.profile_id: p
            for p in await self._decision_service.list_quality_profiles(session, "tv")
        }
        files_map = {
            f.id: f for f in (await session.execute(select(TvEpisodeFile))).scalars().all()
        }
        eps = (
            (
                await session.execute(
                    select(TvEpisode).where(
                        TvEpisode.monitored.is_(True),
                        TvEpisode.episode_file_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )

        out: list[WantedEpisodeItem] = []
        for ep in eps:
            series = series_map.get(ep.series_id)
            if series is None:
                continue
            ef = files_map.get(ep.episode_file_id or "")
            prof = profiles.get(series.quality_profile_id or "")
            if ef is None or prof is None or not prof.upgrade_allowed:
                continue
            if ranks.get(ef.quality_id, 0) < ranks.get(prof.cutoff_quality_id, 0):
                out.append(
                    WantedEpisodeItem(
                        episode_id=ep.id,
                        series_id=series.id,
                        series_title=series.title,
                        series_type=cast(SeriesType, series.series_type),
                        season_number=ep.season_number,
                        episode_number=ep.episode_number,
                        absolute_episode_number=ep.absolute_episode_number,
                        episode_title=ep.title,
                        air_date_utc=_ensure_utc(ep.air_date_utc),
                        current_quality_id=ef.quality_id,
                        current_quality_title=ef.quality_title,
                        cutoff_quality_id=prof.cutoff_quality_id,
                    )
                )
        return out

    async def wanted_batch_search(
        self,
        req: TvWantedBatchSearchRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TvWantedBatchSearchResponse:
        async with self._db.session() as session:
            items = (
                await self.list_wanted_missing(session)
                if req.kind == "missing"
                else await self.list_wanted_cutoff_unmet(session)
            )
        if req.episode_ids:
            wanted_set = set(req.episode_ids)
            items = [i for i in items if i.episode_id in wanted_set]
        items = items[: req.max_episodes]

        results: list[TvAutoSearchResult] = []
        grabbed = 0
        for item in items:
            res = await self.auto_search_series(
                item.series_id,
                season_number=item.season_number,
                episode_id=item.episode_id,
                transport=transport,
            )
            results.append(res)
            if res.grabbed:
                grabbed += 1
        return TvWantedBatchSearchResponse(
            kind=req.kind,
            searched=len(results),
            grabbed=grabbed,
            results=results,
        )

    async def bulk_edit_series(
        self, session: AsyncSession, req: SeriesBulkEditRequest
    ) -> SeriesBulkActionResponse:
        rows = (
            (await session.execute(select(TvSeries).where(TvSeries.id.in_(req.series_ids))))
            .scalars()
            .all()
        )
        prefs = await self.get_preferences(session)
        naming_opts = self._prefs_to_naming_options(prefs)

        target_rf: TvRootFolder | None = None
        if req.root_folder_id is not None:
            target_rf = await session.get(TvRootFolder, req.root_folder_id)
            if target_rf is None:
                raise TvNotFoundError("Target TV Root Folder not found")

        moved_total = 0
        now = utcnow()
        for series in rows:
            if req.monitored is not None:
                series.monitored = req.monitored
            if req.monitor_new_seasons is not None:
                series.monitor_new_seasons = req.monitor_new_seasons
            if req.series_type is not None:
                series.series_type = req.series_type
            if req.season_folder is not None:
                series.season_folder = req.season_folder
            if req.quality_profile_id is not None:
                series.quality_profile_id = req.quality_profile_id
            if req.tags is not None:
                existing_tags = set(_json_list(series.tags_json))
                incoming = {t.strip() for t in req.tags if t.strip()}
                if req.tags_mode == "add":
                    final_tags = existing_tags | incoming
                elif req.tags_mode == "remove":
                    final_tags = existing_tags - incoming
                else:
                    final_tags = incoming
                series.tags_json = json.dumps(sorted(final_tags))
            if target_rf is not None and target_rf.id != series.root_folder_id:
                old_folder = Path(series.folder_path) if series.folder_path else None
                new_folder = Path(target_rf.path) / format_series_folder(
                    series_title=series.title,
                    series_year=series.year,
                    tvdb_id=series.tvdb_id,
                    tmdb_id=series.tmdb_id,
                    options=naming_opts,
                )
                series.root_folder_id = target_rf.id
                series.folder_path = str(new_folder)
                if req.move_files:
                    moved_total += await self._move_series_files_to_folder(
                        session, series, old_folder, new_folder, Path(target_rf.path)
                    )
            series.updated_at = now

        await session.commit()
        return SeriesBulkActionResponse(
            affected=len(rows),
            series_ids=[r.id for r in rows],
            moved_files=moved_total,
        )

    async def bulk_delete_series(
        self, session: AsyncSession, req: SeriesBulkDeleteRequest
    ) -> SeriesBulkActionResponse:
        rows = (
            (await session.execute(select(TvSeries).where(TvSeries.id.in_(req.series_ids))))
            .scalars()
            .all()
        )
        deleted_files = 0
        ids: list[str] = []
        for series in rows:
            ids.append(series.id)
            if req.delete_files:
                files = (
                    (
                        await session.execute(
                            select(TvEpisodeFile).where(TvEpisodeFile.series_id == series.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                for ef in files:
                    p = Path(ef.absolute_path)
                    if await asyncio.to_thread(p.is_file):
                        await self._recycle_or_remove_file(session, p)
                        deleted_files += 1
            await session.delete(series)
        await session.commit()
        return SeriesBulkActionResponse(
            affected=len(ids),
            series_ids=ids,
            deleted_files=deleted_files,
        )

    # ------------------------------------------------------------------
    # US4: Two-Step Read-Only Library Import Scanner, Organize/Rename, Refresh & Disk Sync
    # ------------------------------------------------------------------

    async def scan_library_folder(
        self,
        req: TvLibraryScanRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TvLibraryScanResponse:
        """Step 1 (Read-Only): Scan a TV Root Folder without mutating disk or DB."""
        async with self._db.session() as session:
            rf_id: str | None = req.root_folder_id
            if req.path:
                req_path = req.path
                root_path = await asyncio.to_thread(lambda: Path(req_path).expanduser().resolve())
            else:
                rf_id, rf_path_str = await self._resolve_root_folder(session, req.root_folder_id)
                root_path = Path(rf_path_str)
            existing_series = (await session.execute(select(TvSeries))).scalars().all()

        existing_by_folder = {
            _norm_path_key(s.folder_path): s.id for s in existing_series if s.folder_path
        }
        existing_by_title = {s.title.lower(): s.id for s in existing_series}

        raw_folders = await self._scanner.scan_root_folder(root_path)
        items: list[TvScannedSeriesItem] = []
        warnings: list[str] = []

        for rf in raw_folders:
            existing_id = existing_by_folder.get(
                _norm_path_key(rf.folder_path)
            ) or existing_by_title.get(rf.inferred_title.lower())
            proposed: TvLookupItem | None = None
            confidence: Literal["high", "medium", "low"] = "low"
            try:
                hits = await self.lookup(rf.inferred_title, transport=transport)
                if hits:
                    # Prefer exact title or year match
                    best = hits[0]
                    for h in hits:
                        if h.title.lower() == rf.inferred_title.lower() and (
                            rf.inferred_year is None or h.year == rf.inferred_year
                        ):
                            best = h
                            confidence = "high"
                            break
                    else:
                        confidence = "medium"
                    proposed = best
                    if best.existing_series_id and not existing_id:
                        existing_id = best.existing_series_id
            except TvMetadataUnavailableError:
                if (
                    "Metadata providers unavailable during scan; manual titles proposed."
                    not in warnings
                ):
                    warnings.append(
                        "Metadata providers unavailable during scan; manual titles proposed."
                    )

            items.append(
                TvScannedSeriesItem(
                    folder_path=rf.folder_path,
                    inferred_title=rf.inferred_title,
                    inferred_year=rf.inferred_year,
                    inferred_series_type=rf.inferred_series_type,
                    confidence=confidence,
                    already_tracked=existing_id is not None,
                    existing_series_id=existing_id,
                    proposed_match=proposed,
                    episode_file_count=len(rf.episodes),
                    season_numbers_found=rf.season_numbers_found,
                    episodes=rf.episodes,
                    warnings=rf.warnings,
                )
            )

        return TvLibraryScanResponse(
            root_folder_path=str(root_path),
            root_folder_id=rf_id,
            total_folders=len(items),
            items=items,
            warnings=warnings,
        )

    async def commit_library_scan(
        self,
        req: TvLibraryCommitRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TvLibraryCommitResponse:
        """Step 2: Register selected scanned series & EpisodeFile links leaving disk UNTOUCHED."""
        imported_series = 0
        linked_files = 0
        series_ids: list[str] = []
        warnings: list[str] = []

        for item in req.items:
            folder = Path(item.folder_path)
            if not await asyncio.to_thread(folder.is_dir):
                warnings.append(f"Folder does not exist: {item.folder_path}")
                continue

            # Scan the folder's existing files read-only
            scanned_list = await self._scanner.scan_root_folder(folder.parent)
            scanned_folder = next(
                (
                    s
                    for s in scanned_list
                    if _norm_path_key(s.folder_path) == _norm_path_key(str(folder))
                ),
                None,
            )

            meta = (
                await self._fetch_series_metadata_with_failover(
                    tvdb_id=item.tvdb_id,
                    tmdb_id=item.tmdb_id,
                    imdb_id=item.imdb_id,
                    title_fallback=item.title
                    or (scanned_folder.inferred_title if scanned_folder else folder.name),
                    transport=transport,
                )
                or {}
            )

            tvdb_id = item.tvdb_id if item.tvdb_id is not None else meta.get("tvdb_id")
            tmdb_id = item.tmdb_id if item.tmdb_id is not None else meta.get("tmdb_id")
            imdb_id = (item.imdb_id or meta.get("imdb_id") or "").strip() or None
            title = (
                item.title
                or str(meta.get("title") or "")
                or (scanned_folder.inferred_title if scanned_folder else folder.name)
            ).strip()
            year = (
                item.year
                if item.year is not None
                else (
                    meta.get("year") or (scanned_folder.inferred_year if scanned_folder else None)
                )
            )

            poster_url = str(meta["poster_url"]) if meta.get("poster_url") else None
            poster_cache = await self._cache_artwork_url(poster_url, transport=transport)

            async with self._db.session() as session:
                dup = await self._find_duplicate_series(
                    session, tvdb_id=tvdb_id, tmdb_id=tmdb_id, imdb_id=imdb_id
                )
                if dup is not None:
                    warnings.append(f"Skipped already-tracked series '{dup.title}'")
                    continue

                rf_id, rf_path_str = await self._resolve_root_folder(session, req.root_folder_id)
                rf_path = Path(rf_path_str)
                qp_id = item.quality_profile_id
                if not qp_id:
                    profiles = await self._decision_service.list_quality_profiles(session, "tv")
                    default_p = next((p for p in profiles if p.is_default), None) or (
                        profiles[0] if profiles else None
                    )
                    qp_id = default_p.profile_id if default_p is not None else None

                now = utcnow()
                mon_new = item.monitor_new_seasons or default_monitor_new_seasons(
                    item.monitoring_policy
                )
                series = TvSeries(
                    tvdb_id=tvdb_id,
                    tmdb_id=tmdb_id,
                    imdb_id=imdb_id,
                    title=title,
                    sort_title=compute_sort_title(title),
                    alternate_titles_json=json.dumps(list(meta.get("alternate_titles") or [])),
                    year=year,
                    series_type=item.series_type,
                    status=str(meta.get("status") or "continuing"),
                    network=str(meta.get("network") or ""),
                    runtime_minutes=(
                        int(meta["runtime_minutes"])
                        if isinstance(meta.get("runtime_minutes"), int)
                        else 45
                    ),
                    overview=str(meta.get("overview") or ""),
                    genres_json=json.dumps(list(meta.get("genres") or [])),
                    poster_url=poster_url,
                    poster_cache_path=poster_cache,
                    monitored=item.monitoring_policy != "none",
                    monitor_new_seasons=mon_new,
                    season_folder=item.season_folder,
                    quality_profile_id=qp_id,
                    root_folder_id=rf_id,
                    folder_path=str(folder),
                    tags_json=json.dumps(sorted({t.strip() for t in item.tags if t.strip()})),
                    added_at=now,
                    refreshed_at=now if meta else None,
                    updated_at=now,
                )
                session.add(series)
                await session.flush()

                # Build Seasons & Episodes from metadata OR synthesized from scanned files
                seasons_by_num: dict[int, TvSeason] = {}
                eps_by_key: dict[tuple[int, int], TvEpisode] = {}
                eps_by_abs: dict[int, TvEpisode] = {}

                for s_data in meta.get("seasons") or []:
                    s_num = int(s_data.get("season_number", 0))
                    s_row = TvSeason(
                        series_id=series.id,
                        season_number=s_num,
                        title=str(
                            s_data.get("title") or ("Specials" if s_num == 0 else f"Season {s_num}")
                        ),
                        overview=str(s_data.get("overview") or ""),
                        monitored=False,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(s_row)
                    await session.flush()
                    seasons_by_num[s_num] = s_row
                    for e_data in s_data.get("episodes") or []:
                        ep_num = int(e_data.get("episode_number", 0))
                        if ep_num <= 0:
                            continue
                        abs_n = (
                            int(e_data["absolute_episode_number"])
                            if isinstance(e_data.get("absolute_episode_number"), int)
                            else None
                        )
                        ep_row = TvEpisode(
                            series_id=series.id,
                            season_id=s_row.id,
                            season_number=s_num,
                            episode_number=ep_num,
                            absolute_episode_number=abs_n,
                            title=str(e_data.get("title") or "TBA"),
                            overview=str(e_data.get("overview") or ""),
                            air_date_utc=_parse_iso_dt(e_data.get("air_date_utc")),
                            runtime_minutes=(
                                int(e_data["runtime_minutes"])
                                if isinstance(e_data.get("runtime_minutes"), int)
                                else series.runtime_minutes
                            ),
                            monitored=False,
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(ep_row)
                        await session.flush()
                        eps_by_key[(s_num, ep_num)] = ep_row
                        if abs_n is not None:
                            eps_by_abs[abs_n] = ep_row

                # Link existing video files in-place (ZERO disk writes/renames!)
                for sc_ep in scanned_folder.episodes if scanned_folder else []:
                    matched_eps: list[TvEpisode] = []
                    if item.series_type == "anime" and sc_ep.absolute_episode_numbers:
                        matched_eps = [
                            eps_by_abs[a] for a in sc_ep.absolute_episode_numbers if a in eps_by_abs
                        ]
                    if (
                        not matched_eps
                        and sc_ep.season_number is not None
                        and sc_ep.episode_numbers
                    ):
                        s_num = sc_ep.season_number
                        if s_num not in seasons_by_num:
                            s_row = TvSeason(
                                series_id=series.id,
                                season_number=s_num,
                                title="Specials" if s_num == 0 else f"Season {s_num}",
                                monitored=False,
                                created_at=now,
                                updated_at=now,
                            )
                            session.add(s_row)
                            await session.flush()
                            seasons_by_num[s_num] = s_row
                        for en in sc_ep.episode_numbers:
                            existing_ep = eps_by_key.get((s_num, en))
                            if existing_ep is None:
                                existing_ep = TvEpisode(
                                    series_id=series.id,
                                    season_id=seasons_by_num[s_num].id,
                                    season_number=s_num,
                                    episode_number=en,
                                    title=f"Episode {en}",
                                    monitored=False,
                                    created_at=now,
                                    updated_at=now,
                                )
                                session.add(existing_ep)
                                await session.flush()
                                eps_by_key[(s_num, en)] = existing_ep
                            matched_eps.append(existing_ep)
                    elif not matched_eps and sc_ep.absolute_episode_numbers:
                        # Synthesize Season 1 episodes for anime with no metadata provider
                        s_num = sc_ep.season_number if sc_ep.season_number is not None else 1
                        if s_num not in seasons_by_num:
                            s_row = TvSeason(
                                series_id=series.id,
                                season_number=s_num,
                                title=f"Season {s_num}",
                                monitored=False,
                                created_at=now,
                                updated_at=now,
                            )
                            session.add(s_row)
                            await session.flush()
                            seasons_by_num[s_num] = s_row
                        for an in sc_ep.absolute_episode_numbers:
                            existing_abs_ep = eps_by_key.get((s_num, an))
                            if existing_abs_ep is None:
                                existing_abs_ep = TvEpisode(
                                    series_id=series.id,
                                    season_id=seasons_by_num[s_num].id,
                                    season_number=s_num,
                                    episode_number=an,
                                    absolute_episode_number=an,
                                    title=f"Episode {an}",
                                    monitored=False,
                                    created_at=now,
                                    updated_at=now,
                                )
                                session.add(existing_abs_ep)
                                await session.flush()
                                eps_by_key[(s_num, an)] = existing_abs_ep
                                eps_by_abs[an] = existing_abs_ep
                            matched_eps.append(existing_abs_ep)

                    if not matched_eps:
                        continue

                    vpath = Path(sc_ep.file_path)
                    try:
                        rel_p = str(vpath.relative_to(rf_path))
                    except ValueError:
                        rel_p = vpath.name

                    ef = TvEpisodeFile(
                        series_id=series.id,
                        season_number=matched_eps[0].season_number,
                        relative_path=rel_p,
                        absolute_path=str(vpath),
                        size_bytes=sc_ep.size_bytes,
                        quality_id=sc_ep.quality_id,
                        quality_title=sc_ep.quality_title,
                        release_title=vpath.name,
                        media_info_json=sc_ep.media_info.model_dump_json(),
                        imported_at=now,
                        updated_at=now,
                    )
                    session.add(ef)
                    await session.flush()
                    for ep_row in matched_eps:
                        ep_row.episode_file_id = ef.id
                    linked_files += 1

                # Apply requested Monitoring Policy now that `has_file` is accurately known
                all_s_eps = list(eps_by_key.values())
                candidates = [
                    EpisodeMonitorCandidate(
                        season_number=e.season_number,
                        episode_number=e.episode_number,
                        air_date_utc=_ensure_utc(e.air_date_utc),
                        has_file=e.episode_file_id is not None,
                    )
                    for e in all_s_eps
                ]
                s_mon, e_mon = compute_initial_monitoring(
                    candidates, policy=item.monitoring_policy, now_utc=now
                )
                for sn, s_row in seasons_by_num.items():
                    s_row.monitored = s_mon.get(sn, False)
                for ep_row in all_s_eps:
                    ep_row.monitored = e_mon.get(
                        (ep_row.season_number, ep_row.episode_number), False
                    )

                await session.commit()
                imported_series += 1
                series_ids.append(series.id)

        return TvLibraryCommitResponse(
            imported_series=imported_series,
            linked_episode_files=linked_files,
            series_ids=series_ids,
            warnings=warnings,
        )

    async def rename_preview(
        self,
        session: AsyncSession,
        series_id: str,
        *,
        season_number: int | None = None,
    ) -> list[TvRenamePreviewItem]:
        series = await session.get(TvSeries, series_id)
        if series is None:
            raise TvNotFoundError(f"TV Series '{series_id}' not found")
        prefs = await self.get_preferences(session)
        naming_opts = self._prefs_to_naming_options(prefs)
        _rf_id, rf_path_str = await self._resolve_root_folder(session, series.root_folder_id)

        series_dir = (
            Path(series.folder_path)
            if series.folder_path
            else Path(rf_path_str)
            / format_series_folder(
                series_title=series.title,
                series_year=series.year,
                tvdb_id=series.tvdb_id,
                tmdb_id=series.tmdb_id,
                options=naming_opts,
            )
        )

        stmt = select(TvEpisodeFile).where(TvEpisodeFile.series_id == series_id)
        if season_number is not None:
            stmt = stmt.where(TvEpisodeFile.season_number == season_number)
        files = (await session.execute(stmt)).scalars().all()
        episodes = (
            (await session.execute(select(TvEpisode).where(TvEpisode.series_id == series_id)))
            .scalars()
            .all()
        )

        eps_by_file: dict[str, list[TvEpisode]] = {}
        for ep in episodes:
            if ep.episode_file_id:
                eps_by_file.setdefault(ep.episode_file_id, []).append(ep)

        items: list[TvRenamePreviewItem] = []
        for ef in files:
            linked = sorted(
                eps_by_file.get(ef.id, []),
                key=lambda e: (e.season_number, e.episode_number),
            )
            if not linked:
                continue
            media_info = _parse_media_info(ef.media_info_json)
            s_num = linked[0].season_number
            ep_nums = [e.episode_number for e in linked]
            abs_nums = [
                e.absolute_episode_number for e in linked if e.absolute_episode_number is not None
            ]
            air_dt = _ensure_utc(linked[0].air_date_utc)
            air_str = air_dt.date().isoformat() if air_dt else None
            ext = Path(ef.absolute_path).suffix.lower() or ".mkv"

            dest_dir = (
                series_dir / format_season_folder(s_num, options=naming_opts)
                if series.season_folder
                else series_dir
            )
            new_name = format_episode_filename(
                TvEpisodeNamingContext(
                    series_title=series.title,
                    series_year=series.year,
                    series_type=cast(SeriesType, series.series_type),
                    season_number=s_num,
                    episode_numbers=ep_nums,
                    episode_title=linked[0].title,
                    absolute_episode_numbers=abs_nums or None,
                    air_date=air_str,
                    quality_full=ef.quality_title,
                    video_codec=media_info.video_codec,
                    audio_codec=media_info.audio_codec,
                    dynamic_range=media_info.dynamic_range,
                    release_group=ef.release_group,
                    tvdb_id=series.tvdb_id,
                    tmdb_id=series.tmdb_id,
                    extension=ext,
                ),
                options=naming_opts,
            )
            new_path = str(dest_dir / new_name)
            items.append(
                TvRenamePreviewItem(
                    episode_file_id=ef.id,
                    season_number=s_num,
                    episode_numbers=ep_nums,
                    existing_path=ef.absolute_path,
                    new_path=new_path,
                    changed=_norm_path_key(ef.absolute_path) != _norm_path_key(new_path),
                )
            )
        return items

    async def rename_apply(
        self,
        session: AsyncSession,
        series_id: str,
        *,
        season_number: int | None = None,
    ) -> TvRenameApplyResponse:
        preview = await self.rename_preview(session, series_id, season_number=season_number)
        series = await session.get(TvSeries, series_id)
        if series is None:
            raise TvNotFoundError(f"TV Series '{series_id}' not found")
        _rf_id, rf_path_str = await self._resolve_root_folder(session, series.root_folder_id)
        rf_path = Path(rf_path_str)

        renamed = 0
        skipped = 0
        warnings: list[str] = []
        for item in preview:
            if not item.changed:
                skipped += 1
                continue
            src = Path(item.existing_path)
            dst = Path(item.new_path)
            if not await asyncio.to_thread(src.is_file):
                warnings.append(f"Missing source file: {src}")
                skipped += 1
                continue
            await asyncio.to_thread(dst.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.move, str(src), str(dst))
            ef = await session.get(TvEpisodeFile, item.episode_file_id)
            if ef is not None:
                ef.absolute_path = str(dst)
                try:
                    ef.relative_path = str(dst.relative_to(rf_path))
                except ValueError:
                    ef.relative_path = dst.name
                ef.updated_at = utcnow()
            await self._import_service.record_history_event(
                session,
                media_type="tv",
                event_type="renamed",
                release_title=dst.name,
                media_item_id=series_id,
                source_path=str(src),
                destination_path=str(dst),
                details={
                    "episode_file_id": item.episode_file_id,
                    "season_number": item.season_number,
                },
            )
            renamed += 1

        await session.commit()
        return TvRenameApplyResponse(
            series_id=series_id,
            renamed=renamed,
            skipped=skipped,
            items=preview,
            warnings=warnings,
        )

    async def run_metadata_refresh(
        self, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> int:
        """Periodic `tv.metadata_refresh` job refreshing continuing/upcoming series."""
        async with self._db.session() as session:
            series_ids = [
                row[0]
                for row in (
                    await session.execute(select(TvSeries.id).where(TvSeries.status != "ended"))
                ).all()
            ]
        refreshed = 0
        for sid in series_ids:
            try:
                await self.refresh_series(sid, transport=transport)
                refreshed += 1
            except Exception as exc:
                logger.warning("tv_scheduled_refresh_failed", series_id=sid, error=str(exc))
        return refreshed

    async def run_disk_sync(self) -> dict[str, int]:
        """Periodic `tv.disk_sync` verifying tracked `TvEpisodeFile` paths read-only (`FR-012`)."""
        removed_files = 0
        unmonitored_episodes = 0
        async with self._db.session() as session:
            prefs = await self.get_preferences(session)
            files = (await session.execute(select(TvEpisodeFile))).scalars().all()
            for ef in files:
                exists = await asyncio.to_thread(Path(ef.absolute_path).is_file)
                if exists:
                    continue
                linked_eps = (
                    (
                        await session.execute(
                            select(TvEpisode).where(TvEpisode.episode_file_id == ef.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                for ep in linked_eps:
                    ep.episode_file_id = None
                    if prefs.unmonitor_deleted_episodes and ep.monitored:
                        ep.monitored = False
                        unmonitored_episodes += 1
                    ep.updated_at = utcnow()
                await self._import_service.record_history_event(
                    session,
                    media_type="tv",
                    event_type="deleted",
                    release_title=ef.release_title or Path(ef.absolute_path).name,
                    media_item_id=ef.series_id,
                    quality_id=ef.quality_id,
                    source_path=ef.absolute_path,
                    details={
                        "reason": "file_missing_on_disk",
                        "unmonitored_deleted_episodes": prefs.unmonitor_deleted_episodes,
                    },
                )
                await session.delete(ef)
                removed_files += 1
            await session.commit()
        return {
            "removed_episode_files": removed_files,
            "unmonitored_episodes": unmonitored_episodes,
        }
