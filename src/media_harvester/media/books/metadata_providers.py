"""Built-in Pluggable Book Metadata Providers (`FR-002`, `Q1`, Principles II & V).

Exposed strictly via `BooksMediaModule.get_builtin_plugins()` when `books` is enabled:
1. `OpenLibraryMetadataProviderPlugin` (`books.openlibrary`, zero API key, default enabled)
2. `HardcoverMetadataProviderPlugin` (`books.hardcover`, optional user API token)
3. `GoogleBooksMetadataProviderPlugin` (`books.googlebooks`, optional user API key)

Cover artwork is cached STRICTLY inside `<data_dir>/cache/books/covers/` and NEVER
written into user Books library folders (Constitution Principle II).
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from datetime import date
from pathlib import Path
from typing import Any, ClassVar

import httpx
from pydantic import Field

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.specifications import canonicalize_language
from media_harvester.core.plugins.contracts import (
    ConnectionTestResult,
    MetadataProviderPlugin,
    MetadataSearchResult,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)
from media_harvester.media.books.monitoring import (
    compute_edition_completeness_score,
    normalize_isbn10,
    normalize_isbn13,
    normalize_isbn_pair,
)

DEFAULT_USER_AGENT = "MediaHarvester/0.1.0 (https://github.com/pirish/media-harvester)"
_ISBN_QUERY_RE = re.compile(r"^(?:isbn[:\s-]*)?([0-9Xx][0-9\-\s]{8,16}[0-9Xx])$")


def detect_isbn_query(query: str) -> str | None:
    """Return canonical ISBN-13 or ISBN-10 if `query` looks like an ISBN lookup."""
    m = _ISBN_QUERY_RE.match(query.strip())
    if not m:
        return None
    raw = m.group(1)
    i13 = normalize_isbn13(raw)
    if i13:
        return i13
    return normalize_isbn10(raw)


def _parse_partial_date(raw: str | int | None) -> tuple[date | None, int | None]:
    if raw is None:
        return (None, None)
    text = str(raw).strip()
    if not text:
        return (None, None)
    m_full = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m_full:
        try:
            d = date(int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3)))
            return (d, d.year)
        except ValueError:
            pass
    m_year = re.search(r"\b(1[5-9]\d{2}|20\d{2}|21\d{2})\b", text)
    if m_year:
        yr = int(m_year.group(1))
        return (date(yr, 1, 1), yr)
    return (None, None)


def deduplicate_editions(editions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate edition dicts by canonical ISBN-13 / ASIN / normalized key, keeping richest."""
    best_by_key: dict[str, dict[str, Any]] = {}
    for raw in editions:
        i10, i13 = normalize_isbn_pair(raw.get("isbn10"), raw.get("isbn13"))
        asin = (str(raw["asin"]).strip().upper() if raw.get("asin") else None) or None
        lang = canonicalize_language(str(raw.get("language") or "en"))[0]
        pub = str(raw.get("publisher") or "").strip()
        pages_raw = raw.get("page_count")
        pages = int(pages_raw) if isinstance(pages_raw, int) and pages_raw > 0 else None
        pub_date_raw = raw.get("publication_date")
        pub_date: date | None
        if isinstance(pub_date_raw, date):
            pub_date = pub_date_raw
        else:
            pub_date, _ = _parse_partial_date(pub_date_raw)
        fmt_type = str(raw.get("format_type") or "ebook").strip().lower()
        cover_url = raw.get("cover_url")
        score = compute_edition_completeness_score(
            isbn13=i13,
            isbn10=i10,
            asin=asin,
            language=lang,
            publisher=pub,
            page_count=pages,
            publication_date=pub_date,
            has_cover=bool(cover_url),
            format_type=fmt_type,
        )
        normalized = {
            "external_id": raw.get("external_id"),
            "isbn10": i10,
            "isbn13": i13,
            "asin": asin,
            "title": str(raw.get("title") or "").strip(),
            "edition_notes": str(raw.get("edition_notes") or "").strip(),
            "language": lang,
            "publisher": pub,
            "page_count": pages,
            "publication_date": pub_date.isoformat() if pub_date else None,
            "format_type": fmt_type,
            "cover_url": cover_url,
            "completeness_score": score,
        }
        if i13:
            key = f"isbn13:{i13}"
        elif asin:
            key = f"asin:{asin}"
        else:
            norm_title = re.sub(r"[^a-z0-9]+", "", str(normalized["title"]).lower())
            norm_pub = re.sub(r"[^a-z0-9]+", "", pub.lower())
            key = f"fallback:{norm_title}:{lang}:{norm_pub}"
        existing = best_by_key.get(key)
        if existing is None or score > int(existing["completeness_score"]):
            best_by_key[key] = normalized

    return sorted(
        best_by_key.values(),
        key=lambda e: (-int(e["completeness_score"]), str(e["title"])),
    )


class _RateLimiter:
    """Simple async per-provider rate limiter."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._last_ts: float = 0.0

    async def wait(self, rate_limit_per_second: float) -> None:
        if rate_limit_per_second <= 0:
            return
        min_interval = 1.0 / rate_limit_per_second
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_ts
            if self._last_ts > 0 and elapsed < min_interval:
                await asyncio.sleep(min_interval - elapsed)
            self._last_ts = time.monotonic()


# ---------------------------------------------------------------------------
# Internal Cover Art Cache (strictly under `<data_dir>/cache/books/covers/`)
# ---------------------------------------------------------------------------


def cover_cache_dir(data_dir: Path) -> Path:
    return data_dir / "cache" / "books" / "covers"


def make_cover_cache_key(source_url: str) -> str:
    return hashlib.sha256(source_url.encode("utf-8")).hexdigest()[:32]


def _write_bytes_sync(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)


async def fetch_and_cache_cover(
    *,
    data_dir: Path,
    source_url: str | None,
    http_client: httpx.AsyncClient,
) -> str | None:
    """Download cover artwork into internal app cache (NEVER user Books root folders)."""
    if not source_url or not source_url.startswith(("http://", "https://")):
        return None
    cache_key = make_cover_cache_key(source_url)
    target = cover_cache_dir(data_dir) / f"{cache_key}.jpg"
    if target.exists() and target.stat().st_size > 0:
        return cache_key
    try:
        resp = await http_client.get(source_url, timeout=10.0)
        if resp.status_code == 200 and resp.content and len(resp.content) <= 5_000_000:
            await asyncio.to_thread(_write_bytes_sync, target, resp.content)
            return cache_key
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# 1. OpenLibrary (Zero-Key Default Provider)
# ---------------------------------------------------------------------------


class OpenLibraryConfig(PluginConfigSchema):
    base_url: str = Field(
        default="https://openlibrary.org",
        description="OpenLibrary API base URL",
    )
    covers_base_url: str = Field(
        default="https://covers.openlibrary.org",
        description="OpenLibrary Covers CDN base URL",
    )
    priority: int = Field(default=10, ge=1, le=100, description="Lookup priority (lower = first)")
    rate_limit_per_second: float = Field(default=2.0, gt=0.0, le=20.0)
    user_agent: str = Field(default=DEFAULT_USER_AGENT, min_length=3, max_length=256)


class OpenLibraryMetadataProviderPlugin(MetadataProviderPlugin[OpenLibraryConfig]):
    """Built-in zero-key OpenLibrary Metadata Provider (`books.openlibrary`)."""

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="books.openlibrary",
        name="OpenLibrary",
        version="1.0.0",
        category="metadata",
        author="Media Harvester",
        description="Zero-key open book catalog via OpenLibrary (works, authors, ISBNs, covers).",
        capabilities={
            "media_types": ["books"],
            "zero_key": True,
            "supports_isbn": True,
            "supports_series": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = OpenLibraryConfig

    def __init__(self) -> None:
        self._limiter = _RateLimiter()

    def _headers(self, config: OpenLibraryConfig) -> dict[str, str]:
        return {"User-Agent": config.user_agent, "Accept": "application/json"}

    async def test_connection(
        self,
        config: OpenLibraryConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        base = config.base_url.rstrip("/")
        t0 = time.monotonic()
        try:
            resp = await ctx.http_client.get(
                f"{base}/search.json",
                params={"q": "dune", "limit": "1"},
                headers=self._headers(config),
                timeout=10.0,
            )
            latency = int((time.monotonic() - t0) * 1000)
            if resp.status_code == 200:
                return ConnectionTestResult(
                    ok=True,
                    message="Connected to OpenLibrary API successfully.",
                    latency_ms=latency,
                )
            return ConnectionTestResult(
                ok=False,
                message=f"OpenLibrary returned HTTP {resp.status_code}.",
                latency_ms=latency,
            )
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=f"OpenLibrary connection failed: {exc}")

    async def search(
        self,
        config: OpenLibraryConfig,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
    ) -> list[MetadataSearchResult]:
        if media_type != "books":
            return []
        await self._limiter.wait(config.rate_limit_per_second)
        base = config.base_url.rstrip("/")
        covers = config.covers_base_url.rstrip("/")

        isbn = detect_isbn_query(query)
        params: dict[str, Any] = {"limit": 15}
        if isbn:
            params["isbn"] = isbn
        else:
            params["q"] = query.strip()

        resp = await ctx.http_client.get(
            f"{base}/search.json",
            params=params,
            headers=self._headers(config),
            timeout=15.0,
        )
        resp.raise_for_status()
        payload = resp.json()
        docs = payload.get("docs") or []

        results: list[MetadataSearchResult] = []
        for doc in docs:
            work_key = str(doc.get("key") or "").strip()
            title = str(doc.get("title") or "").strip()
            if not work_key or not title:
                continue
            author_names = doc.get("author_name") or []
            author_keys = doc.get("author_key") or []
            author_name = str(author_names[0]) if author_names else "Unknown Author"
            author_ext = (
                f"/authors/{author_keys[0]}"
                if author_keys and not str(author_keys[0]).startswith("/authors/")
                else (str(author_keys[0]) if author_keys else None)
            )
            year_raw = doc.get("first_publish_year")
            year = int(year_raw) if isinstance(year_raw, int) else None
            cover_id = doc.get("cover_i")
            cover_url = f"{covers}/b/id/{cover_id}-L.jpg" if cover_id else None

            raw_isbns = [str(x) for x in (doc.get("isbn") or [])]
            i10: str | None = None
            i13: str | None = None
            for cand in raw_isbns:
                if i13 is None:
                    i13 = normalize_isbn13(cand)
                if i10 is None:
                    i10 = normalize_isbn10(cand)
                if i10 and i13:
                    break
            i10, i13 = normalize_isbn_pair(i10, i13)

            raw_langs = doc.get("language") or []
            lang = canonicalize_language(str(raw_langs[0]))[0] if raw_langs else "en"
            pages = doc.get("number_of_pages_median")
            page_count = int(pages) if isinstance(pages, int) and pages > 0 else None

            series_title: str | None = None
            series_pos: str | None = None
            series_list = doc.get("series") or []
            if isinstance(series_list, list) and series_list:
                first_series = str(series_list[0])
                m_ser = re.match(r"^(.+?)(?:\s*#(\d+(?:\.\d+)?))?$", first_series.strip())
                if m_ser:
                    series_title = m_ser.group(1).strip()
                    series_pos = m_ser.group(2)

            edition_entry = {
                "external_id": f"{work_key}:primary",
                "isbn10": i10,
                "isbn13": i13,
                "title": title,
                "language": lang,
                "publisher": str((doc.get("publisher") or [""])[0]),
                "page_count": page_count,
                "publication_date": date(year, 1, 1).isoformat() if year else None,
                "format_type": "ebook",
                "cover_url": cover_url,
            }

            results.append(
                MetadataSearchResult(
                    external_id=work_key,
                    title=title,
                    year=year,
                    media_type="books",
                    overview=str(
                        doc.get("first_sentence", "")
                        if isinstance(doc.get("first_sentence"), str)
                        else ""
                    ),
                    extra={
                        "provider": "openlibrary",
                        "author_external_id": author_ext,
                        "author_name": author_name,
                        "series_title": series_title,
                        "series_position": series_pos,
                        "isbn10": i10,
                        "isbn13": i13,
                        "language": lang,
                        "page_count": page_count,
                        "cover_url": cover_url,
                        "editions": deduplicate_editions([edition_entry]),
                    },
                )
            )
        return results

    async def get_by_id(
        self,
        config: OpenLibraryConfig,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None:
        """Fetch an Author (`/authors/OL...A`), Work (`/works/OL...W`), or ISBN bundle."""
        if media_type != "books":
            return None
        await self._limiter.wait(config.rate_limit_per_second)
        base = config.base_url.rstrip("/")
        covers = config.covers_base_url.rstrip("/")
        ext = external_id.strip()

        if ext.startswith("/authors/") or (ext.startswith("OL") and ext.endswith("A")):
            author_key = ext if ext.startswith("/authors/") else f"/authors/{ext}"
            a_resp = await ctx.http_client.get(
                f"{base}{author_key}.json",
                headers=self._headers(config),
                timeout=15.0,
            )
            if a_resp.status_code == 404:
                return None
            a_resp.raise_for_status()
            a_data = a_resp.json()
            bio_raw = a_data.get("bio")
            bio = (
                str(bio_raw.get("value") or "") if isinstance(bio_raw, dict) else str(bio_raw or "")
            )
            photos = a_data.get("photos") or []
            author_cover = f"{covers}/a/id/{photos[0]}-L.jpg" if photos else None

            works_resp = await ctx.http_client.get(
                f"{base}{author_key}/works.json",
                params={"limit": 50},
                headers=self._headers(config),
                timeout=15.0,
            )
            works_list: list[dict[str, Any]] = []
            if works_resp.status_code == 200:
                for entry in works_resp.json().get("entries") or []:
                    w_key = str(entry.get("key") or "")
                    w_title = str(entry.get("title") or "").strip()
                    if not w_key or not w_title:
                        continue
                    desc_raw = entry.get("description")
                    desc = (
                        str(desc_raw.get("value") or "")
                        if isinstance(desc_raw, dict)
                        else str(desc_raw or "")
                    )
                    w_covers = entry.get("covers") or []
                    w_cover = f"{covers}/b/id/{w_covers[0]}-L.jpg" if w_covers else None
                    rel_date, rel_year = _parse_partial_date(entry.get("first_publish_date"))
                    raw_editions = entry.get("editions") or []
                    editions = deduplicate_editions(raw_editions) if raw_editions else []
                    works_list.append(
                        {
                            "external_id": w_key,
                            "title": w_title,
                            "overview": desc,
                            "release_date": rel_date.isoformat() if rel_date else None,
                            "release_year": rel_year,
                            "series_title": entry.get("series_title"),
                            "series_position": entry.get("series_position"),
                            "cover_url": w_cover,
                            "editions": editions,
                        }
                    )

            return {
                "kind": "author",
                "provider": "openlibrary",
                "external_id": author_key,
                "name": str(a_data.get("name") or "Unknown Author"),
                "bio": bio,
                "cover_url": author_cover,
                "books": works_list,
            }

        # Work lookup (`/works/OL...W`)
        work_key = ext if ext.startswith("/works/") else f"/works/{ext}"
        w_resp = await ctx.http_client.get(
            f"{base}{work_key}.json",
            headers=self._headers(config),
            timeout=15.0,
        )
        if w_resp.status_code == 404:
            return None
        w_resp.raise_for_status()
        w_data = w_resp.json()
        desc_raw = w_data.get("description")
        desc = (
            str(desc_raw.get("value") or "") if isinstance(desc_raw, dict) else str(desc_raw or "")
        )
        w_covers = w_data.get("covers") or []
        w_cover = f"{covers}/b/id/{w_covers[0]}-L.jpg" if w_covers else None
        rel_date, rel_year = _parse_partial_date(w_data.get("first_publish_date"))

        # Fetch editions for deduplication
        ed_resp = await ctx.http_client.get(
            f"{base}{work_key}/editions.json",
            params={"limit": 30},
            headers=self._headers(config),
            timeout=15.0,
        )
        work_raw_editions: list[dict[str, Any]] = []
        if ed_resp.status_code == 200:
            for ed in ed_resp.json().get("entries") or []:
                ed_langs = ed.get("languages") or []
                lang_key = ""
                if ed_langs and isinstance(ed_langs[0], dict):
                    lang_key = str(ed_langs[0].get("key") or "").rsplit("/", 1)[-1]
                ed_covers = ed.get("covers") or []
                ed_cover = f"{covers}/b/id/{ed_covers[0]}-L.jpg" if ed_covers else w_cover
                i10_list = ed.get("isbn_10") or []
                i13_list = ed.get("isbn_13") or []
                work_raw_editions.append(
                    {
                        "external_id": str(ed.get("key") or ""),
                        "isbn10": str(i10_list[0]) if i10_list else None,
                        "isbn13": str(i13_list[0]) if i13_list else None,
                        "title": str(ed.get("title") or w_data.get("title") or ""),
                        "edition_notes": str(ed.get("edition_name") or ""),
                        "language": lang_key or "en",
                        "publisher": str((ed.get("publishers") or [""])[0]),
                        "page_count": ed.get("number_of_pages"),
                        "publication_date": ed.get("publish_date"),
                        "format_type": str(ed.get("physical_format") or "ebook").lower(),
                        "cover_url": ed_cover,
                    }
                )

        author_refs = w_data.get("authors") or []
        work_author_key: str | None = None
        if author_refs and isinstance(author_refs[0], dict):
            nested = author_refs[0].get("author")
            if isinstance(nested, dict):
                work_author_key = str(nested.get("key") or "") or None

        return {
            "kind": "book",
            "provider": "openlibrary",
            "external_id": work_key,
            "author_external_id": work_author_key,
            "title": str(w_data.get("title") or ""),
            "overview": desc,
            "release_date": rel_date.isoformat() if rel_date else None,
            "release_year": rel_year,
            "series_title": w_data.get("series_title"),
            "series_position": w_data.get("series_position"),
            "cover_url": w_cover,
            "editions": deduplicate_editions(work_raw_editions),
        }


# ---------------------------------------------------------------------------
# 2. Hardcover (Optional GraphQL Provider with User API Token)
# ---------------------------------------------------------------------------


class HardcoverConfig(PluginConfigSchema):
    base_url: str = Field(
        default="https://api.hardcover.app/v1/graphql",
        description="Hardcover GraphQL API endpoint",
    )
    api_token: str = Field(
        default="",
        description="Hardcover personal API Bearer token",
        json_schema_extra={"secret": True},
    )
    priority: int = Field(default=20, ge=1, le=100, description="Lookup priority (lower = first)")
    rate_limit_per_second: float = Field(default=1.0, gt=0.0, le=10.0)


class HardcoverMetadataProviderPlugin(MetadataProviderPlugin[HardcoverConfig]):
    """Built-in optional Hardcover GraphQL Metadata Provider (`books.hardcover`)."""

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="books.hardcover",
        name="Hardcover",
        version="1.0.0",
        category="metadata",
        author="Media Harvester",
        description=(
            "Community book metadata, rich series ordering & editions via Hardcover GraphQL."
        ),
        capabilities={
            "media_types": ["books"],
            "zero_key": False,
            "supports_isbn": True,
            "supports_series": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = HardcoverConfig

    def __init__(self) -> None:
        self._limiter = _RateLimiter()

    def _headers(self, config: HardcoverConfig) -> dict[str, str]:
        headers = {"User-Agent": DEFAULT_USER_AGENT, "Content-Type": "application/json"}
        if config.api_token.strip():
            token = config.api_token.strip()
            headers["Authorization"] = token if token.startswith("Bearer ") else f"Bearer {token}"
        return headers

    async def test_connection(
        self,
        config: HardcoverConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        if not config.api_token.strip():
            return ConnectionTestResult(ok=False, message="Hardcover API token is required.")
        t0 = time.monotonic()
        try:
            resp = await ctx.http_client.post(
                config.base_url,
                json={"query": "{ me { id } }"},
                headers=self._headers(config),
                timeout=10.0,
            )
            latency = int((time.monotonic() - t0) * 1000)
            if resp.status_code == 200 and "errors" not in resp.json():
                return ConnectionTestResult(
                    ok=True,
                    message="Connected to Hardcover GraphQL API successfully.",
                    latency_ms=latency,
                )
            return ConnectionTestResult(
                ok=False,
                message=f"Hardcover returned HTTP {resp.status_code}.",
                latency_ms=latency,
            )
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=f"Hardcover connection failed: {exc}")

    async def search(
        self,
        config: HardcoverConfig,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
    ) -> list[MetadataSearchResult]:
        if media_type != "books" or not config.api_token.strip():
            return []
        await self._limiter.wait(config.rate_limit_per_second)
        gql = (
            "query SearchBooks($q: String!) { "
            "books(where: {title: {_ilike: $q}}, limit: 15) { "
            "id title description release_date pages cached_image "
            "contributions { author { id name } } "
            "book_series { position series { id name } } "
            "editions { id isbn_10 isbn_13 title pages publisher { name } language { code2 } } "
            "} }"
        )
        resp = await ctx.http_client.post(
            config.base_url,
            json={"query": gql, "variables": {"q": f"%{query.strip()}%"}},
            headers=self._headers(config),
            timeout=15.0,
        )
        resp.raise_for_status()
        body = resp.json()
        books = (body.get("data") or {}).get("books") or []
        results: list[MetadataSearchResult] = []
        for item in books:
            book_id = str(item.get("id") or "")
            title = str(item.get("title") or "").strip()
            if not book_id or not title:
                continue
            contribs = item.get("contributions") or []
            author_obj = (contribs[0].get("author") or {}) if contribs else {}
            author_name = str(author_obj.get("name") or "Unknown Author")
            author_ext = f"hc:author:{author_obj['id']}" if author_obj.get("id") else None

            series_links = item.get("book_series") or []
            series_title: str | None = None
            series_pos: str | None = None
            if series_links:
                ser = series_links[0].get("series") or {}
                series_title = ser.get("name")
                pos_val = series_links[0].get("position")
                series_pos = str(pos_val) if pos_val is not None else None

            rel_date, rel_year = _parse_partial_date(item.get("release_date"))
            img = item.get("cached_image")
            cover_url = img.get("url") if isinstance(img, dict) else None
            raw_editions: list[dict[str, Any]] = []
            for ed in item.get("editions") or []:
                pub_obj = ed.get("publisher") or {}
                lang_obj = ed.get("language") or {}
                raw_editions.append(
                    {
                        "external_id": f"hc:edition:{ed.get('id')}",
                        "isbn10": ed.get("isbn_10"),
                        "isbn13": ed.get("isbn_13"),
                        "title": str(ed.get("title") or title),
                        "language": str(lang_obj.get("code2") or "en"),
                        "publisher": str(pub_obj.get("name") or ""),
                        "page_count": ed.get("pages") or item.get("pages"),
                        "publication_date": rel_date.isoformat() if rel_date else None,
                        "format_type": "ebook",
                        "cover_url": cover_url,
                    }
                )
            editions = deduplicate_editions(raw_editions)
            primary_ed = editions[0] if editions else {}
            results.append(
                MetadataSearchResult(
                    external_id=f"hc:book:{book_id}",
                    title=title,
                    year=rel_year,
                    media_type="books",
                    overview=str(item.get("description") or ""),
                    extra={
                        "provider": "hardcover",
                        "author_external_id": author_ext,
                        "author_name": author_name,
                        "series_title": series_title,
                        "series_position": series_pos,
                        "isbn10": primary_ed.get("isbn10"),
                        "isbn13": primary_ed.get("isbn13"),
                        "language": primary_ed.get("language", "en"),
                        "page_count": primary_ed.get("page_count") or item.get("pages"),
                        "cover_url": cover_url,
                        "editions": editions,
                    },
                )
            )
        return results

    async def get_by_id(
        self,
        config: HardcoverConfig,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None:
        if media_type != "books" or not config.api_token.strip():
            return None
        await self._limiter.wait(config.rate_limit_per_second)
        raw_id = external_id.rsplit(":", 1)[-1]
        if external_id.startswith("hc:author:"):
            gql = (
                "query GetAuthor($id: Int!) { authors_by_pk(id: $id) { "
                "id name bio cached_image contributions { book { id title description "
                "release_date pages cached_image book_series { position series { name } } "
                "editions { id isbn_10 isbn_13 title pages language { code2 } publisher { name } } "
                "} } } }"
            )
            resp = await ctx.http_client.post(
                config.base_url,
                json={"query": gql, "variables": {"id": int(raw_id) if raw_id.isdigit() else 0}},
                headers=self._headers(config),
                timeout=15.0,
            )
            resp.raise_for_status()
            author = (resp.json().get("data") or {}).get("authors_by_pk")
            if not author:
                return None
            books: list[dict[str, Any]] = []
            for c in author.get("contributions") or []:
                b = c.get("book") or {}
                if not b.get("id"):
                    continue
                rel_date, rel_year = _parse_partial_date(b.get("release_date"))
                ser_links = b.get("book_series") or []
                ser_title = (ser_links[0].get("series") or {}).get("name") if ser_links else None
                ser_pos = (
                    str(ser_links[0].get("position"))
                    if ser_links and ser_links[0].get("position") is not None
                    else None
                )
                img = b.get("cached_image")
                cov = img.get("url") if isinstance(img, dict) else None
                eds = deduplicate_editions(
                    [
                        {
                            "external_id": f"hc:edition:{e.get('id')}",
                            "isbn10": e.get("isbn_10"),
                            "isbn13": e.get("isbn_13"),
                            "title": str(e.get("title") or b.get("title") or ""),
                            "language": str((e.get("language") or {}).get("code2") or "en"),
                            "publisher": str((e.get("publisher") or {}).get("name") or ""),
                            "page_count": e.get("pages") or b.get("pages"),
                            "publication_date": rel_date.isoformat() if rel_date else None,
                            "cover_url": cov,
                        }
                        for e in (b.get("editions") or [])
                    ]
                )
                books.append(
                    {
                        "external_id": f"hc:book:{b['id']}",
                        "title": str(b.get("title") or ""),
                        "overview": str(b.get("description") or ""),
                        "release_date": rel_date.isoformat() if rel_date else None,
                        "release_year": rel_year,
                        "series_title": ser_title,
                        "series_position": ser_pos,
                        "cover_url": cov,
                        "editions": eds,
                    }
                )
            a_img = author.get("cached_image")
            return {
                "kind": "author",
                "provider": "hardcover",
                "external_id": f"hc:author:{author['id']}",
                "name": str(author.get("name") or "Unknown Author"),
                "bio": str(author.get("bio") or ""),
                "cover_url": a_img.get("url") if isinstance(a_img, dict) else None,
                "books": books,
            }
        return None


# ---------------------------------------------------------------------------
# 3. Google Books (Optional REST Provider with Optional User API Key)
# ---------------------------------------------------------------------------


class GoogleBooksConfig(PluginConfigSchema):
    base_url: str = Field(
        default="https://www.googleapis.com/books/v1",
        description="Google Books API base URL",
    )
    api_key: str = Field(
        default="",
        description="Optional Google Books API key",
        json_schema_extra={"secret": True},
    )
    priority: int = Field(default=30, ge=1, le=100, description="Lookup priority (lower = first)")
    rate_limit_per_second: float = Field(default=2.0, gt=0.0, le=20.0)


class GoogleBooksMetadataProviderPlugin(MetadataProviderPlugin[GoogleBooksConfig]):
    """Built-in optional Google Books Metadata Provider (`books.googlebooks`)."""

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="books.googlebooks",
        name="Google Books",
        version="1.0.0",
        category="metadata",
        author="Media Harvester",
        description="Book, ISBN & cover metadata via Google Books Volumes API.",
        capabilities={
            "media_types": ["books"],
            "zero_key": True,
            "supports_isbn": True,
            "supports_series": False,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = GoogleBooksConfig

    def __init__(self) -> None:
        self._limiter = _RateLimiter()

    async def test_connection(
        self,
        config: GoogleBooksConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        base = config.base_url.rstrip("/")
        params: dict[str, Any] = {"q": "dune", "maxResults": 1}
        if config.api_key.strip():
            params["key"] = config.api_key.strip()
        t0 = time.monotonic()
        try:
            resp = await ctx.http_client.get(
                f"{base}/volumes",
                params=params,
                headers={"User-Agent": DEFAULT_USER_AGENT},
                timeout=10.0,
            )
            latency = int((time.monotonic() - t0) * 1000)
            if resp.status_code == 200:
                return ConnectionTestResult(
                    ok=True,
                    message="Connected to Google Books API successfully.",
                    latency_ms=latency,
                )
            return ConnectionTestResult(
                ok=False,
                message=f"Google Books returned HTTP {resp.status_code}.",
                latency_ms=latency,
            )
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=f"Google Books connection failed: {exc}")

    async def search(
        self,
        config: GoogleBooksConfig,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
    ) -> list[MetadataSearchResult]:
        if media_type != "books":
            return []
        await self._limiter.wait(config.rate_limit_per_second)
        base = config.base_url.rstrip("/")
        isbn = detect_isbn_query(query)
        q_param = f"isbn:{isbn}" if isbn else query.strip()
        params: dict[str, Any] = {"q": q_param, "maxResults": 15}
        if config.api_key.strip():
            params["key"] = config.api_key.strip()
        resp = await ctx.http_client.get(
            f"{base}/volumes",
            params=params,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            timeout=15.0,
        )
        resp.raise_for_status()
        items = resp.json().get("items") or []
        results: list[MetadataSearchResult] = []
        for item in items:
            vol_id = str(item.get("id") or "")
            info = item.get("volumeInfo") or {}
            title = str(info.get("title") or "").strip()
            if not vol_id or not title:
                continue
            authors = info.get("authors") or []
            author_name = str(authors[0]) if authors else "Unknown Author"
            rel_date, rel_year = _parse_partial_date(info.get("publishedDate"))
            i10: str | None = None
            i13: str | None = None
            for ident in info.get("industryIdentifiers") or []:
                itype = str(ident.get("type") or "")
                ival = str(ident.get("identifier") or "")
                if itype == "ISBN_13":
                    i13 = ival
                elif itype == "ISBN_10":
                    i10 = ival
            i10, i13 = normalize_isbn_pair(i10, i13)
            lang = canonicalize_language(str(info.get("language") or "en"))[0]
            pages = info.get("pageCount")
            page_count = int(pages) if isinstance(pages, int) and pages > 0 else None
            imgs = info.get("imageLinks") or {}
            cover_url = imgs.get("thumbnail") or imgs.get("smallThumbnail")
            edition = {
                "external_id": f"gb:edition:{vol_id}",
                "isbn10": i10,
                "isbn13": i13,
                "title": title,
                "language": lang,
                "publisher": str(info.get("publisher") or ""),
                "page_count": page_count,
                "publication_date": rel_date.isoformat() if rel_date else None,
                "format_type": "ebook",
                "cover_url": cover_url,
            }
            results.append(
                MetadataSearchResult(
                    external_id=f"gb:vol:{vol_id}",
                    title=title,
                    year=rel_year,
                    media_type="books",
                    overview=str(info.get("description") or ""),
                    extra={
                        "provider": "googlebooks",
                        "author_external_id": f"gb:author:{author_name.lower()}",
                        "author_name": author_name,
                        "series_title": None,
                        "series_position": None,
                        "isbn10": i10,
                        "isbn13": i13,
                        "language": lang,
                        "page_count": page_count,
                        "cover_url": cover_url,
                        "editions": deduplicate_editions([edition]),
                    },
                )
            )
        return results

    async def get_by_id(
        self,
        config: GoogleBooksConfig,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None:
        if media_type != "books":
            return None
        await self._limiter.wait(config.rate_limit_per_second)
        base = config.base_url.rstrip("/")
        vol_id = external_id.removeprefix("gb:vol:")
        params: dict[str, Any] = {}
        if config.api_key.strip():
            params["key"] = config.api_key.strip()
        resp = await ctx.http_client.get(
            f"{base}/volumes/{vol_id}",
            params=params,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            timeout=15.0,
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        item = resp.json()
        info = item.get("volumeInfo") or {}
        rel_date, rel_year = _parse_partial_date(info.get("publishedDate"))
        i10: str | None = None
        i13: str | None = None
        for ident in info.get("industryIdentifiers") or []:
            if ident.get("type") == "ISBN_13":
                i13 = str(ident.get("identifier") or "")
            elif ident.get("type") == "ISBN_10":
                i10 = str(ident.get("identifier") or "")
        i10, i13 = normalize_isbn_pair(i10, i13)
        lang = canonicalize_language(str(info.get("language") or "en"))[0]
        imgs = info.get("imageLinks") or {}
        cover_url = imgs.get("thumbnail") or imgs.get("smallThumbnail")
        authors = info.get("authors") or []
        return {
            "kind": "book",
            "provider": "googlebooks",
            "external_id": f"gb:vol:{vol_id}",
            "author_name": str(authors[0]) if authors else "Unknown Author",
            "title": str(info.get("title") or ""),
            "overview": str(info.get("description") or ""),
            "release_date": rel_date.isoformat() if rel_date else None,
            "release_year": rel_year,
            "cover_url": cover_url,
            "editions": deduplicate_editions(
                [
                    {
                        "external_id": f"gb:edition:{vol_id}",
                        "isbn10": i10,
                        "isbn13": i13,
                        "title": str(info.get("title") or ""),
                        "language": lang,
                        "publisher": str(info.get("publisher") or ""),
                        "page_count": info.get("pageCount"),
                        "publication_date": rel_date.isoformat() if rel_date else None,
                        "format_type": "ebook",
                        "cover_url": cover_url,
                    }
                ]
            ),
        }
