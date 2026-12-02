"""Movies domain orchestration service (`006-media-movies`).

Coordinates Library CRUD, Root Folders, Preferences, Exclusions, TMDB Metadata & Artwork
Caching, Collections, Library Import Scanning, Automatic/RSS/Interactive/Wanted Search,
Grab Delegation, Safe File Import hooks, Organize/Rename, Calendar, and Bulk Management.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import TrackedLibraryFile
from media_harvester.core.decisions.models import (
    DecisionContext,
    ParsedReleaseInfo,
    QualityProfileDTO,
)
from media_harvester.core.decisions.service import DecisionProfileService
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.events import EventBus
from media_harvester.core.importing.naming import NamingTemplateEngine
from media_harvester.core.importing.service import (
    CompanionFileSpec,
    DomainImportContext,
    ImportPipelineService,
    PostImportPayload,
    PostRenamePayload,
)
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
from media_harvester.core.settings.service import ScopedSettingService, ScopedSettingUpsertDTO
from media_harvester.media.movies.availability import (
    compute_cutoff_unmet,
    compute_movie_availability,
    compute_movie_status,
)
from media_harvester.media.movies.calendar import build_calendar_events, render_icalendar
from media_harvester.media.movies.db_models import (
    Movie,
    MovieCollection,
    MovieFile,
    MovieImportExclusion,
    MoviesRootFolder,
)
from media_harvester.media.movies.mediainfo import VideoMediaInfoProber
from media_harvester.media.movies.parser import MoviesMediaParser
from media_harvester.media.movies.scanner import MoviesLibraryScanner
from media_harvester.media.movies.schemas import (
    CollectionAddMissingResponse,
    LibraryImportCommitRequest,
    LibraryImportCommitResponse,
    LibraryImportScanResponse,
    MinimumAvailability,
    MovieAutoSearchResult,
    MovieBulkActionResponse,
    MovieBulkDeleteRequest,
    MovieBulkEditRequest,
    MovieCalendarEvent,
    MovieCollectionPart,
    MovieCollectionResponse,
    MovieCollectionUpdateRequest,
    MovieCreateRequest,
    MovieDetail,
    MovieFileResponse,
    MovieGrabRequest,
    MovieImportExclusionResponse,
    MovieInteractiveSearchResponse,
    MovieLookupItem,
    MovieRenameApplyResponse,
    MovieRenamePreviewItem,
    MoviesPreferencesResponse,
    MoviesPreferencesUpdateRequest,
    MoviesRootFolderResponse,
    MovieStatus,
    MovieSummary,
    MovieUpdateRequest,
    VideoMediaInfo,
    WantedBatchSearchRequest,
    WantedBatchSearchResponse,
)
from media_harvester.media.movies.strategy import (
    MoviesImportStrategy,
    find_companion_subtitles,
)
from media_harvester.media.movies.tmdb import (
    MoviesArtworkCache,
    TmdbConfig,
    TmdbMetadataProviderPlugin,
    get_cached_metadata,
    put_cached_metadata,
)

logger = structlog.get_logger(__name__)

_PREF_RELEASE_DELAY = "availability.release_delay_days"
_PREF_IMPORT_SUBS = "subtitles.import_extra_files"
_PREF_SUB_EXTS = "subtitles.extra_extensions"
_PREF_DL_CATEGORY = "download_client.category"
_PREF_IDX_CATS = "indexers.default_categories"

_LEADING_ARTICLE_RE = re.compile(r"^(?:the|an|a)\s+", re.IGNORECASE)


class MovieAlreadyExistsError(ValueError):
    """Raised when attempting to add a TMDB movie that is already tracked."""


class MovieNotFoundError(KeyError):
    """Raised when a movie, collection, or root folder ID is not found."""


class RootFolderInUseError(ValueError):
    """Raised when attempting to delete a root folder still referenced by movies/collections."""


class MetadataProviderUnavailableError(RuntimeError):
    """Raised when TMDB is not configured or unreachable."""


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _make_sort_title(title: str) -> str:
    stripped = _LEADING_ARTICLE_RE.sub("", title.strip())
    return (stripped or title.strip()).lower()


def _parse_date_opt(raw: Any) -> date | None:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return date.fromisoformat(raw.strip()[:10])
        except ValueError:
            return None
    return None


def _normalize_tags(tags: Sequence[str]) -> list[str]:
    seen: list[str] = []
    for t in tags:
        clean = t.strip().lower()
        if clean and clean not in seen:
            seen.append(clean)
    return seen


def _stat_root_folder_sync(path_str: str) -> tuple[bool, int | None, int | None]:
    p = Path(path_str)
    if not p.exists() or not p.is_dir():
        return False, None, None
    try:
        usage = shutil.disk_usage(p)
        return True, int(usage.free), int(usage.total)
    except OSError:
        return False, None, None


class MoviesService:
    """Primary domain service for the Movies Media Module (`006-media-movies`)."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        settings_service: ScopedSettingService,
        plugin_service: PluginInstanceService,
        plugin_guard: PluginExecutionGuard,
        indexer_service: IndexerOrchestrationService,
        download_service: DownloadOrchestrationService,
        decision_service: DecisionProfileService,
        import_service: ImportPipelineService,
        event_bus: EventBus,
        parser: MoviesMediaParser | None = None,
        strategy: MoviesImportStrategy | None = None,
        prober: VideoMediaInfoProber | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._settings_service = settings_service
        self._plugin_service = plugin_service
        self._plugin_guard = plugin_guard
        self._indexer_service = indexer_service
        self._download_service = download_service
        self._decision_service = decision_service
        self._import_service = import_service
        self._event_bus = event_bus
        self.parser = parser or MoviesMediaParser()
        self.strategy = strategy or MoviesImportStrategy()
        self.prober = prober or VideoMediaInfoProber(concurrency=config.import_io_concurrency)
        self.artwork_cache = MoviesArtworkCache(config.data_dir)
        self._scanner = MoviesLibraryScanner(
            parser=self.parser,
            strategy=self.strategy,
            prober=self.prober,
        )

    # --- Preferences ---

    async def get_preferences(self, session: AsyncSession) -> MoviesPreferencesResponse:
        rows = await self._settings_service.list_scope(session, "media:movies")
        by_key = {r.key: r.value for r in rows}
        defaults = MoviesPreferencesResponse()
        delay = defaults.release_delay_days
        if isinstance(by_key.get(_PREF_RELEASE_DELAY), int):
            delay = int(by_key[_PREF_RELEASE_DELAY])
        imp_subs = (
            bool(by_key[_PREF_IMPORT_SUBS])
            if isinstance(by_key.get(_PREF_IMPORT_SUBS), bool)
            else defaults.import_extra_subtitles
        )
        sub_exts = (
            [str(x) for x in by_key[_PREF_SUB_EXTS]]
            if isinstance(by_key.get(_PREF_SUB_EXTS), list)
            else list(defaults.extra_subtitle_extensions)
        )
        dl_cat = (
            str(by_key[_PREF_DL_CATEGORY]).strip()
            if isinstance(by_key.get(_PREF_DL_CATEGORY), str)
            and str(by_key[_PREF_DL_CATEGORY]).strip()
            else defaults.download_client_category
        )
        idx_cats = (
            [str(x) for x in by_key[_PREF_IDX_CATS]]
            if isinstance(by_key.get(_PREF_IDX_CATS), list)
            else list(defaults.default_indexer_categories)
        )
        return MoviesPreferencesResponse(
            release_delay_days=max(0, min(365, delay)),
            import_extra_subtitles=imp_subs,
            extra_subtitle_extensions=sub_exts,
            download_client_category=dl_cat,
            default_indexer_categories=idx_cats,
        )

    async def update_preferences(
        self,
        session: AsyncSession,
        req: MoviesPreferencesUpdateRequest,
    ) -> MoviesPreferencesResponse:
        updates: list[ScopedSettingUpsertDTO] = []
        if req.release_delay_days is not None:
            updates.append(
                ScopedSettingUpsertDTO(key=_PREF_RELEASE_DELAY, value=req.release_delay_days)
            )
        if req.import_extra_subtitles is not None:
            updates.append(
                ScopedSettingUpsertDTO(key=_PREF_IMPORT_SUBS, value=req.import_extra_subtitles)
            )
        if req.extra_subtitle_extensions is not None:
            norm_exts = [
                e.strip().lower() if e.strip().startswith(".") else f".{e.strip().lower()}"
                for e in req.extra_subtitle_extensions
                if e.strip()
            ]
            updates.append(ScopedSettingUpsertDTO(key=_PREF_SUB_EXTS, value=norm_exts))
        if req.download_client_category is not None and req.download_client_category.strip():
            updates.append(
                ScopedSettingUpsertDTO(
                    key=_PREF_DL_CATEGORY, value=req.download_client_category.strip()
                )
            )
        if req.default_indexer_categories is not None:
            updates.append(
                ScopedSettingUpsertDTO(
                    key=_PREF_IDX_CATS,
                    value=[c.strip() for c in req.default_indexer_categories if c.strip()],
                )
            )
        if updates:
            await self._settings_service.upsert_scope(session, "media:movies", updates)
        return await self.get_preferences(session)

    # --- Movies Root Folders (Clarification Q1) ---

    async def _ensure_fallback_root_folder(self, session: AsyncSession) -> list[MoviesRootFolder]:
        rows = list(
            (
                await session.execute(
                    select(MoviesRootFolder).order_by(
                        MoviesRootFolder.is_default.desc(), MoviesRootFolder.path.asc()
                    )
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            imp_settings = await self._import_service.get_import_settings(session, "movies")
            if imp_settings.root_folder.strip():
                now = utcnow()
                rf = MoviesRootFolder(
                    path=str(Path(imp_settings.root_folder.strip())),
                    label="Default Movies Root",
                    is_default=True,
                    created_at=now,
                    updated_at=now,
                )
                session.add(rf)
                await session.commit()
                rows = [rf]
        return rows

    async def list_root_folders(self, session: AsyncSession) -> list[MoviesRootFolderResponse]:
        rows = await self._ensure_fallback_root_folder(session)
        counts_raw = (
            await session.execute(
                select(Movie.root_folder_id, func.count(Movie.movie_id)).group_by(
                    Movie.root_folder_id
                )
            )
        ).all()
        counts = {str(rid): int(cnt) for rid, cnt in counts_raw if rid is not None}

        out: list[MoviesRootFolderResponse] = []
        for row in rows:
            accessible, free_b, total_b = await asyncio.to_thread(_stat_root_folder_sync, row.path)
            out.append(
                MoviesRootFolderResponse(
                    root_folder_id=row.root_folder_id,
                    path=row.path,
                    label=row.label,
                    is_default=row.is_default,
                    accessible=accessible,
                    free_space_bytes=free_b,
                    total_space_bytes=total_b,
                    movie_count=counts.get(row.root_folder_id, 0),
                )
            )
        return out

    async def create_root_folder(
        self,
        session: AsyncSession,
        *,
        path: str,
        label: str = "",
        is_default: bool = False,
    ) -> MoviesRootFolderResponse:
        clean_path = str(Path(path.strip()))
        existing = (
            await session.execute(
                select(MoviesRootFolder).where(MoviesRootFolder.path == clean_path)
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ValueError(f"Movies root folder '{clean_path}' already exists.")

        all_existing = list((await session.execute(select(MoviesRootFolder))).scalars().all())
        make_default = is_default or len(all_existing) == 0
        if make_default:
            for other in all_existing:
                other.is_default = False

        now = utcnow()
        row = MoviesRootFolder(
            path=clean_path,
            label=label.strip(),
            is_default=make_default,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()

        # Keep Feature 005 ImportSettings.root_folder synchronized for default root compatibility
        imp_settings = await self._import_service.get_import_settings(session, "movies")
        if make_default or not imp_settings.root_folder.strip():
            await self._import_service.update_import_settings(
                session,
                "movies",
                root_folder=clean_path,
                use_hardlinks=imp_settings.use_hardlinks,
                min_free_space_mb=imp_settings.min_free_space_mb,
                recycle_bin_path=imp_settings.recycle_bin_path,
                recycle_bin_cleanup_days=imp_settings.recycle_bin_cleanup_days,
                file_permissions=imp_settings.file_permissions,
                folder_permissions=imp_settings.folder_permissions,
                allowed_extensions=imp_settings.allowed_extensions,
                ignore_samples=imp_settings.ignore_samples,
            )

        accessible, free_b, total_b = await asyncio.to_thread(_stat_root_folder_sync, row.path)
        return MoviesRootFolderResponse(
            root_folder_id=row.root_folder_id,
            path=row.path,
            label=row.label,
            is_default=row.is_default,
            accessible=accessible,
            free_space_bytes=free_b,
            total_space_bytes=total_b,
            movie_count=0,
        )

    async def delete_root_folder(self, session: AsyncSession, root_folder_id: str) -> None:
        row = await session.get(MoviesRootFolder, root_folder_id)
        if row is None:
            raise MovieNotFoundError(f"Root folder '{root_folder_id}' not found.")
        movie_ref = (
            await session.execute(
                select(Movie.movie_id).where(Movie.root_folder_id == root_folder_id).limit(1)
            )
        ).scalar_one_or_none()
        col_ref = (
            await session.execute(
                select(MovieCollection.collection_id)
                .where(
                    MovieCollection.root_folder_id == root_folder_id,
                    MovieCollection.monitored.is_(True),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if movie_ref is not None or col_ref is not None:
            raise RootFolderInUseError(
                "Root folder is still assigned to existing movies or monitored collections."
            )
        await session.delete(row)
        await session.commit()

    # --- TMDB Resolution & Cached Fetch ---

    async def _resolve_tmdb_plugin(
        self,
        session: AsyncSession,
    ) -> tuple[str, TmdbMetadataProviderPlugin, TmdbConfig]:
        resolved = await self._plugin_service.resolve_instances(
            session,
            category="metadata",
            media_type="movies",
            include_open_circuits=False,
        )
        for item in resolved:
            if item.dto.plugin_id == "core.metadata.tmdb" and isinstance(
                item.plugin_cls(), TmdbMetadataProviderPlugin
            ):
                return (
                    item.dto.instance_id,
                    cast(TmdbMetadataProviderPlugin, item.plugin_cls()),
                    cast(TmdbConfig, item.validated_config),
                )
        raise MetadataProviderUnavailableError(
            "No enabled TMDB Metadata Provider configured in Movies Settings."
        )

    async def _fetch_tmdb_movie(
        self,
        session: AsyncSession,
        tmdb_id: int,
        *,
        force_refresh: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> tuple[dict[str, Any], TmdbConfig | None]:
        try:
            instance_id, plugin, cfg = await self._resolve_tmdb_plugin(session)
        except MetadataProviderUnavailableError:
            raise

        cache_key = f"movie:{tmdb_id}:{cfg.language}:{cfg.region}"
        if not force_refresh:
            cached = await get_cached_metadata(session, cache_key)
            if cached is not None:
                return cached, cfg

        async def _op(ctx: PluginContext) -> dict[str, Any] | None:
            return await plugin.get_by_id(cfg, ctx, str(tmdb_id), "movies")

        async with httpx.AsyncClient(
            timeout=self._config.plugin_default_timeout_seconds,
            transport=transport,
        ) as client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id=plugin.metadata.plugin_id,
                http_client=client,
                logger=logger,
            )
            data = await self._plugin_guard.execute(
                instance_id=instance_id,
                operation=lambda: _op(ctx),
                media_type="movies",
            )
        if data is None:
            raise MovieNotFoundError(f"TMDB movie {tmdb_id} not found.")
        await put_cached_metadata(session, cache_key, data, ttl_hours=cfg.cache_ttl_hours)
        await session.commit()
        return data, cfg

    async def _fetch_tmdb_collection(
        self,
        session: AsyncSession,
        tmdb_collection_id: int,
        *,
        force_refresh: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> dict[str, Any] | None:
        instance_id, plugin, cfg = await self._resolve_tmdb_plugin(session)
        cache_key = f"collection:{tmdb_collection_id}:{cfg.language}"
        if not force_refresh:
            cached = await get_cached_metadata(session, cache_key)
            if cached is not None:
                return cached

        async with httpx.AsyncClient(
            timeout=self._config.plugin_default_timeout_seconds,
            transport=transport,
        ) as client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id=plugin.metadata.plugin_id,
                http_client=client,
                logger=logger,
            )
            data = await self._plugin_guard.execute(
                instance_id=instance_id,
                operation=lambda: plugin.get_collection(cfg, ctx, tmdb_collection_id),
                media_type="movies",
            )
        if data is not None:
            await put_cached_metadata(session, cache_key, data, ttl_hours=cfg.cache_ttl_hours)
            await session.commit()
        return data

    async def lookup_movies(
        self,
        session: AsyncSession,
        query: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[MovieLookupItem]:
        instance_id, plugin, cfg = await self._resolve_tmdb_plugin(session)
        async with httpx.AsyncClient(
            timeout=self._config.plugin_default_timeout_seconds,
            transport=transport,
        ) as client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id=plugin.metadata.plugin_id,
                http_client=client,
                logger=logger,
            )
            results: list[MetadataSearchResult] = await self._plugin_guard.execute(
                instance_id=instance_id,
                operation=lambda: plugin.search(cfg, ctx, query, "movies"),
                media_type="movies",
            )

        existing_rows = (await session.execute(select(Movie.tmdb_id, Movie.movie_id))).all()
        by_tmdb = {int(tid): str(mid) for tid, mid in existing_rows}

        items: list[MovieLookupItem] = []
        for res in results:
            tid = int(res.external_id)
            ex = res.extra
            items.append(
                MovieLookupItem(
                    tmdb_id=tid,
                    imdb_id=str(ex["imdb_id"]) if ex.get("imdb_id") else None,
                    title=res.title,
                    original_title=str(ex.get("original_title") or res.title),
                    year=res.year,
                    overview=res.overview,
                    runtime_minutes=(
                        int(ex["runtime_minutes"])
                        if isinstance(ex.get("runtime_minutes"), int)
                        else None
                    ),
                    poster_url=str(ex["poster_url"]) if ex.get("poster_url") else None,
                    backdrop_url=str(ex["backdrop_url"]) if ex.get("backdrop_url") else None,
                    vote_average=(
                        float(ex["vote_average"])
                        if isinstance(ex.get("vote_average"), (int, float))
                        else None
                    ),
                    in_library=tid in by_tmdb,
                    existing_movie_id=by_tmdb.get(tid),
                )
            )
        return items

    # --- Internal Helpers for Computing Folder Path & Summaries ---

    async def _compute_movie_folder_path(
        self,
        session: AsyncSession,
        *,
        root_folder_path: str | None,
        title: str,
        year: int | None,
        imdb_id: str | None,
        tmdb_id: int,
    ) -> str:
        naming = await self._import_service.get_naming_config(session, "movies")
        parsed = self.parser.parse_release(f"{title} ({year})" if year else title)
        tokens = self.strategy.build_naming_tokens(
            parsed=parsed,
            title=title,
            year=year,
            extra_tokens={"ImdbId": imdb_id or "", "TmdbId": str(tmdb_id)},
        )
        preview = NamingTemplateEngine.format_relative_path(naming, tokens, extension=".mkv")
        folder_rel = preview.folder_name.strip("/")
        if root_folder_path and root_folder_path.strip():
            base = root_folder_path.strip()
            return str(Path(base) / folder_rel) if folder_rel else base
        return folder_rel

    async def _upsert_collection_from_movie(
        self,
        session: AsyncSession,
        col_stub: dict[str, Any],
        *,
        default_profile_id: str,
        default_root_folder_id: str | None,
        force_refresh: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MovieCollection:
        tmdb_cid = int(col_stub["tmdb_collection_id"])
        row = (
            await session.execute(
                select(MovieCollection).where(MovieCollection.tmdb_collection_id == tmdb_cid)
            )
        ).scalar_one_or_none()
        full_col: dict[str, Any] | None = None
        try:
            full_col = await self._fetch_tmdb_collection(
                session, tmdb_cid, force_refresh=force_refresh, transport=transport
            )
        except Exception as exc:
            logger.debug(
                "tmdb_collection_fetch_skipped",
                tmdb_collection_id=tmdb_cid,
                error=str(exc),
            )

        title = str((full_col or col_stub).get("title") or f"Collection #{tmdb_cid}").strip()
        overview = str((full_col or {}).get("overview") or "").strip()
        poster_url = (full_col or col_stub).get("poster_url")
        backdrop_url = (full_col or col_stub).get("backdrop_url")
        parts = (full_col or {}).get("parts", [])
        now = utcnow()

        poster_cached = await self.artwork_cache.cache_image(
            entity_type="collections",
            tmdb_id=tmdb_cid,
            kind="poster",
            url=str(poster_url) if poster_url else None,
            transport=transport,
        )
        backdrop_cached = await self.artwork_cache.cache_image(
            entity_type="collections",
            tmdb_id=tmdb_cid,
            kind="backdrop",
            url=str(backdrop_url) if backdrop_url else None,
            transport=transport,
        )

        if row is None:
            row = MovieCollection(
                tmdb_collection_id=tmdb_cid,
                title=title,
                sort_title=_make_sort_title(title),
                overview=overview,
                poster_url=str(poster_url) if poster_url else None,
                backdrop_url=str(backdrop_url) if backdrop_url else None,
                poster_cached=poster_cached,
                backdrop_cached=backdrop_cached,
                monitored=False,
                search_on_add=False,
                quality_profile_id=default_profile_id,
                root_folder_id=default_root_folder_id,
                minimum_availability="released",
                parts_json=json.dumps(parts),
                last_refreshed_at=now,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.flush()
        else:
            row.title = title
            row.sort_title = _make_sort_title(title)
            if overview:
                row.overview = overview
            if poster_url:
                row.poster_url = str(poster_url)
            if backdrop_url:
                row.backdrop_url = str(backdrop_url)
            if poster_cached:
                row.poster_cached = True
            if backdrop_cached:
                row.backdrop_cached = True
            if parts:
                row.parts_json = json.dumps(parts)
            row.last_refreshed_at = now
            row.updated_at = now
            await session.flush()
        return row

    async def _build_summary_maps(
        self,
        session: AsyncSession,
    ) -> tuple[
        dict[str, QualityProfileDTO],
        dict[str, int],
        MoviesPreferencesResponse,
    ]:
        profiles = await self._decision_service.list_quality_profiles(session, "movies")
        qdefs = await self._decision_service.list_quality_definitions(session, "movies")
        prefs = await self.get_preferences(session)
        return (
            {p.profile_id: p for p in profiles},
            {qd.quality_id: qd.rank for qd in qdefs},
            prefs,
        )

    def _file_to_response(self, mf: MovieFile) -> MovieFileResponse:
        try:
            mi = VideoMediaInfo.model_validate(json.loads(mf.media_info_json or "{}"))
        except Exception:
            mi = VideoMediaInfo()
        subs = [str(s) for s in json.loads(mf.subtitle_paths_json or "[]")]
        return MovieFileResponse(
            movie_file_id=mf.movie_file_id,
            relative_path=mf.relative_path,
            absolute_path=mf.absolute_path,
            size_bytes=mf.size_bytes,
            quality_id=mf.quality_id,
            quality_title=mf.quality_title,
            edition=mf.edition,
            release_group=mf.release_group,
            media_info=mi,
            subtitle_paths=subs,
            imported_at=_ensure_utc(mf.imported_at),
        )

    def _movie_to_summary(
        self,
        movie: Movie,
        *,
        mfile: MovieFile | None,
        profiles_by_id: dict[str, QualityProfileDTO],
        quality_ranks: dict[str, int],
        release_delay_days: int,
    ) -> MovieSummary:
        has_file = mfile is not None
        min_avail = cast(MinimumAvailability, movie.minimum_availability)
        is_avail = compute_movie_availability(
            minimum_availability=min_avail,
            in_cinemas_at=movie.in_cinemas_at,
            digital_release_at=movie.digital_release_at,
            physical_release_at=movie.physical_release_at,
            tmdb_status=movie.tmdb_status,
            year=movie.year,
            release_delay_days=release_delay_days,
        )
        cutoff_unmet = compute_cutoff_unmet(
            monitored=movie.monitored,
            has_file=has_file,
            current_quality_id=mfile.quality_id if mfile is not None else None,
            profile=profiles_by_id.get(movie.quality_profile_id),
            quality_ranks=quality_ranks,
        )
        poster = (
            f"/api/v1/movies/media-cover/movies/{movie.tmdb_id}/poster"
            if movie.poster_cached
            else movie.poster_url
        )
        backdrop = (
            f"/api/v1/movies/media-cover/movies/{movie.tmdb_id}/backdrop"
            if movie.backdrop_cached
            else movie.backdrop_url
        )
        return MovieSummary(
            movie_id=movie.movie_id,
            tmdb_id=movie.tmdb_id,
            imdb_id=movie.imdb_id,
            title=movie.title,
            sort_title=movie.sort_title,
            year=movie.year,
            runtime_minutes=movie.runtime_minutes,
            certification=movie.certification,
            genres=[str(g) for g in json.loads(movie.genres_json or "[]")],
            status=cast(MovieStatus, movie.status),
            minimum_availability=min_avail,
            is_available=is_avail,
            cutoff_unmet=cutoff_unmet,
            monitored=movie.monitored,
            quality_profile_id=movie.quality_profile_id,
            root_folder_id=movie.root_folder_id,
            folder_path=movie.folder_path,
            collection_id=movie.collection_id,
            poster_url=poster,
            backdrop_url=backdrop,
            has_file=has_file,
            size_bytes=mfile.size_bytes if mfile is not None else 0,
            file_quality_title=mfile.quality_title if mfile is not None else None,
            in_cinemas_at=movie.in_cinemas_at,
            digital_release_at=movie.digital_release_at,
            physical_release_at=movie.physical_release_at,
            tags=[str(t) for t in json.loads(movie.tags_json or "[]")],
            added_at=_ensure_utc(movie.added_at),
        )

    async def _movie_to_detail(
        self,
        session: AsyncSession,
        movie: Movie,
        *,
        mfile: MovieFile | None = None,
    ) -> MovieDetail:
        profiles_by_id, quality_ranks, prefs = await self._build_summary_maps(session)
        if mfile is None:
            mfile = (
                await session.execute(
                    select(MovieFile).where(MovieFile.movie_id == movie.movie_id).limit(1)
                )
            ).scalar_one_or_none()
        summary = self._movie_to_summary(
            movie,
            mfile=mfile,
            profiles_by_id=profiles_by_id,
            quality_ranks=quality_ranks,
            release_delay_days=prefs.release_delay_days,
        )
        col_title: str | None = None
        if movie.collection_id:
            col_row = await session.get(MovieCollection, movie.collection_id)
            if col_row is not None:
                col_title = col_row.title
        ratings_raw = json.loads(movie.ratings_json or "{}")
        return MovieDetail(
            **summary.model_dump(),
            original_title=movie.original_title,
            alternate_titles=[str(a) for a in json.loads(movie.alternate_titles_json or "[]")],
            overview=movie.overview,
            ratings=ratings_raw if isinstance(ratings_raw, dict) else {},
            tmdb_status=movie.tmdb_status,
            collection_title=col_title,
            movie_file=self._file_to_response(mfile) if mfile is not None else None,
            last_refreshed_at=(
                _ensure_utc(movie.last_refreshed_at) if movie.last_refreshed_at else None
            ),
        )

    # --- Library CRUD (US1) ---

    async def list_movies(
        self,
        session: AsyncSession,
        *,
        search: str | None = None,
        status: MovieStatus | None = None,
        monitored: bool | None = None,
        quality_profile_id: str | None = None,
        root_folder_id: str | None = None,
        collection_id: str | None = None,
        tag: str | None = None,
        sort_by: Literal["sort_title", "year", "added_at", "status", "size_bytes"] = "sort_title",
        sort_dir: Literal["asc", "desc"] = "asc",
    ) -> list[MovieSummary]:
        stmt = select(Movie)
        if status is not None:
            stmt = stmt.where(Movie.status == status)
        if monitored is not None:
            stmt = stmt.where(Movie.monitored.is_(monitored))
        if quality_profile_id is not None:
            stmt = stmt.where(Movie.quality_profile_id == quality_profile_id)
        if root_folder_id is not None:
            stmt = stmt.where(Movie.root_folder_id == root_folder_id)
        if collection_id is not None:
            stmt = stmt.where(Movie.collection_id == collection_id)

        rows = list((await session.execute(stmt)).scalars().all())
        files_rows = list((await session.execute(select(MovieFile))).scalars().all())
        files_by_movie: dict[str, MovieFile] = {f.movie_id: f for f in files_rows}
        profiles_by_id, quality_ranks, prefs = await self._build_summary_maps(session)

        q_norm = search.strip().lower() if search and search.strip() else None
        tag_norm = tag.strip().lower() if tag and tag.strip() else None

        summaries: list[MovieSummary] = []
        for m in rows:
            if (
                q_norm
                and q_norm not in m.title.lower()
                and q_norm not in m.original_title.lower()
                and not (m.imdb_id and q_norm in m.imdb_id.lower())
            ):
                continue
            if tag_norm:
                m_tags = [str(t).lower() for t in json.loads(m.tags_json or "[]")]
                if tag_norm not in m_tags:
                    continue
            summaries.append(
                self._movie_to_summary(
                    m,
                    mfile=files_by_movie.get(m.movie_id),
                    profiles_by_id=profiles_by_id,
                    quality_ranks=quality_ranks,
                    release_delay_days=prefs.release_delay_days,
                )
            )

        reverse = sort_dir == "desc"
        if sort_by == "year":
            summaries.sort(key=lambda s: (s.year or 0, s.sort_title), reverse=reverse)
        elif sort_by == "added_at":
            summaries.sort(key=lambda s: s.added_at, reverse=reverse)
        elif sort_by == "status":
            summaries.sort(key=lambda s: (s.status, s.sort_title), reverse=reverse)
        elif sort_by == "size_bytes":
            summaries.sort(key=lambda s: (s.size_bytes, s.sort_title), reverse=reverse)
        else:
            summaries.sort(key=lambda s: s.sort_title, reverse=reverse)
        return summaries

    async def get_movie_detail(self, session: AsyncSession, movie_id: str) -> MovieDetail:
        movie = await session.get(Movie, movie_id)
        if movie is None:
            raise MovieNotFoundError(f"Movie '{movie_id}' not found.")
        return await self._movie_to_detail(session, movie)

    async def add_movie(
        self,
        session: AsyncSession,
        req: MovieCreateRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MovieDetail:
        existing = (
            await session.execute(select(Movie).where(Movie.tmdb_id == req.tmdb_id))
        ).scalar_one_or_none()
        if existing is not None:
            raise MovieAlreadyExistsError(
                f"Movie with TMDB ID {req.tmdb_id} ('{existing.title}') is already in the library."
            )

        profiles = await self._decision_service.list_quality_profiles(session, "movies")
        if req.quality_profile_id:
            if not any(p.profile_id == req.quality_profile_id for p in profiles):
                raise ValueError(f"Quality Profile '{req.quality_profile_id}' not found.")
            profile_id = req.quality_profile_id
        else:
            profile_id = profiles[0].profile_id

        roots = await self._ensure_fallback_root_folder(session)
        root_row: MoviesRootFolder | None = None
        if req.root_folder_id:
            root_row = await session.get(MoviesRootFolder, req.root_folder_id)
            if root_row is None:
                raise MovieNotFoundError(f"Movies root folder '{req.root_folder_id}' not found.")
        elif roots:
            root_row = roots[0]

        meta, _cfg = await self._fetch_tmdb_movie(
            session, req.tmdb_id, force_refresh=False, transport=transport
        )
        prefs = await self.get_preferences(session)

        in_cinemas = _parse_date_opt(meta.get("in_cinemas_at"))
        digital_rel = _parse_date_opt(meta.get("digital_release_at"))
        physical_rel = _parse_date_opt(meta.get("physical_release_at"))
        title = str(meta["title"])
        year = meta.get("year")
        imdb_id = meta.get("imdb_id")
        tmdb_status = str(meta.get("tmdb_status") or "Released")

        poster_cached = await self.artwork_cache.cache_image(
            entity_type="movies",
            tmdb_id=req.tmdb_id,
            kind="poster",
            url=meta.get("poster_url"),
            transport=transport,
        )
        backdrop_cached = await self.artwork_cache.cache_image(
            entity_type="movies",
            tmdb_id=req.tmdb_id,
            kind="backdrop",
            url=meta.get("backdrop_url"),
            transport=transport,
        )

        collection_id: str | None = None
        if isinstance(meta.get("collection"), dict):
            col_row = await self._upsert_collection_from_movie(
                session,
                meta["collection"],
                default_profile_id=profile_id,
                default_root_folder_id=root_row.root_folder_id if root_row else None,
                transport=transport,
            )
            collection_id = col_row.collection_id

        folder_path = await self._compute_movie_folder_path(
            session,
            root_folder_path=root_row.path if root_row else None,
            title=title,
            year=year,
            imdb_id=imdb_id,
            tmdb_id=req.tmdb_id,
        )
        initial_status = compute_movie_status(
            has_file=False,
            existing_status=None,
            monitored=req.monitored,
            minimum_availability=req.minimum_availability,
            in_cinemas_at=in_cinemas,
            digital_release_at=digital_rel,
            physical_release_at=physical_rel,
            tmdb_status=tmdb_status,
            year=year,
            release_delay_days=prefs.release_delay_days,
        )
        now = utcnow()
        movie = Movie(
            tmdb_id=req.tmdb_id,
            imdb_id=imdb_id,
            title=title,
            sort_title=_make_sort_title(title),
            original_title=str(meta.get("original_title") or title),
            alternate_titles_json=json.dumps(meta.get("alternate_titles", [])),
            year=year,
            overview=str(meta.get("overview") or ""),
            runtime_minutes=meta.get("runtime_minutes"),
            certification=str(meta.get("certification") or ""),
            genres_json=json.dumps(meta.get("genres", [])),
            ratings_json=json.dumps(meta.get("ratings", {})),
            tmdb_status=tmdb_status,
            status=initial_status,
            minimum_availability=req.minimum_availability,
            monitored=req.monitored,
            quality_profile_id=profile_id,
            root_folder_id=root_row.root_folder_id if root_row else None,
            folder_path=folder_path,
            collection_id=collection_id,
            in_cinemas_at=in_cinemas,
            digital_release_at=digital_rel,
            physical_release_at=physical_rel,
            poster_url=meta.get("poster_url"),
            backdrop_url=meta.get("backdrop_url"),
            poster_cached=poster_cached,
            backdrop_cached=backdrop_cached,
            tags_json=json.dumps(_normalize_tags(req.tags)),
            last_refreshed_at=now,
            added_at=now,
            updated_at=now,
        )
        session.add(movie)
        await session.commit()

        await self._event_bus.publish(
            "movies.added",
            {"movie_id": movie.movie_id, "tmdb_id": movie.tmdb_id, "title": movie.title},
            media_type="movies",
        )

        if req.search_on_add and req.monitored:
            try:
                await self.auto_search_movie(movie.movie_id, transport=transport)
            except Exception as exc:
                logger.warning(
                    "movies_search_on_add_failed",
                    movie_id=movie.movie_id,
                    error=redact_string(str(exc)),
                )

        return await self._movie_to_detail(session, movie)

    async def update_movie(
        self,
        session: AsyncSession,
        movie_id: str,
        req: MovieUpdateRequest,
    ) -> MovieDetail:
        movie = await session.get(Movie, movie_id)
        if movie is None:
            raise MovieNotFoundError(f"Movie '{movie_id}' not found.")

        prefs = await self.get_preferences(session)
        root_changed = False
        new_root_path: str | None = None
        if req.root_folder_id is not None and req.root_folder_id != movie.root_folder_id:
            new_root = await session.get(MoviesRootFolder, req.root_folder_id)
            if new_root is None:
                raise MovieNotFoundError(f"Movies root folder '{req.root_folder_id}' not found.")
            movie.root_folder_id = new_root.root_folder_id
            new_root_path = new_root.path
            root_changed = True

        if req.quality_profile_id is not None:
            profiles = await self._decision_service.list_quality_profiles(session, "movies")
            if not any(p.profile_id == req.quality_profile_id for p in profiles):
                raise ValueError(f"Quality Profile '{req.quality_profile_id}' not found.")
            movie.quality_profile_id = req.quality_profile_id

        if req.monitored is not None:
            movie.monitored = req.monitored
        if req.minimum_availability is not None:
            movie.minimum_availability = req.minimum_availability
        if req.tags is not None:
            movie.tags_json = json.dumps(_normalize_tags(req.tags))

        mfile = (
            await session.execute(
                select(MovieFile).where(MovieFile.movie_id == movie.movie_id).limit(1)
            )
        ).scalar_one_or_none()

        if root_changed and new_root_path is not None:
            movie.folder_path = await self._compute_movie_folder_path(
                session,
                root_folder_path=new_root_path,
                title=movie.title,
                year=movie.year,
                imdb_id=movie.imdb_id,
                tmdb_id=movie.tmdb_id,
            )
            # Clarification Q1: Move files on disk ONLY if opted in (`move_files=True`)
            if req.move_files and mfile is not None:
                await self._move_movie_file_to_root(session, movie, mfile, Path(new_root_path))

        movie.status = compute_movie_status(
            has_file=mfile is not None,
            existing_status=movie.status,
            monitored=movie.monitored,
            minimum_availability=cast(MinimumAvailability, movie.minimum_availability),
            in_cinemas_at=movie.in_cinemas_at,
            digital_release_at=movie.digital_release_at,
            physical_release_at=movie.physical_release_at,
            tmdb_status=movie.tmdb_status,
            year=movie.year,
            release_delay_days=prefs.release_delay_days,
        )
        movie.updated_at = utcnow()
        await session.commit()
        return await self._movie_to_detail(session, movie, mfile=mfile)

    async def _move_movie_file_to_root(
        self,
        session: AsyncSession,
        movie: Movie,
        mfile: MovieFile,
        new_root: Path,
    ) -> None:
        cur_path = Path(mfile.absolute_path)
        exists = await asyncio.to_thread(cur_path.exists)
        if not exists:
            return
        target_path = new_root / mfile.relative_path
        if target_path == cur_path:
            return
        settings = await self._import_service.get_import_settings(session, "movies")
        outcome = await self._import_service._transfer.transfer_file(
            source=cur_path,
            destination=target_path,
            relative_path=mfile.relative_path,
            requested_mode="move",
            settings=settings,
            cleanup_root=cur_path.parent,
        )
        mfile.absolute_path = str(outcome.destination_path)
        mfile.updated_at = utcnow()
        if mfile.tracked_library_file_id:
            tlf = await session.get(TrackedLibraryFile, mfile.tracked_library_file_id)
            if tlf is not None:
                tlf.absolute_path = str(outcome.destination_path)
                tlf.updated_at = utcnow()
        await self._import_service.record_history_event(
            session,
            media_type="movies",
            event_type="renamed",
            release_title=cur_path.name,
            media_item_id=movie.movie_id,
            file_id=mfile.tracked_library_file_id,
            quality_id=mfile.quality_id,
            source_path=str(cur_path),
            destination_path=str(outcome.destination_path),
            details={"root_folder_move": True},
        )

    async def delete_movie(
        self,
        session: AsyncSession,
        movie_id: str,
        *,
        delete_files: bool = False,
        add_import_exclusion: bool = False,
    ) -> None:
        movie = await session.get(Movie, movie_id)
        if movie is None:
            raise MovieNotFoundError(f"Movie '{movie_id}' not found.")
        mfiles = list(
            (await session.execute(select(MovieFile).where(MovieFile.movie_id == movie_id)))
            .scalars()
            .all()
        )
        if delete_files and mfiles:
            settings = await self._import_service.get_import_settings(session, "movies")
            for mf in mfiles:
                await self._delete_or_recycle_file(
                    Path(mf.absolute_path), mf.relative_path, settings.recycle_bin_path
                )
                if mf.tracked_library_file_id:
                    tlf = await session.get(TrackedLibraryFile, mf.tracked_library_file_id)
                    if tlf is not None:
                        await session.delete(tlf)
                await self._import_service.record_history_event(
                    session,
                    media_type="movies",
                    event_type="deleted",
                    release_title=Path(mf.absolute_path).name,
                    media_item_id=movie.movie_id,
                    quality_id=mf.quality_id,
                    source_path=mf.absolute_path,
                    details={"delete_files": True},
                )
        if add_import_exclusion:
            existing_ex = (
                await session.execute(
                    select(MovieImportExclusion).where(
                        MovieImportExclusion.tmdb_id == movie.tmdb_id
                    )
                )
            ).scalar_one_or_none()
            if existing_ex is None:
                session.add(
                    MovieImportExclusion(
                        tmdb_id=movie.tmdb_id,
                        title=movie.title,
                        year=movie.year,
                        created_at=utcnow(),
                    )
                )
        await session.delete(movie)
        await session.commit()

    async def _delete_or_recycle_file(
        self,
        file_path: Path,
        relative_path: str,
        recycle_bin_path: str,
    ) -> None:
        def _op() -> None:
            if not file_path.exists():
                return
            if recycle_bin_path.strip():
                dest = Path(recycle_bin_path.strip()) / relative_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    ts = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
                    dest = dest.with_name(f"{dest.stem}.{ts}{dest.suffix}")
                shutil.move(str(file_path), str(dest))
            else:
                file_path.unlink(missing_ok=True)

        await asyncio.to_thread(_op)

    async def refresh_movie(
        self,
        session: AsyncSession,
        movie_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MovieDetail:
        movie = await session.get(Movie, movie_id)
        if movie is None:
            raise MovieNotFoundError(f"Movie '{movie_id}' not found.")

        # Explicit Refresh always bypasses cached reads (force_refresh=True)
        meta, _cfg = await self._fetch_tmdb_movie(
            session, movie.tmdb_id, force_refresh=True, transport=transport
        )
        prefs = await self.get_preferences(session)

        movie.imdb_id = meta.get("imdb_id") or movie.imdb_id
        movie.title = str(meta["title"])
        movie.sort_title = _make_sort_title(movie.title)
        movie.original_title = str(meta.get("original_title") or movie.title)
        movie.alternate_titles_json = json.dumps(meta.get("alternate_titles", []))
        movie.year = meta.get("year") if meta.get("year") is not None else movie.year
        movie.overview = str(meta.get("overview") or "")
        movie.runtime_minutes = meta.get("runtime_minutes") or movie.runtime_minutes
        movie.certification = str(meta.get("certification") or "")
        movie.genres_json = json.dumps(meta.get("genres", []))
        movie.ratings_json = json.dumps(meta.get("ratings", {}))
        movie.tmdb_status = str(meta.get("tmdb_status") or movie.tmdb_status)
        movie.in_cinemas_at = _parse_date_opt(meta.get("in_cinemas_at"))
        movie.digital_release_at = _parse_date_opt(meta.get("digital_release_at"))
        movie.physical_release_at = _parse_date_opt(meta.get("physical_release_at"))
        if meta.get("poster_url"):
            movie.poster_url = str(meta["poster_url"])
        if meta.get("backdrop_url"):
            movie.backdrop_url = str(meta["backdrop_url"])

        if await self.artwork_cache.cache_image(
            entity_type="movies",
            tmdb_id=movie.tmdb_id,
            kind="poster",
            url=movie.poster_url,
            transport=transport,
        ):
            movie.poster_cached = True
        if await self.artwork_cache.cache_image(
            entity_type="movies",
            tmdb_id=movie.tmdb_id,
            kind="backdrop",
            url=movie.backdrop_url,
            transport=transport,
        ):
            movie.backdrop_cached = True

        if isinstance(meta.get("collection"), dict):
            col_row = await self._upsert_collection_from_movie(
                session,
                meta["collection"],
                default_profile_id=movie.quality_profile_id,
                default_root_folder_id=movie.root_folder_id,
                force_refresh=True,
                transport=transport,
            )
            movie.collection_id = col_row.collection_id

        mfile = (
            await session.execute(
                select(MovieFile).where(MovieFile.movie_id == movie.movie_id).limit(1)
            )
        ).scalar_one_or_none()
        movie.status = compute_movie_status(
            has_file=mfile is not None,
            existing_status=movie.status,
            monitored=movie.monitored,
            minimum_availability=cast(MinimumAvailability, movie.minimum_availability),
            in_cinemas_at=movie.in_cinemas_at,
            digital_release_at=movie.digital_release_at,
            physical_release_at=movie.physical_release_at,
            tmdb_status=movie.tmdb_status,
            year=movie.year,
            release_delay_days=prefs.release_delay_days,
        )
        now = utcnow()
        movie.last_refreshed_at = now
        movie.updated_at = now
        await session.commit()
        return await self._movie_to_detail(session, movie, mfile=mfile)

    # --- Exclusions ---

    async def list_exclusions(self, session: AsyncSession) -> list[MovieImportExclusionResponse]:
        rows = (
            await session.execute(
                select(MovieImportExclusion).order_by(MovieImportExclusion.created_at.desc())
            )
        ).scalars().all()
        return [
            MovieImportExclusionResponse(
                exclusion_id=r.exclusion_id,
                tmdb_id=r.tmdb_id,
                title=r.title,
                year=r.year,
                created_at=_ensure_utc(r.created_at),
            )
            for r in rows
        ]

    async def delete_exclusion(self, session: AsyncSession, exclusion_id: str) -> None:
        row = await session.get(MovieImportExclusion, exclusion_id)
        if row is None:
            raise MovieNotFoundError(f"Exclusion '{exclusion_id}' not found.")
        await session.delete(row)
        await session.commit()

    # --- Bulk Edit & Bulk Delete (US4, SC-005 < 2s for 100 movies) ---

    async def bulk_edit_movies(
        self,
        session: AsyncSession,
        req: MovieBulkEditRequest,
    ) -> MovieBulkActionResponse:
        rows = list(
            (await session.execute(select(Movie).where(Movie.movie_id.in_(req.movie_ids))))
            .scalars()
            .all()
        )
        if not rows:
            return MovieBulkActionResponse(affected_count=0, movie_ids=[])

        prefs = await self.get_preferences(session)
        new_root: MoviesRootFolder | None = None
        if req.root_folder_id is not None:
            new_root = await session.get(MoviesRootFolder, req.root_folder_id)
            if new_root is None:
                raise MovieNotFoundError(f"Movies root folder '{req.root_folder_id}' not found.")

        if req.quality_profile_id is not None:
            profiles = await self._decision_service.list_quality_profiles(session, "movies")
            if not any(p.profile_id == req.quality_profile_id for p in profiles):
                raise ValueError(f"Quality Profile '{req.quality_profile_id}' not found.")

        files_rows = list(
            (
                await session.execute(
                    select(MovieFile).where(MovieFile.movie_id.in_([m.movie_id for m in rows]))
                )
            )
            .scalars()
            .all()
        )
        files_by_movie = {f.movie_id: f for f in files_rows}
        naming = await self._import_service.get_naming_config(session, "movies")
        now = utcnow()
        warnings: list[str] = []

        for movie in rows:
            if req.monitored is not None:
                movie.monitored = req.monitored
            if req.quality_profile_id is not None:
                movie.quality_profile_id = req.quality_profile_id
            if req.minimum_availability is not None:
                movie.minimum_availability = req.minimum_availability
            if req.tags is not None:
                incoming = _normalize_tags(req.tags)
                current = _normalize_tags(json.loads(movie.tags_json or "[]"))
                if req.tag_mode == "replace":
                    merged = incoming
                elif req.tag_mode == "add":
                    merged = _normalize_tags([*current, *incoming])
                else:
                    rem = set(incoming)
                    merged = [t for t in current if t not in rem]
                movie.tags_json = json.dumps(merged)

            if new_root is not None and movie.root_folder_id != new_root.root_folder_id:
                movie.root_folder_id = new_root.root_folder_id
                parsed = self.parser.parse_release(
                    f"{movie.title} ({movie.year})" if movie.year else movie.title
                )
                tokens = self.strategy.build_naming_tokens(
                    parsed=parsed,
                    title=movie.title,
                    year=movie.year,
                    extra_tokens={"ImdbId": movie.imdb_id or "", "TmdbId": str(movie.tmdb_id)},
                )
                folder_rel = NamingTemplateEngine.format_relative_path(
                    naming, tokens, extension=".mkv"
                ).folder_name.strip("/")
                movie.folder_path = (
                    str(Path(new_root.path) / folder_rel) if folder_rel else new_root.path
                )
                mfile = files_by_movie.get(movie.movie_id)
                if req.move_files and mfile is not None:
                    try:
                        await self._move_movie_file_to_root(
                            session, movie, mfile, Path(new_root.path)
                        )
                    except Exception as exc:
                        warnings.append(f"Failed moving '{movie.title}': {exc}")

            movie.status = compute_movie_status(
                has_file=movie.movie_id in files_by_movie,
                existing_status=movie.status,
                monitored=movie.monitored,
                minimum_availability=cast(MinimumAvailability, movie.minimum_availability),
                in_cinemas_at=movie.in_cinemas_at,
                digital_release_at=movie.digital_release_at,
                physical_release_at=movie.physical_release_at,
                tmdb_status=movie.tmdb_status,
                year=movie.year,
                release_delay_days=prefs.release_delay_days,
            )
            movie.updated_at = now

        await session.commit()
        return MovieBulkActionResponse(
            affected_count=len(rows),
            movie_ids=[m.movie_id for m in rows],
            warnings=warnings,
        )

    async def bulk_delete_movies(
        self,
        session: AsyncSession,
        req: MovieBulkDeleteRequest,
    ) -> MovieBulkActionResponse:
        affected: list[str] = []
        warnings: list[str] = []
        for mid in req.movie_ids:
            try:
                await self.delete_movie(
                    session,
                    mid,
                    delete_files=req.delete_files,
                    add_import_exclusion=req.add_import_exclusion,
                )
                affected.append(mid)
            except MovieNotFoundError:
                warnings.append(f"Movie '{mid}' not found.")
        return MovieBulkActionResponse(
            affected_count=len(affected),
            movie_ids=affected,
            warnings=warnings,
        )

    # --- Acquisition: Interactive Search, Auto Search, Grab, RSS Sync, Fallback (US2) ---

    def _build_decision_context(
        self,
        movie: Movie,
        mfile: MovieFile | None,
        *,
        enforce_client_availability: bool = False,
    ) -> DecisionContext:
        ext_ids: dict[str, str] = {"tmdb_id": str(movie.tmdb_id)}
        if movie.imdb_id:
            ext_ids["imdb_id"] = movie.imdb_id
        return DecisionContext(
            media_type="movies",
            expected_title=movie.title,
            expected_year=movie.year,
            expected_external_ids=ext_ids,
            existing_quality_id=mfile.quality_id if mfile is not None else None,
            duration_minutes=float(movie.runtime_minutes) if movie.runtime_minutes else None,
            tags=[str(t) for t in json.loads(movie.tags_json or "[]")],
            enforce_client_availability=enforce_client_availability,
        )

    async def _search_indexers_for_movie(
        self,
        movie: Movie,
        *,
        mode: Literal["interactive", "automatic"],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> tuple[list[ReleaseCandidate], list[dict[str, Any]]]:
        async with self._db.session() as session:
            prefs = await self.get_preferences(session)

        ext_ids: dict[str, str] = {"tmdbid": str(movie.tmdb_id)}
        if movie.imdb_id:
            ext_ids["imdbid"] = movie.imdb_id
        q_str = f"{movie.title} {movie.year}" if movie.year else movie.title
        query = SearchQuery(
            media_type="movies",
            mode=mode,
            query=q_str,
            external_ids=ext_ids,
            categories=list(prefs.default_indexer_categories),
            limit=100,
        )
        res = await self._indexer_service.search(
            "movies",
            query,
            mode=mode,
            transport=transport,
        )
        candidates = list(res.candidates)
        errors = [e.model_dump(mode="json") for e in res.warnings]

        # Title + year fallback when ID search returned empty
        if not candidates and ext_ids:
            fallback_q = SearchQuery(
                media_type="movies",
                mode=mode,
                query=q_str,
                external_ids={},
                categories=list(prefs.default_indexer_categories),
                limit=100,
            )
            fb_res = await self._indexer_service.search(
                "movies",
                fallback_q,
                mode=mode,
                transport=transport,
            )
            candidates = list(fb_res.candidates)
            errors.extend(e.model_dump(mode="json") for e in fb_res.warnings)

        return candidates, errors

    async def interactive_search_movie(
        self,
        movie_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MovieInteractiveSearchResponse:
        async with self._db.session() as session:
            movie = await session.get(Movie, movie_id)
            if movie is None:
                raise MovieNotFoundError(f"Movie '{movie_id}' not found.")
            mfile = (
                await session.execute(
                    select(MovieFile).where(MovieFile.movie_id == movie_id).limit(1)
                )
            ).scalar_one_or_none()

        candidates, errors = await self._search_indexers_for_movie(
            movie, mode="interactive", transport=transport
        )
        ctx = self._build_decision_context(movie, mfile)
        _prof, evaluated, _ms = await self._decision_service.evaluate_candidates(
            "movies",
            candidates,
            quality_profile_id=movie.quality_profile_id,
            context=ctx,
        )
        results_payload: list[dict[str, Any]] = []
        for ev in evaluated:
            cand_dict = ev.candidate.model_dump(mode="json")
            cand_dict["decision"] = ev.decision.model_dump(mode="json")
            results_payload.append(cand_dict)

        return MovieInteractiveSearchResponse(
            movie_id=movie.movie_id,
            title=movie.title,
            year=movie.year,
            imdb_id=movie.imdb_id,
            tmdb_id=movie.tmdb_id,
            total_results=len(results_payload),
            results=results_payload,
            indexer_errors=errors,
        )

    async def auto_search_movie(
        self,
        movie_id: str,
        *,
        ignore_availability: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MovieAutoSearchResult:
        async with self._db.session() as session:
            movie = await session.get(Movie, movie_id)
            if movie is None:
                raise MovieNotFoundError(f"Movie '{movie_id}' not found.")
            mfile = (
                await session.execute(
                    select(MovieFile).where(MovieFile.movie_id == movie_id).limit(1)
                )
            ).scalar_one_or_none()
            prefs = await self.get_preferences(session)

        if not ignore_availability:
            is_avail = compute_movie_availability(
                minimum_availability=cast(MinimumAvailability, movie.minimum_availability),
                in_cinemas_at=movie.in_cinemas_at,
                digital_release_at=movie.digital_release_at,
                physical_release_at=movie.physical_release_at,
                tmdb_status=movie.tmdb_status,
                year=movie.year,
                release_delay_days=prefs.release_delay_days,
            )
            if not is_avail:
                return MovieAutoSearchResult(
                    movie_id=movie.movie_id,
                    status="skipped_unavailable",
                    candidates_evaluated=0,
                    message=(
                        f"Movie '{movie.title}' has not yet reached minimum availability "
                        f"'{movie.minimum_availability}'."
                    ),
                )

        candidates, _errors = await self._search_indexers_for_movie(
            movie, mode="automatic", transport=transport
        )
        if not candidates:
            return MovieAutoSearchResult(
                movie_id=movie.movie_id,
                status="no_approved_candidates",
                candidates_evaluated=0,
                message="No release candidates returned by enabled Movies indexers.",
            )

        ctx = self._build_decision_context(movie, mfile, enforce_client_availability=True)
        _prof, evaluated, _ms = await self._decision_service.evaluate_candidates(
            "movies",
            candidates,
            quality_profile_id=movie.quality_profile_id,
            context=ctx,
        )
        approved = [ev for ev in evaluated if ev.decision.approved]
        if not approved:
            return MovieAutoSearchResult(
                movie_id=movie.movie_id,
                status="no_approved_candidates",
                candidates_evaluated=len(evaluated),
                message=(
                    f"Evaluated {len(evaluated)} candidate(s); none approved by Decision Engine."
                ),
            )

        best = approved[0]
        tracked = await self._download_service.grab_release(
            "movies",
            best.candidate,
            media_item_id=movie.movie_id,
            is_interactive=False,
            custom_format_score=best.decision.custom_format_score,
            tags=[str(t) for t in json.loads(movie.tags_json or "[]")],
            transport=transport,
        )
        async with self._db.session() as session:
            await self._import_service.record_history_event(
                session,
                media_type="movies",
                event_type="grabbed",
                release_title=best.candidate.title,
                media_item_id=movie.movie_id,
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

        return MovieAutoSearchResult(
            movie_id=movie.movie_id,
            status="grabbed",
            candidates_evaluated=len(evaluated),
            grabbed_title=best.candidate.title,
            download_id=tracked.download_id,
            message=f"Grabbed '{best.candidate.title}' ({best.decision.quality_title}).",
        )

    async def grab_movie_release(
        self,
        movie_id: str,
        req: MovieGrabRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MovieAutoSearchResult:
        async with self._db.session() as session:
            movie = await session.get(Movie, movie_id)
            if movie is None:
                raise MovieNotFoundError(f"Movie '{movie_id}' not found.")

        cand = ReleaseCandidate(
            title=req.release_title,
            indexer_id=req.indexer_id,
            protocol=req.protocol,
            download_url=req.download_url,
            magnet_uri=req.magnet_uri,
            info_hash=req.info_hash,
            guid=req.guid or req.release_title,
            size_bytes=req.size_bytes,
        )
        parsed = self.parser.parse_release(req.release_title)
        tracked = await self._download_service.grab_release(
            "movies",
            cand,
            media_item_id=movie.movie_id,
            is_interactive=True,
            force_bypass_blocklist=req.force_bypass_blocklist,
            tags=[str(t) for t in json.loads(movie.tags_json or "[]")],
            transport=transport,
        )
        async with self._db.session() as session:
            await self._import_service.record_history_event(
                session,
                media_type="movies",
                event_type="grabbed",
                release_title=cand.title,
                media_item_id=movie.movie_id,
                quality_id=parsed.quality_id,
                indexer_id=cand.indexer_id or None,
                download_client_id=tracked.client_instance_id,
                details={
                    "download_id": tracked.download_id,
                    "protocol": cand.protocol,
                    "force_bypass_blocklist": req.force_bypass_blocklist,
                },
            )
            await session.commit()

        return MovieAutoSearchResult(
            movie_id=movie.movie_id,
            status="grabbed",
            candidates_evaluated=1,
            grabbed_title=cand.title,
            download_id=tracked.download_id,
            message=f"Manually grabbed '{cand.title}'.",
        )

    async def handle_failed_download_fallback(
        self,
        media_type: MediaType,
        failed: TrackedDownloadDTO,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if media_type != "movies" or not failed.media_item_id:
            return
        try:
            res = await self.auto_search_movie(failed.media_item_id, transport=transport)
            logger.info(
                "movies_failed_download_fallback_completed",
                movie_id=failed.media_item_id,
                status=res.status,
                grabbed_title=res.grabbed_title,
            )
        except Exception as exc:
            logger.warning(
                "movies_failed_download_fallback_error",
                movie_id=failed.media_item_id,
                error=redact_string(str(exc)),
            )

    async def process_rss_candidates(
        self,
        candidates: Sequence[ReleaseCandidate],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[MovieAutoSearchResult]:
        """Match RSS feed candidates against monitored available missing/cutoff-unmet movies."""
        if not candidates:
            return []
        async with self._db.session() as session:
            monitored = list(
                (await session.execute(select(Movie).where(Movie.monitored.is_(True))))
                .scalars()
                .all()
            )
            files_by_movie = {
                f.movie_id: f
                for f in (await session.execute(select(MovieFile))).scalars().all()
            }
            profiles_by_id, quality_ranks, prefs = await self._build_summary_maps(session)

        results: list[MovieAutoSearchResult] = []
        for movie in monitored:
            mfile = files_by_movie.get(movie.movie_id)
            is_avail = compute_movie_availability(
                minimum_availability=cast(MinimumAvailability, movie.minimum_availability),
                in_cinemas_at=movie.in_cinemas_at,
                digital_release_at=movie.digital_release_at,
                physical_release_at=movie.physical_release_at,
                tmdb_status=movie.tmdb_status,
                year=movie.year,
                release_delay_days=prefs.release_delay_days,
            )
            if not is_avail:
                continue
            needs_file = mfile is None
            needs_upgrade = compute_cutoff_unmet(
                monitored=True,
                has_file=mfile is not None,
                current_quality_id=mfile.quality_id if mfile else None,
                profile=profiles_by_id.get(movie.quality_profile_id),
                quality_ranks=quality_ranks,
            )
            if not needs_file and not needs_upgrade:
                continue

            ctx = self._build_decision_context(movie, mfile, enforce_client_availability=True)
            _prof, evaluated, _ms = await self._decision_service.evaluate_candidates(
                "movies",
                candidates,
                quality_profile_id=movie.quality_profile_id,
                context=ctx,
            )
            approved = [ev for ev in evaluated if ev.decision.approved]
            if not approved:
                continue
            best = approved[0]
            try:
                tracked = await self._download_service.grab_release(
                    "movies",
                    best.candidate,
                    media_item_id=movie.movie_id,
                    is_interactive=False,
                    custom_format_score=best.decision.custom_format_score,
                    tags=[str(t) for t in json.loads(movie.tags_json or "[]")],
                    transport=transport,
                )
                results.append(
                    MovieAutoSearchResult(
                        movie_id=movie.movie_id,
                        status="grabbed",
                        candidates_evaluated=len(evaluated),
                        grabbed_title=best.candidate.title,
                        download_id=tracked.download_id,
                        message=f"RSS grabbed '{best.candidate.title}'.",
                    )
                )
            except Exception as exc:
                logger.warning(
                    "movies_rss_grab_failed",
                    movie_id=movie.movie_id,
                    error=redact_string(str(exc)),
                )
        return results

    # --- ImportPipelineService Domain Hooks (T003 + T020) ---

    async def resolve_import_context(
        self,
        media_type: MediaType,
        media_item_id: str | None,
        source_root: Path,
        video_file: Path,
        parsed: ParsedReleaseInfo,
    ) -> DomainImportContext | None:
        if media_type != "movies":
            return None

        async with self._db.session() as session:
            movie: Movie | None = None
            if media_item_id:
                movie = await session.get(Movie, media_item_id)
            if movie is None and parsed.extra_tokens.get("tmdb_id"):
                movie = (
                    await session.execute(
                        select(Movie).where(Movie.tmdb_id == int(parsed.extra_tokens["tmdb_id"]))
                    )
                ).scalar_one_or_none()
            if movie is None and parsed.extra_tokens.get("imdb_id"):
                movie = (
                    await session.execute(
                        select(Movie).where(Movie.imdb_id == str(parsed.extra_tokens["imdb_id"]))
                    )
                ).scalar_one_or_none()
            if movie is None:
                # Try matching normalized title + year against tracked movies
                all_movies = list((await session.execute(select(Movie))).scalars().all())
                norm_p = parsed.normalized_title.lower().strip()
                for cand_m in all_movies:
                    if cand_m.title.lower().strip() == norm_p and (
                        parsed.year is None
                        or cand_m.year is None
                        or abs(cand_m.year - parsed.year) <= 1
                    ):
                        movie = cand_m
                        break

            prefs = await self.get_preferences(session)
            root_path: Path | None = None
            if movie is not None and movie.root_folder_id:
                rf = await session.get(MoviesRootFolder, movie.root_folder_id)
                if rf is not None:
                    root_path = Path(rf.path)

        # Read-only video probing (Principle II, FR-007)
        media_info = await self.prober.probe(video_file)
        extra_tokens: dict[str, Any] = {}
        if media_info.video_codec:
            extra_tokens["MediaInfo VideoCodec"] = media_info.video_codec
        if media_info.audio_codec:
            extra_tokens["MediaInfo AudioCodec"] = media_info.audio_codec
        if media_info.audio_channels:
            extra_tokens["MediaInfo AudioChannels"] = media_info.audio_channels
        if media_info.video_dynamic_range:
            extra_tokens["MediaInfo VideoDynamicRange"] = media_info.video_dynamic_range

        if movie is not None:
            extra_tokens["ImdbId"] = movie.imdb_id or ""
            extra_tokens["TmdbId"] = str(movie.tmdb_id)

        companions: list[CompanionFileSpec] = []
        if prefs.import_extra_subtitles:
            found_subs = await asyncio.to_thread(
                find_companion_subtitles,
                source_root,
                video_file,
                prefs.extra_subtitle_extensions,
            )
            companions = [
                CompanionFileSpec(source_path=sp, suffix_tag=tag) for sp, tag in found_subs
            ]

        return DomainImportContext(
            root_folder=root_path,
            title=movie.title if movie is not None else None,
            year=movie.year if movie is not None else None,
            media_item_id=movie.movie_id if movie is not None else media_item_id,
            extra_tokens=extra_tokens,
            companion_files=companions,
            domain_metadata={"media_info": media_info.model_dump(mode="json")},
        )

    async def on_post_import(self, payload: PostImportPayload) -> None:
        if payload.media_type != "movies" or not payload.media_item_id:
            return
        async with self._db.session() as session:
            movie = await session.get(Movie, payload.media_item_id)
            if movie is None:
                return
            existing_files = list(
                (
                    await session.execute(
                        select(MovieFile).where(MovieFile.movie_id == movie.movie_id)
                    )
                )
                .scalars()
                .all()
            )
            had_file = bool(existing_files)
            for old in existing_files:
                await session.delete(old)
            await session.flush()

            mi_raw = payload.domain_metadata.get("media_info")
            mi_json = json.dumps(mi_raw) if isinstance(mi_raw, dict) else "{}"
            qdefs = await self._decision_service.list_quality_definitions(session, "movies")
            q_titles = {qd.quality_id: qd.title for qd in qdefs}
            now = utcnow()
            session.add(
                MovieFile(
                    movie_id=movie.movie_id,
                    tracked_library_file_id=payload.tracked_file.file_id,
                    relative_path=payload.tracked_file.relative_path,
                    absolute_path=payload.tracked_file.absolute_path,
                    size_bytes=payload.tracked_file.size_bytes,
                    quality_id=payload.tracked_file.quality_id,
                    quality_title=q_titles.get(
                        payload.tracked_file.quality_id, payload.tracked_file.quality_id
                    ),
                    edition=payload.tracked_file.edition,
                    release_group=payload.tracked_file.release_group,
                    original_file_path=payload.source_path,
                    media_info_json=mi_json,
                    subtitle_paths_json=json.dumps(payload.companion_relative_paths),
                    imported_at=now,
                    updated_at=now,
                )
            )
            movie.status = "upgraded" if (payload.is_upgrade or had_file) else "downloaded"
            dest_parent = str(Path(payload.tracked_file.absolute_path).parent)
            if dest_parent:
                movie.folder_path = dest_parent
            movie.updated_at = now
            await session.commit()

    async def on_post_rename(self, payload: PostRenamePayload) -> None:
        if payload.media_type != "movies":
            return
        async with self._db.session() as session:
            mfile = (
                await session.execute(
                    select(MovieFile).where(
                        (MovieFile.tracked_library_file_id == payload.file_id)
                        | (MovieFile.absolute_path == payload.previous_absolute_path)
                    )
                )
            ).scalar_one_or_none()
            if mfile is None:
                return
            mfile.absolute_path = payload.new_absolute_path
            mfile.relative_path = payload.new_relative_path
            mfile.updated_at = utcnow()
            movie = await session.get(Movie, mfile.movie_id)
            if movie is not None:
                movie.folder_path = str(Path(payload.new_absolute_path).parent)
                movie.updated_at = utcnow()
            await session.commit()

    # --- Single-Movie Organize / Rename (US2 / FR-009) ---

    async def preview_movie_rename(
        self,
        session: AsyncSession,
        movie_id: str,
    ) -> list[MovieRenamePreviewItem]:
        movie = await session.get(Movie, movie_id)
        if movie is None:
            raise MovieNotFoundError(f"Movie '{movie_id}' not found.")
        mfiles = list(
            (await session.execute(select(MovieFile).where(MovieFile.movie_id == movie_id)))
            .scalars()
            .all()
        )
        if not mfiles:
            return []
        naming = await self._import_service.get_naming_config(session, "movies")
        items: list[MovieRenamePreviewItem] = []
        for mf in mfiles:
            cur_path = Path(mf.absolute_path)
            parsed = self.parser.parse_release(cur_path.name)
            parsed.quality_id = mf.quality_id
            parsed.quality_title = mf.quality_title
            if mf.edition is not None:
                parsed.edition = mf.edition
            if mf.release_group is not None:
                parsed.release_group = mf.release_group
            mi = VideoMediaInfo.model_validate(json.loads(mf.media_info_json or "{}"))
            extra: dict[str, Any] = {"ImdbId": movie.imdb_id or "", "TmdbId": str(movie.tmdb_id)}
            if mi.video_codec:
                extra["MediaInfo VideoCodec"] = mi.video_codec
            if mi.audio_codec:
                extra["MediaInfo AudioCodec"] = mi.audio_codec
            if mi.audio_channels:
                extra["MediaInfo AudioChannels"] = mi.audio_channels
            if mi.video_dynamic_range:
                extra["MediaInfo VideoDynamicRange"] = mi.video_dynamic_range
            tokens = self.strategy.build_naming_tokens(
                parsed=parsed,
                title=movie.title,
                year=movie.year,
                extra_tokens=extra,
            )
            formatted = NamingTemplateEngine.format_relative_path(
                naming, tokens, extension=cur_path.suffix
            )
            items.append(
                MovieRenamePreviewItem(
                    movie_file_id=mf.movie_file_id,
                    current_relative_path=mf.relative_path,
                    target_relative_path=formatted.relative_path,
                    will_change=mf.relative_path != formatted.relative_path,
                )
            )
        return items

    async def apply_movie_rename(
        self,
        session: AsyncSession,
        movie_id: str,
    ) -> MovieRenameApplyResponse:
        movie = await session.get(Movie, movie_id)
        if movie is None:
            raise MovieNotFoundError(f"Movie '{movie_id}' not found.")
        previews = await self.preview_movie_rename(session, movie_id)
        if not previews:
            return MovieRenameApplyResponse(renamed_count=0, items=[])

        settings = await self._import_service.get_import_settings(session, "movies")
        root_dir: Path | None = None
        if movie.root_folder_id:
            rf = await session.get(MoviesRootFolder, movie.root_folder_id)
            if rf is not None:
                root_dir = Path(rf.path)
        if root_dir is None and settings.root_folder.strip():
            root_dir = Path(settings.root_folder.strip())
        if root_dir is None:
            raise ValueError("Cannot rename movie without an assigned Movies root folder.")

        renamed_count = 0
        for item in previews:
            if not item.will_change:
                continue
            mf = await session.get(MovieFile, item.movie_file_id)
            if mf is None:
                continue
            cur = Path(mf.absolute_path)
            tgt = root_dir / item.target_relative_path
            await self._import_service._transfer.rename_library_file(
                current_path=cur,
                target_path=tgt,
                settings=settings,
                library_root=root_dir,
            )
            mf.absolute_path = str(tgt)
            mf.relative_path = item.target_relative_path
            mf.updated_at = utcnow()
            movie.folder_path = str(tgt.parent)
            movie.updated_at = utcnow()
            if mf.tracked_library_file_id:
                tlf = await session.get(TrackedLibraryFile, mf.tracked_library_file_id)
                if tlf is not None:
                    tlf.absolute_path = str(tgt)
                    tlf.relative_path = item.target_relative_path
                    tlf.updated_at = utcnow()
            await self._import_service.record_history_event(
                session,
                media_type="movies",
                event_type="renamed",
                release_title=cur.name,
                media_item_id=movie.movie_id,
                file_id=mf.tracked_library_file_id,
                quality_id=mf.quality_id,
                source_path=str(cur),
                destination_path=str(tgt),
                details={"previous_path": str(cur)},
            )
            renamed_count += 1
        await session.commit()
        return MovieRenameApplyResponse(renamed_count=renamed_count, items=previews)

    # --- Two-Step Read-Only Library Import Scanner (US3, Clarification Q4) ---

    async def scan_library_import(
        self,
        session: AsyncSession,
        *,
        root_folder_id: str | None = None,
        path: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> LibraryImportScanResponse:
        resolved_root_id: str | None = None
        if root_folder_id:
            rf = await session.get(MoviesRootFolder, root_folder_id)
            if rf is None:
                raise MovieNotFoundError(f"Root folder '{root_folder_id}' not found.")
            scan_root = Path(rf.path)
            resolved_root_id = rf.root_folder_id
        elif path and path.strip():
            scan_root = Path(path.strip())
        else:
            roots = await self._ensure_fallback_root_folder(session)
            if not roots:
                raise ValueError("Specify root_folder_id or path to scan.")
            scan_root = Path(roots[0].path)
            resolved_root_id = roots[0].root_folder_id

        imp_settings = await self._import_service.get_import_settings(session, "movies")
        existing_tmdb_ids = {
            int(tid) for tid in (await session.execute(select(Movie.tmdb_id))).scalars().all()
        }
        existing_file_paths = {
            str(ap)
            for ap in (await session.execute(select(MovieFile.absolute_path))).scalars().all()
        }

        lookup_fn = None
        try:
            instance_id, plugin, cfg = await self._resolve_tmdb_plugin(session)

            async def _lookup(q: str) -> list[MetadataSearchResult]:
                async with httpx.AsyncClient(
                    timeout=self._config.plugin_default_timeout_seconds,
                    transport=transport,
                ) as client:
                    ctx = PluginContext(
                        instance_id=instance_id,
                        plugin_id=plugin.metadata.plugin_id,
                        http_client=client,
                        logger=logger,
                    )
                    return await self._plugin_guard.execute(
                        instance_id=instance_id,
                        operation=lambda: plugin.search(cfg, ctx, q, "movies"),
                        media_type="movies",
                    )

            lookup_fn = _lookup
        except MetadataProviderUnavailableError:
            lookup_fn = None

        candidates, ignored_count = await self._scanner.scan(
            scan_root,
            allowed_extensions=imp_settings.allowed_extensions,
            existing_tmdb_ids=existing_tmdb_ids,
            existing_file_paths=existing_file_paths,
            lookup_fn=lookup_fn,
        )
        return LibraryImportScanResponse(
            root_folder_id=resolved_root_id,
            root_path=str(scan_root),
            candidates=candidates,
            ignored_count=ignored_count,
        )

    async def commit_library_import(
        self,
        session: AsyncSession,
        req: LibraryImportCommitRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> LibraryImportCommitResponse:
        rf = await session.get(MoviesRootFolder, req.root_folder_id)
        if rf is None:
            raise MovieNotFoundError(f"Root folder '{req.root_folder_id}' not found.")
        root_dir = Path(rf.path)

        profiles = await self._decision_service.list_quality_profiles(session, "movies")
        profile_id = req.quality_profile_id or profiles[0].profile_id
        qdefs = await self._decision_service.list_quality_definitions(session, "movies")
        q_titles = {qd.quality_id: qd.title for qd in qdefs}

        imported_ids: list[str] = []
        skipped = 0
        warnings: list[str] = []

        for item in req.items:
            fpath = Path(item.file_path)
            exists = await asyncio.to_thread(fpath.exists)
            if not exists:
                skipped += 1
                warnings.append(f"Skipped missing file: {item.file_path}")
                continue
            existing = (
                await session.execute(select(Movie).where(Movie.tmdb_id == item.tmdb_id))
            ).scalar_one_or_none()
            if existing is not None:
                skipped += 1
                warnings.append(f"Skipped already-tracked movie TMDB #{item.tmdb_id}.")
                continue

            # Fetch metadata from TMDB (gracefully fallback to filename if TMDB absent)
            meta: dict[str, Any]
            try:
                meta, _cfg = await self._fetch_tmdb_movie(
                    session, item.tmdb_id, force_refresh=False, transport=transport
                )
            except Exception as exc:
                parsed_fb = self.parser.parse_release(fpath.name)
                meta = {
                    "tmdb_id": item.tmdb_id,
                    "title": parsed_fb.normalized_title or fpath.stem,
                    "original_title": parsed_fb.normalized_title or fpath.stem,
                    "year": parsed_fb.year,
                    "tmdb_status": "Released",
                }
                warnings.append(f"Used filename fallback for TMDB #{item.tmdb_id}: {exc}")

            parsed = self.parser.parse_release(fpath.name)
            qual_id = item.quality_id or parsed.quality_id
            qual_title = q_titles.get(qual_id, parsed.quality_title)
            edition = item.edition if item.edition is not None else parsed.edition
            group = item.release_group if item.release_group is not None else parsed.release_group
            media_info = await self.prober.probe(fpath)
            fsize = (await asyncio.to_thread(fpath.stat)).st_size

            try:
                rel_path = str(fpath.relative_to(root_dir)).replace("\\", "/")
            except ValueError:
                rel_path = fpath.name

            collection_id: str | None = None
            if isinstance(meta.get("collection"), dict):
                col_row = await self._upsert_collection_from_movie(
                    session,
                    meta["collection"],
                    default_profile_id=profile_id,
                    default_root_folder_id=rf.root_folder_id,
                    transport=transport,
                )
                collection_id = col_row.collection_id

            poster_cached = await self.artwork_cache.cache_image(
                entity_type="movies",
                tmdb_id=item.tmdb_id,
                kind="poster",
                url=meta.get("poster_url"),
                transport=transport,
            )
            backdrop_cached = await self.artwork_cache.cache_image(
                entity_type="movies",
                tmdb_id=item.tmdb_id,
                kind="backdrop",
                url=meta.get("backdrop_url"),
                transport=transport,
            )

            now = utcnow()
            title = str(meta["title"])
            movie = Movie(
                tmdb_id=item.tmdb_id,
                imdb_id=meta.get("imdb_id"),
                title=title,
                sort_title=_make_sort_title(title),
                original_title=str(meta.get("original_title") or title),
                alternate_titles_json=json.dumps(meta.get("alternate_titles", [])),
                year=meta.get("year"),
                overview=str(meta.get("overview") or ""),
                runtime_minutes=meta.get("runtime_minutes"),
                certification=str(meta.get("certification") or ""),
                genres_json=json.dumps(meta.get("genres", [])),
                ratings_json=json.dumps(meta.get("ratings", {})),
                tmdb_status=str(meta.get("tmdb_status") or "Released"),
                status="downloaded",
                minimum_availability=req.minimum_availability,
                monitored=req.monitored,
                quality_profile_id=profile_id,
                root_folder_id=rf.root_folder_id,
                folder_path=str(fpath.parent),
                collection_id=collection_id,
                in_cinemas_at=_parse_date_opt(meta.get("in_cinemas_at")),
                digital_release_at=_parse_date_opt(meta.get("digital_release_at")),
                physical_release_at=_parse_date_opt(meta.get("physical_release_at")),
                poster_url=meta.get("poster_url"),
                backdrop_url=meta.get("backdrop_url"),
                poster_cached=poster_cached,
                backdrop_cached=backdrop_cached,
                tags_json=json.dumps(_normalize_tags(req.tags)),
                last_refreshed_at=now,
                added_at=now,
                updated_at=now,
            )
            session.add(movie)
            await session.flush()

            tlf = TrackedLibraryFile(
                media_type="movies",
                media_item_id=movie.movie_id,
                title=movie.title,
                year=movie.year,
                relative_path=rel_path,
                absolute_path=str(fpath),
                quality_id=qual_id,
                custom_formats_json="[]",
                release_group=group,
                edition=edition,
                release_title=fpath.name,
                size_bytes=fsize,
                transfer_mode="existing_scan",
                extra_tokens_json=json.dumps(
                    {
                        "ImdbId": movie.imdb_id or "",
                        "TmdbId": str(movie.tmdb_id),
                        "MediaInfo VideoCodec": media_info.video_codec or "",
                        "MediaInfo AudioCodec": media_info.audio_codec or "",
                        "MediaInfo VideoDynamicRange": media_info.video_dynamic_range or "",
                    }
                ),
                imported_at=now,
                updated_at=now,
            )
            session.add(tlf)
            await session.flush()

            session.add(
                MovieFile(
                    movie_id=movie.movie_id,
                    tracked_library_file_id=tlf.file_id,
                    relative_path=rel_path,
                    absolute_path=str(fpath),
                    size_bytes=fsize,
                    quality_id=qual_id,
                    quality_title=qual_title,
                    edition=edition,
                    release_group=group,
                    original_file_path=str(fpath),
                    media_info_json=json.dumps(media_info.model_dump(mode="json")),
                    subtitle_paths_json="[]",
                    imported_at=now,
                    updated_at=now,
                )
            )
            await self._import_service.record_history_event(
                session,
                media_type="movies",
                event_type="imported",
                release_title=fpath.name,
                media_item_id=movie.movie_id,
                file_id=tlf.file_id,
                quality_id=qual_id,
                source_path=str(fpath),
                destination_path=str(fpath),
                transfer_mode="existing_scan",
                details={"library_import_scan": True},
            )
            await session.commit()
            imported_ids.append(movie.movie_id)

        return LibraryImportCommitResponse(
            imported_count=len(imported_ids),
            skipped_count=skipped,
            movie_ids=imported_ids,
            warnings=warnings,
        )

    # --- Collections (US3 / FR-010) ---

    async def list_collections(self, session: AsyncSession) -> list[MovieCollectionResponse]:
        cols = list(
            (
                await session.execute(
                    select(MovieCollection).order_by(MovieCollection.sort_title.asc())
                )
            )
            .scalars()
            .all()
        )
        movies_by_tmdb = {
            m.tmdb_id: m for m in (await session.execute(select(Movie))).scalars().all()
        }
        excluded_tmdbs = {
            int(e)
            for e in (await session.execute(select(MovieImportExclusion.tmdb_id))).scalars().all()
        }
        return [
            self._collection_to_response(c, movies_by_tmdb, excluded_tmdbs) for c in cols
        ]

    def _collection_to_response(
        self,
        col: MovieCollection,
        movies_by_tmdb: dict[int, Movie],
        excluded_tmdbs: set[int],
    ) -> MovieCollectionResponse:
        raw_parts = json.loads(col.parts_json or "[]")
        parts: list[MovieCollectionPart] = []
        owned = 0
        missing = 0
        for p in raw_parts:
            if not isinstance(p, dict) or not p.get("tmdb_id"):
                continue
            tid = int(p["tmdb_id"])
            tracked = movies_by_tmdb.get(tid)
            in_lib = tracked is not None
            if in_lib:
                owned += 1
            else:
                missing += 1
            parts.append(
                MovieCollectionPart(
                    tmdb_id=tid,
                    title=str(p.get("title") or f"TMDB #{tid}"),
                    year=p.get("year"),
                    overview=str(p.get("overview") or ""),
                    poster_url=p.get("poster_url"),
                    in_library=in_lib,
                    movie_id=tracked.movie_id if tracked else None,
                    status=tracked.status if tracked else None,
                    excluded=tid in excluded_tmdbs,
                )
            )
        poster = (
            f"/api/v1/movies/media-cover/collections/{col.tmdb_collection_id}/poster"
            if col.poster_cached
            else col.poster_url
        )
        backdrop = (
            f"/api/v1/movies/media-cover/collections/{col.tmdb_collection_id}/backdrop"
            if col.backdrop_cached
            else col.backdrop_url
        )
        return MovieCollectionResponse(
            collection_id=col.collection_id,
            tmdb_collection_id=col.tmdb_collection_id,
            title=col.title,
            overview=col.overview,
            poster_url=poster,
            backdrop_url=backdrop,
            monitored=col.monitored,
            search_on_add=col.search_on_add,
            quality_profile_id=col.quality_profile_id,
            root_folder_id=col.root_folder_id,
            minimum_availability=cast(MinimumAvailability, col.minimum_availability),
            owned_count=owned,
            missing_count=missing,
            parts=parts,
        )

    async def update_collection(
        self,
        session: AsyncSession,
        collection_id: str,
        req: MovieCollectionUpdateRequest,
    ) -> MovieCollectionResponse:
        col = await session.get(MovieCollection, collection_id)
        if col is None:
            raise MovieNotFoundError(f"Collection '{collection_id}' not found.")
        if req.monitored is not None:
            col.monitored = req.monitored
        if req.search_on_add is not None:
            col.search_on_add = req.search_on_add
        if req.quality_profile_id is not None:
            col.quality_profile_id = req.quality_profile_id
        if req.root_folder_id is not None:
            col.root_folder_id = req.root_folder_id
        if req.minimum_availability is not None:
            col.minimum_availability = req.minimum_availability
        col.updated_at = utcnow()
        await session.commit()

        movies_by_tmdb = {
            m.tmdb_id: m for m in (await session.execute(select(Movie))).scalars().all()
        }
        excluded_tmdbs = {
            int(e)
            for e in (await session.execute(select(MovieImportExclusion.tmdb_id))).scalars().all()
        }
        return self._collection_to_response(col, movies_by_tmdb, excluded_tmdbs)

    async def add_missing_collection_movies(
        self,
        session: AsyncSession,
        collection_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> CollectionAddMissingResponse:
        col = await session.get(MovieCollection, collection_id)
        if col is None:
            raise MovieNotFoundError(f"Collection '{collection_id}' not found.")

        existing_tmdbs = {
            int(tid) for tid in (await session.execute(select(Movie.tmdb_id))).scalars().all()
        }
        excluded_tmdbs = {
            int(e)
            for e in (await session.execute(select(MovieImportExclusion.tmdb_id))).scalars().all()
        }
        raw_parts = json.loads(col.parts_json or "[]")
        added_ids: list[str] = []
        skipped_excluded = 0

        for part in raw_parts:
            if not isinstance(part, dict) or not part.get("tmdb_id"):
                continue
            tid = int(part["tmdb_id"])
            if tid in existing_tmdbs:
                continue
            if tid in excluded_tmdbs:
                skipped_excluded += 1
                continue
            created = await self.add_movie(
                session,
                MovieCreateRequest(
                    tmdb_id=tid,
                    quality_profile_id=col.quality_profile_id,
                    root_folder_id=col.root_folder_id,
                    minimum_availability=cast(MinimumAvailability, col.minimum_availability),
                    monitored=True,
                    search_on_add=col.search_on_add,
                ),
                transport=transport,
            )
            added_ids.append(created.movie_id)
            existing_tmdbs.add(tid)

        return CollectionAddMissingResponse(
            collection_id=col.collection_id,
            added_count=len(added_ids),
            skipped_excluded_count=skipped_excluded,
            movie_ids=added_ids,
        )

    # --- Wanted & Calendar (US4) ---

    async def list_wanted_missing(self, session: AsyncSession) -> list[MovieSummary]:
        all_movies = await self.list_movies(session, monitored=True)
        return [m for m in all_movies if not m.has_file and m.is_available]

    async def list_wanted_cutoff_unmet(self, session: AsyncSession) -> list[MovieSummary]:
        all_movies = await self.list_movies(session, monitored=True)
        return [m for m in all_movies if m.has_file and m.cutoff_unmet]

    async def batch_search_wanted(
        self,
        session: AsyncSession,
        req: WantedBatchSearchRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> WantedBatchSearchResponse:
        if req.scope == "missing":
            target_ids = [m.movie_id for m in await self.list_wanted_missing(session)]
        elif req.scope == "cutoff_unmet":
            target_ids = [m.movie_id for m in await self.list_wanted_cutoff_unmet(session)]
        else:
            target_ids = list(req.movie_ids)

        results: list[MovieAutoSearchResult] = []
        grabbed = 0
        for mid in target_ids:
            try:
                res = await self.auto_search_movie(mid, transport=transport)
                results.append(res)
                if res.status == "grabbed":
                    grabbed += 1
            except MovieNotFoundError:
                continue
        return WantedBatchSearchResponse(
            searched_count=len(results),
            grabbed_count=grabbed,
            results=results,
        )

    async def get_calendar_events(
        self,
        session: AsyncSession,
        *,
        start: date | None = None,
        end: date | None = None,
        include_unmonitored: bool = False,
    ) -> list[MovieCalendarEvent]:
        movies = list((await session.execute(select(Movie))).scalars().all())
        has_file_ids = {
            str(mid) for mid in (await session.execute(select(MovieFile.movie_id))).scalars().all()
        }
        return build_calendar_events(
            movies,
            movie_has_file=has_file_ids,
            start=start,
            end=end,
            include_unmonitored=include_unmonitored,
        )

    async def get_calendar_ics(
        self,
        session: AsyncSession,
        *,
        past_days: int = 30,
        future_days: int = 90,
        include_unmonitored: bool = False,
    ) -> str:
        today = datetime.now(tz=UTC).date()
        events = await self.get_calendar_events(
            session,
            start=today - timedelta(days=max(0, past_days)),
            end=today + timedelta(days=max(1, future_days)),
            include_unmonitored=include_unmonitored,
        )
        return render_icalendar(events)

    # --- Scheduled Background Jobs (FR-012) ---

    async def run_metadata_and_collections_refresh(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> dict[str, int]:
        refreshed = 0
        added_from_cols = 0
        async with self._db.session() as session:
            movie_ids = list((await session.execute(select(Movie.movie_id))).scalars().all())
            for mid in movie_ids:
                try:
                    await self.refresh_movie(session, mid, transport=transport)
                    refreshed += 1
                except Exception as exc:
                    logger.debug("movies_scheduled_refresh_skipped", movie_id=mid, error=str(exc))

            monitored_cols = list(
                (
                    await session.execute(
                        select(MovieCollection).where(MovieCollection.monitored.is_(True))
                    )
                )
                .scalars()
                .all()
            )
            for col in monitored_cols:
                try:
                    res = await self.add_missing_collection_movies(
                        session, col.collection_id, transport=transport
                    )
                    added_from_cols += res.added_count
                except Exception as exc:
                    logger.debug(
                        "movies_collection_auto_add_skipped",
                        collection_id=col.collection_id,
                        error=str(exc),
                    )
        return {"refreshed_movies": refreshed, "added_from_collections": added_from_cols}

    async def run_disk_sync(self) -> dict[str, int]:
        """Verify tracked MovieFiles exist on disk; preserve 'upgraded' while present (C2)."""
        verified = 0
        removed = 0
        async with self._db.session() as session:
            prefs = await self.get_preferences(session)
            movies = list((await session.execute(select(Movie))).scalars().all())
            files_by_movie = {
                f.movie_id: f
                for f in (await session.execute(select(MovieFile))).scalars().all()
            }
            for movie in movies:
                mfile = files_by_movie.get(movie.movie_id)
                if mfile is not None:
                    exists = await asyncio.to_thread(Path(mfile.absolute_path).exists)
                    if exists:
                        verified += 1
                        # Preserve 'upgraded' status while file remains on disk (C2)
                        movie.status = compute_movie_status(
                            has_file=True,
                            existing_status=movie.status,
                            monitored=movie.monitored,
                            minimum_availability=cast(
                                MinimumAvailability, movie.minimum_availability
                            ),
                            in_cinemas_at=movie.in_cinemas_at,
                            digital_release_at=movie.digital_release_at,
                            physical_release_at=movie.physical_release_at,
                            tmdb_status=movie.tmdb_status,
                            year=movie.year,
                            release_delay_days=prefs.release_delay_days,
                        )
                    else:
                        await session.delete(mfile)
                        removed += 1
                        movie.status = compute_movie_status(
                            has_file=False,
                            existing_status=None,
                            monitored=movie.monitored,
                            minimum_availability=cast(
                                MinimumAvailability, movie.minimum_availability
                            ),
                            in_cinemas_at=movie.in_cinemas_at,
                            digital_release_at=movie.digital_release_at,
                            physical_release_at=movie.physical_release_at,
                            tmdb_status=movie.tmdb_status,
                            year=movie.year,
                            release_delay_days=prefs.release_delay_days,
                        )
                else:
                    movie.status = compute_movie_status(
                        has_file=False,
                        existing_status=None,
                        monitored=movie.monitored,
                        minimum_availability=cast(MinimumAvailability, movie.minimum_availability),
                        in_cinemas_at=movie.in_cinemas_at,
                        digital_release_at=movie.digital_release_at,
                        physical_release_at=movie.physical_release_at,
                        tmdb_status=movie.tmdb_status,
                        year=movie.year,
                        release_delay_days=prefs.release_delay_days,
                    )
            await session.commit()
        return {"verified_files": verified, "missing_files_removed": removed}
