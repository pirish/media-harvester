"""Books (eBooks) Domain Service (`010-media-books`, FR-001..FR-012, Q1..Q5)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, cast

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.decisions.models import DecisionContext
from media_harvester.core.decisions.parser import normalize_search_text
from media_harvester.core.decisions.service import DecisionProfileService
from media_harvester.core.decisions.specifications import canonicalize_language
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.events import EventBus
from media_harvester.core.importing.models import (
    ImportResultDTO,
    ImportSettingsDTO,
    TrackedLibraryFileDTO,
    TransferMode,
)
from media_harvester.core.importing.service import ImportPipelineService
from media_harvester.core.importing.transfer import _move_to_recycle_bin, _prune_empty_dirs
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.plugins.contracts import (
    MetadataProviderPlugin,
    MetadataSearchResult,
    PluginContext,
    ReleaseCandidate,
    SearchQuery,
)
from media_harvester.core.plugins.guard import PluginExecutionGuard
from media_harvester.core.plugins.service import PluginInstanceService, ResolvedPluginInstance
from media_harvester.media.books.calendar import render_books_ics
from media_harvester.media.books.db_models import (
    BookAuthorRow,
    BookEditionRow,
    BookFileRow,
    BookMetadataProfileRow,
    BookRootFolderRow,
    BookRow,
    BookSeriesRow,
    BooksNamingConfigRow,
)
from media_harvester.media.books.ebook_probe import EbookProbeResult, probe_ebook_file
from media_harvester.media.books.health import BOOKS_METADATA_PLUGIN_IDS, BooksHealthCheck
from media_harvester.media.books.metadata_providers import (
    cover_cache_dir,
    deduplicate_editions,
    fetch_and_cache_cover,
)
from media_harvester.media.books.monitoring import (
    EditionCandidateInfo,
    MetadataProfileRules,
    compute_edition_completeness_score,
    is_omnibus_or_box_set,
    normalize_isbn_pair,
    parse_series_position_num,
    select_best_edition_id,
    should_monitor_book_on_add,
)
from media_harvester.media.books.naming import (
    BookNamingContext,
    compute_author_sort_name,
    preview_books_naming,
    render_author_folder,
    render_book_relative_path,
)
from media_harvester.media.books.parser import BooksMediaParser
from media_harvester.media.books.scanner import discover_book_files_readonly
from media_harvester.media.books.schemas import (
    AddAuthorOrBookRequest,
    AuthorBulkDeleteRequest,
    AuthorBulkEditRequest,
    AuthorDetailDTO,
    AuthorSummaryDTO,
    AuthorUpdateRequest,
    BookBulkEditRequest,
    BookDetailDTO,
    BookEditionDTO,
    BookFileDTO,
    BookGrabRequest,
    BookLookupEditionDTO,
    BookLookupResponse,
    BookLookupResultDTO,
    BookMetadataProfileCreate,
    BookMetadataProfileDTO,
    BookMetadataProfileUpdate,
    BookMonitorPolicy,
    BookReleasesResponse,
    BookRootFolderCreate,
    BookRootFolderDTO,
    BooksCalendarEntryDTO,
    BookSearchResultDTO,
    BookSeriesDTO,
    BooksImportResultDTO,
    BooksManualImportRequest,
    BooksNamingConfigDTO,
    BooksNamingConfigUpdate,
    BooksNamingPreviewRequest,
    BooksNamingPreviewResponse,
    BookStatus,
    BookSummaryDTO,
    BookUpdateRequest,
    BulkOperationResultDTO,
    DiskSyncResultDTO,
    LibraryImportCandidateDTO,
    LibraryImportCommitRequest,
    LibraryImportCommitResponse,
    LibraryImportScanRequest,
    LibraryImportScanResponse,
    MultiFormatPolicy,
    OrganizeApplyResponse,
    OrganizeChangeDTO,
    OrganizePreviewRequest,
    OrganizePreviewResponse,
    SeriesUpdateRequest,
    WantedSearchRequest,
)
from media_harvester.media.books.strategy import FORMAT_TO_QUALITY_ID, BooksImportStrategy

logger = structlog.get_logger(__name__)


class BooksNotFoundError(Exception):
    pass


class BooksConflictError(Exception):
    pass


class BooksMetadataUnavailableError(Exception):
    pass


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _json_dict(raw: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _json_str_list(raw: str | None) -> list[str]:
    try:
        parsed = json.loads(raw or "[]")
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _parse_iso_date(raw: str | date | None) -> date | None:
    if isinstance(raw, date):
        return raw
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _sort_title(title: str) -> str:
    low = title.strip().lower()
    for prefix in ("the ", "a ", "an "):
        if low.startswith(prefix):
            return low[len(prefix) :].strip()
    return low


def _cover_url(cache_key: str | None) -> str | None:
    return f"/api/v1/books/artwork/{cache_key}" if cache_key else None


def _disk_stats_sync(path_str: str) -> tuple[bool, int | None, int | None]:
    p = Path(path_str)
    if not p.exists() or not p.is_dir():
        return (False, None, None)
    try:
        usage = shutil.disk_usage(p)
        return (True, int(usage.free), int(usage.total))
    except OSError:
        return (True, None, None)


def _discover_download_files_sync(source_path: Path) -> list[tuple[Path, int]]:
    if not source_path.exists():
        return []
    if source_path.is_file():
        return [(source_path, source_path.stat().st_size)]
    found: list[tuple[Path, int]] = []
    for entry in sorted(source_path.rglob("*")):
        if entry.is_file():
            with contextlib.suppress(OSError):
                found.append((entry, entry.stat().st_size))
    return found


def _resolve_dir_sync(raw_path: str) -> tuple[str, bool]:
    p = Path(raw_path.strip()).expanduser().resolve()
    return (str(p), p.exists() and p.is_dir())


def _resolve_file_sync(raw_path: str) -> tuple[Path, bool]:
    p = Path(raw_path.strip()).expanduser().resolve()
    return (p, p.exists() and p.is_file())


def _is_dir_sync(path: Path) -> bool:
    return path.is_dir()


def _remove_file_respecting_recycle_sync(
    file_path: Path,
    *,
    relative_path: str,
    root_path: Path,
    recycle_bin: str | None,
) -> Path | None:
    if not file_path.exists():
        return None
    recycled: Path | None = None
    if recycle_bin and recycle_bin.strip():
        recycled = _move_to_recycle_bin(
            file_path,
            relative_path=relative_path,
            recycle_bin_root=Path(recycle_bin.strip()),
        )
    else:
        file_path.unlink(missing_ok=True)
    _prune_empty_dirs(file_path.parent, stop_at=root_path)
    return recycled


class BooksService:
    """Orchestrates all Books domain operations strictly within the `books` slice."""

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
        parser: BooksMediaParser | None = None,
        strategy: BooksImportStrategy | None = None,
        health_check: BooksHealthCheck | None = None,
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
        self._parser = parser or BooksMediaParser()
        self._strategy = strategy or BooksImportStrategy()
        self._health_check = health_check

    # ------------------------------------------------------------------
    # Startup Seeding (Strictly When `books` Is Enabled)
    # ------------------------------------------------------------------

    async def seed_defaults(self, session: AsyncSession) -> None:
        """Seed starter BookMetadataProfiles, BooksNamingConfig & zero-key OpenLibrary plugin."""
        existing_profiles = (await session.execute(select(BookMetadataProfileRow))).scalars().all()
        if not existing_profiles:
            session.add(
                BookMetadataProfileRow(
                    name="Standard English",
                    is_default=True,
                    allowed_languages_json='["en"]',
                    min_pages=30,
                    skip_missing_isbn=False,
                    skip_summaries=True,
                    skip_box_sets=False,
                )
            )
            session.add(
                BookMetadataProfileRow(
                    name="All Editions",
                    is_default=False,
                    allowed_languages_json="[]",
                    min_pages=0,
                    skip_missing_isbn=False,
                    skip_summaries=False,
                    skip_box_sets=False,
                )
            )

        naming_row = await session.get(BooksNamingConfigRow, "books")
        if naming_row is None:
            session.add(BooksNamingConfigRow(id="books"))

        # Seed zero-key OpenLibrary metadata provider instance if none configured
        resolved_meta = await self._plugin_service.resolve_instances(
            session, category="metadata", media_type="books"
        )
        if not any(r.dto.plugin_id in BOOKS_METADATA_PLUGIN_IDS for r in resolved_meta):
            with contextlib.suppress(Exception):
                await self._plugin_service.create_instance(
                    session,
                    plugin_id="books.openlibrary",
                    display_name="OpenLibrary (Default)",
                    settings={"priority": 10, "rate_limit_per_second": 2.0},
                    enabled=True,
                    media_types=["books"],
                )
        await session.commit()

    # ------------------------------------------------------------------
    # Priority-Ordered Metadata Provider Orchestration (`Q1`)
    # ------------------------------------------------------------------

    async def _list_enabled_metadata_providers(
        self,
        session: AsyncSession,
    ) -> list[tuple[ResolvedPluginInstance, MetadataProviderPlugin[Any], Any, int]]:
        instances = await self._plugin_service.resolve_instances(
            session, category="metadata", media_type="books"
        )
        resolved: list[tuple[ResolvedPluginInstance, MetadataProviderPlugin[Any], Any, int]] = []
        for inst in instances:
            if not inst.dto.enabled or inst.dto.plugin_id not in BOOKS_METADATA_PLUGIN_IDS:
                continue
            plugin_obj = inst.plugin_cls()
            if not isinstance(plugin_obj, MetadataProviderPlugin):
                continue
            cfg = inst.validated_config
            prio = int(getattr(cfg, "priority", 50))
            resolved.append((inst, plugin_obj, cfg, prio))

        resolved.sort(key=lambda item: (item[3], item[0].dto.plugin_id))
        return resolved

    async def lookup_metadata(
        self,
        query: str,
        *,
        mode: Literal["auto", "isbn", "title", "author"] = "auto",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> BookLookupResponse:
        """Query enabled Book Metadata Providers in priority order with fallback (`Q1`)."""
        async with self._db.session() as session:
            providers = await self._list_enabled_metadata_providers(session)
            existing_authors = (await session.execute(select(BookAuthorRow))).scalars().all()
            existing_books = (await session.execute(select(BookRow))).scalars().all()

        if not providers:
            msg = "No enabled Book Metadata Providers configured."
            if self._health_check:
                self._health_check.set_metadata_warning(msg)
            return BookLookupResponse(query=query, provider_used=None, results=[], warnings=[msg])

        author_by_ext: dict[str, str] = {}
        for a in existing_authors:
            for val in _json_dict(a.external_ids_json).values():
                if val:
                    author_by_ext[str(val)] = a.id
        book_by_ext: dict[str, str] = {}
        for b in existing_books:
            for val in _json_dict(b.external_ids_json).values():
                if val:
                    book_by_ext[str(val)] = b.id

        warnings: list[str] = []
        raw_results: list[MetadataSearchResult] = []
        provider_used: str | None = None

        async with httpx.AsyncClient(transport=transport, timeout=15.0) as http_client:
            for inst, plugin_obj, cfg, _prio in providers:
                ctx = PluginContext(
                    instance_id=inst.dto.instance_id,
                    plugin_id=inst.dto.plugin_id,
                    http_client=http_client,
                    logger=logger,
                )

                async def _do_search(
                    _p: MetadataProviderPlugin[Any] = plugin_obj,
                    _c: Any = cfg,
                    _ctx: PluginContext = ctx,
                ) -> list[MetadataSearchResult]:
                    return await _p.search(_c, _ctx, query, "books")

                try:
                    found = await self._plugin_guard.execute(
                        instance_id=inst.dto.instance_id,
                        operation=_do_search,
                        media_type="books",
                    )
                    if found:
                        raw_results = found
                        provider_used = inst.dto.plugin_id
                        if self._health_check:
                            self._health_check.set_metadata_warning(None)
                        break
                    warnings.append(
                        f"{inst.dto.display_name} returned no matches; trying fallback provider."
                    )
                except Exception as exc:
                    warn_msg = f"Metadata provider '{inst.dto.display_name}' failed: {exc}"
                    warnings.append(warn_msg)
                    if self._health_check:
                        self._health_check.set_metadata_warning(warn_msg)

            out: list[BookLookupResultDTO] = []
            for item in raw_results:
                extra = item.extra or {}
                src_cover = extra.get("cover_url")
                cache_key = await fetch_and_cache_cover(
                    data_dir=self._config.data_dir,
                    source_url=str(src_cover) if src_cover else None,
                    http_client=http_client,
                )
                editions_dto: list[BookLookupEditionDTO] = []
                for ed in extra.get("editions") or []:
                    ed_cov_key = cache_key
                    if ed.get("cover_url") and ed.get("cover_url") != src_cover:
                        ed_cov_key = await fetch_and_cache_cover(
                            data_dir=self._config.data_dir,
                            source_url=str(ed["cover_url"]),
                            http_client=http_client,
                        )
                    editions_dto.append(
                        BookLookupEditionDTO(
                            external_id=ed.get("external_id"),
                            isbn10=ed.get("isbn10"),
                            isbn13=ed.get("isbn13"),
                            asin=ed.get("asin"),
                            title=str(ed.get("title") or item.title),
                            edition_notes=str(ed.get("edition_notes") or ""),
                            language=str(ed.get("language") or "en"),
                            publisher=str(ed.get("publisher") or ""),
                            page_count=ed.get("page_count"),
                            publication_date=_parse_iso_date(ed.get("publication_date")),
                            format_type=str(ed.get("format_type") or "ebook"),
                            cover_url=_cover_url(ed_cov_key),
                            completeness_score=int(ed.get("completeness_score") or 0),
                        )
                    )
                a_ext = extra.get("author_external_id")
                existing_b_id = book_by_ext.get(item.external_id)
                existing_a_id = author_by_ext.get(str(a_ext)) if a_ext else None
                out.append(
                    BookLookupResultDTO(
                        provider=str(extra.get("provider") or provider_used or "openlibrary"),
                        result_type="book",
                        external_id=item.external_id,
                        author_external_id=str(a_ext) if a_ext else None,
                        author_name=str(extra.get("author_name") or "Unknown Author"),
                        title=item.title,
                        overview=item.overview,
                        release_year=item.year,
                        release_date=date(item.year, 1, 1) if item.year else None,
                        series_title=extra.get("series_title"),
                        series_position=extra.get("series_position"),
                        isbn10=extra.get("isbn10"),
                        isbn13=extra.get("isbn13"),
                        language=str(extra.get("language") or "en"),
                        page_count=extra.get("page_count"),
                        cover_url=_cover_url(cache_key),
                        in_library=bool(existing_b_id),
                        existing_author_id=existing_a_id,
                        existing_book_id=existing_b_id,
                        editions=editions_dto,
                    )
                )

        return BookLookupResponse(
            query=query,
            provider_used=provider_used,
            results=out,
            warnings=warnings,
        )

    def get_cached_cover_path(self, cache_key: str) -> Path:
        safe = "".join(c for c in cache_key if c.isalnum())
        if not safe or safe != cache_key:
            raise BooksNotFoundError("Invalid cover artwork key.")
        target = cover_cache_dir(self._config.data_dir) / f"{safe}.jpg"
        if not target.exists():
            raise BooksNotFoundError(f"Cover artwork '{cache_key}' not found in cache.")
        return target

    # ------------------------------------------------------------------
    # Root Folders (`FR-010`)
    # ------------------------------------------------------------------

    async def list_root_folders(self) -> list[BookRootFolderDTO]:
        async with self._db.session() as session:
            rows = (
                (await session.execute(select(BookRootFolderRow).order_by(BookRootFolderRow.path)))
                .scalars()
                .all()
            )
        out: list[BookRootFolderDTO] = []
        for row in rows:
            accessible, free_b, total_b = await asyncio.to_thread(_disk_stats_sync, row.path)
            out.append(
                BookRootFolderDTO(
                    id=row.id,
                    path=row.path,
                    label=row.label,
                    is_default=row.is_default,
                    accessible=accessible,
                    free_space_bytes=free_b,
                    total_space_bytes=total_b,
                    created_at=_ensure_utc(row.created_at),
                    updated_at=_ensure_utc(row.updated_at),
                )
            )
        return out

    async def create_root_folder(self, req: BookRootFolderCreate) -> BookRootFolderDTO:
        norm_path, is_valid_dir = await asyncio.to_thread(_resolve_dir_sync, req.path)
        if not is_valid_dir:
            raise ValueError(
                f"Books root folder path does not exist or is not a directory: {norm_path}"
            )
        p = Path(norm_path)

        async with self._db.session() as session:
            existing = (
                await session.execute(
                    select(BookRootFolderRow).where(BookRootFolderRow.path == norm_path)
                )
            ).scalar_one_or_none()
            if existing is not None:
                raise BooksConflictError(f"Books root folder '{norm_path}' already exists.")

            all_rows = (await session.execute(select(BookRootFolderRow))).scalars().all()
            make_default = req.is_default or len(all_rows) == 0
            if make_default:
                for rf in all_rows:
                    rf.is_default = False

            row = BookRootFolderRow(
                path=norm_path,
                label=req.label.strip() or p.name or norm_path,
                is_default=make_default,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)

        accessible, free_b, total_b = await asyncio.to_thread(_disk_stats_sync, row.path)
        return BookRootFolderDTO(
            id=row.id,
            path=row.path,
            label=row.label,
            is_default=row.is_default,
            accessible=accessible,
            free_space_bytes=free_b,
            total_space_bytes=total_b,
            created_at=_ensure_utc(row.created_at),
            updated_at=_ensure_utc(row.updated_at),
        )

    async def delete_root_folder(self, root_folder_id: str) -> None:
        async with self._db.session() as session:
            row = await session.get(BookRootFolderRow, root_folder_id)
            if row is None:
                raise BooksNotFoundError(f"Books root folder '{root_folder_id}' not found.")
            in_use = (
                await session.execute(
                    select(func.count())
                    .select_from(BookAuthorRow)
                    .where(BookAuthorRow.root_folder_id == root_folder_id)
                )
            ).scalar_one()
            if in_use > 0:
                raise BooksConflictError(
                    "Cannot delete Books root folder while authors are assigned to it."
                )
            await session.delete(row)
            await session.commit()

    # ------------------------------------------------------------------
    # Book Metadata Profiles & Immediate Unowned Re-evaluation (`FR-003`, `Q4`)
    # ------------------------------------------------------------------

    @staticmethod
    def _profile_to_dto(row: BookMetadataProfileRow) -> BookMetadataProfileDTO:
        return BookMetadataProfileDTO(
            id=row.id,
            name=row.name,
            is_default=row.is_default,
            allowed_languages=_json_str_list(row.allowed_languages_json),
            min_pages=row.min_pages,
            skip_missing_isbn=row.skip_missing_isbn,
            skip_summaries=row.skip_summaries,
            skip_box_sets=row.skip_box_sets,
            created_at=_ensure_utc(row.created_at),
            updated_at=_ensure_utc(row.updated_at),
        )

    async def list_metadata_profiles(self) -> list[BookMetadataProfileDTO]:
        async with self._db.session() as session:
            rows = (
                (
                    await session.execute(
                        select(BookMetadataProfileRow).order_by(BookMetadataProfileRow.name)
                    )
                )
                .scalars()
                .all()
            )
        return [self._profile_to_dto(r) for r in rows]

    async def create_metadata_profile(
        self, req: BookMetadataProfileCreate
    ) -> BookMetadataProfileDTO:
        async with self._db.session() as session:
            dup = (
                await session.execute(
                    select(BookMetadataProfileRow).where(
                        BookMetadataProfileRow.name == req.name.strip()
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise BooksConflictError(f"Book Metadata Profile '{req.name}' already exists.")
            if req.is_default:
                for other in (
                    (await session.execute(select(BookMetadataProfileRow))).scalars().all()
                ):
                    other.is_default = False
            langs = [canonicalize_language(x)[0] for x in req.allowed_languages if x.strip()]
            row = BookMetadataProfileRow(
                name=req.name.strip(),
                is_default=req.is_default,
                allowed_languages_json=json.dumps(langs),
                min_pages=req.min_pages,
                skip_missing_isbn=req.skip_missing_isbn,
                skip_summaries=req.skip_summaries,
                skip_box_sets=req.skip_box_sets,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
        return self._profile_to_dto(row)

    async def _reevaluate_unowned_books_for_author(
        self,
        session: AsyncSession,
        author: BookAuthorRow,
        profile: BookMetadataProfileRow,
    ) -> int:
        """Clarification Q4: re-evaluate ONLY unowned books (file_count == 0) immediately."""
        rules = MetadataProfileRules.from_json(
            allowed_languages_json=profile.allowed_languages_json,
            min_pages=profile.min_pages,
            skip_missing_isbn=profile.skip_missing_isbn,
            skip_summaries=profile.skip_summaries,
            skip_box_sets=profile.skip_box_sets,
        )
        books = (
            (await session.execute(select(BookRow).where(BookRow.author_id == author.id)))
            .scalars()
            .all()
        )
        if not books:
            return 0

        book_ids = [b.id for b in books]
        file_counts_rows = (
            await session.execute(
                select(BookFileRow.book_id, func.count(BookFileRow.id))
                .where(BookFileRow.book_id.in_(book_ids))
                .group_by(BookFileRow.book_id)
            )
        ).all()
        owned_ids = {row[0] for row in file_counts_rows if int(row[1]) > 0}

        ed_rows = (
            (
                await session.execute(
                    select(BookEditionRow).where(BookEditionRow.book_id.in_(book_ids))
                )
            )
            .scalars()
            .all()
        )
        editions_by_book: dict[str, list[EditionCandidateInfo]] = {}
        for ed in ed_rows:
            editions_by_book.setdefault(ed.book_id, []).append(
                EditionCandidateInfo(
                    edition_id=ed.id,
                    title=ed.title,
                    language=ed.language,
                    isbn10=ed.isbn10,
                    isbn13=ed.isbn13,
                    page_count=ed.page_count,
                    completeness_score=ed.completeness_score,
                )
            )

        updated = 0
        for book in books:
            if book.id in owned_ids:
                # Q4: leave already-owned books completely untouched
                continue
            qualifies, best_ed_id = select_best_edition_id(
                editions_by_book.get(book.id, []),
                rules,
                book_title=book.title,
                current_selected_id=book.selected_edition_id,
            )
            changed = False
            desired_monitored = (
                qualifies if author.monitored and author.monitor_policy != "none" else False
            )
            if book.monitored != desired_monitored:
                book.monitored = desired_monitored
                changed = True
            if best_ed_id != book.selected_edition_id and best_ed_id is not None:
                book.selected_edition_id = best_ed_id
                changed = True
            if changed:
                updated += 1
        return updated

    async def update_metadata_profile(
        self,
        profile_id: str,
        req: BookMetadataProfileUpdate,
    ) -> BookMetadataProfileDTO:
        async with self._db.session() as session:
            row = await session.get(BookMetadataProfileRow, profile_id)
            if row is None:
                raise BooksNotFoundError(f"Book Metadata Profile '{profile_id}' not found.")
            if req.name is not None:
                row.name = req.name.strip()
            if req.is_default is True:
                for other in (
                    (await session.execute(select(BookMetadataProfileRow))).scalars().all()
                ):
                    other.is_default = other.id == profile_id
            elif req.is_default is False:
                row.is_default = False
            if req.allowed_languages is not None:
                langs = [canonicalize_language(x)[0] for x in req.allowed_languages if x.strip()]
                row.allowed_languages_json = json.dumps(langs)
            if req.min_pages is not None:
                row.min_pages = req.min_pages
            if req.skip_missing_isbn is not None:
                row.skip_missing_isbn = req.skip_missing_isbn
            if req.skip_summaries is not None:
                row.skip_summaries = req.skip_summaries
            if req.skip_box_sets is not None:
                row.skip_box_sets = req.skip_box_sets

            # Q4: Immediately re-evaluate unowned books across all authors using this profile
            authors = (
                (
                    await session.execute(
                        select(BookAuthorRow).where(BookAuthorRow.metadata_profile_id == profile_id)
                    )
                )
                .scalars()
                .all()
            )
            for author in authors:
                await self._reevaluate_unowned_books_for_author(session, author, row)

            await session.commit()
            await session.refresh(row)
        return self._profile_to_dto(row)

    async def delete_metadata_profile(self, profile_id: str) -> None:
        async with self._db.session() as session:
            row = await session.get(BookMetadataProfileRow, profile_id)
            if row is None:
                raise BooksNotFoundError(f"Book Metadata Profile '{profile_id}' not found.")
            in_use = (
                await session.execute(
                    select(func.count())
                    .select_from(BookAuthorRow)
                    .where(BookAuthorRow.metadata_profile_id == profile_id)
                )
            ).scalar_one()
            if in_use > 0:
                raise BooksConflictError(
                    "Cannot delete Book Metadata Profile while authors are assigned to it."
                )
            await session.delete(row)
            await session.commit()

    # ------------------------------------------------------------------
    # Books Naming & Multi-Format Bundle Settings (`FR-008`, `FR-009`, `Q2`)
    # ------------------------------------------------------------------

    @staticmethod
    def _naming_to_dto(row: BooksNamingConfigRow) -> BooksNamingConfigDTO:
        return BooksNamingConfigDTO(
            rename_books=row.rename_books,
            flat_folder_mode=row.flat_folder_mode,
            author_folder_format=row.author_folder_format,
            book_folder_format=row.book_folder_format,
            book_file_format=row.book_file_format,
            illegal_char_replacement=row.illegal_char_replacement,
            multi_format_policy=cast(MultiFormatPolicy, row.multi_format_policy),
            updated_at=_ensure_utc(row.updated_at),
        )

    async def _get_naming_row(self, session: AsyncSession) -> BooksNamingConfigRow:
        row = await session.get(BooksNamingConfigRow, "books")
        if row is None:
            row = BooksNamingConfigRow(id="books")
            session.add(row)
            await session.flush()
        return row

    async def get_naming_config(self) -> BooksNamingConfigDTO:
        async with self._db.session() as session:
            row = await self._get_naming_row(session)
            await session.commit()
            return self._naming_to_dto(row)

    async def update_naming_config(self, req: BooksNamingConfigUpdate) -> BooksNamingConfigDTO:
        async with self._db.session() as session:
            row = await self._get_naming_row(session)
            if req.rename_books is not None:
                row.rename_books = req.rename_books
            if req.flat_folder_mode is not None:
                row.flat_folder_mode = req.flat_folder_mode
            if req.author_folder_format is not None:
                row.author_folder_format = req.author_folder_format
            if req.book_folder_format is not None:
                row.book_folder_format = req.book_folder_format
            if req.book_file_format is not None:
                row.book_file_format = req.book_file_format
            if req.illegal_char_replacement is not None:
                row.illegal_char_replacement = req.illegal_char_replacement
            if req.multi_format_policy is not None:
                row.multi_format_policy = req.multi_format_policy
            await session.commit()
            await session.refresh(row)
            return self._naming_to_dto(row)

    def preview_naming(self, req: BooksNamingPreviewRequest) -> BooksNamingPreviewResponse:
        dto = BooksNamingConfigDTO(
            flat_folder_mode=req.flat_folder_mode,
            author_folder_format=req.author_folder_format,
            book_folder_format=req.book_folder_format,
            book_file_format=req.book_file_format,
            illegal_char_replacement=req.illegal_char_replacement,
        )
        return preview_books_naming(dto)

    # ------------------------------------------------------------------
    # Quality & Cutoff Helpers (`Q2`)
    # ------------------------------------------------------------------

    async def _load_quality_rank_and_cutoff(
        self,
        session: AsyncSession,
    ) -> tuple[dict[str, dict[str, int]], dict[str, int], dict[str, set[str]]]:
        profiles = await self._decision_service.list_quality_profiles(session, "books")
        if not profiles:
            await self._decision_service.seed_defaults_for_media_type(session, "books")
            profiles = await self._decision_service.list_quality_profiles(session, "books")
        rank_by_profile: dict[str, dict[str, int]] = {}
        cutoff_by_profile: dict[str, int] = {}
        allowed_by_profile: dict[str, set[str]] = {}
        for prof in profiles:
            rmap: dict[str, int] = {}
            allowed: set[str] = set()
            cutoff_rank = 0
            for idx, item in enumerate(prof.items, start=1):
                for qid in item.quality_ids:
                    rmap[qid] = idx
                    if item.allowed:
                        allowed.add(qid)
                if item.id == prof.cutoff_quality_id or prof.cutoff_quality_id in item.quality_ids:
                    cutoff_rank = idx
            rank_by_profile[prof.profile_id] = rmap
            cutoff_by_profile[prof.profile_id] = cutoff_rank
            allowed_by_profile[prof.profile_id] = allowed
        return (rank_by_profile, cutoff_by_profile, allowed_by_profile)

    def _compute_book_summary(
        self,
        book: BookRow,
        *,
        author_name: str,
        series_map: dict[str, BookSeriesRow],
        editions_by_book: dict[str, list[BookEditionRow]],
        files_by_book: dict[str, list[BookFileRow]],
        downloading_book_ids: set[str],
        quality_ranks: dict[str, int],
        cutoff_rank: int,
    ) -> BookSummaryDTO:
        files = files_by_book.get(book.id, [])
        editions = editions_by_book.get(book.id, [])
        sel_ed = next((e for e in editions if e.id == book.selected_edition_id), None)
        if sel_ed is None and editions:
            sel_ed = max(editions, key=lambda e: e.completeness_score)

        # Q2: Cutoff evaluated against highest-ranked owned BookFile
        best_file: BookFileRow | None = None
        best_rank = 0
        for bf in files:
            r = quality_ranks.get(bf.quality_id, 0)
            if best_file is None or r > best_rank:
                best_file = bf
                best_rank = r

        cutoff_met = bool(best_file is not None and (cutoff_rank <= 0 or best_rank >= cutoff_rank))
        today = date.today()
        status: BookStatus
        if files:
            status = "owned"
        elif book.id in downloading_book_ids:
            status = "downloading"
        elif book.release_date is not None and book.release_date > today:
            status = "unreleased"
        elif book.monitored:
            status = "missing"
        else:
            status = "unmonitored"

        ser = series_map.get(book.series_id) if book.series_id else None
        owned_formats = sorted({f.format for f in files})
        return BookSummaryDTO(
            id=book.id,
            author_id=book.author_id,
            author_name=author_name,
            series_id=book.series_id,
            series_title=ser.title if ser else None,
            series_position=book.series_position,
            series_position_num=book.series_position_num,
            external_ids={str(k): str(v) for k, v in _json_dict(book.external_ids_json).items()},
            local_only=book.local_only,
            title=book.title,
            sort_title=book.sort_title,
            overview=book.overview,
            release_date=book.release_date,
            release_year=book.release_year,
            is_omnibus=book.is_omnibus,
            cover_url=_cover_url(
                book.cover_cache_key or (sel_ed.cover_cache_key if sel_ed else None)
            ),
            monitored=book.monitored,
            selected_edition_id=book.selected_edition_id,
            selected_edition_isbn13=sel_ed.isbn13 if sel_ed else None,
            selected_edition_language=sel_ed.language if sel_ed else "en",
            status=status,
            owned_formats=owned_formats,
            best_quality_id=best_file.quality_id if best_file else None,
            best_quality_title=best_file.quality_title if best_file else None,
            cutoff_met=cutoff_met,
            file_count=len(files),
            size_bytes=sum(f.size_bytes for f in files),
            tags=_json_str_list(book.tags_json),
        )

    async def _active_downloading_book_ids(self) -> set[str]:
        async with self._db.session() as session:
            items = await self._download_service.list_queue(session, "books")
        return {
            it.media_item_id
            for it in items
            if it.media_item_id and it.status not in ("imported", "failed", "removed")
        }

    # ------------------------------------------------------------------
    # Add Author / Book / ISBN & Refresh Metadata (`FR-006`, `US1`)
    # ------------------------------------------------------------------

    async def _resolve_defaults(
        self,
        session: AsyncSession,
        *,
        root_folder_id: str | None,
        quality_profile_id: str | None,
        metadata_profile_id: str | None,
    ) -> tuple[BookRootFolderRow, str, BookMetadataProfileRow]:
        rf: BookRootFolderRow | None = None
        if root_folder_id:
            rf = await session.get(BookRootFolderRow, root_folder_id)
        if rf is None:
            rf = (
                (
                    await session.execute(
                        select(BookRootFolderRow).order_by(BookRootFolderRow.is_default.desc())
                    )
                )
                .scalars()
                .first()
            )
        if rf is None:
            raise ValueError("No Books Root Folder configured. Add a Books Root Folder first.")

        qprofiles = await self._decision_service.list_quality_profiles(session, "books")
        if not qprofiles:
            await self._decision_service.seed_defaults_for_media_type(session, "books")
            qprofiles = await self._decision_service.list_quality_profiles(session, "books")
        qp_id = quality_profile_id
        if not qp_id or not any(p.profile_id == qp_id for p in qprofiles):
            default_qp = next((p for p in qprofiles if p.is_default), qprofiles[0])
            qp_id = default_qp.profile_id

        mp: BookMetadataProfileRow | None = None
        if metadata_profile_id:
            mp = await session.get(BookMetadataProfileRow, metadata_profile_id)
        if mp is None:
            mp = (
                (
                    await session.execute(
                        select(BookMetadataProfileRow).order_by(
                            BookMetadataProfileRow.is_default.desc()
                        )
                    )
                )
                .scalars()
                .first()
            )
        if mp is None:
            await self.seed_defaults(session)
            mp = (await session.execute(select(BookMetadataProfileRow))).scalars().first()
            assert mp is not None

        return (rf, qp_id, mp)

    async def _fetch_provider_entity(
        self,
        session: AsyncSession,
        *,
        external_id: str,
        preferred_provider: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> dict[str, Any] | None:
        providers = await self._list_enabled_metadata_providers(session)
        if preferred_provider:
            providers.sort(
                key=lambda item: (
                    0 if item[0].dto.plugin_id.endswith(preferred_provider) else 1,
                    item[3],
                )
            )
        async with httpx.AsyncClient(transport=transport, timeout=15.0) as http_client:
            for inst, plugin_obj, cfg, _prio in providers:
                ctx = PluginContext(
                    instance_id=inst.dto.instance_id,
                    plugin_id=inst.dto.plugin_id,
                    http_client=http_client,
                    logger=logger,
                )

                async def _do_get(
                    _p: MetadataProviderPlugin[Any] = plugin_obj,
                    _c: Any = cfg,
                    _ctx: PluginContext = ctx,
                ) -> dict[str, Any] | None:
                    return await _p.get_by_id(_c, _ctx, external_id, "books")

                try:
                    data = await self._plugin_guard.execute(
                        instance_id=inst.dto.instance_id,
                        operation=_do_get,
                        media_type="books",
                    )
                    if data:
                        return data
                except Exception:
                    continue
        return None

    async def add_author_or_book(
        self,
        req: AddAuthorOrBookRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AuthorDetailDTO:
        """Add an Author (and/or specific Book/ISBN) with full series, editions & monitoring."""
        lookup_book_data: dict[str, Any] | None = None
        lookup_author_data: dict[str, Any] | None = None
        selected_book_ext = req.book_external_id
        author_ext = req.author_external_id
        author_name = (req.author_name or "").strip()
        book_title = (req.book_title or "").strip()

        # If ISBN provided without external IDs, resolve via priority metadata lookup
        if req.isbn and not selected_book_ext:
            lres = await self.lookup_metadata(req.isbn, mode="isbn", transport=transport)
            if lres.results:
                top = lres.results[0]
                selected_book_ext = top.external_id
                author_ext = author_ext or top.author_external_id
                author_name = author_name or top.author_name
                book_title = book_title or top.title

        async with self._db.session() as session:
            if selected_book_ext:
                lookup_book_data = await self._fetch_provider_entity(
                    session,
                    external_id=selected_book_ext,
                    preferred_provider=req.provider,
                    transport=transport,
                )
                if lookup_book_data:
                    author_ext = author_ext or lookup_book_data.get("author_external_id")
                    author_name = author_name or str(lookup_book_data.get("author_name") or "")
                    book_title = book_title or str(lookup_book_data.get("title") or "")

            if author_ext:
                lookup_author_data = await self._fetch_provider_entity(
                    session,
                    external_id=author_ext,
                    preferred_provider=req.provider,
                    transport=transport,
                )
                if lookup_author_data:
                    author_name = str(lookup_author_data.get("name") or author_name)

            if not author_name:
                author_name = "Unknown Author"

            rf, qp_id, mp = await self._resolve_defaults(
                session,
                root_folder_id=req.root_folder_id,
                quality_profile_id=req.quality_profile_id,
                metadata_profile_id=req.metadata_profile_id,
            )
            naming_row = await self._get_naming_row(session)
            naming_dto = self._naming_to_dto(naming_row)

            # Reuse existing Author if already tracked by external ID or exact name
            all_authors = (await session.execute(select(BookAuthorRow))).scalars().all()
            author_row: BookAuthorRow | None = None
            for existing in all_authors:
                ext_map = _json_dict(existing.external_ids_json)
                if author_ext and author_ext in ext_map.values():
                    author_row = existing
                    break
                if existing.name.strip().lower() == author_name.lower():
                    author_row = existing
                    break

            async with httpx.AsyncClient(transport=transport, timeout=10.0) as http_client:
                author_cover_key: str | None = None
                if lookup_author_data and lookup_author_data.get("cover_url"):
                    author_cover_key = await fetch_and_cache_cover(
                        data_dir=self._config.data_dir,
                        source_url=str(lookup_author_data["cover_url"]),
                        http_client=http_client,
                    )

                if author_row is None:
                    ext_ids: dict[str, str] = {}
                    if author_ext:
                        ext_ids[req.provider] = author_ext
                    rel_folder = render_author_folder(naming_dto, author_name=author_name)
                    full_folder = str(Path(rf.path) / rel_folder) if rel_folder else rf.path
                    author_row = BookAuthorRow(
                        external_ids_json=json.dumps(ext_ids),
                        primary_provider=req.provider,
                        name=author_name,
                        sort_name=compute_author_sort_name(author_name),
                        bio=str((lookup_author_data or {}).get("bio") or ""),
                        cover_cache_key=author_cover_key,
                        monitored=req.monitored,
                        monitor_policy=req.monitor_policy,
                        quality_profile_id=qp_id,
                        metadata_profile_id=mp.id,
                        root_folder_id=rf.id,
                        folder_path=full_folder,
                        tags_json=json.dumps(req.tags),
                        last_refreshed_at=datetime.now(UTC),
                    )
                    session.add(author_row)
                    await session.flush()

                # Gather candidate books from author bibliography + specifically requested book
                candidate_books: list[dict[str, Any]] = []
                if lookup_author_data and lookup_author_data.get("books"):
                    candidate_books.extend(lookup_author_data["books"])
                if lookup_book_data:
                    if not any(
                        b.get("external_id") == lookup_book_data.get("external_id")
                        for b in candidate_books
                    ):
                        candidate_books.append(lookup_book_data)
                    else:
                        # Merge richer editions from lookup_book_data into matching author work
                        for b in candidate_books:
                            if b.get("external_id") == lookup_book_data.get("external_id"):
                                merged_eds = deduplicate_editions(
                                    list(b.get("editions") or [])
                                    + list(lookup_book_data.get("editions") or [])
                                )
                                b["editions"] = merged_eds
                                if lookup_book_data.get("series_title") and not b.get(
                                    "series_title"
                                ):
                                    b["series_title"] = lookup_book_data["series_title"]
                                    b["series_position"] = lookup_book_data.get("series_position")

                if not candidate_books and book_title:
                    i10, i13 = normalize_isbn_pair(req.isbn, req.isbn)
                    candidate_books.append(
                        {
                            "external_id": selected_book_ext or f"manual:{uuid.uuid4().hex[:8]}",
                            "title": book_title,
                            "overview": "",
                            "release_date": None,
                            "release_year": None,
                            "series_title": req.selected_series_title,
                            "series_position": None,
                            "editions": [
                                {
                                    "isbn10": i10,
                                    "isbn13": i13,
                                    "title": book_title,
                                    "language": "en",
                                    "format_type": "ebook",
                                }
                            ],
                        }
                    )

                rules = MetadataProfileRules.from_json(
                    allowed_languages_json=mp.allowed_languages_json,
                    min_pages=mp.min_pages,
                    skip_missing_isbn=mp.skip_missing_isbn,
                    skip_summaries=mp.skip_summaries,
                    skip_box_sets=mp.skip_box_sets,
                )

                created_monitored_book_ids: list[str] = []
                await self._upsert_books_for_author(
                    session,
                    author=author_row,
                    books_payload=candidate_books,
                    provider=req.provider,
                    rules=rules,
                    monitor_policy=req.monitor_policy,
                    selected_book_ext=selected_book_ext,
                    selected_series_title=req.selected_series_title,
                    http_client=http_client,
                    created_monitored_ids=created_monitored_book_ids,
                )

            await session.commit()
            author_id = author_row.id

        if req.search_on_add and created_monitored_book_ids:
            for bid in created_monitored_book_ids[:5]:
                with contextlib.suppress(Exception):
                    await self.search_book(bid, transport=transport)

        return await self.get_author_detail(author_id)

    async def _upsert_books_for_author(
        self,
        session: AsyncSession,
        *,
        author: BookAuthorRow,
        books_payload: list[dict[str, Any]],
        provider: str,
        rules: MetadataProfileRules,
        monitor_policy: str,
        selected_book_ext: str | None,
        selected_series_title: str | None,
        http_client: httpx.AsyncClient,
        created_monitored_ids: list[str],
    ) -> None:
        existing_series = (
            (
                await session.execute(
                    select(BookSeriesRow).where(BookSeriesRow.author_id == author.id)
                )
            )
            .scalars()
            .all()
        )
        series_by_lower: dict[str, BookSeriesRow] = {s.title.lower(): s for s in existing_series}

        existing_books = (
            (await session.execute(select(BookRow).where(BookRow.author_id == author.id)))
            .scalars()
            .all()
        )
        book_by_ext: dict[str, BookRow] = {}
        book_by_title: dict[str, BookRow] = {}
        for eb in existing_books:
            book_by_title[eb.title.strip().lower()] = eb
            for v in _json_dict(eb.external_ids_json).values():
                if v:
                    book_by_ext[str(v)] = eb

        for item in books_payload:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            ext_id = str(item.get("external_id") or "").strip() or None
            series_title = (str(item.get("series_title") or "").strip()) or None
            series_pos = (str(item.get("series_position") or "").strip()) or None

            series_row: BookSeriesRow | None = None
            if series_title:
                series_row = series_by_lower.get(series_title.lower())
                if series_row is None:
                    series_row = BookSeriesRow(
                        author_id=author.id,
                        title=series_title,
                        monitored=True,
                    )
                    session.add(series_row)
                    await session.flush()
                    series_by_lower[series_title.lower()] = series_row

            rel_date = _parse_iso_date(item.get("release_date"))
            rel_year = item.get("release_year")
            if rel_year is None and rel_date is not None:
                rel_year = rel_date.year

            cover_key: str | None = None
            if item.get("cover_url"):
                cover_key = await fetch_and_cache_cover(
                    data_dir=self._config.data_dir,
                    source_url=str(item["cover_url"]),
                    http_client=http_client,
                )

            book_row = (book_by_ext.get(ext_id) if ext_id else None) or book_by_title.get(
                title.lower()
            )
            is_new = book_row is None
            if book_row is None:
                b_ext_map = {provider: ext_id} if ext_id else {}
                book_row = BookRow(
                    author_id=author.id,
                    series_id=series_row.id if series_row else None,
                    series_position=series_pos,
                    series_position_num=parse_series_position_num(series_pos),
                    external_ids_json=json.dumps(b_ext_map),
                    title=title,
                    sort_title=_sort_title(title),
                    overview=str(item.get("overview") or ""),
                    release_date=rel_date,
                    release_year=int(rel_year) if isinstance(rel_year, int) else None,
                    is_omnibus=is_omnibus_or_box_set(title),
                    cover_cache_key=cover_key,
                    monitored=False,
                )
                session.add(book_row)
                await session.flush()
                if ext_id:
                    book_by_ext[ext_id] = book_row
                book_by_title[title.lower()] = book_row
            else:
                if series_row and book_row.series_id is None:
                    book_row.series_id = series_row.id
                    book_row.series_position = series_pos
                    book_row.series_position_num = parse_series_position_num(series_pos)
                if cover_key and not book_row.cover_cache_key:
                    book_row.cover_cache_key = cover_key
                if item.get("overview") and not book_row.overview:
                    book_row.overview = str(item["overview"])

            # Upsert deduplicated editions
            deduped_eds = deduplicate_editions(list(item.get("editions") or []))
            existing_eds: list[BookEditionRow] = list(
                (
                    await session.execute(
                        select(BookEditionRow).where(BookEditionRow.book_id == book_row.id)
                    )
                )
                .scalars()
                .all()
            )
            existing_isbn13s = {e.isbn13 for e in existing_eds if e.isbn13}
            existing_ed_ext = {e.external_id for e in existing_eds if e.external_id}

            for ed in deduped_eds:
                if ed.get("isbn13") and ed["isbn13"] in existing_isbn13s:
                    continue
                if ed.get("external_id") and ed["external_id"] in existing_ed_ext:
                    continue
                ed_cov = cover_key
                if ed.get("cover_url") and ed.get("cover_url") != item.get("cover_url"):
                    ed_cov = await fetch_and_cache_cover(
                        data_dir=self._config.data_dir,
                        source_url=str(ed["cover_url"]),
                        http_client=http_client,
                    )
                ed_row = BookEditionRow(
                    book_id=book_row.id,
                    external_id=ed.get("external_id"),
                    isbn10=ed.get("isbn10"),
                    isbn13=ed.get("isbn13"),
                    asin=ed.get("asin"),
                    title=str(ed.get("title") or title),
                    edition_notes=str(ed.get("edition_notes") or ""),
                    language=str(ed.get("language") or "en"),
                    publisher=str(ed.get("publisher") or ""),
                    page_count=ed.get("page_count"),
                    publication_date=_parse_iso_date(ed.get("publication_date")),
                    format_type=str(ed.get("format_type") or "ebook"),
                    cover_cache_key=ed_cov,
                    completeness_score=int(ed.get("completeness_score") or 0),
                )
                session.add(ed_row)
                existing_eds.append(ed_row)
            await session.flush()

            ed_infos = [
                EditionCandidateInfo(
                    edition_id=e.id,
                    title=e.title,
                    language=e.language,
                    isbn10=e.isbn10,
                    isbn13=e.isbn13,
                    page_count=e.page_count,
                    completeness_score=e.completeness_score,
                )
                for e in existing_eds
            ]
            qualifies, best_ed_id = select_best_edition_id(
                ed_infos,
                rules,
                book_title=book_row.title,
                current_selected_id=book_row.selected_edition_id,
            )
            if best_ed_id:
                book_row.selected_edition_id = best_ed_id
            elif existing_eds and book_row.selected_edition_id is None:
                book_row.selected_edition_id = existing_eds[0].id

            if is_new:
                is_selected = bool(selected_book_ext and ext_id == selected_book_ext) or (
                    selected_book_ext is None and len(books_payload) == 1
                )
                in_sel_series = bool(
                    selected_series_title
                    and series_title
                    and series_title.lower() == selected_series_title.lower()
                )
                book_row.monitored = should_monitor_book_on_add(
                    monitor_policy=monitor_policy,
                    qualifies_profile=qualifies,
                    is_selected_book=is_selected,
                    in_selected_series=in_sel_series,
                    release_date=rel_date,
                )
                if book_row.monitored:
                    created_monitored_ids.append(book_row.id)

    async def refresh_author_metadata(
        self,
        author_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AuthorDetailDTO:
        async with self._db.session() as session:
            author = await session.get(BookAuthorRow, author_id)
            if author is None:
                raise BooksNotFoundError(f"Books author '{author_id}' not found.")
            if author.local_only:
                return await self.get_author_detail(author_id)
            ext_map = _json_dict(author.external_ids_json)
            ext_id = ext_map.get(author.primary_provider) or next(iter(ext_map.values()), None)
            if not ext_id:
                return await self.get_author_detail(author_id)
            data = await self._fetch_provider_entity(
                session,
                external_id=str(ext_id),
                preferred_provider=author.primary_provider,
                transport=transport,
            )
            if data and data.get("books"):
                mp = await session.get(BookMetadataProfileRow, author.metadata_profile_id)
                assert mp is not None
                rules = MetadataProfileRules.from_json(
                    allowed_languages_json=mp.allowed_languages_json,
                    min_pages=mp.min_pages,
                    skip_missing_isbn=mp.skip_missing_isbn,
                    skip_summaries=mp.skip_summaries,
                    skip_box_sets=mp.skip_box_sets,
                )
                if data.get("bio"):
                    author.bio = str(data["bio"])
                async with httpx.AsyncClient(transport=transport, timeout=10.0) as http_client:
                    await self._upsert_books_for_author(
                        session,
                        author=author,
                        books_payload=list(data["books"]),
                        provider=author.primary_provider,
                        rules=rules,
                        monitor_policy=author.monitor_policy,
                        selected_book_ext=None,
                        selected_series_title=None,
                        http_client=http_client,
                        created_monitored_ids=[],
                    )
            author.last_refreshed_at = datetime.now(UTC)
            await session.commit()
        return await self.get_author_detail(author_id)

    async def run_metadata_refresh(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> int:
        async with self._db.session() as session:
            authors = (
                (
                    await session.execute(
                        select(BookAuthorRow).where(BookAuthorRow.local_only.is_(False))
                    )
                )
                .scalars()
                .all()
            )
        refreshed = 0
        for a in authors:
            with contextlib.suppress(Exception):
                await self.refresh_author_metadata(a.id, transport=transport)
                refreshed += 1
        return refreshed

    # ------------------------------------------------------------------
    # Author / Book / Series Queries & Updates
    # ------------------------------------------------------------------

    async def list_authors(
        self,
        *,
        search: str | None = None,
        monitored: bool | None = None,
        quality_profile_id: str | None = None,
        metadata_profile_id: str | None = None,
        root_folder_id: str | None = None,
        tag: str | None = None,
    ) -> list[AuthorSummaryDTO]:
        async with self._db.session() as session:
            stmt = select(BookAuthorRow).order_by(BookAuthorRow.sort_name)
            if monitored is not None:
                stmt = stmt.where(BookAuthorRow.monitored.is_(monitored))
            if quality_profile_id:
                stmt = stmt.where(BookAuthorRow.quality_profile_id == quality_profile_id)
            if metadata_profile_id:
                stmt = stmt.where(BookAuthorRow.metadata_profile_id == metadata_profile_id)
            if root_folder_id:
                stmt = stmt.where(BookAuthorRow.root_folder_id == root_folder_id)
            authors = (await session.execute(stmt)).scalars().all()
            books = (await session.execute(select(BookRow))).scalars().all()
            files = (await session.execute(select(BookFileRow))).scalars().all()

        files_by_book: dict[str, list[BookFileRow]] = {}
        for f in files:
            files_by_book.setdefault(f.book_id, []).append(f)
        books_by_author: dict[str, list[BookRow]] = {}
        for b in books:
            books_by_author.setdefault(b.author_id, []).append(b)

        out: list[AuthorSummaryDTO] = []
        q_low = (search or "").strip().lower()
        t_low = (tag or "").strip().lower()
        for a in authors:
            tags = _json_str_list(a.tags_json)
            if q_low and q_low not in a.name.lower():
                continue
            if t_low and not any(t.lower() == t_low for t in tags):
                continue
            a_books = books_by_author.get(a.id, [])
            owned_cnt = sum(1 for b in a_books if files_by_book.get(b.id))
            size_total = sum(f.size_bytes for b in a_books for f in files_by_book.get(b.id, []))
            out.append(
                AuthorSummaryDTO(
                    id=a.id,
                    external_ids={
                        str(k): str(v) for k, v in _json_dict(a.external_ids_json).items()
                    },
                    primary_provider=a.primary_provider,
                    local_only=a.local_only,
                    name=a.name,
                    sort_name=a.sort_name,
                    bio=a.bio,
                    cover_url=_cover_url(a.cover_cache_key),
                    monitored=a.monitored,
                    monitor_policy=cast(BookMonitorPolicy, a.monitor_policy),
                    quality_profile_id=a.quality_profile_id,
                    metadata_profile_id=a.metadata_profile_id,
                    root_folder_id=a.root_folder_id,
                    folder_path=a.folder_path,
                    tags=tags,
                    book_count=len(a_books),
                    monitored_book_count=sum(1 for b in a_books if b.monitored),
                    owned_book_count=owned_cnt,
                    total_size_bytes=size_total,
                    last_refreshed_at=_ensure_utc(a.last_refreshed_at)
                    if a.last_refreshed_at
                    else None,
                    created_at=_ensure_utc(a.created_at),
                    updated_at=_ensure_utc(a.updated_at),
                )
            )
        return out

    async def get_author_detail(self, author_id: str) -> AuthorDetailDTO:
        downloading_ids = await self._active_downloading_book_ids()
        async with self._db.session() as session:
            author = await session.get(BookAuthorRow, author_id)
            if author is None:
                raise BooksNotFoundError(f"Books author '{author_id}' not found.")
            series_rows = (
                (
                    await session.execute(
                        select(BookSeriesRow)
                        .where(BookSeriesRow.author_id == author_id)
                        .order_by(BookSeriesRow.title)
                    )
                )
                .scalars()
                .all()
            )
            book_rows = (
                (await session.execute(select(BookRow).where(BookRow.author_id == author_id)))
                .scalars()
                .all()
            )
            book_ids = [b.id for b in book_rows]
            ed_rows = (
                (
                    await session.execute(
                        select(BookEditionRow).where(BookEditionRow.book_id.in_(book_ids))
                    )
                )
                .scalars()
                .all()
                if book_ids
                else []
            )
            file_rows = (
                (
                    await session.execute(
                        select(BookFileRow).where(BookFileRow.book_id.in_(book_ids))
                    )
                )
                .scalars()
                .all()
                if book_ids
                else []
            )
            rank_by_prof, cutoff_by_prof, _ = await self._load_quality_rank_and_cutoff(session)

        series_map = {s.id: s for s in series_rows}
        eds_by_book: dict[str, list[BookEditionRow]] = {}
        for ed in ed_rows:
            eds_by_book.setdefault(ed.book_id, []).append(ed)
        files_by_book: dict[str, list[BookFileRow]] = {}
        for f in file_rows:
            files_by_book.setdefault(f.book_id, []).append(f)

        qranks = rank_by_prof.get(author.quality_profile_id, {})
        cutoff_r = cutoff_by_prof.get(author.quality_profile_id, 0)
        summaries = [
            self._compute_book_summary(
                b,
                author_name=author.name,
                series_map=series_map,
                editions_by_book=eds_by_book,
                files_by_book=files_by_book,
                downloading_book_ids=downloading_ids,
                quality_ranks=qranks,
                cutoff_rank=cutoff_r,
            )
            for b in book_rows
        ]
        # Chronological ordering (publication date ascending, undated last)
        chrono = sorted(
            summaries,
            key=lambda b: (b.release_date is None, b.release_date or date.max, b.sort_title),
        )

        # Series grouping ordered by numeric series_position_num
        series_dtos: list[BookSeriesDTO] = []
        for s in series_rows:
            s_books = sorted(
                [b for b in summaries if b.series_id == s.id],
                key=lambda b: (
                    b.series_position_num is None,
                    b.series_position_num or 9999.0,
                    b.release_date or date.max,
                    b.sort_title,
                ),
            )
            series_dtos.append(
                BookSeriesDTO(
                    id=s.id,
                    author_id=s.author_id,
                    external_id=s.external_id,
                    title=s.title,
                    description=s.description,
                    monitored=s.monitored,
                    book_count=len(s_books),
                    owned_count=sum(1 for b in s_books if b.file_count > 0),
                    books=s_books,
                )
            )
        standalone = [b for b in chrono if b.series_id is None]

        return AuthorDetailDTO(
            id=author.id,
            external_ids={str(k): str(v) for k, v in _json_dict(author.external_ids_json).items()},
            primary_provider=author.primary_provider,
            local_only=author.local_only,
            name=author.name,
            sort_name=author.sort_name,
            bio=author.bio,
            cover_url=_cover_url(author.cover_cache_key),
            monitored=author.monitored,
            monitor_policy=cast(BookMonitorPolicy, author.monitor_policy),
            quality_profile_id=author.quality_profile_id,
            metadata_profile_id=author.metadata_profile_id,
            root_folder_id=author.root_folder_id,
            folder_path=author.folder_path,
            tags=_json_str_list(author.tags_json),
            book_count=len(summaries),
            monitored_book_count=sum(1 for b in summaries if b.monitored),
            owned_book_count=sum(1 for b in summaries if b.file_count > 0),
            total_size_bytes=sum(b.size_bytes for b in summaries),
            last_refreshed_at=_ensure_utc(author.last_refreshed_at)
            if author.last_refreshed_at
            else None,
            created_at=_ensure_utc(author.created_at),
            updated_at=_ensure_utc(author.updated_at),
            series=series_dtos,
            standalone_books=standalone,
            books=chrono,
        )

    async def update_author(self, author_id: str, req: AuthorUpdateRequest) -> AuthorDetailDTO:
        async with self._db.session() as session:
            author = await session.get(BookAuthorRow, author_id)
            if author is None:
                raise BooksNotFoundError(f"Books author '{author_id}' not found.")
            if req.monitored is not None:
                author.monitored = req.monitored
            if req.monitor_policy is not None:
                author.monitor_policy = req.monitor_policy
            if req.quality_profile_id is not None:
                author.quality_profile_id = req.quality_profile_id
            if req.tags is not None:
                author.tags_json = json.dumps(req.tags)

            if req.root_folder_id is not None and req.root_folder_id != author.root_folder_id:
                new_rf = await session.get(BookRootFolderRow, req.root_folder_id)
                if new_rf is None:
                    raise BooksNotFoundError(f"Books root folder '{req.root_folder_id}' not found.")
                old_rf = await session.get(BookRootFolderRow, author.root_folder_id)
                naming_dto = self._naming_to_dto(await self._get_naming_row(session))
                rel_author = render_author_folder(naming_dto, author_name=author.name)
                author.root_folder_id = new_rf.id
                author.folder_path = (
                    str(Path(new_rf.path) / rel_author) if rel_author else new_rf.path
                )

                if req.move_files and old_rf is not None:
                    await self._move_author_files_to_root(session, author_id, old_rf, new_rf)

            if (
                req.metadata_profile_id is not None
                and req.metadata_profile_id != author.metadata_profile_id
            ):
                new_mp = await session.get(BookMetadataProfileRow, req.metadata_profile_id)
                if new_mp is None:
                    raise BooksNotFoundError(
                        f"Book Metadata Profile '{req.metadata_profile_id}' not found."
                    )
                author.metadata_profile_id = new_mp.id
                await self._reevaluate_unowned_books_for_author(session, author, new_mp)

            await session.commit()
        return await self.get_author_detail(author_id)

    async def _move_author_files_to_root(
        self,
        session: AsyncSession,
        author_id: str,
        old_rf: BookRootFolderRow,
        new_rf: BookRootFolderRow,
    ) -> int:
        book_ids = [
            b_id
            for (b_id,) in (
                await session.execute(select(BookRow.id).where(BookRow.author_id == author_id))
            ).all()
        ]
        if not book_ids:
            return 0
        files = (
            (await session.execute(select(BookFileRow).where(BookFileRow.book_id.in_(book_ids))))
            .scalars()
            .all()
        )
        moved = 0
        for bf in files:
            src = Path(old_rf.path) / bf.relative_path
            dst = Path(new_rf.path) / bf.relative_path
            if src.exists():
                await asyncio.to_thread(self._move_file_sync, src, dst, Path(old_rf.path))
                moved += 1
            bf.root_folder_id = new_rf.id
        return moved

    @staticmethod
    def _move_file_sync(src: Path, dst: Path, old_root: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        _prune_empty_dirs(src.parent, stop_at=old_root)

    async def delete_author(self, author_id: str, *, delete_files: bool = False) -> None:
        async with self._db.session() as session:
            author = await session.get(BookAuthorRow, author_id)
            if author is None:
                raise BooksNotFoundError(f"Books author '{author_id}' not found.")
            if delete_files:
                imp_cfg = await self._import_service.get_import_settings(session, "books")
                book_ids = [
                    b_id
                    for (b_id,) in (
                        await session.execute(
                            select(BookRow.id).where(BookRow.author_id == author_id)
                        )
                    ).all()
                ]
                if book_ids:
                    files = (
                        (
                            await session.execute(
                                select(BookFileRow).where(BookFileRow.book_id.in_(book_ids))
                            )
                        )
                        .scalars()
                        .all()
                    )
                    rf_cache: dict[str, BookRootFolderRow] = {}
                    for bf in files:
                        rf = rf_cache.get(bf.root_folder_id) or await session.get(
                            BookRootFolderRow, bf.root_folder_id
                        )
                        if rf:
                            rf_cache[rf.id] = rf
                            await asyncio.to_thread(
                                _remove_file_respecting_recycle_sync,
                                Path(rf.path) / bf.relative_path,
                                relative_path=bf.relative_path,
                                root_path=Path(rf.path),
                                recycle_bin=imp_cfg.recycle_bin_path,
                            )
            await session.delete(author)
            await session.commit()

    async def list_books(
        self,
        *,
        author_id: str | None = None,
        series_id: str | None = None,
        status: BookStatus | None = None,
        monitored: bool | None = None,
        book_format: str | None = None,
        language: str | None = None,
        search: str | None = None,
    ) -> list[BookSummaryDTO]:
        downloading_ids = await self._active_downloading_book_ids()
        async with self._db.session() as session:
            stmt = select(BookRow).order_by(BookRow.sort_title)
            if author_id:
                stmt = stmt.where(BookRow.author_id == author_id)
            if series_id:
                stmt = stmt.where(BookRow.series_id == series_id)
            if monitored is not None:
                stmt = stmt.where(BookRow.monitored.is_(monitored))
            books = (await session.execute(stmt)).scalars().all()
            authors = {
                a.id: a for a in (await session.execute(select(BookAuthorRow))).scalars().all()
            }
            series_map = {
                s.id: s for s in (await session.execute(select(BookSeriesRow))).scalars().all()
            }
            ed_rows = (await session.execute(select(BookEditionRow))).scalars().all()
            file_rows = (await session.execute(select(BookFileRow))).scalars().all()
            rank_by_prof, cutoff_by_prof, _ = await self._load_quality_rank_and_cutoff(session)

        eds_by_book: dict[str, list[BookEditionRow]] = {}
        for ed in ed_rows:
            eds_by_book.setdefault(ed.book_id, []).append(ed)
        files_by_book: dict[str, list[BookFileRow]] = {}
        for f in file_rows:
            files_by_book.setdefault(f.book_id, []).append(f)

        q_low = (search or "").strip().lower()
        fmt_low = (book_format or "").strip().lower()
        lang_code = canonicalize_language(language)[0] if language else None

        out: list[BookSummaryDTO] = []
        for b in books:
            author = authors.get(b.author_id)
            a_name = author.name if author else "Unknown Author"
            qp_id = author.quality_profile_id if author else ""
            dto = self._compute_book_summary(
                b,
                author_name=a_name,
                series_map=series_map,
                editions_by_book=eds_by_book,
                files_by_book=files_by_book,
                downloading_book_ids=downloading_ids,
                quality_ranks=rank_by_prof.get(qp_id, {}),
                cutoff_rank=cutoff_by_prof.get(qp_id, 0),
            )
            if status and dto.status != status:
                continue
            if fmt_low and fmt_low not in dto.owned_formats:
                continue
            if lang_code and dto.selected_edition_language != lang_code:
                continue
            if q_low and q_low not in dto.title.lower() and q_low not in dto.author_name.lower():
                continue
            out.append(dto)
        return out

    async def get_book_detail(self, book_id: str) -> BookDetailDTO:
        downloading_ids = await self._active_downloading_book_ids()
        async with self._db.session() as session:
            book = await session.get(BookRow, book_id)
            if book is None:
                raise BooksNotFoundError(f"Book '{book_id}' not found.")
            author = await session.get(BookAuthorRow, book.author_id)
            series_row = (
                await session.get(BookSeriesRow, book.series_id) if book.series_id else None
            )
            ed_rows = (
                (
                    await session.execute(
                        select(BookEditionRow)
                        .where(BookEditionRow.book_id == book_id)
                        .order_by(BookEditionRow.completeness_score.desc())
                    )
                )
                .scalars()
                .all()
            )
            file_rows = (
                (await session.execute(select(BookFileRow).where(BookFileRow.book_id == book_id)))
                .scalars()
                .all()
            )
            rank_by_prof, cutoff_by_prof, _ = await self._load_quality_rank_and_cutoff(session)
            hist_items = await self._import_service.list_history(
                session, media_type="books", media_item_id=book_id, limit=50
            )

        series_map = {series_row.id: series_row} if series_row else {}
        qp_id = author.quality_profile_id if author else ""
        base = self._compute_book_summary(
            book,
            author_name=author.name if author else "Unknown Author",
            series_map=series_map,
            editions_by_book={book.id: list(ed_rows)},
            files_by_book={book.id: list(file_rows)},
            downloading_book_ids=downloading_ids,
            quality_ranks=rank_by_prof.get(qp_id, {}),
            cutoff_rank=cutoff_by_prof.get(qp_id, 0),
        )
        return BookDetailDTO(
            **base.model_dump(),
            editions=[
                BookEditionDTO(
                    id=e.id,
                    book_id=e.book_id,
                    external_id=e.external_id,
                    isbn10=e.isbn10,
                    isbn13=e.isbn13,
                    asin=e.asin,
                    title=e.title,
                    edition_notes=e.edition_notes,
                    language=e.language,
                    publisher=e.publisher,
                    page_count=e.page_count,
                    publication_date=e.publication_date,
                    format_type=e.format_type,
                    cover_url=_cover_url(e.cover_cache_key),
                    completeness_score=e.completeness_score,
                )
                for e in ed_rows
            ],
            files=[
                BookFileDTO(
                    id=f.id,
                    book_id=f.book_id,
                    edition_id=f.edition_id,
                    root_folder_id=f.root_folder_id,
                    relative_path=f.relative_path,
                    size_bytes=f.size_bytes,
                    format=f.format,
                    quality_id=f.quality_id,
                    quality_title=f.quality_title,
                    release_group=f.release_group,
                    embedded_metadata=_json_dict(f.embedded_metadata_json),
                    imported_at=_ensure_utc(f.imported_at),
                )
                for f in file_rows
            ],
            history=[h.model_dump(mode="json") for h in hist_items],
        )

    async def update_book(self, book_id: str, req: BookUpdateRequest) -> BookDetailDTO:
        async with self._db.session() as session:
            book = await session.get(BookRow, book_id)
            if book is None:
                raise BooksNotFoundError(f"Book '{book_id}' not found.")
            if req.monitored is not None:
                book.monitored = req.monitored
            if req.is_omnibus is not None:
                book.is_omnibus = req.is_omnibus
            if req.tags is not None:
                book.tags_json = json.dumps(req.tags)
            if req.selected_edition_id is not None:
                ed = await session.get(BookEditionRow, req.selected_edition_id)
                if ed is None or ed.book_id != book_id:
                    raise BooksNotFoundError(
                        f"Edition '{req.selected_edition_id}' does not belong to book '{book_id}'."
                    )
                book.selected_edition_id = ed.id
            await session.commit()
        return await self.get_book_detail(book_id)

    async def delete_book(self, book_id: str, *, delete_files: bool = False) -> None:
        async with self._db.session() as session:
            book = await session.get(BookRow, book_id)
            if book is None:
                raise BooksNotFoundError(f"Book '{book_id}' not found.")
            if delete_files:
                imp_cfg = await self._import_service.get_import_settings(session, "books")
                files = (
                    (
                        await session.execute(
                            select(BookFileRow).where(BookFileRow.book_id == book_id)
                        )
                    )
                    .scalars()
                    .all()
                )
                for bf in files:
                    rf = await session.get(BookRootFolderRow, bf.root_folder_id)
                    if rf:
                        await asyncio.to_thread(
                            _remove_file_respecting_recycle_sync,
                            Path(rf.path) / bf.relative_path,
                            relative_path=bf.relative_path,
                            root_path=Path(rf.path),
                            recycle_bin=imp_cfg.recycle_bin_path,
                        )
            await session.delete(book)
            await session.commit()

    async def update_series(self, series_id: str, req: SeriesUpdateRequest) -> BookSeriesDTO:
        async with self._db.session() as session:
            series = await session.get(BookSeriesRow, series_id)
            if series is None:
                raise BooksNotFoundError(f"Book Series '{series_id}' not found.")
            series.monitored = req.monitored
            if req.apply_to_unowned_books:
                books = (
                    (await session.execute(select(BookRow).where(BookRow.series_id == series_id)))
                    .scalars()
                    .all()
                )
                for b in books:
                    f_cnt = (
                        await session.execute(
                            select(func.count())
                            .select_from(BookFileRow)
                            .where(BookFileRow.book_id == b.id)
                        )
                    ).scalar_one()
                    if f_cnt == 0:
                        b.monitored = req.monitored
            await session.commit()
            author_id = series.author_id
        detail = await self.get_author_detail(author_id)
        found = next((s for s in detail.series if s.id == series_id), None)
        if found is None:
            raise BooksNotFoundError(f"Book Series '{series_id}' not found.")
        return found

    # ------------------------------------------------------------------
    # Search, Interactive Search, RSS Sync, Grab & Fallback (`FR-007`, `Q3`)
    # ------------------------------------------------------------------

    async def _build_book_decision_context(
        self,
        session: AsyncSession,
        book: BookRow,
        author: BookAuthorRow,
    ) -> tuple[DecisionContext, str, list[str], dict[str, str]]:
        mp = await session.get(BookMetadataProfileRow, author.metadata_profile_id)
        allowed_langs = _json_str_list(mp.allowed_languages_json) if mp else ["en"]
        eds = (
            (await session.execute(select(BookEditionRow).where(BookEditionRow.book_id == book.id)))
            .scalars()
            .all()
        )
        sel_ed = next((e for e in eds if e.id == book.selected_edition_id), eds[0] if eds else None)
        ext_ids: dict[str, str] = {
            "author_name": author.name,
            "is_omnibus": "true" if book.is_omnibus else "false",
        }
        if sel_ed and sel_ed.isbn13:
            ext_ids["isbn13"] = sel_ed.isbn13
        if sel_ed and sel_ed.isbn10:
            ext_ids["isbn10"] = sel_ed.isbn10

        files = (
            (await session.execute(select(BookFileRow).where(BookFileRow.book_id == book.id)))
            .scalars()
            .all()
        )
        rank_by_prof, _, _ = await self._load_quality_rank_and_cutoff(session)
        qranks = rank_by_prof.get(author.quality_profile_id, {})
        best_qid: str | None = None
        best_rank = 0
        for bf in files:
            r = qranks.get(bf.quality_id, 0)
            if best_qid is None or r > best_rank:
                best_qid = bf.quality_id
                best_rank = r

        tags = sorted(set(_json_str_list(author.tags_json) + _json_str_list(book.tags_json)))
        ctx = DecisionContext(
            media_type="books",
            expected_title=book.title,
            expected_year=book.release_year,
            expected_external_ids=ext_ids,
            existing_quality_id=best_qid,
            tags=tags,
            allowed_languages=allowed_langs,
        )
        return (ctx, author.quality_profile_id, allowed_langs, ext_ids)

    async def get_book_releases(
        self,
        book_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> BookReleasesResponse:
        async with self._db.session() as session:
            book = await session.get(BookRow, book_id)
            if book is None:
                raise BooksNotFoundError(f"Book '{book_id}' not found.")
            author = await session.get(BookAuthorRow, book.author_id)
            assert author is not None
            ctx, qp_id, _langs, ext_ids = await self._build_book_decision_context(
                session, book, author
            )
            title = book.title
            author_name = author.name
            year = book.release_year

        query = SearchQuery(
            media_type="books",
            mode="interactive",
            query_text=f"{author_name} {title}".strip(),
            author=author_name,
            title=title,
            year=year,
            external_ids={k: v for k, v in ext_ids.items() if k in ("isbn13", "isbn10")},
        )
        search_res = await self._indexer_service.search(
            "books", query, mode="interactive", transport=transport
        )
        _, evaluated, _ = await self._decision_service.evaluate_candidates(
            "books",
            search_res.candidates,
            quality_profile_id=qp_id,
            context=ctx,
        )
        return BookReleasesResponse(book_id=book_id, book_title=title, candidates=evaluated)

    async def grab_book_release(
        self,
        book_id: str,
        req: BookGrabRequest,
        *,
        is_interactive: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TrackedDownloadDTO:
        async with self._db.session() as session:
            book = await session.get(BookRow, book_id)
            if book is None:
                raise BooksNotFoundError(f"Book '{book_id}' not found.")
            author = await session.get(BookAuthorRow, book.author_id)
            assert author is not None
            tags = _json_str_list(author.tags_json)

        cand = ReleaseCandidate(
            indexer_id=req.indexer_id,
            indexer_name=req.indexer_id,
            guid=req.guid,
            title=req.title,
            protocol=req.protocol,
            download_url=req.download_url,
            magnet_uri=req.magnet_uri,
            info_hash=req.info_hash,
            size_bytes=req.size_bytes,
        )
        tracked = await self._download_service.grab_release(
            "books",
            cand,
            media_item_id=book_id,
            is_interactive=is_interactive,
            tags=tags,
            transport=transport,
        )
        parsed = self._parser.parse_release(req.title)
        async with self._db.session() as session:
            await self._import_service.record_history_event(
                session,
                media_type="books",
                event_type="grabbed",
                release_title=req.title,
                media_item_id=book_id,
                quality_id=parsed.quality_id,
                indexer_id=req.indexer_id or None,
                download_client_id=tracked.client_instance_id,
                details={
                    "protocol": req.protocol,
                    "download_id": tracked.download_id,
                    "language": parsed.language,
                    "is_omnibus": bool(parsed.extra_tokens.get("is_omnibus")),
                },
            )
            await session.commit()
        return tracked

    async def search_book(
        self,
        book_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> BookSearchResultDTO:
        rel_res = await self.get_book_releases(book_id, transport=transport)
        approved = [ev for ev in rel_res.candidates if ev.decision.approved]
        if not approved:
            return BookSearchResultDTO(
                searched_books=1,
                candidates_found=len(rel_res.candidates),
                grabbed_count=0,
                messages=[f"No approved eBook release found for '{rel_res.book_title}'."],
            )
        best = approved[0]
        cand = best.candidate
        await self.grab_book_release(
            book_id,
            BookGrabRequest(
                guid=cand.guid,
                indexer_id=cand.indexer_id,
                title=cand.title,
                protocol=cand.protocol,
                download_url=cand.download_url,
                magnet_uri=cand.magnet_uri,
                info_hash=cand.info_hash,
                size_bytes=cand.size_bytes,
            ),
            is_interactive=False,
            transport=transport,
        )
        return BookSearchResultDTO(
            searched_books=1,
            candidates_found=len(rel_res.candidates),
            grabbed_count=1,
            grabbed_titles=[cand.title],
            messages=[f"Grabbed '{cand.title}' for '{rel_res.book_title}'."],
        )

    async def search_author(
        self,
        author_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> BookSearchResultDTO:
        detail = await self.get_author_detail(author_id)
        targets = [
            b for b in detail.books if b.monitored and (b.file_count == 0 or not b.cutoff_met)
        ]
        return await self._search_book_list([b.id for b in targets], transport=transport)

    async def search_series(
        self,
        series_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> BookSearchResultDTO:
        books = await self.list_books(series_id=series_id, monitored=True)
        targets = [b for b in books if b.file_count == 0 or not b.cutoff_met]
        return await self._search_book_list([b.id for b in targets], transport=transport)

    async def _search_book_list(
        self,
        book_ids: Sequence[str],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> BookSearchResultDTO:
        total_searched = 0
        total_candidates = 0
        grabbed_titles: list[str] = []
        messages: list[str] = []
        for bid in book_ids:
            try:
                res = await self.search_book(bid, transport=transport)
                total_searched += res.searched_books
                total_candidates += res.candidates_found
                grabbed_titles.extend(res.grabbed_titles)
                messages.extend(res.messages)
            except Exception as exc:
                messages.append(f"Search failed for book '{bid}': {exc}")
        return BookSearchResultDTO(
            searched_books=total_searched,
            candidates_found=total_candidates,
            grabbed_count=len(grabbed_titles),
            grabbed_titles=grabbed_titles,
            messages=messages,
        )

    async def process_rss_candidates(
        self,
        candidates: list[ReleaseCandidate],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> int:
        if not candidates:
            return 0
        async with self._db.session() as session:
            monitored_books = (
                (await session.execute(select(BookRow).where(BookRow.monitored.is_(True))))
                .scalars()
                .all()
            )
            authors = {
                a.id: a for a in (await session.execute(select(BookAuthorRow))).scalars().all()
            }
            eval_targets: list[tuple[str, DecisionContext, str]] = []
            for book in monitored_books:
                author = authors.get(book.author_id)
                if not author:
                    continue
                ctx, qp_id, _, _ = await self._build_book_decision_context(session, book, author)
                eval_targets.append((book.id, ctx, qp_id))

        grabbed = 0
        for book_id, ctx, qp_id in eval_targets:
            _, evaluated, _ = await self._decision_service.evaluate_candidates(
                "books", candidates, quality_profile_id=qp_id, context=ctx
            )
            approved = [ev for ev in evaluated if ev.decision.approved]
            if approved:
                cand = approved[0].candidate
                with contextlib.suppress(Exception):
                    await self.grab_book_release(
                        book_id,
                        BookGrabRequest(
                            guid=cand.guid,
                            indexer_id=cand.indexer_id,
                            title=cand.title,
                            protocol=cand.protocol,
                            download_url=cand.download_url,
                            magnet_uri=cand.magnet_uri,
                            info_hash=cand.info_hash,
                            size_bytes=cand.size_bytes,
                        ),
                        is_interactive=False,
                        transport=transport,
                    )
                    grabbed += 1
        return grabbed

    async def handle_failed_download_fallback(
        self,
        media_type: MediaType,
        failed: TrackedDownloadDTO,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if media_type != "books" or not failed.media_item_id:
            return
        async with self._db.session() as session:
            await self._import_service.record_history_event(
                session,
                media_type="books",
                event_type="download_failed",
                release_title=failed.release_title,
                media_item_id=failed.media_item_id,
                download_client_id=failed.client_instance_id,
                details={"download_id": failed.download_id, "reason": failed.failure_reason or ""},
            )
            await session.commit()
        with contextlib.suppress(Exception):
            await self.search_book(failed.media_item_id, transport=transport)

    # ------------------------------------------------------------------
    # Read-Only Verified Import Pipeline (`FR-008`, `Q2`, `Q3`, `Q5`, Principle II)
    # ------------------------------------------------------------------

    @staticmethod
    def _check_embedded_metadata_contradiction(
        probe: EbookProbeResult,
        *,
        book: BookRow,
        author: BookAuthorRow,
        known_isbns: set[str],
        allowed_languages: list[str],
    ) -> tuple[str | None, str | None]:
        """Clarifications Q3 & Q5: allow absent tags; block explicit contradictions."""
        # 1. Explicit embedded language mismatch (`Q3`)
        if probe.language and allowed_languages:
            allowed_codes = {canonicalize_language(x)[0] for x in allowed_languages if x.strip()}
            if allowed_codes and "any" not in allowed_codes and "*" not in allowed_codes:
                probe_code, probe_display = canonicalize_language(probe.language)
                if probe_code not in allowed_codes:
                    return (
                        "LANGUAGE_MISMATCH",
                        f"Embedded eBook language {probe_display} not allowed by Books profile.",
                    )

        # 2. Explicit embedded ISBN contradiction (`Q5`)
        probe_isbns = {x for x in (probe.isbn13, probe.isbn10) if x}
        if probe_isbns and known_isbns and not (probe_isbns & known_isbns):
            isbns_str = ", ".join(sorted(probe_isbns))
            return (
                "METADATA_MISMATCH",
                f"Embedded ISBN ({isbns_str}) contradicts target book '{book.title}'.",
            )

        # 3. Explicit embedded title + author contradiction (`Q5`)
        if probe.title:
            target_tokens = {t for t in normalize_search_text(book.title).split() if len(t) >= 2}
            probe_tokens = {t for t in normalize_search_text(probe.title).split() if len(t) >= 2}
            if target_tokens and probe_tokens:
                overlap = len(target_tokens & probe_tokens) / len(target_tokens)
                author_ok = True
                if probe.author:
                    a_tokens = {
                        t for t in normalize_search_text(author.name).split() if len(t) >= 3
                    }
                    pa_tokens = {
                        t for t in normalize_search_text(probe.author).split() if len(t) >= 3
                    }
                    author_ok = bool(a_tokens & pa_tokens) if (a_tokens and pa_tokens) else True
                if overlap < 0.35 and not author_ok:
                    return (
                        "METADATA_MISMATCH",
                        f"Embedded metadata ('{probe.title}' by '{probe.author or 'unknown'}') "
                        f"contradicts target book '{book.title}' by '{author.name}'.",
                    )

        return (None, None)

    async def _execute_verified_book_import(
        self,
        *,
        source_path: Path,
        book_id: str,
        edition_id: str | None,
        release_title: str,
        transfer_mode: TransferMode,
        override_validation: bool = False,
        override_reason: str | None = None,
        download_id: str | None = None,
        indexer_id: str | None = None,
        client_instance_id: str | None = None,
    ) -> BooksImportResultDTO:
        async with self._db.session() as session:
            book = await session.get(BookRow, book_id)
            if book is None:
                raise BooksNotFoundError(f"Book '{book_id}' not found.")
            author = await session.get(BookAuthorRow, book.author_id)
            assert author is not None
            rf = await session.get(BookRootFolderRow, author.root_folder_id)
            assert rf is not None
            mp = await session.get(BookMetadataProfileRow, author.metadata_profile_id)
            allowed_langs = _json_str_list(mp.allowed_languages_json) if mp else ["en"]
            series_row = (
                await session.get(BookSeriesRow, book.series_id) if book.series_id else None
            )
            eds = (
                (
                    await session.execute(
                        select(BookEditionRow).where(BookEditionRow.book_id == book.id)
                    )
                )
                .scalars()
                .all()
            )
            naming_dto = self._naming_to_dto(await self._get_naming_row(session))
            imp_cfg: ImportSettingsDTO = await self._import_service.get_import_settings(
                session, "books"
            )
            rank_by_prof, _, allowed_by_prof = await self._load_quality_rank_and_cutoff(session)
            qranks = rank_by_prof.get(author.quality_profile_id, {})
            allowed_qids = allowed_by_prof.get(author.quality_profile_id, set())

            # Optional edition switch during Manual Import (`Q5`)
            active_ed = next(
                (e for e in eds if e.id == (edition_id or book.selected_edition_id)), None
            )
            if edition_id and active_ed is not None:
                book.selected_edition_id = active_ed.id
            if active_ed is None and eds:
                active_ed = eds[0]

            known_isbns: set[str] = set()
            for ed in eds:
                if ed.isbn13:
                    known_isbns.add(ed.isbn13)
                if ed.isbn10:
                    known_isbns.add(ed.isbn10)

            # 1. Check Omnibus/Box Set bundle on grab or folder title
            parsed_rel = self._parser.parse_release(release_title or source_path.name)
            if (
                parsed_rel.extra_tokens.get("is_omnibus")
                and not book.is_omnibus
                and not override_validation
            ):
                msg = (
                    f"Download '{release_title or source_path.name}' appears to be an "
                    "Omnibus / Box Set; review via Manual Import."
                )
                return BooksImportResultDTO(
                    imported=False,
                    status="import_blocked",
                    book_id=book_id,
                    warnings=[msg],
                    rejection_code="OMNIBUS_BUNDLE",
                    message=msg,
                )

            # 2. Discover & classify candidate eBook files
            discovered = await asyncio.to_thread(_discover_download_files_sync, source_path)
            media_candidates: list[Path] = []
            for fpath, fsize in discovered:
                cls_res = self._strategy.classify_file(
                    fpath, size_bytes=fsize, allowed_extensions=imp_cfg.allowed_extensions
                )
                if cls_res.kind == "media":
                    media_candidates.append(fpath)

            if not media_candidates:
                msg = f"No valid eBook files found in '{source_path}'."
                return BooksImportResultDTO(
                    imported=False,
                    status="import_blocked",
                    book_id=book_id,
                    warnings=[msg],
                    rejection_code="NO_VALID_FILES",
                    message=msg,
                )

            # 3. Read-only structural & embedded metadata probe on all candidate files
            probed_valid: list[tuple[Path, EbookProbeResult, str, str, int]] = []
            corrupt_errors: list[str] = []
            mismatch_code: str | None = None
            mismatch_msg: str | None = None

            for fpath in media_candidates:
                probe = await probe_ebook_file(fpath)
                if not probe.valid:
                    corrupt_errors.append(
                        f"{fpath.name}: {probe.error or 'Invalid eBook structure'}"
                    )
                    continue
                if not override_validation:
                    c_code, c_msg = self._check_embedded_metadata_contradiction(
                        probe,
                        book=book,
                        author=author,
                        known_isbns=known_isbns,
                        allowed_languages=allowed_langs,
                    )
                    if c_code:
                        mismatch_code = c_code
                        mismatch_msg = c_msg
                        continue

                qid, qtitle = FORMAT_TO_QUALITY_ID.get(probe.format, ("epub", probe.format.upper()))
                rank = qranks.get(qid, 0)
                if allowed_qids and qid not in allowed_qids and not override_validation:
                    continue
                probed_valid.append((fpath, probe, qid, qtitle, rank))

            if not probed_valid:
                if mismatch_code and mismatch_msg:
                    return BooksImportResultDTO(
                        imported=False,
                        status="import_blocked",
                        book_id=book_id,
                        warnings=[mismatch_msg],
                        rejection_code=mismatch_code,
                        message=mismatch_msg,
                    )
                err_text = (
                    "; ".join(corrupt_errors)
                    if corrupt_errors
                    else "No eBook files allowed by the Author's Quality Profile."
                )
                return BooksImportResultDTO(
                    imported=False,
                    status="import_blocked",
                    book_id=book_id,
                    warnings=[err_text],
                    rejection_code="CORRUPT_FILE" if corrupt_errors else "QUALITY_NOT_ALLOWED",
                    message=err_text,
                )

            # 4. Select files per `multi_format_policy` (`Q2`)
            probed_valid.sort(key=lambda item: (-item[4], -item[1].size_bytes, item[0].name))
            selected: list[tuple[Path, EbookProbeResult, str, str, int]]
            if naming_dto.multi_format_policy == "import_all_allowed_formats":
                seen_formats: set[str] = set()
                selected = []
                for item in probed_valid:
                    if item[1].format not in seen_formats:
                        seen_formats.add(item[1].format)
                        selected.append(item)
            else:
                selected = [probed_valid[0]]

            # 5. Determine existing files to replace via recycle bin (`Q2`)
            existing_files = (
                (await session.execute(select(BookFileRow).where(BookFileRow.book_id == book.id)))
                .scalars()
                .all()
            )
            incoming_formats = {item[1].format for item in selected}
            to_replace: list[BookFileRow]
            if naming_dto.multi_format_policy == "import_all_allowed_formats":
                to_replace = [ef for ef in existing_files if ef.format in incoming_formats]
            else:
                to_replace = list(existing_files)

            replaced_paths: list[str] = []
            for old_bf in to_replace:
                old_rf = await session.get(BookRootFolderRow, old_bf.root_folder_id)
                if old_rf:
                    await asyncio.to_thread(
                        _remove_file_respecting_recycle_sync,
                        Path(old_rf.path) / old_bf.relative_path,
                        relative_path=old_bf.relative_path,
                        root_path=Path(old_rf.path),
                        recycle_bin=imp_cfg.recycle_bin_path,
                    )
                replaced_paths.append(old_bf.relative_path)
                await session.delete(old_bf)
            await session.flush()

            # 6. Transfer verified eBook files strictly without writing sidecars (Principle II)
            imported_dtos: list[BookFileDTO] = []
            src_is_dir = await asyncio.to_thread(_is_dir_sync, source_path)
            cleanup_root = source_path if src_is_dir else source_path.parent
            for fpath, probe, qid, qtitle, _rank in selected:
                naming_ctx = BookNamingContext(
                    author_name=author.name,
                    author_sort_name=author.sort_name,
                    book_title=book.title,
                    book_series=series_row.title if series_row else None,
                    book_series_position=book.series_position,
                    release_year=book.release_year,
                    edition=active_ed.edition_notes if active_ed else None,
                    isbn=(active_ed.isbn13 or active_ed.isbn10) if active_ed else probe.isbn13,
                    book_format=probe.format,
                    language=probe.language or (active_ed.language if active_ed else "en"),
                )
                rel_dest = (
                    render_book_relative_path(naming_dto, naming_ctx)
                    if naming_dto.rename_books
                    else fpath.name
                )
                abs_dest = Path(rf.path) / rel_dest
                outcome = await self._import_service.transfer_engine.transfer_file(
                    source=fpath,
                    destination=abs_dest,
                    relative_path=rel_dest,
                    requested_mode=transfer_mode,
                    settings=imp_cfg,
                    cleanup_root=cleanup_root,
                )

                bf_row = BookFileRow(
                    book_id=book.id,
                    edition_id=active_ed.id if active_ed else None,
                    root_folder_id=rf.id,
                    relative_path=rel_dest,
                    size_bytes=outcome.size_bytes,
                    format=probe.format,
                    quality_id=qid,
                    quality_title=qtitle,
                    release_group=parsed_rel.release_group,
                    embedded_metadata_json=json.dumps(probe.to_metadata_dict()),
                )
                session.add(bf_row)
                await session.flush()

                event_type: Literal["upgraded", "imported"] = (
                    "upgraded" if replaced_paths else "imported"
                )
                await self._import_service.record_history_event(
                    session,
                    media_type="books",
                    event_type=event_type,
                    release_title=release_title or fpath.name,
                    media_item_id=book.id,
                    file_id=bf_row.id,
                    quality_id=qid,
                    indexer_id=indexer_id,
                    download_client_id=client_instance_id,
                    source_path=str(fpath),
                    destination_path=str(abs_dest),
                    transfer_mode=outcome.transfer_mode,
                    details={
                        "format": probe.format,
                        "multi_format_policy": naming_dto.multi_format_policy,
                        "replaced_files": replaced_paths,
                        "override_validation": override_validation,
                        "override_reason": override_reason or "",
                        "embedded_metadata": probe.to_metadata_dict(),
                        "download_id": download_id or "",
                    },
                )
                imported_dtos.append(
                    BookFileDTO(
                        id=bf_row.id,
                        book_id=bf_row.book_id,
                        edition_id=bf_row.edition_id,
                        root_folder_id=bf_row.root_folder_id,
                        relative_path=bf_row.relative_path,
                        size_bytes=bf_row.size_bytes,
                        format=bf_row.format,
                        quality_id=bf_row.quality_id,
                        quality_title=bf_row.quality_title,
                        release_group=bf_row.release_group,
                        embedded_metadata=probe.to_metadata_dict(),
                        imported_at=_ensure_utc(bf_row.imported_at),
                    )
                )

            await session.commit()

        return BooksImportResultDTO(
            imported=True,
            status="imported",
            book_id=book_id,
            imported_files=imported_dtos,
            replaced_files=replaced_paths,
            warnings=corrupt_errors,
            message=f"Imported {len(imported_dtos)} verified eBook file(s) for '{book.title}'.",
        )

    async def import_completed_download(self, tracked: TrackedDownloadDTO) -> ImportResultDTO:
        """Domain importer registered via `register_domain_importer('books', ...)`."""
        local_raw = tracked.mapped_local_path or tracked.remote_output_path or ""
        if not local_raw.strip():
            msg = "Completed Books download has no local or mapped output path."
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        if not tracked.media_item_id:
            msg = (
                "Completed Books download is not linked to a tracked Book; "
                "resolve via Manual Import."
            )
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=msg
            )
            return ImportResultDTO(status="import_blocked", warnings=[msg])

        async with self._db.session() as session:
            imp_cfg = await self._import_service.get_import_settings(session, "books")
        transfer_mode: TransferMode = (
            ("hardlink" if imp_cfg.use_hardlinks else "copy")
            if tracked.protocol == "torrent"
            else "move"
        )

        res = await self._execute_verified_book_import(
            source_path=Path(local_raw),
            book_id=tracked.media_item_id,
            edition_id=None,
            release_title=tracked.release_title,
            transfer_mode=transfer_mode,
            override_validation=False,
            download_id=tracked.download_id,
            indexer_id=tracked.indexer_id,
            client_instance_id=tracked.client_instance_id,
        )
        if not res.imported:
            await self._import_service.set_download_blocked_status(
                tracked.download_id, status="import_blocked", warning=res.message
            )
            return ImportResultDTO(status="import_blocked", warnings=res.warnings)

        await self._download_service.mark_imported(tracked.download_id)
        tracked_files = [
            TrackedLibraryFileDTO(
                file_id=bf.id,
                media_type="books",
                media_item_id=bf.book_id,
                title=tracked.release_title,
                release_title=tracked.release_title,
                root_folder="",
                relative_path=bf.relative_path,
                absolute_path=bf.relative_path,
                quality_id=bf.quality_id,
                quality_title=bf.quality_title,
                size_bytes=bf.size_bytes,
                transfer_mode=transfer_mode,
                source_download_id=tracked.download_id,
                imported_at=bf.imported_at,
                updated_at=bf.imported_at,
            )
            for bf in res.imported_files
        ]
        return ImportResultDTO(
            status="imported", imported_files=tracked_files, warnings=res.warnings
        )

    async def manual_import(self, req: BooksManualImportRequest) -> BooksImportResultDTO:
        async with self._db.session() as session:
            imp_cfg = await self._import_service.get_import_settings(session, "books")
        transfer_mode: TransferMode = (
            ("manual_hardlink" if imp_cfg.use_hardlinks else "manual_copy")
            if req.protocol == "torrent"
            else "manual_move"
        )
        res = await self._execute_verified_book_import(
            source_path=Path(req.source_path.strip()),
            book_id=req.book_id,
            edition_id=req.edition_id,
            release_title=Path(req.source_path.strip()).name,
            transfer_mode=transfer_mode,
            override_validation=req.override_validation,
            override_reason=req.override_reason,
            download_id=req.tracked_download_id,
        )
        if res.imported and req.tracked_download_id:
            with contextlib.suppress(Exception):
                await self._download_service.mark_imported(req.tracked_download_id)
        return res

    # ------------------------------------------------------------------
    # Organize / Rename, Two-Step Library Import Scanner & Disk Sync (`FR-010`)
    # ------------------------------------------------------------------

    async def preview_organize(self, req: OrganizePreviewRequest) -> OrganizePreviewResponse:
        async with self._db.session() as session:
            naming_dto = self._naming_to_dto(await self._get_naming_row(session))
            stmt = select(BookRow)
            if req.book_id:
                stmt = stmt.where(BookRow.id == req.book_id)
            elif req.author_id:
                stmt = stmt.where(BookRow.author_id == req.author_id)
            books = (await session.execute(stmt)).scalars().all()
            authors = {
                a.id: a for a in (await session.execute(select(BookAuthorRow))).scalars().all()
            }
            series_map = {
                s.id: s for s in (await session.execute(select(BookSeriesRow))).scalars().all()
            }
            book_ids = [b.id for b in books]
            files = (
                (
                    await session.execute(
                        select(BookFileRow).where(BookFileRow.book_id.in_(book_ids))
                    )
                )
                .scalars()
                .all()
                if book_ids
                else []
            )
            eds = {
                e.id: e
                for e in (
                    (
                        await session.execute(
                            select(BookEditionRow).where(BookEditionRow.book_id.in_(book_ids))
                        )
                    )
                    .scalars()
                    .all()
                    if book_ids
                    else []
                )
            }
            books_by_id = {b.id: b for b in books}

        changes: list[OrganizeChangeDTO] = []
        for bf in files:
            book = books_by_id[bf.book_id]
            author = authors[book.author_id]
            ser = series_map.get(book.series_id) if book.series_id else None
            ed = eds.get(bf.edition_id or book.selected_edition_id or "")
            meta = _json_dict(bf.embedded_metadata_json)
            ctx = BookNamingContext(
                author_name=author.name,
                author_sort_name=author.sort_name,
                book_title=book.title,
                book_series=ser.title if ser else None,
                book_series_position=book.series_position,
                release_year=book.release_year,
                edition=ed.edition_notes if ed else None,
                isbn=(ed.isbn13 or ed.isbn10) if ed else meta.get("isbn13"),
                book_format=bf.format,
                language=meta.get("language") or (ed.language if ed else "en"),
            )
            target_rel = render_book_relative_path(naming_dto, ctx)
            changes.append(
                OrganizeChangeDTO(
                    book_file_id=bf.id,
                    book_id=book.id,
                    book_title=book.title,
                    current_relative_path=bf.relative_path,
                    target_relative_path=target_rel,
                    changed=bf.relative_path != target_rel,
                )
            )
        return OrganizePreviewResponse(
            changes=changes,
            changed_count=sum(1 for c in changes if c.changed),
        )

    async def apply_organize(self, req: OrganizePreviewRequest) -> OrganizeApplyResponse:
        preview = await self.preview_organize(req)
        renamed = 0
        skipped = 0
        errors: list[str] = []
        async with self._db.session() as session:
            imp_cfg = await self._import_service.get_import_settings(session, "books")
            for ch in preview.changes:
                if not ch.changed:
                    skipped += 1
                    continue
                bf = await session.get(BookFileRow, ch.book_file_id)
                if bf is None:
                    skipped += 1
                    continue
                rf = await session.get(BookRootFolderRow, bf.root_folder_id)
                if rf is None:
                    errors.append(f"Missing root folder for file '{bf.relative_path}'.")
                    continue
                cur = Path(rf.path) / bf.relative_path
                tgt = Path(rf.path) / ch.target_relative_path
                try:
                    await asyncio.to_thread(
                        self._import_service.transfer_engine._sync_rename_library_file,
                        current_path=cur,
                        target_path=tgt,
                        settings=imp_cfg,
                        library_root=Path(rf.path),
                    )
                    bf.relative_path = ch.target_relative_path
                    await self._import_service.record_history_event(
                        session,
                        media_type="books",
                        event_type="renamed",
                        release_title=ch.book_title,
                        media_item_id=bf.book_id,
                        file_id=bf.id,
                        source_path=str(cur),
                        destination_path=str(tgt),
                        details={"from": ch.current_relative_path, "to": ch.target_relative_path},
                    )
                    renamed += 1
                except Exception as exc:
                    errors.append(f"{bf.relative_path}: {exc}")
            await session.commit()
        return OrganizeApplyResponse(renamed_count=renamed, skipped_count=skipped, errors=errors)

    async def scan_library_import(
        self,
        req: LibraryImportScanRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> LibraryImportScanResponse:
        """Step 1: Strictly read-only existing Books directory scan (zero disk/DB writes)."""
        async with self._db.session() as session:
            rf: BookRootFolderRow | None = None
            if req.root_folder_id:
                rf = await session.get(BookRootFolderRow, req.root_folder_id)
                if rf is None:
                    raise BooksNotFoundError(f"Books root folder '{req.root_folder_id}' not found.")
                scan_dir = Path(rf.path)
            elif req.path:
                resolved_scan_str, _ = await asyncio.to_thread(_resolve_dir_sync, req.path)
                scan_dir = Path(resolved_scan_str)
            else:
                rf = (
                    (
                        await session.execute(
                            select(BookRootFolderRow).order_by(BookRootFolderRow.is_default.desc())
                        )
                    )
                    .scalars()
                    .first()
                )
                if rf is None:
                    raise ValueError("Specify root_folder_id or path to scan.")
                scan_dir = Path(rf.path)

            tracked_rel = {
                f.relative_path
                for f in (
                    await session.execute(
                        select(BookFileRow).where(
                            BookFileRow.root_folder_id == (rf.id if rf else "")
                        )
                    )
                )
                .scalars()
                .all()
            }

        discovered = await discover_book_files_readonly(scan_dir)
        candidates: list[LibraryImportCandidateDTO] = []

        for item in discovered:
            p = item.probe
            if not p.valid:
                candidates.append(
                    LibraryImportCandidateDTO(
                        source_path=str(item.source_path),
                        relative_path=item.relative_path,
                        size_bytes=p.size_bytes,
                        format=p.format,
                        valid=False,
                        validation_error=p.error,
                        match_status="invalid",
                    )
                )
                continue

            if item.relative_path in tracked_rel:
                candidates.append(
                    LibraryImportCandidateDTO(
                        source_path=str(item.source_path),
                        relative_path=item.relative_path,
                        size_bytes=p.size_bytes,
                        format=p.format,
                        embedded_title=p.title,
                        embedded_author=p.author,
                        embedded_isbn=p.isbn13 or p.isbn10,
                        embedded_language=p.language,
                        embedded_page_count=p.page_count,
                        valid=True,
                        match_status="already_tracked",
                        proposed_author_name=item.inferred_author,
                        proposed_book_title=item.inferred_title,
                    )
                )
                continue

            lookup_q = (
                p.isbn13
                or p.isbn10
                or f"{item.inferred_author or ''} {item.inferred_title or ''}".strip()
            )
            top: BookLookupResultDTO | None = None
            if lookup_q:
                with contextlib.suppress(Exception):
                    lres = await self.lookup_metadata(lookup_q, transport=transport)
                    if lres.results:
                        top = lres.results[0]

            if top is not None:
                candidates.append(
                    LibraryImportCandidateDTO(
                        source_path=str(item.source_path),
                        relative_path=item.relative_path,
                        size_bytes=p.size_bytes,
                        format=p.format,
                        embedded_title=p.title,
                        embedded_author=p.author,
                        embedded_isbn=p.isbn13 or p.isbn10,
                        embedded_language=p.language,
                        embedded_page_count=p.page_count,
                        valid=True,
                        match_status="matched",
                        proposed_provider=top.provider,
                        proposed_author_external_id=top.author_external_id,
                        proposed_book_external_id=top.external_id,
                        proposed_author_name=top.author_name,
                        proposed_book_title=top.title,
                        proposed_series_title=top.series_title or item.inferred_series,
                        proposed_series_position=top.series_position
                        or item.inferred_series_position,
                        proposed_release_year=top.release_year or item.inferred_year,
                        proposed_isbn13=top.isbn13 or p.isbn13,
                        proposed_language=p.language or top.language or "en",
                    )
                )
            else:
                candidates.append(
                    LibraryImportCandidateDTO(
                        source_path=str(item.source_path),
                        relative_path=item.relative_path,
                        size_bytes=p.size_bytes,
                        format=p.format,
                        embedded_title=p.title,
                        embedded_author=p.author,
                        embedded_isbn=p.isbn13 or p.isbn10,
                        embedded_language=p.language,
                        embedded_page_count=p.page_count,
                        valid=True,
                        match_status="unmatched",
                        proposed_author_name=item.inferred_author,
                        proposed_book_title=item.inferred_title,
                        proposed_series_title=item.inferred_series,
                        proposed_series_position=item.inferred_series_position,
                        proposed_release_year=item.inferred_year,
                        proposed_isbn13=p.isbn13,
                        proposed_language=p.language or "en",
                    )
                )

        return LibraryImportScanResponse(
            root_folder_id=rf.id if rf else None,
            scanned_path=str(scan_dir),
            total_files=len(candidates),
            matched_count=sum(1 for c in candidates if c.match_status == "matched"),
            unmatched_count=sum(1 for c in candidates if c.match_status == "unmatched"),
            already_tracked_count=sum(1 for c in candidates if c.match_status == "already_tracked"),
            invalid_count=sum(1 for c in candidates if c.match_status == "invalid"),
            candidates=candidates,
        )

    async def commit_library_import(
        self,
        req: LibraryImportCommitRequest,
    ) -> LibraryImportCommitResponse:
        """Step 2: Non-destructively register confirmed eBook files without moving disk files."""
        imported = 0
        skipped = 0
        created_authors = 0
        created_books = 0
        errors: list[str] = []

        async with self._db.session() as session:
            rf, qp_id, mp = await self._resolve_defaults(
                session,
                root_folder_id=req.root_folder_id,
                quality_profile_id=req.quality_profile_id,
                metadata_profile_id=req.metadata_profile_id,
            )
            root_str, _ = await asyncio.to_thread(_resolve_dir_sync, rf.path)
            root_path = Path(root_str)

            for item in req.items:
                src, is_valid_file = await asyncio.to_thread(_resolve_file_sync, item.source_path)
                if not is_valid_file:
                    errors.append(f"File not found: {item.source_path}")
                    skipped += 1
                    continue
                try:
                    rel_path = src.relative_to(root_path).as_posix()
                except ValueError:
                    errors.append(f"File '{src}' is outside root folder '{root_path}'.")
                    skipped += 1
                    continue

                dup_file = (
                    await session.execute(
                        select(BookFileRow).where(
                            BookFileRow.root_folder_id == rf.id,
                            BookFileRow.relative_path == rel_path,
                        )
                    )
                ).scalar_one_or_none()
                if dup_file is not None:
                    skipped += 1
                    continue

                is_unmatched = not item.book_external_id
                if is_unmatched and not (item.local_only or req.allow_local_unmatched):
                    skipped += 1
                    continue

                probe = await probe_ebook_file(src)
                if not probe.valid:
                    errors.append(f"{src.name}: {probe.error}")
                    skipped += 1
                    continue

                author_name = (item.author_name or probe.author or "Unknown Author").strip()
                book_title = (item.book_title or probe.title or src.stem).strip()

                author_row = (
                    (
                        await session.execute(
                            select(BookAuthorRow).where(
                                func.lower(BookAuthorRow.name) == author_name.lower()
                            )
                        )
                    )
                    .scalars()
                    .first()
                )
                if author_row is None:
                    ext_a = (
                        {item.provider or "openlibrary": item.author_external_id}
                        if item.author_external_id
                        else {}
                    )
                    author_row = BookAuthorRow(
                        external_ids_json=json.dumps(ext_a),
                        primary_provider="local"
                        if is_unmatched
                        else (item.provider or "openlibrary"),
                        local_only=is_unmatched,
                        name=author_name,
                        sort_name=compute_author_sort_name(author_name),
                        monitored=req.monitored,
                        monitor_policy="specific_book",
                        quality_profile_id=qp_id,
                        metadata_profile_id=mp.id,
                        root_folder_id=rf.id,
                        folder_path=str(src.parent),
                    )
                    session.add(author_row)
                    await session.flush()
                    created_authors += 1

                series_row: BookSeriesRow | None = None
                if item.series_title:
                    series_row = (
                        (
                            await session.execute(
                                select(BookSeriesRow).where(
                                    BookSeriesRow.author_id == author_row.id,
                                    func.lower(BookSeriesRow.title)
                                    == item.series_title.strip().lower(),
                                )
                            )
                        )
                        .scalars()
                        .first()
                    )
                    if series_row is None:
                        series_row = BookSeriesRow(
                            author_id=author_row.id,
                            title=item.series_title.strip(),
                            monitored=req.monitored,
                        )
                        session.add(series_row)
                        await session.flush()

                book_row = (
                    (
                        await session.execute(
                            select(BookRow).where(
                                BookRow.author_id == author_row.id,
                                func.lower(BookRow.title) == book_title.lower(),
                            )
                        )
                    )
                    .scalars()
                    .first()
                )
                if book_row is None:
                    ext_b = (
                        {item.provider or "openlibrary": item.book_external_id}
                        if item.book_external_id
                        else {}
                    )
                    book_row = BookRow(
                        author_id=author_row.id,
                        series_id=series_row.id if series_row else None,
                        series_position=item.series_position,
                        series_position_num=parse_series_position_num(item.series_position),
                        external_ids_json=json.dumps(ext_b),
                        local_only=is_unmatched,
                        title=book_title,
                        sort_title=_sort_title(book_title),
                        release_year=item.release_year,
                        release_date=date(item.release_year, 1, 1) if item.release_year else None,
                        is_omnibus=is_omnibus_or_box_set(book_title),
                        monitored=req.monitored,
                    )
                    session.add(book_row)
                    await session.flush()
                    created_books += 1

                i10, i13 = normalize_isbn_pair(probe.isbn10, item.isbn13 or probe.isbn13)
                ed_row = BookEditionRow(
                    book_id=book_row.id,
                    isbn10=i10,
                    isbn13=i13,
                    title=book_title,
                    language=canonicalize_language(probe.language or item.language)[0],
                    publisher=probe.publisher or "",
                    page_count=probe.page_count,
                    format_type="ebook",
                    completeness_score=compute_edition_completeness_score(
                        isbn13=i13,
                        isbn10=i10,
                        language=probe.language or item.language,
                        publisher=probe.publisher or "",
                        page_count=probe.page_count,
                    ),
                )
                session.add(ed_row)
                await session.flush()
                if book_row.selected_edition_id is None:
                    book_row.selected_edition_id = ed_row.id

                qid, qtitle = FORMAT_TO_QUALITY_ID.get(probe.format, ("epub", probe.format.upper()))
                bf_row = BookFileRow(
                    book_id=book_row.id,
                    edition_id=ed_row.id,
                    root_folder_id=rf.id,
                    relative_path=rel_path,
                    size_bytes=probe.size_bytes,
                    format=probe.format,
                    quality_id=qid,
                    quality_title=qtitle,
                    embedded_metadata_json=json.dumps(probe.to_metadata_dict()),
                )
                session.add(bf_row)
                imported += 1

            await session.commit()

        return LibraryImportCommitResponse(
            imported_count=imported,
            skipped_count=skipped,
            created_authors=created_authors,
            created_books=created_books,
            errors=errors,
        )

    async def run_disk_sync(self) -> DiskSyncResultDTO:
        """Periodic Books Disk Sync: prune orphaned BookFile rows for missing disk files."""
        async with self._db.session() as session:
            files = (await session.execute(select(BookFileRow))).scalars().all()
            rfs = {
                rf.id: rf
                for rf in (await session.execute(select(BookRootFolderRow))).scalars().all()
            }
            checks = [
                (bf, Path(rfs[bf.root_folder_id].path) / bf.relative_path)
                for bf in files
                if bf.root_folder_id in rfs
            ]

            def _missing_paths_sync(paths: list[Path]) -> list[bool]:
                return [not p.exists() for p in paths]

            is_missing = await asyncio.to_thread(_missing_paths_sync, [p for _, p in checks])
            missing_paths: list[str] = []
            for (bf, full_path), vanished in zip(checks, is_missing, strict=True):
                if vanished:
                    missing_paths.append(str(full_path))
                    await session.delete(bf)
            await session.commit()

        return DiskSyncResultDTO(
            checked_files=len(checks),
            removed_orphans=len(missing_paths),
            missing_paths=missing_paths,
        )

    # ------------------------------------------------------------------
    # Calendar, Wanted & Atomic Bulk Management (`FR-011`, `SC-008`)
    # ------------------------------------------------------------------

    async def list_calendar(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        monitored_only: bool = True,
    ) -> list[BooksCalendarEntryDTO]:
        books = await self.list_books(monitored=True if monitored_only else None)
        out: list[BooksCalendarEntryDTO] = []
        for b in books:
            if b.release_date is None:
                continue
            if start is not None and b.release_date < start:
                continue
            if end is not None and b.release_date > end:
                continue
            out.append(
                BooksCalendarEntryDTO(
                    book_id=b.id,
                    author_id=b.author_id,
                    author_name=b.author_name,
                    title=b.title,
                    series_title=b.series_title,
                    series_position=b.series_position,
                    release_date=b.release_date,
                    cover_url=b.cover_url,
                    monitored=b.monitored,
                    status=b.status,
                    owned_formats=b.owned_formats,
                )
            )
        out.sort(key=lambda e: (e.release_date, e.author_name, e.title))
        return out

    async def render_calendar_ics(self, *, monitored_only: bool = True) -> str:
        entries = await self.list_calendar(monitored_only=monitored_only)
        return render_books_ics(entries)

    async def list_wanted_missing(self) -> list[BookSummaryDTO]:
        books = await self.list_books(monitored=True)
        return [b for b in books if b.status == "missing"]

    async def list_wanted_cutoff_unmet(self) -> list[BookSummaryDTO]:
        books = await self.list_books(monitored=True)
        return [b for b in books if b.file_count > 0 and not b.cutoff_met]

    async def search_wanted(
        self,
        req: WantedSearchRequest,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> BookSearchResultDTO:
        if req.search_all or not req.book_ids:
            targets = (
                await self.list_wanted_missing()
                if req.mode == "missing"
                else await self.list_wanted_cutoff_unmet()
            )
            ids = [b.id for b in targets]
        else:
            ids = list(req.book_ids)
        return await self._search_book_list(ids, transport=transport)

    async def bulk_edit_authors(self, req: AuthorBulkEditRequest) -> BulkOperationResultDTO:
        updated = 0
        re_evaluated = 0
        moved_files = 0
        async with self._db.session() as session:
            authors = (
                (
                    await session.execute(
                        select(BookAuthorRow).where(BookAuthorRow.id.in_(req.author_ids))
                    )
                )
                .scalars()
                .all()
            )
            new_mp: BookMetadataProfileRow | None = None
            if req.metadata_profile_id:
                new_mp = await session.get(BookMetadataProfileRow, req.metadata_profile_id)
                if new_mp is None:
                    raise BooksNotFoundError(
                        f"Book Metadata Profile '{req.metadata_profile_id}' not found."
                    )
            new_rf: BookRootFolderRow | None = None
            if req.root_folder_id:
                new_rf = await session.get(BookRootFolderRow, req.root_folder_id)
                if new_rf is None:
                    raise BooksNotFoundError(f"Books root folder '{req.root_folder_id}' not found.")
            naming_dto = self._naming_to_dto(await self._get_naming_row(session))

            for author in authors:
                if req.monitored is not None:
                    author.monitored = req.monitored
                if req.quality_profile_id is not None:
                    author.quality_profile_id = req.quality_profile_id
                if req.add_tags or req.remove_tags:
                    tags = set(_json_str_list(author.tags_json))
                    tags.update(req.add_tags)
                    tags.difference_update(req.remove_tags)
                    author.tags_json = json.dumps(sorted(tags))
                if new_rf is not None and new_rf.id != author.root_folder_id:
                    old_rf = await session.get(BookRootFolderRow, author.root_folder_id)
                    rel_a = render_author_folder(naming_dto, author_name=author.name)
                    author.root_folder_id = new_rf.id
                    author.folder_path = str(Path(new_rf.path) / rel_a) if rel_a else new_rf.path
                    if req.move_files and old_rf is not None:
                        moved_files += await self._move_author_files_to_root(
                            session, author.id, old_rf, new_rf
                        )
                if new_mp is not None and new_mp.id != author.metadata_profile_id:
                    author.metadata_profile_id = new_mp.id
                    re_evaluated += await self._reevaluate_unowned_books_for_author(
                        session, author, new_mp
                    )
                updated += 1
            await session.commit()
        return BulkOperationResultDTO(
            updated_count=updated,
            re_evaluated_books=re_evaluated,
            moved_files=moved_files,
        )

    async def bulk_delete_authors(self, req: AuthorBulkDeleteRequest) -> BulkOperationResultDTO:
        deleted = 0
        for aid in req.author_ids:
            try:
                await self.delete_author(aid, delete_files=req.delete_files)
                deleted += 1
            except BooksNotFoundError:
                continue
        return BulkOperationResultDTO(deleted_count=deleted)

    async def bulk_edit_books(self, req: BookBulkEditRequest) -> BulkOperationResultDTO:
        updated = 0
        async with self._db.session() as session:
            books = (
                (await session.execute(select(BookRow).where(BookRow.id.in_(req.book_ids))))
                .scalars()
                .all()
            )
            for b in books:
                if req.monitored is not None:
                    b.monitored = req.monitored
                if req.add_tags or req.remove_tags:
                    tags = set(_json_str_list(b.tags_json))
                    tags.update(req.add_tags)
                    tags.difference_update(req.remove_tags)
                    b.tags_json = json.dumps(sorted(tags))
                updated += 1
            await session.commit()
        return BulkOperationResultDTO(updated_count=updated)
