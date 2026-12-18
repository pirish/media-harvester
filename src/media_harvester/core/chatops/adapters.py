"""Enabled-domain ChatOps adapters strictly isolating disabled media modules (`013`)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Protocol

import httpx

from media_harvester.core.config import MediaType
from media_harvester.core.db.engine import DatabaseManager


@dataclass(frozen=True)
class ChatSearchCandidate:
    """Normalized metadata search result presented for numbered selection in chat."""

    media_type: MediaType
    external_id: str
    title: str
    year: int | None = None
    subtitle: str = ""
    in_library: bool = False
    provider_payload: dict[str, Any] | None = None


@dataclass(frozen=True)
class ChatAddOutcome:
    """Outcome returned when adding & monitoring a candidate from chat."""

    media_type: MediaType
    title: str
    already_exists: bool
    search_triggered: bool
    summary: str


@dataclass(frozen=True)
class ChatWantedEntry:
    media_type: MediaType
    title: str
    detail: str = ""


@dataclass(frozen=True)
class ChatCalendarEntry:
    media_type: MediaType
    release_date: date
    title: str
    detail: str = ""


class DomainChatAdapter(Protocol):
    media_type: MediaType

    async def count_library_items(self) -> int: ...

    async def search_metadata(
        self,
        query: str,
        *,
        limit: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[ChatSearchCandidate]: ...

    async def add_candidate(
        self,
        candidate: ChatSearchCandidate,
        *,
        auto_search: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ChatAddOutcome: ...

    async def list_wanted(self, *, limit: int = 10) -> list[ChatWantedEntry]: ...

    async def list_calendar(self, *, days: int = 7) -> list[ChatCalendarEntry]: ...

    async def trigger_missing_search(
        self, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> str: ...


class _MoviesChatAdapter:
    media_type: MediaType = "movies"

    def __init__(self, db: DatabaseManager, service: Any) -> None:
        self._db = db
        self._service = service

    async def count_library_items(self) -> int:
        async with self._db.session() as session:
            items = await self._service.list_movies(session)
            return len(items)

    async def search_metadata(
        self,
        query: str,
        *,
        limit: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[ChatSearchCandidate]:
        async with self._db.session() as session:
            results = await self._service.lookup_movies(session, query, transport=transport)
        out: list[ChatSearchCandidate] = []
        for item in results[:limit]:
            out.append(
                ChatSearchCandidate(
                    media_type="movies",
                    external_id=str(item.tmdb_id),
                    title=item.title,
                    year=item.year,
                    subtitle=f"TMDB {item.tmdb_id}",
                    in_library=bool(getattr(item, "in_library", False)),
                    provider_payload={"tmdb_id": item.tmdb_id},
                )
            )
        return out

    async def add_candidate(
        self,
        candidate: ChatSearchCandidate,
        *,
        auto_search: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ChatAddOutcome:
        from media_harvester.media.movies.schemas import MovieCreateRequest
        from media_harvester.media.movies.service import MovieAlreadyExistsError

        tmdb_id = int((candidate.provider_payload or {}).get("tmdb_id") or candidate.external_id)
        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
            if not roots:
                raise ValueError(
                    "No Movies root folder configured yet. Add a root folder in Web UI first."
                )
            default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
            req = MovieCreateRequest(
                tmdb_id=tmdb_id,
                root_folder_id=default_root.root_folder_id,
                monitored=True,
                search_on_add=False,
            )
            try:
                detail = await self._service.add_movie(session, req, transport=transport)
            except MovieAlreadyExistsError:
                return ChatAddOutcome(
                    media_type="movies",
                    title=candidate.title,
                    already_exists=True,
                    search_triggered=False,
                    summary=f"'{candidate.title}' is already in your Movies library.",
                )

        search_triggered = False
        if auto_search:
            try:
                await self._service.auto_search_movie(
                    detail.movie_id, ignore_availability=False, transport=transport
                )
                search_triggered = True
            except Exception:
                search_triggered = False
        suffix = " and triggered search." if search_triggered else " (monitored)."
        return ChatAddOutcome(
            media_type="movies",
            title=detail.title,
            already_exists=False,
            search_triggered=search_triggered,
            summary=f"Added movie '{detail.title}'{suffix}",
        )

    async def list_wanted(self, *, limit: int = 10) -> list[ChatWantedEntry]:
        async with self._db.session() as session:
            items = await self._service.list_wanted_missing(session)
        return [
            ChatWantedEntry(
                media_type="movies",
                title=f"{m.title} ({m.year})" if m.year else m.title,
                detail=str(m.status),
            )
            for m in items[:limit]
        ]

    async def list_calendar(self, *, days: int = 7) -> list[ChatCalendarEntry]:
        today = date.today()
        async with self._db.session() as session:
            events = await self._service.get_calendar_events(
                session, start=today, end=today + timedelta(days=days)
            )
        return [
            ChatCalendarEntry(
                media_type="movies",
                release_date=ev.release_date,
                title=ev.title,
                detail=str(getattr(ev, "milestone", "")),
            )
            for ev in events
        ]

    async def trigger_missing_search(
        self, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> str:
        from media_harvester.media.movies.schemas import WantedBatchSearchRequest

        async with self._db.session() as session:
            res = await self._service.batch_search_wanted(
                session, WantedBatchSearchRequest(), transport=transport
            )
        return f"movies: searched {res.searched}, grabbed {res.grabbed}"


class _AudiobooksChatAdapter:
    media_type: MediaType = "audiobooks"

    def __init__(self, db: DatabaseManager, service: Any) -> None:
        self._db = db
        self._service = service

    async def count_library_items(self) -> int:
        async with self._db.session() as session:
            return len(await self._service.list_audiobooks(session))

    async def search_metadata(
        self,
        query: str,
        *,
        limit: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[ChatSearchCandidate]:
        async with self._db.session() as session:
            items = await self._service.lookup(
                session, query, kind="audiobook", transport=transport
            )
        out: list[ChatSearchCandidate] = []
        for item in items[:limit]:
            authors = ", ".join(item.authors[:2]) if getattr(item, "authors", None) else ""
            out.append(
                ChatSearchCandidate(
                    media_type="audiobooks",
                    external_id=item.external_id,
                    title=item.title,
                    subtitle=authors,
                    provider_payload={
                        "asin": item.asin,
                        "isbn": item.isbn,
                        "openlibrary_key": item.openlibrary_key,
                        "title": item.title,
                        "author_name": item.authors[0] if item.authors else "Unknown Author",
                        "narrators": list(item.narrators or []),
                    },
                )
            )
        return out

    async def add_candidate(
        self,
        candidate: ChatSearchCandidate,
        *,
        auto_search: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ChatAddOutcome:
        from media_harvester.media.audiobooks.schemas import AudiobookCreateRequest
        from media_harvester.media.audiobooks.service import AudiobookAlreadyExistsError

        payload = candidate.provider_payload or {}
        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
            if not roots:
                raise ValueError(
                    "No Audiobooks root folder configured yet. Add one in Web UI first."
                )
            default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
            req = AudiobookCreateRequest(
                asin=payload.get("asin"),
                isbn=payload.get("isbn"),
                openlibrary_key=payload.get("openlibrary_key"),
                title=payload.get("title") or candidate.title,
                author_name=payload.get("author_name") or "Unknown Author",
                narrators=payload.get("narrators") or [],
                root_folder_id=default_root.root_folder_id,
                monitored=True,
                search_on_add=False,
            )
            try:
                detail = await self._service.add_audiobook(session, req, transport=transport)
            except AudiobookAlreadyExistsError:
                return ChatAddOutcome(
                    media_type="audiobooks",
                    title=candidate.title,
                    already_exists=True,
                    search_triggered=False,
                    summary=f"'{candidate.title}' is already in your Audiobooks library.",
                )

        search_triggered = False
        if auto_search:
            try:
                await self._service.auto_search_audiobook(
                    detail.audiobook_id, transport=transport
                )
                search_triggered = True
            except Exception:
                search_triggered = False
        suffix = " and triggered search." if search_triggered else " (monitored)."
        return ChatAddOutcome(
            media_type="audiobooks",
            title=detail.title,
            already_exists=False,
            search_triggered=search_triggered,
            summary=f"Added audiobook '{detail.title}'{suffix}",
        )

    async def list_wanted(self, *, limit: int = 10) -> list[ChatWantedEntry]:
        async with self._db.session() as session:
            items = await self._service.list_wanted_missing(session)
        return [
            ChatWantedEntry(media_type="audiobooks", title=item.title, detail=str(item.status))
            for item in items[:limit]
        ]

    async def list_calendar(self, *, days: int = 7) -> list[ChatCalendarEntry]:
        today = date.today()
        async with self._db.session() as session:
            events = await self._service.list_calendar_events(
                session, start=today, end=today + timedelta(days=days)
            )
        return [
            ChatCalendarEntry(
                media_type="audiobooks",
                release_date=ev.release_date,
                title=ev.title,
                detail=str(getattr(ev, "author_name", "")),
            )
            for ev in events
        ]

    async def trigger_missing_search(
        self, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> str:
        from media_harvester.media.audiobooks.schemas import AudiobookWantedBatchSearchRequest

        async with self._db.session() as session:
            res = await self._service.wanted_batch_search(
                session, AudiobookWantedBatchSearchRequest(), transport=transport
            )
        return f"audiobooks: searched {res.searched}, grabbed {res.grabbed}"


class _TvChatAdapter:
    media_type: MediaType = "tv"

    def __init__(self, db: DatabaseManager, service: Any) -> None:
        self._db = db
        self._service = service

    async def count_library_items(self) -> int:
        async with self._db.session() as session:
            return len(await self._service.list_series(session))

    async def search_metadata(
        self,
        query: str,
        *,
        limit: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[ChatSearchCandidate]:
        items = await self._service.lookup(query, transport=transport)
        out: list[ChatSearchCandidate] = []
        for item in items[:limit]:
            ext_id = str(item.tvdb_id or item.tmdb_id or item.imdb_id or item.title)
            out.append(
                ChatSearchCandidate(
                    media_type="tv",
                    external_id=ext_id,
                    title=item.title,
                    year=item.year,
                    subtitle=item.network or item.provider,
                    provider_payload={
                        "tvdb_id": item.tvdb_id,
                        "tmdb_id": item.tmdb_id,
                        "imdb_id": item.imdb_id,
                        "title": item.title,
                        "year": item.year,
                    },
                )
            )
        return out

    async def add_candidate(
        self,
        candidate: ChatSearchCandidate,
        *,
        auto_search: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ChatAddOutcome:
        from media_harvester.media.tv.schemas import SeriesCreateRequest
        from media_harvester.media.tv.service import TvConflictError

        payload = candidate.provider_payload or {}
        async with self._db.session() as session:
            roots = await self._service.list_root_folders(session)
        if not roots:
            raise ValueError("No TV root folder configured yet. Add one in Web UI first.")
        default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
        req = SeriesCreateRequest(
            tvdb_id=payload.get("tvdb_id"),
            tmdb_id=payload.get("tmdb_id"),
            imdb_id=payload.get("imdb_id"),
            title=payload.get("title") or candidate.title,
            year=payload.get("year") or candidate.year,
            root_folder_id=default_root.root_folder_id,
            monitored=True,
            search_on_add=False,
        )
        try:
            detail = await self._service.add_series(req, transport=transport)
        except TvConflictError:
            return ChatAddOutcome(
                media_type="tv",
                title=candidate.title,
                already_exists=True,
                search_triggered=False,
                summary=f"'{candidate.title}' is already in your TV library.",
            )

        search_triggered = False
        if auto_search:
            try:
                await self._service.auto_search_series(detail.series_id, transport=transport)
                search_triggered = True
            except Exception:
                search_triggered = False
        suffix = " and triggered search." if search_triggered else " (monitored)."
        return ChatAddOutcome(
            media_type="tv",
            title=detail.title,
            already_exists=False,
            search_triggered=search_triggered,
            summary=f"Added TV series '{detail.title}'{suffix}",
        )

    async def list_wanted(self, *, limit: int = 10) -> list[ChatWantedEntry]:
        async with self._db.session() as session:
            items = await self._service.list_wanted_missing(session)
        return [
            ChatWantedEntry(
                media_type="tv",
                title=f"{ep.series_title} S{ep.season_number:02d}E{ep.episode_number:02d}",
                detail=ep.episode_title or "",
            )
            for ep in items[:limit]
        ]

    async def list_calendar(self, *, days: int = 7) -> list[ChatCalendarEntry]:
        today = date.today()
        async with self._db.session() as session:
            events = await self._service.get_calendar(
                session, start=today, end=today + timedelta(days=days)
            )
        return [
            ChatCalendarEntry(
                media_type="tv",
                release_date=ev.air_date,
                title=f"{ev.series_title} S{ev.season_number:02d}E{ev.episode_number:02d}",
                detail=ev.episode_title or "",
            )
            for ev in events
            if ev.air_date is not None
        ]

    async def trigger_missing_search(
        self, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> str:
        from media_harvester.media.tv.schemas import TvWantedBatchSearchRequest

        res = await self._service.wanted_batch_search(
            TvWantedBatchSearchRequest(), transport=transport
        )
        return f"tv: searched {res.searched}, grabbed {res.grabbed}"


class _MusicChatAdapter:
    media_type: MediaType = "music"

    def __init__(self, service: Any) -> None:
        self._service = service

    async def count_library_items(self) -> int:
        return len(await self._service.list_artists())

    async def search_metadata(
        self,
        query: str,
        *,
        limit: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[ChatSearchCandidate]:
        items = await self._service.search_metadata(query, entity="artist", transport=transport)
        return [
            ChatSearchCandidate(
                media_type="music",
                external_id=item.musicbrainz_id,
                title=item.title,
                year=item.release_year,
                subtitle=item.disambiguation or item.artist_type or "MusicBrainz",
                provider_payload={"musicbrainz_artist_id": item.musicbrainz_id},
            )
            for item in items[:limit]
        ]

    async def add_candidate(
        self,
        candidate: ChatSearchCandidate,
        *,
        auto_search: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ChatAddOutcome:
        from media_harvester.media.music.schemas import MusicArtistCreate
        from media_harvester.media.music.service import MusicConflictError

        roots = await self._service.list_root_folders()
        if not roots:
            raise ValueError("No Music root folder configured yet. Add one in Web UI first.")
        default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
        mbid = str(
            (candidate.provider_payload or {}).get("musicbrainz_artist_id")
            or candidate.external_id
        )
        req = MusicArtistCreate(
            musicbrainz_artist_id=mbid,
            root_folder_id=default_root.root_folder_id,
            monitored=True,
            search_for_missing=False,
        )
        try:
            detail = await self._service.add_artist(req, transport=transport)
        except MusicConflictError:
            return ChatAddOutcome(
                media_type="music",
                title=candidate.title,
                already_exists=True,
                search_triggered=False,
                summary=f"'{candidate.title}' is already in your Music library.",
            )

        search_triggered = False
        if auto_search:
            try:
                await self._service.search_artist_missing(detail.artist_id, transport=transport)
                search_triggered = True
            except Exception:
                search_triggered = False
        suffix = " and triggered search." if search_triggered else " (monitored)."
        return ChatAddOutcome(
            media_type="music",
            title=detail.name,
            already_exists=False,
            search_triggered=search_triggered,
            summary=f"Added artist '{detail.name}'{suffix}",
        )

    async def list_wanted(self, *, limit: int = 10) -> list[ChatWantedEntry]:
        res = await self._service.list_wanted(mode="missing", page=1, page_size=limit)
        return [
            ChatWantedEntry(
                media_type="music",
                title=f"{item.artist_name} - {item.title}",
                detail=str(item.primary_type),
            )
            for item in res.items[:limit]
        ]

    async def list_calendar(self, *, days: int = 7) -> list[ChatCalendarEntry]:
        today = date.today()
        events = await self._service.get_calendar(start=today, end=today + timedelta(days=days))
        return [
            ChatCalendarEntry(
                media_type="music",
                release_date=ev.release_date,
                title=f"{ev.artist_name} - {ev.title}",
                detail=str(ev.primary_type),
            )
            for ev in events
            if ev.release_date is not None
        ]

    async def trigger_missing_search(
        self, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> str:
        from media_harvester.media.music.schemas import MusicWantedSearchRequest

        res = await self._service.wanted_batch_search(
            MusicWantedSearchRequest(search_all=True), transport=transport
        )
        return f"music: searched {res.searched_albums}, grabbed {res.grabbed_albums}"


class _BooksChatAdapter:
    media_type: MediaType = "books"

    def __init__(self, service: Any) -> None:
        self._service = service

    async def count_library_items(self) -> int:
        return len(await self._service.list_books())

    async def search_metadata(
        self,
        query: str,
        *,
        limit: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[ChatSearchCandidate]:
        resp = await self._service.lookup_metadata(query, mode="auto", transport=transport)
        out: list[ChatSearchCandidate] = []
        for item in resp.results[:limit]:
            out.append(
                ChatSearchCandidate(
                    media_type="books",
                    external_id=str(item.book_external_id or item.author_external_id or item.title),
                    title=item.title,
                    year=item.publication_year,
                    subtitle=item.author_name or "",
                    provider_payload={
                        "provider": item.provider,
                        "author_external_id": item.author_external_id,
                        "book_external_id": item.book_external_id,
                        "isbn": item.isbn_13 or item.isbn_10,
                        "author_name": item.author_name,
                        "book_title": item.title,
                    },
                )
            )
        return out

    async def add_candidate(
        self,
        candidate: ChatSearchCandidate,
        *,
        auto_search: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ChatAddOutcome:
        from media_harvester.media.books.schemas import AddAuthorOrBookRequest
        from media_harvester.media.books.service import BooksConflictError

        roots = await self._service.list_root_folders()
        if not roots:
            raise ValueError("No Books root folder configured yet. Add one in Web UI first.")
        default_root = next((r for r in roots if getattr(r, "is_default", False)), roots[0])
        payload = candidate.provider_payload or {}
        req = AddAuthorOrBookRequest(
            provider=payload.get("provider"),
            author_external_id=payload.get("author_external_id"),
            book_external_id=payload.get("book_external_id"),
            isbn=payload.get("isbn"),
            author_name=payload.get("author_name"),
            book_title=payload.get("book_title") or candidate.title,
            root_folder_id=default_root.root_folder_id,
            monitored=True,
        )
        try:
            detail = await self._service.add_author_or_book(req, transport=transport)
        except BooksConflictError:
            return ChatAddOutcome(
                media_type="books",
                title=candidate.title,
                already_exists=True,
                search_triggered=False,
                summary=f"'{candidate.title}' is already in your Books library.",
            )

        search_triggered = False
        if auto_search:
            try:
                await self._service.search_author(detail.author_id, transport=transport)
                search_triggered = True
            except Exception:
                search_triggered = False
        suffix = " and triggered search." if search_triggered else " (monitored)."
        return ChatAddOutcome(
            media_type="books",
            title=candidate.title,
            already_exists=False,
            search_triggered=search_triggered,
            summary=f"Added book '{candidate.title}' ({detail.name}){suffix}",
        )

    async def list_wanted(self, *, limit: int = 10) -> list[ChatWantedEntry]:
        items = await self._service.list_wanted_missing()
        return [
            ChatWantedEntry(
                media_type="books",
                title=b.title,
                detail=b.author_name or str(b.status),
            )
            for b in items[:limit]
        ]

    async def list_calendar(self, *, days: int = 7) -> list[ChatCalendarEntry]:
        today = date.today()
        events = await self._service.list_calendar(start=today, end=today + timedelta(days=days))
        return [
            ChatCalendarEntry(
                media_type="books",
                release_date=ev.release_date,
                title=ev.title,
                detail=ev.author_name or "",
            )
            for ev in events
            if ev.release_date is not None
        ]

    async def trigger_missing_search(
        self, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> str:
        from media_harvester.media.books.schemas import WantedSearchRequest

        res = await self._service.search_wanted(
            WantedSearchRequest(search_all=True), transport=transport
        )
        return f"books: searched {res.searched}, grabbed {res.grabbed}"


def build_enabled_domain_adapters(
    *,
    db: DatabaseManager,
    enabled_media_types: tuple[MediaType, ...],
    service_lookup: Callable[[MediaType], Any | None],
) -> dict[MediaType, DomainChatAdapter]:
    """Instantiate ChatOps adapters strictly for enabled media domains (Principle III)."""
    adapters: dict[MediaType, DomainChatAdapter] = {}
    for mt in enabled_media_types:
        svc = service_lookup(mt)
        if svc is None:
            continue
        if mt == "movies":
            adapters[mt] = _MoviesChatAdapter(db, svc)
        elif mt == "audiobooks":
            adapters[mt] = _AudiobooksChatAdapter(db, svc)
        elif mt == "tv":
            adapters[mt] = _TvChatAdapter(db, svc)
        elif mt == "music":
            adapters[mt] = _MusicChatAdapter(svc)
        elif mt == "books":
            adapters[mt] = _BooksChatAdapter(svc)
    return adapters
