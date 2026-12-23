"""Enabled-domain Media-Cron adapters preserving strict domain isolation (`014`, `FR-017`)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx
from sqlalchemy import select

from media_harvester.core.config import MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import TrackedLibraryFile
from media_harvester.core.integrations.media_cron.models import (
    AdHocDetectedMetadata,
    DelegatedUpgradeExistingFile,
)


async def _load_tracked_upgrade_files(
    db: DatabaseManager,
    media_type: MediaType,
    media_item_id: str | None,
) -> list[DelegatedUpgradeExistingFile]:
    if not media_item_id:
        return []
    async with db.session() as session:
        rows = (
            await session.execute(
                select(TrackedLibraryFile).where(
                    TrackedLibraryFile.media_type == media_type,
                    TrackedLibraryFile.media_item_id == media_item_id,
                )
            )
        ).scalars().all()
    return [
        DelegatedUpgradeExistingFile(
            existing_file_id=r.file_id,
            existing_path=r.absolute_path,
        )
        for r in rows
        if r.absolute_path
    ]


def _parse_int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(str(val).strip())
    except ValueError:
        return None


@dataclass(frozen=True)
class DomainDelegatedContext:
    """Authoritative catalog context resolved by an enabled domain adapter."""

    entity_id: str | None = None
    entity_type: str = "media"
    title: str = ""
    sort_title: str = ""
    year: int | None = None
    parent_title: str | None = None
    external_ids: dict[str, str] = field(default_factory=dict)
    root_folder: Path | None = None
    upgrade_existing_files: list[DelegatedUpgradeExistingFile] = field(default_factory=list)


@dataclass(frozen=True)
class AdHocMatchedEntity:
    """Catalog entry matched (or auto-created unmonitored) during ad-hoc intake."""

    entity_id: str
    title: str
    year: int | None = None
    root_folder: Path | None = None
    auto_created: bool = False


class MediaCronDomainAdapter(Protocol):
    media_type: MediaType

    async def list_root_folders(self) -> list[Path]: ...

    async def resolve_delegated_context(
        self,
        *,
        media_item_id: str | None,
        release_title: str,
    ) -> DomainDelegatedContext: ...

    async def match_adhoc_entity(
        self,
        metadata: AdHocDetectedMetadata,
    ) -> AdHocMatchedEntity | None: ...

    async def auto_create_untracked_entity(
        self,
        metadata: AdHocDetectedMetadata,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AdHocMatchedEntity | None: ...


def _norm_text(val: str | None) -> str:
    return " ".join((val or "").strip().lower().split())


class _MoviesMediaCronAdapter:
    media_type: MediaType = "movies"

    def __init__(self, db: DatabaseManager, service: Any) -> None:
        self._db = db
        self._service = service

    async def list_root_folders(self) -> list[Path]:
        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
        return [Path(str(r.path)) for r in roots if getattr(r, "path", None)]

    async def resolve_delegated_context(
        self,
        *,
        media_item_id: str | None,
        release_title: str,
    ) -> DomainDelegatedContext:
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        if not media_item_id:
            return DomainDelegatedContext(
                entity_type="movie",
                title=release_title,
                sort_title=release_title.lower(),
                root_folder=default_root,
            )
        async with self._db.session() as session:
            try:
                detail = await self._service.get_movie(session, media_item_id)
            except Exception:
                return DomainDelegatedContext(
                    entity_id=media_item_id,
                    entity_type="movie",
                    title=release_title,
                    sort_title=release_title.lower(),
                    root_folder=default_root,
                )
        ext_ids: dict[str, str] = {}
        if getattr(detail, "tmdb_id", None):
            ext_ids["tmdb_id"] = str(detail.tmdb_id)
        if getattr(detail, "imdb_id", None):
            ext_ids["imdb_id"] = str(detail.imdb_id)
        root_p = (
            Path(str(detail.root_folder_path))
            if getattr(detail, "root_folder_path", None)
            else default_root
        )
        existing_upgrades: list[DelegatedUpgradeExistingFile] = []
        movie_file = getattr(detail, "movie_file", None)
        if movie_file is not None and getattr(movie_file, "absolute_path", None):
            existing_upgrades.append(
                DelegatedUpgradeExistingFile(
                    existing_file_id=str(
                        getattr(movie_file, "file_id", None) or getattr(movie_file, "id", "")
                    ),
                    existing_path=str(movie_file.absolute_path),
                )
            )
        return DomainDelegatedContext(
            entity_id=str(getattr(detail, "movie_id", media_item_id)),
            entity_type="movie",
            title=str(getattr(detail, "title", release_title)),
            sort_title=str(getattr(detail, "sort_title", "") or detail.title.lower()),
            year=getattr(detail, "year", None),
            external_ids=ext_ids,
            root_folder=root_p,
            upgrade_existing_files=existing_upgrades,
        )

    async def match_adhoc_entity(
        self, metadata: AdHocDetectedMetadata
    ) -> AdHocMatchedEntity | None:
        async with self._db.session() as session:
            movies = await self._service.list_movies(session)
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        ext = metadata.external_ids or {}
        want_tmdb = str(ext.get("tmdb_id") or ext.get("tmdb") or "").strip()
        want_imdb = str(ext.get("imdb_id") or ext.get("imdb") or "").strip().lower()
        want_title = _norm_text(metadata.title)

        for m in movies:
            if want_tmdb and str(getattr(m, "tmdb_id", "")) == want_tmdb:
                return AdHocMatchedEntity(
                    entity_id=str(m.movie_id),
                    title=m.title,
                    year=m.year,
                    root_folder=default_root,
                )
            if want_imdb and str(getattr(m, "imdb_id", "") or "").lower() == want_imdb:
                return AdHocMatchedEntity(
                    entity_id=str(m.movie_id),
                    title=m.title,
                    year=m.year,
                    root_folder=default_root,
                )
        for m in movies:
            if (
                want_title
                and _norm_text(m.title) == want_title
                and (metadata.year is None or m.year is None or m.year == metadata.year)
            ):
                return AdHocMatchedEntity(
                    entity_id=str(m.movie_id),
                    title=m.title,
                    year=m.year,
                    root_folder=default_root,
                )
        return None

    async def auto_create_untracked_entity(
        self,
        metadata: AdHocDetectedMetadata,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AdHocMatchedEntity | None:
        from media_harvester.media.movies.schemas import MovieCreateRequest

        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
            if not roots:
                return None
            default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
            tmdb_raw = (metadata.external_ids or {}).get("tmdb_id") or (
                metadata.external_ids or {}
            ).get("tmdb")
            tmdb_id: int | None = None
            if tmdb_raw:
                try:
                    tmdb_id = int(str(tmdb_raw))
                except ValueError:
                    tmdb_id = None
            if tmdb_id is None and metadata.title.strip():
                results = await self._service.lookup_movies(
                    session, metadata.title.strip(), transport=transport
                )
                exact = [
                    r
                    for r in results
                    if _norm_text(r.title) == _norm_text(metadata.title)
                    and (metadata.year is None or r.year is None or r.year == metadata.year)
                ]
                if len(exact) == 1:
                    tmdb_id = int(exact[0].tmdb_id)
                elif len(results) == 1:
                    tmdb_id = int(results[0].tmdb_id)
            if tmdb_id is None:
                return None
            req = MovieCreateRequest(
                tmdb_id=tmdb_id,
                root_folder_id=default_root.root_folder_id,
                monitored=False,  # Created UNMONITORED by default per Session 2026-12-23
                search_on_add=False,
            )
            detail = await self._service.add_movie(session, req, transport=transport)
        return AdHocMatchedEntity(
            entity_id=str(detail.movie_id),
            title=detail.title,
            year=detail.year,
            root_folder=Path(str(default_root.path)),
            auto_created=True,
        )


class _BooksMediaCronAdapter:
    media_type: MediaType = "books"

    def __init__(self, service: Any) -> None:
        self._service = service

    async def list_root_folders(self) -> list[Path]:
        roots = await self._service.list_root_folders()
        return [Path(str(r.path)) for r in roots if getattr(r, "path", None)]

    async def resolve_delegated_context(
        self,
        *,
        media_item_id: str | None,
        release_title: str,
    ) -> DomainDelegatedContext:
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        books = await self._service.list_books()
        found = next((b for b in books if str(getattr(b, "id", "")) == media_item_id), None)
        if found is None:
            return DomainDelegatedContext(
                entity_id=media_item_id,
                entity_type="book",
                title=release_title,
                sort_title=release_title.lower(),
                root_folder=default_root,
            )
        ext_ids = {
            str(k): str(v) for k, v in (getattr(found, "external_ids", None) or {}).items() if v
        }
        if getattr(found, "selected_edition_isbn13", None):
            ext_ids["isbn13"] = str(found.selected_edition_isbn13)
        return DomainDelegatedContext(
            entity_id=str(found.id),
            entity_type="book",
            title=str(found.title),
            sort_title=str(getattr(found, "sort_title", "") or found.title.lower()),
            year=getattr(found, "release_year", None),
            parent_title=getattr(found, "author_name", None),
            external_ids=ext_ids,
            root_folder=default_root,
        )

    async def match_adhoc_entity(
        self, metadata: AdHocDetectedMetadata
    ) -> AdHocMatchedEntity | None:
        books = await self._service.list_books()
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        ext = metadata.external_ids or {}
        want_ol = str(ext.get("openlibrary_id") or ext.get("openlibrary") or "").strip()
        want_isbn = str(ext.get("isbn13") or ext.get("isbn") or "").strip()
        want_title = _norm_text(metadata.title)

        for b in books:
            b_ext = getattr(b, "external_ids", None) or {}
            if want_ol and want_ol in [str(v) for v in b_ext.values()]:
                return AdHocMatchedEntity(
                    entity_id=str(b.id),
                    title=b.title,
                    year=getattr(b, "release_year", None),
                    root_folder=default_root,
                )
            if want_isbn and str(getattr(b, "selected_edition_isbn13", "") or "") == want_isbn:
                return AdHocMatchedEntity(
                    entity_id=str(b.id),
                    title=b.title,
                    year=getattr(b, "release_year", None),
                    root_folder=default_root,
                )
        for b in books:
            if want_title and _norm_text(b.title) == want_title:
                return AdHocMatchedEntity(
                    entity_id=str(b.id),
                    title=b.title,
                    year=getattr(b, "release_year", None),
                    root_folder=default_root,
                )
        return None

    async def auto_create_untracked_entity(
        self,
        metadata: AdHocDetectedMetadata,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AdHocMatchedEntity | None:
        from media_harvester.media.books.schemas import AddAuthorOrBookRequest

        roots = await self._service.list_root_folders()
        if not roots or not metadata.title.strip():
            return None
        default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
        ext = metadata.external_ids or {}
        req = AddAuthorOrBookRequest(
            book_external_id=ext.get("openlibrary_id") or ext.get("book_external_id"),
            isbn=ext.get("isbn13") or ext.get("isbn"),
            author_name=metadata.author or "Unknown Author",
            book_title=metadata.title.strip(),
            root_folder_id=str(default_root.id),
            monitored=False,  # Created UNMONITORED by default per Session 2026-12-23
            monitor_policy="none",
            search_on_add=False,
        )
        detail = await self._service.add_author_or_book(req, transport=transport)
        books_list = list(getattr(detail, "books", []) or [])
        target = next(
            (b for b in books_list if _norm_text(b.title) == _norm_text(metadata.title)),
            books_list[0] if books_list else None,
        )
        if target is None:
            return None
        return AdHocMatchedEntity(
            entity_id=str(target.id),
            title=target.title,
            year=getattr(target, "release_year", metadata.year),
            root_folder=Path(str(default_root.path)),
            auto_created=True,
        )


class _TvMediaCronAdapter:
    """Authoritative TV Series adapter (`T037`)."""

    media_type: MediaType = "tv"

    def __init__(self, db: DatabaseManager, service: Any) -> None:
        self._db = db
        self._service = service

    async def list_root_folders(self) -> list[Path]:
        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
        return [Path(str(r.path)) for r in roots if getattr(r, "path", None)]

    async def resolve_delegated_context(
        self,
        *,
        media_item_id: str | None,
        release_title: str,
    ) -> DomainDelegatedContext:
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        if not media_item_id:
            return DomainDelegatedContext(
                entity_type="series",
                title=release_title,
                sort_title=release_title.lower(),
                root_folder=default_root,
            )
        async with self._db.session() as session:
            try:
                detail = await self._service.get_series(session, media_item_id)
            except Exception:
                return DomainDelegatedContext(
                    entity_id=media_item_id,
                    entity_type="series",
                    title=release_title,
                    sort_title=release_title.lower(),
                    root_folder=default_root,
                )
        ext_ids: dict[str, str] = {}
        if getattr(detail, "tvdb_id", None):
            ext_ids["tvdb_id"] = str(detail.tvdb_id)
        if getattr(detail, "tmdb_id", None):
            ext_ids["tmdb_id"] = str(detail.tmdb_id)
        if getattr(detail, "imdb_id", None):
            ext_ids["imdb_id"] = str(detail.imdb_id)
        root_p = (
            Path(str(detail.root_folder_path))
            if getattr(detail, "root_folder_path", None)
            else default_root
        )
        upgrades = await _load_tracked_upgrade_files(self._db, "tv", str(detail.id))
        return DomainDelegatedContext(
            entity_id=str(detail.id),
            entity_type="series",
            title=str(getattr(detail, "title", release_title)),
            sort_title=str(getattr(detail, "sort_title", "") or detail.title.lower()),
            year=getattr(detail, "year", None),
            external_ids=ext_ids,
            root_folder=root_p,
            upgrade_existing_files=upgrades,
        )

    async def match_adhoc_entity(
        self, metadata: AdHocDetectedMetadata
    ) -> AdHocMatchedEntity | None:
        async with self._db.session() as session:
            items = await self._service.list_series(session)
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        ext = metadata.external_ids or {}
        want_tvdb = str(ext.get("tvdb_id") or ext.get("tvdb") or "").strip()
        want_tmdb = str(ext.get("tmdb_id") or ext.get("tmdb") or "").strip()
        want_imdb = str(ext.get("imdb_id") or ext.get("imdb") or "").strip().lower()
        want_title = _norm_text(metadata.title)

        for s in items:
            sid = str(getattr(s, "series_id", getattr(s, "id", "")))
            if want_tvdb and str(getattr(s, "tvdb_id", "") or "") == want_tvdb:
                return AdHocMatchedEntity(
                    entity_id=sid,
                    title=str(s.title),
                    year=getattr(s, "year", None),
                    root_folder=default_root,
                )
            if want_tmdb and str(getattr(s, "tmdb_id", "") or "") == want_tmdb:
                return AdHocMatchedEntity(
                    entity_id=sid,
                    title=str(s.title),
                    year=getattr(s, "year", None),
                    root_folder=default_root,
                )
            if want_imdb and str(getattr(s, "imdb_id", "") or "").lower() == want_imdb:
                return AdHocMatchedEntity(
                    entity_id=sid,
                    title=str(s.title),
                    year=getattr(s, "year", None),
                    root_folder=default_root,
                )
        for s in items:
            if (
                want_title
                and _norm_text(getattr(s, "title", "")) == want_title
                and (
                    metadata.year is None
                    or getattr(s, "year", None) is None
                    or getattr(s, "year", None) == metadata.year
                )
            ):
                sid = str(getattr(s, "series_id", getattr(s, "id", "")))
                return AdHocMatchedEntity(
                    entity_id=sid,
                    title=str(s.title),
                    year=getattr(s, "year", None),
                    root_folder=default_root,
                )
        return None

    async def auto_create_untracked_entity(
        self,
        metadata: AdHocDetectedMetadata,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AdHocMatchedEntity | None:
        from media_harvester.media.tv.schemas import SeriesCreateRequest

        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
        if not roots:
            return None
        default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
        ext = metadata.external_ids or {}
        tvdb_id = _parse_int(ext.get("tvdb_id") or ext.get("tvdb"))
        tmdb_id = _parse_int(ext.get("tmdb_id") or ext.get("tmdb"))
        imdb_id = str(ext.get("imdb_id") or ext.get("imdb") or "").strip() or None
        if tvdb_id is None and tmdb_id is None and imdb_id is None:
            return None
        req = SeriesCreateRequest(
            tvdb_id=tvdb_id,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            title=metadata.title.strip() or None,
            year=metadata.year,
            monitoring_policy="none",
            monitor_new_seasons="none",
            root_folder_id=str(
                getattr(default_root, "id", getattr(default_root, "root_folder_id", ""))
            ),
            search_on_add=False,
        )
        detail = await self._service.add_series(req, transport=transport)
        return AdHocMatchedEntity(
            entity_id=str(detail.id),
            title=str(detail.title),
            year=getattr(detail, "year", metadata.year),
            root_folder=Path(str(default_root.path)),
            auto_created=True,
        )


class _MusicMediaCronAdapter:
    """Authoritative Music Artist/Album adapter (`T037`)."""

    media_type: MediaType = "music"

    def __init__(self, db: DatabaseManager, service: Any) -> None:
        self._db = db
        self._service = service

    async def list_root_folders(self) -> list[Path]:
        roots = await self._service.list_root_folders()
        return [Path(str(r.path)) for r in roots if getattr(r, "path", None)]

    async def resolve_delegated_context(
        self,
        *,
        media_item_id: str | None,
        release_title: str,
    ) -> DomainDelegatedContext:
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        if not media_item_id:
            return DomainDelegatedContext(
                entity_type="album",
                title=release_title,
                sort_title=release_title.lower(),
                root_folder=default_root,
            )
        ext_ids: dict[str, str] = {}
        title = release_title
        sort_title = release_title.lower()
        year: int | None = None
        parent_title: str | None = None
        entity_type = "album"
        try:
            album = await self._service.get_album_detail(media_item_id)
            title = str(getattr(album, "title", release_title))
            sort_title = title.lower()
            year = getattr(album, "release_year", None)
            parent_title = getattr(album, "artist_name", None)
            if getattr(album, "musicbrainz_release_group_id", None):
                ext_ids["musicbrainz_release_group_id"] = str(album.musicbrainz_release_group_id)
            if getattr(album, "artist_mbid", None):
                ext_ids["musicbrainz_artist_id"] = str(album.artist_mbid)
        except Exception:
            try:
                artist = await self._service.get_artist_detail(media_item_id)
                entity_type = "artist"
                title = str(getattr(artist, "name", release_title))
                sort_title = str(getattr(artist, "sort_name", "") or title.lower())
                if getattr(artist, "musicbrainz_artist_id", None):
                    ext_ids["musicbrainz_artist_id"] = str(artist.musicbrainz_artist_id)
            except Exception:
                pass
        upgrades = await _load_tracked_upgrade_files(self._db, "music", media_item_id)
        return DomainDelegatedContext(
            entity_id=media_item_id,
            entity_type=entity_type,
            title=title,
            sort_title=sort_title,
            year=year,
            parent_title=parent_title,
            external_ids=ext_ids,
            root_folder=default_root,
            upgrade_existing_files=upgrades,
        )

    async def match_adhoc_entity(
        self, metadata: AdHocDetectedMetadata
    ) -> AdHocMatchedEntity | None:
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        artists = await self._service.list_artists()
        ext = metadata.external_ids or {}
        want_rg = str(
            ext.get("musicbrainz_release_group_id") or ext.get("release_group_mbid") or ""
        ).strip().lower()
        want_artist_mbid = str(
            ext.get("musicbrainz_artist_id") or ext.get("artist_mbid") or ""
        ).strip().lower()
        want_title = _norm_text(metadata.title)
        want_artist = _norm_text(metadata.artist)

        for art in artists:
            art_mbid = str(getattr(art, "musicbrainz_artist_id", "") or "").lower()
            if want_rg or (want_title and (not want_artist or _norm_text(art.name) == want_artist)):
                try:
                    detail = await self._service.get_artist_detail(str(art.id))
                    for alb in getattr(detail, "albums", []) or []:
                        alb_rg = str(
                            getattr(alb, "musicbrainz_release_group_id", "") or ""
                        ).lower()
                        if want_rg and alb_rg == want_rg:
                            return AdHocMatchedEntity(
                                entity_id=str(alb.id),
                                title=str(alb.title),
                                year=getattr(alb, "release_year", None),
                                root_folder=default_root,
                            )
                        if want_title and _norm_text(getattr(alb, "title", "")) == want_title:
                            return AdHocMatchedEntity(
                                entity_id=str(alb.id),
                                title=str(alb.title),
                                year=getattr(alb, "release_year", None),
                                root_folder=default_root,
                            )
                except Exception:
                    pass
            if want_artist_mbid and art_mbid == want_artist_mbid:
                return AdHocMatchedEntity(
                    entity_id=str(art.id),
                    title=str(art.name),
                    root_folder=default_root,
                )
        for art in artists:
            target = want_artist or want_title
            if target and _norm_text(getattr(art, "name", "")) == target:
                return AdHocMatchedEntity(
                    entity_id=str(art.id),
                    title=str(art.name),
                    root_folder=default_root,
                )
        return None

    async def auto_create_untracked_entity(
        self,
        metadata: AdHocDetectedMetadata,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AdHocMatchedEntity | None:
        from media_harvester.media.music.schemas import MusicArtistCreate

        roots = await self._service.list_root_folders()
        if not roots:
            return None
        default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
        ext = metadata.external_ids or {}
        artist_mbid = str(
            ext.get("musicbrainz_artist_id") or ext.get("artist_mbid") or ""
        ).strip()
        if not artist_mbid:
            return None
        rg_mbid = (
            str(
                ext.get("musicbrainz_release_group_id") or ext.get("release_group_mbid") or ""
            ).strip()
            or None
        )
        req = MusicArtistCreate(
            musicbrainz_artist_id=artist_mbid,
            root_folder_id=str(default_root.id),
            monitored=False,
            monitor_policy="none",
            search_for_missing=False,
            target_release_group_mbid=rg_mbid,
        )
        detail = await self._service.add_artist(req, transport=transport)
        if rg_mbid:
            for alb in getattr(detail, "albums", []) or []:
                if (
                    str(getattr(alb, "musicbrainz_release_group_id", "") or "").lower()
                    == rg_mbid.lower()
                ):
                    return AdHocMatchedEntity(
                        entity_id=str(alb.id),
                        title=str(alb.title),
                        year=getattr(alb, "release_year", metadata.year),
                        root_folder=Path(str(default_root.path)),
                        auto_created=True,
                    )
        return AdHocMatchedEntity(
            entity_id=str(detail.id),
            title=str(detail.name),
            root_folder=Path(str(default_root.path)),
            auto_created=True,
        )


class _AudiobooksMediaCronAdapter:
    """Authoritative Audiobooks adapter (`T037`)."""

    media_type: MediaType = "audiobooks"

    def __init__(self, db: DatabaseManager, service: Any) -> None:
        self._db = db
        self._service = service

    async def list_root_folders(self) -> list[Path]:
        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
        return [Path(str(r.path)) for r in roots if getattr(r, "path", None)]

    async def resolve_delegated_context(
        self,
        *,
        media_item_id: str | None,
        release_title: str,
    ) -> DomainDelegatedContext:
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        if not media_item_id:
            return DomainDelegatedContext(
                entity_type="audiobook",
                title=release_title,
                sort_title=release_title.lower(),
                root_folder=default_root,
            )
        async with self._db.session() as session:
            try:
                detail = await self._service.get_audiobook(session, media_item_id)
            except Exception:
                return DomainDelegatedContext(
                    entity_id=media_item_id,
                    entity_type="audiobook",
                    title=release_title,
                    sort_title=release_title.lower(),
                    root_folder=default_root,
                )
        ext_ids: dict[str, str] = {}
        if getattr(detail, "asin", None):
            ext_ids["asin"] = str(detail.asin)
        if getattr(detail, "isbn", None):
            ext_ids["isbn"] = str(detail.isbn)
        if getattr(detail, "openlibrary_key", None):
            ext_ids["openlibrary_key"] = str(detail.openlibrary_key)
        root_p = (
            Path(str(detail.root_folder_path))
            if getattr(detail, "root_folder_path", None)
            else default_root
        )
        rel_date = getattr(detail, "release_date", None)
        year = rel_date.year if rel_date is not None and hasattr(rel_date, "year") else None
        ab_entity_id = str(
            getattr(detail, "audiobook_id", None) or getattr(detail, "id", media_item_id)
        )
        upgrades = await _load_tracked_upgrade_files(self._db, "audiobooks", ab_entity_id)
        return DomainDelegatedContext(
            entity_id=ab_entity_id,
            entity_type="audiobook",
            title=str(getattr(detail, "title", release_title)),
            sort_title=str(getattr(detail, "sort_title", "") or detail.title.lower()),
            year=year,
            parent_title=getattr(detail, "author_name", None),
            external_ids=ext_ids,
            root_folder=root_p,
            upgrade_existing_files=upgrades,
        )

    async def match_adhoc_entity(
        self, metadata: AdHocDetectedMetadata
    ) -> AdHocMatchedEntity | None:
        async with self._db.session() as session:
            items = await self._service.list_audiobooks(session)
        roots = await self.list_root_folders()
        default_root = roots[0] if roots else None
        ext = metadata.external_ids or {}
        want_asin = str(ext.get("asin") or "").strip().upper()
        want_isbn = str(ext.get("isbn") or ext.get("isbn13") or "").strip()
        want_ol = str(ext.get("openlibrary_key") or ext.get("openlibrary_id") or "").strip()
        want_title = _norm_text(metadata.title)

        for ab in items:
            ab_id = str(getattr(ab, "audiobook_id", getattr(ab, "id", "")))
            if want_asin and str(getattr(ab, "asin", "") or "").upper() == want_asin:
                return AdHocMatchedEntity(
                    entity_id=ab_id, title=str(ab.title), root_folder=default_root
                )
            if want_isbn and str(getattr(ab, "isbn", "") or "") == want_isbn:
                return AdHocMatchedEntity(
                    entity_id=ab_id, title=str(ab.title), root_folder=default_root
                )
            if want_ol and str(getattr(ab, "openlibrary_key", "") or "") == want_ol:
                return AdHocMatchedEntity(
                    entity_id=ab_id, title=str(ab.title), root_folder=default_root
                )
        for ab in items:
            if want_title and _norm_text(getattr(ab, "title", "")) == want_title:
                ab_id = str(getattr(ab, "audiobook_id", getattr(ab, "id", "")))
                return AdHocMatchedEntity(
                    entity_id=ab_id, title=str(ab.title), root_folder=default_root
                )
        return None

    async def auto_create_untracked_entity(
        self,
        metadata: AdHocDetectedMetadata,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AdHocMatchedEntity | None:
        from media_harvester.media.audiobooks.schemas import AudiobookCreateRequest

        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
            if not roots:
                return None
            default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
            ext = metadata.external_ids or {}
            asin = str(ext.get("asin") or "").strip() or None
            isbn = str(ext.get("isbn") or ext.get("isbn13") or "").strip() or None
            ol_key = (
                str(ext.get("openlibrary_key") or ext.get("openlibrary_id") or "").strip() or None
            )
            if not (asin or isbn or ol_key or (metadata.title.strip() and metadata.author)):
                return None
            req = AudiobookCreateRequest(
                asin=asin,
                isbn=isbn,
                openlibrary_key=ol_key,
                title=metadata.title.strip() or None,
                author_name=metadata.author,
                root_folder_id=str(
                    getattr(default_root, "root_folder_id", getattr(default_root, "id", ""))
                ),
                monitored=False,
                monitor_mode="none",
                search_on_add=False,
            )
            detail = await self._service.add_audiobook(session, req, transport=transport)
        return AdHocMatchedEntity(
            entity_id=str(getattr(detail, "audiobook_id", getattr(detail, "id", ""))),
            title=str(detail.title),
            root_folder=Path(str(default_root.path)),
            auto_created=True,
        )


def build_enabled_media_cron_adapters(
    *,
    db: DatabaseManager,
    enabled_media_types: tuple[MediaType, ...],
    service_lookup: Callable[[MediaType], Any | None],
) -> dict[MediaType, MediaCronDomainAdapter]:
    """Build Media-Cron adapters strictly for boot-enabled domains (Constitution Principle III)."""
    adapters: dict[MediaType, MediaCronDomainAdapter] = {}
    for mt in enabled_media_types:
        svc = service_lookup(mt)
        if svc is None:
            continue
        if mt == "movies":
            adapters[mt] = _MoviesMediaCronAdapter(db, svc)
        elif mt == "books":
            adapters[mt] = _BooksMediaCronAdapter(svc)
        elif mt == "tv":
            adapters[mt] = _TvMediaCronAdapter(db, svc)
        elif mt == "music":
            adapters[mt] = _MusicMediaCronAdapter(db, svc)
        elif mt == "audiobooks":
            adapters[mt] = _AudiobooksMediaCronAdapter(db, svc)
    return adapters
