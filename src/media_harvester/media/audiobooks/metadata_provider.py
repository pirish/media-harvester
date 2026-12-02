"""Zero-key Audiobooks Metadata Provider Plugin (`builtin.metadata.audnexus`).

Combines:
1. Direct Audnexus ASIN lookup (`/books/{asin}?region={region}`) & author lookup (`/authors`).
2. Audible public zero-key catalog search (`/1.0/catalog/products`) enriched via Audnexus.
3. Automatic OpenLibrary fallback (`/search.json`, `/works/{key}.json`, `/search/authors.json`)
   whenever Audible or Audnexus is unreachable, rate-limited, or returns no matches (Q5).

Exposed strictly by `AudiobooksMediaModule.get_builtin_plugins()` when `audiobooks` is enabled.
"""

from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Any, ClassVar, Literal

from pydantic import Field

from media_harvester.core.config import MediaType
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    MetadataProviderPlugin,
    MetadataSearchResult,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)

AudibleRegion = Literal["us", "uk", "ca", "de", "au", "fr", "it", "es", "jp", "in"]

_REGION_TLD: dict[str, str] = {
    "us": "com",
    "uk": "co.uk",
    "ca": "ca",
    "de": "de",
    "au": "com.au",
    "fr": "fr",
    "it": "it",
    "es": "es",
    "jp": "co.jp",
    "in": "in",
}

_ASIN_RE = re.compile(r"^(?:B[0-9A-Z]{9}|[0-9]{9}[0-9X])$", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_YEAR_RE = re.compile(r"\b(1[89]\d{2}|20\d{2}|21\d{2})\b")


def is_asin(value: str) -> bool:
    return bool(_ASIN_RE.fullmatch(value.strip()))


def parse_release_date(raw: Any) -> tuple[date | None, int | None]:
    if not raw:
        return None, None
    text = str(raw).strip()
    m = _ISO_DATE_RE.search(text)
    if m:
        try:
            dt = date.fromisoformat(m.group(1))
            return dt, dt.year
        except ValueError:
            pass
    ym = _YEAR_RE.search(text)
    if ym:
        return None, int(ym.group(1))
    return None, None


def _audible_base_url(config: AudnexusConfig) -> str:
    if config.audible_base_url.strip():
        return config.audible_base_url.strip().rstrip("/")
    tld = _REGION_TLD.get(config.audible_region, "com")
    return f"https://api.audible.{tld}"


def _normalize_audnexus_book(data: dict[str, Any]) -> dict[str, Any]:
    asin = str(data.get("asin") or "").strip() or None
    isbn = str(data.get("isbn") or "").strip() or None
    title = str(data.get("title") or "").strip() or (asin or "Unknown Audiobook")
    subtitle = str(data.get("subtitle") or "").strip()
    raw_authors = data.get("authors") or []
    authors: list[str] = []
    author_asins: dict[str, str] = {}
    for entry in raw_authors:
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            if name:
                authors.append(name)
                if entry.get("asin"):
                    author_asins[name] = str(entry["asin"]).strip()
        elif isinstance(entry, str) and entry.strip():
            authors.append(entry.strip())

    raw_narrators = data.get("narrators") or []
    narrators: list[str] = []
    for entry in raw_narrators:
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            if name:
                narrators.append(name)
        elif isinstance(entry, str) and entry.strip():
            narrators.append(entry.strip())

    series_primary = data.get("seriesPrimary")
    series_name: str | None = None
    series_position: str | None = None
    if isinstance(series_primary, dict):
        s_name = str(series_primary.get("name") or "").strip()
        s_pos = str(series_primary.get("position") or "").strip()
        series_name = s_name or None
        series_position = s_pos or None

    raw_runtime = data.get("runtimeLengthMin")
    duration_minutes: int | None = None
    if isinstance(raw_runtime, (int, float)) and raw_runtime > 0:
        duration_minutes = round(raw_runtime)
    elif isinstance(raw_runtime, str) and raw_runtime.strip().isdigit():
        val = int(raw_runtime.strip())
        duration_minutes = val if val > 0 else None

    fmt_type = str(data.get("formatType") or "unabridged").strip().lower()
    is_abridged = fmt_type == "abridged"
    rel_date, rel_year = parse_release_date(data.get("releaseDate"))
    raw_genres = data.get("genres") or []
    genres: list[str] = []
    for g in raw_genres:
        if isinstance(g, dict) and g.get("name"):
            genres.append(str(g["name"]).strip())
        elif isinstance(g, str) and g.strip():
            genres.append(g.strip())

    return {
        "external_id": asin or title,
        "asin": asin,
        "isbn": isbn,
        "openlibrary_key": None,
        "source": "audnexus",
        "title": title,
        "subtitle": subtitle,
        "authors": authors or ["Unknown Author"],
        "author_asins": author_asins,
        "narrators": narrators,
        "series_name": series_name,
        "series_position": series_position,
        "duration_minutes": duration_minutes,
        "is_abridged": is_abridged,
        "language": str(data.get("language") or "English").strip().title(),
        "publisher": str(data.get("publisherName") or data.get("publisher") or "").strip(),
        "release_date": rel_date.isoformat() if rel_date else None,
        "release_year": rel_year,
        "overview": str(data.get("summary") or data.get("description") or "").strip(),
        "genres": genres,
        "cover_url": str(data.get("image") or "").strip() or None,
    }


def _normalize_audible_product(product: dict[str, Any]) -> dict[str, Any]:
    asin = str(product.get("asin") or "").strip() or None
    title = str(product.get("title") or "").strip() or (asin or "Unknown Audiobook")
    subtitle = str(product.get("subtitle") or "").strip()
    authors = [
        str(a.get("name")).strip()
        for a in (product.get("authors") or [])
        if isinstance(a, dict) and a.get("name")
    ]
    narrators = [
        str(n.get("name")).strip()
        for n in (product.get("narrators") or [])
        if isinstance(n, dict) and n.get("name")
    ]
    series_list = product.get("series") or []
    series_name: str | None = None
    series_position: str | None = None
    if isinstance(series_list, list) and series_list:
        first_s = series_list[0]
        if isinstance(first_s, dict):
            series_name = str(first_s.get("title") or "").strip() or None
            series_position = str(first_s.get("sequence") or "").strip() or None

    raw_runtime = product.get("runtime_length_min")
    duration_minutes = (
        round(raw_runtime) if isinstance(raw_runtime, (int, float)) and raw_runtime > 0 else None
    )
    fmt_type = str(product.get("format_type") or "unabridged").strip().lower()
    rel_date, rel_year = parse_release_date(
        product.get("release_date") or product.get("issue_date")
    )
    images = product.get("product_images") or {}
    cover_url: str | None = None
    if isinstance(images, dict):
        for key in ("1024", "500", "252"):
            if images.get(key):
                cover_url = str(images[key]).strip()
                break
        if cover_url is None and images:
            cover_url = str(next(iter(images.values()))).strip() or None

    return {
        "external_id": asin or title,
        "asin": asin,
        "isbn": str(product.get("isbn") or "").strip() or None,
        "openlibrary_key": None,
        "source": "audible",
        "title": title,
        "subtitle": subtitle,
        "authors": authors or ["Unknown Author"],
        "author_asins": {},
        "narrators": narrators,
        "series_name": series_name,
        "series_position": series_position,
        "duration_minutes": duration_minutes,
        "is_abridged": fmt_type == "abridged",
        "language": str(product.get("language") or "English").strip().title(),
        "publisher": str(product.get("publisher_name") or "").strip(),
        "release_date": rel_date.isoformat() if rel_date else None,
        "release_year": rel_year,
        "overview": str(
            product.get("merchandising_summary") or product.get("publisher_summary") or ""
        ).strip(),
        "genres": [],
        "cover_url": cover_url,
    }


def _normalize_openlibrary_doc(doc: dict[str, Any]) -> dict[str, Any]:
    ol_key = str(doc.get("key") or "").strip()
    title = str(doc.get("title") or "").strip() or "Unknown Audiobook"
    authors = [str(a).strip() for a in (doc.get("author_name") or []) if str(a).strip()]
    isbns = [str(i).strip() for i in (doc.get("isbn") or []) if str(i).strip()]
    first_year = doc.get("first_publish_year")
    rel_year = int(first_year) if isinstance(first_year, int) else None
    cover_id = doc.get("cover_i")
    cover_url = (
        f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg"
        if isinstance(cover_id, int) and cover_id > 0
        else None
    )
    return {
        "external_id": f"ol:{ol_key}" if ol_key else title,
        "asin": None,
        "isbn": isbns[0] if isbns else None,
        "openlibrary_key": ol_key or None,
        "source": "openlibrary",
        "title": title,
        "subtitle": str(doc.get("subtitle") or "").strip(),
        "authors": authors or ["Unknown Author"],
        "author_asins": {},
        "narrators": [],
        "series_name": None,
        "series_position": None,
        "duration_minutes": None,
        "is_abridged": False,
        "language": "English",
        "publisher": (
            str((doc.get("publisher") or [""])[0]).strip()
            if isinstance(doc.get("publisher"), list) and doc.get("publisher")
            else ""
        ),
        "release_date": f"{rel_year}-01-01" if rel_year else None,
        "release_year": rel_year,
        "overview": "",
        "genres": [str(s).strip() for s in (doc.get("subject") or [])[:5] if str(s).strip()],
        "cover_url": cover_url,
    }


class AudnexusConfig(PluginConfigSchema):
    """Declarative zero-key configuration schema for the built-in Audiobook Metadata Provider."""

    audnexus_base_url: str = Field(
        default="https://api.audnex.us",
        description="Audnexus-compatible API base URL",
        json_schema_extra={"x-ui": {"order": 10}},
    )
    audible_region: AudibleRegion = Field(
        default="us",
        description="Audible catalog region (us, uk, ca, de, au, fr, it, es, jp, in)",
        json_schema_extra={"x-ui": {"order": 20}},
    )
    audible_base_url: str = Field(
        default="",
        description="Optional override for Audible public catalog API base URL",
        json_schema_extra={"x-ui": {"order": 25}},
    )
    openlibrary_base_url: str = Field(
        default="https://openlibrary.org",
        description="OpenLibrary fallback API base URL",
        json_schema_extra={"x-ui": {"order": 30}},
    )
    enable_openlibrary_fallback: bool = Field(
        default=True,
        description="Automatically fall back to OpenLibrary if Audible/Audnexus is unavailable",
        json_schema_extra={"x-ui": {"order": 40}},
    )
    cache_ttl_hours: int = Field(
        default=24,
        ge=1,
        le=720,
        description="Local metadata cache TTL in hours",
        json_schema_extra={"x-ui": {"order": 50}},
    )


class AudnexusMetadataProviderPlugin(MetadataProviderPlugin[AudnexusConfig]):
    """Zero-key Audnexus + Audible public catalog + OpenLibrary fallback Metadata Provider."""

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="builtin.metadata.audnexus",
        name="Audnexus + OpenLibrary (Audiobooks)",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="metadata",
        author="Media Harvester",
        description=(
            "Zero-key Audiobooks metadata provider combining Audnexus ASIN/author lookups, "
            "Audible public catalog search, and automatic OpenLibrary fallback."
        ),
        capabilities={
            "media_types": ["audiobooks"],
            "supports_asin": True,
            "supports_authors": True,
            "zero_key": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = AudnexusConfig

    async def test_connection(
        self,
        config: AudnexusConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        audnexus_base = config.audnexus_base_url.rstrip("/")
        try:
            resp = await ctx.http_client.get(
                f"{audnexus_base}/authors",
                params={"name": "Brandon Sanderson", "region": config.audible_region},
                timeout=8.0,
            )
            if resp.status_code < 500:
                return ConnectionTestResult(
                    ok=True,
                    message=f"Connected to Audnexus ({config.audible_region})",
                    details={"provider": "audnexus", "region": config.audible_region},
                )
        except Exception as exc:
            if not config.enable_openlibrary_fallback:
                return ConnectionTestResult(
                    ok=False,
                    message=f"Audnexus unreachable: {exc}",
                    details={"provider": "audnexus"},
                )

        if config.enable_openlibrary_fallback:
            ol_base = config.openlibrary_base_url.rstrip("/")
            try:
                ol_resp = await ctx.http_client.get(
                    f"{ol_base}/search.json",
                    params={"q": "audiobook", "limit": 1},
                    timeout=8.0,
                )
                if ol_resp.status_code == 200:
                    return ConnectionTestResult(
                        ok=True,
                        message="Audnexus unavailable; OpenLibrary fallback is reachable.",
                        details={"provider": "openlibrary", "degraded": True},
                    )
            except Exception as ol_exc:
                return ConnectionTestResult(
                    ok=False,
                    message=f"Both Audnexus and OpenLibrary unreachable: {ol_exc}",
                    details={"provider": "openlibrary"},
                )

        return ConnectionTestResult(
            ok=False,
            message="Audnexus connection test failed.",
            details={"provider": "audnexus"},
        )

    async def _fetch_audnexus_book(
        self,
        config: AudnexusConfig,
        ctx: PluginContext,
        asin: str,
    ) -> dict[str, Any] | None:
        base = config.audnexus_base_url.rstrip("/")
        resp = await ctx.http_client.get(
            f"{base}/books/{asin}",
            params={"region": config.audible_region},
            timeout=10.0,
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            return None
        return _normalize_audnexus_book(payload)

    async def _search_openlibrary(
        self,
        config: AudnexusConfig,
        ctx: PluginContext,
        query: str,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        ol_base = config.openlibrary_base_url.rstrip("/")
        resp = await ctx.http_client.get(
            f"{ol_base}/search.json",
            params={"q": query, "limit": limit},
            timeout=10.0,
        )
        resp.raise_for_status()
        payload = resp.json()
        docs = payload.get("docs") if isinstance(payload, dict) else []
        if not isinstance(docs, list):
            return []
        return [_normalize_openlibrary_doc(doc) for doc in docs if isinstance(doc, dict)]

    async def search(
        self,
        config: AudnexusConfig,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
    ) -> list[MetadataSearchResult]:
        if media_type != "audiobooks":
            return []
        cleaned = query.strip()
        if not cleaned:
            return []

        items: list[dict[str, Any]] = []
        used_fallback = False

        # 1. Direct ASIN lookup via Audnexus
        if is_asin(cleaned):
            try:
                book = await self._fetch_audnexus_book(config, ctx, cleaned.upper())
                if book is not None:
                    items = [book]
            except Exception as exc:
                ctx.logger.warning("audnexus_asin_lookup_failed", asin=cleaned, error=str(exc))

        # 2. Title / author / narrator search via Audible public catalog + Audnexus enrichment
        if not items and not is_asin(cleaned):
            try:
                audible_base = _audible_base_url(config)
                resp = await ctx.http_client.get(
                    f"{audible_base}/1.0/catalog/products",
                    params={
                        "keywords": cleaned,
                        "num_results": 12,
                        "response_groups": (
                            "contributors,media,product_desc,product_attrs,series,rating"
                        ),
                    },
                    timeout=10.0,
                )
                resp.raise_for_status()
                payload = resp.json()
                products = payload.get("products") if isinstance(payload, dict) else []
                if isinstance(products, list) and products:
                    raw_normalized = [
                        _normalize_audible_product(p) for p in products if isinstance(p, dict)
                    ]
                    # Enrich top results with Audnexus concurrently (best-effort)
                    sem = asyncio.Semaphore(4)

                    async def _enrich(entry: dict[str, Any]) -> dict[str, Any]:
                        asin_val = entry.get("asin")
                        if not asin_val:
                            return entry
                        async with sem:
                            try:
                                enriched = await self._fetch_audnexus_book(config, ctx, asin_val)
                                if enriched is not None:
                                    return enriched
                            except Exception:
                                pass
                        return entry

                    enriched_top = await asyncio.gather(*[_enrich(e) for e in raw_normalized[:6]])
                    items = [*enriched_top, *raw_normalized[6:]]
            except Exception as exc:
                ctx.logger.warning("audible_catalog_search_failed", query=cleaned, error=str(exc))

        # 3. OpenLibrary fallback on error, rate-limit, or empty result (Clarification Q5)
        if not items and config.enable_openlibrary_fallback:
            try:
                items = await self._search_openlibrary(config, ctx, cleaned)
                used_fallback = True
            except Exception as exc:
                ctx.logger.warning("openlibrary_fallback_failed", query=cleaned, error=str(exc))
                raise

        results: list[MetadataSearchResult] = []
        for entry in items:
            extra = dict(entry)
            extra["fallback_used"] = used_fallback
            results.append(
                MetadataSearchResult(
                    external_id=str(entry["external_id"]),
                    title=str(entry["title"]),
                    year=entry.get("release_year"),
                    media_type="audiobooks",
                    overview=str(entry.get("overview") or ""),
                    extra=extra,
                )
            )
        return results

    async def get_by_id(
        self,
        config: AudnexusConfig,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None:
        if media_type != "audiobooks":
            return None
        key = external_id.strip()
        if not key:
            return None

        if key.startswith("author:"):
            author_asin = key.removeprefix("author:").strip()
            base = config.audnexus_base_url.rstrip("/")
            resp = await ctx.http_client.get(
                f"{base}/authors/{author_asin}",
                params={"region": config.audible_region},
                timeout=10.0,
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                return None
            return {
                "kind": "author",
                "external_id": f"author:{data.get('asin') or author_asin}",
                "asin": str(data.get("asin") or author_asin),
                "name": str(data.get("name") or "").strip(),
                "overview": str(data.get("description") or "").strip(),
                "image_url": str(data.get("image") or "").strip() or None,
                "source": "audnexus",
            }

        if key.startswith("ol:"):
            work_key = key.removeprefix("ol:").strip()
            ol_base = config.openlibrary_base_url.rstrip("/")
            path = work_key if work_key.startswith("/") else f"/{work_key}"
            resp = await ctx.http_client.get(f"{ol_base}{path}.json", timeout=10.0)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                return None
            desc = data.get("description")
            if isinstance(desc, dict):
                desc = desc.get("value", "")
            return {
                "external_id": f"ol:{work_key}",
                "asin": None,
                "isbn": None,
                "openlibrary_key": work_key,
                "source": "openlibrary",
                "title": str(data.get("title") or "Unknown Audiobook").strip(),
                "subtitle": str(data.get("subtitle") or "").strip(),
                "authors": ["Unknown Author"],
                "narrators": [],
                "series_name": None,
                "series_position": None,
                "duration_minutes": None,
                "is_abridged": False,
                "language": "English",
                "publisher": "",
                "release_date": None,
                "release_year": None,
                "overview": str(desc or "").strip(),
                "genres": [str(s) for s in (data.get("subjects") or [])[:5]],
                "cover_url": None,
            }

        return await self._fetch_audnexus_book(config, ctx, key)

    async def search_authors(
        self,
        config: AudnexusConfig,
        ctx: PluginContext,
        name: str,
    ) -> list[dict[str, Any]]:
        cleaned = name.strip()
        if not cleaned:
            return []
        audnexus_base = config.audnexus_base_url.rstrip("/")
        try:
            resp = await ctx.http_client.get(
                f"{audnexus_base}/authors",
                params={"name": cleaned, "region": config.audible_region},
                timeout=10.0,
            )
            if resp.status_code == 200:
                payload = resp.json()
                if isinstance(payload, list) and payload:
                    return [
                        {
                            "external_id": f"author:{row.get('asin') or row.get('name')}",
                            "asin": str(row.get("asin") or "").strip() or None,
                            "name": str(row.get("name") or cleaned).strip(),
                            "overview": str(row.get("description") or "").strip(),
                            "image_url": str(row.get("image") or "").strip() or None,
                            "source": "audnexus",
                        }
                        for row in payload
                        if isinstance(row, dict) and row.get("name")
                    ]
        except Exception as exc:
            ctx.logger.warning("audnexus_author_search_failed", name=cleaned, error=str(exc))

        if config.enable_openlibrary_fallback:
            ol_base = config.openlibrary_base_url.rstrip("/")
            resp = await ctx.http_client.get(
                f"{ol_base}/search/authors.json",
                params={"q": cleaned, "limit": 10},
                timeout=10.0,
            )
            resp.raise_for_status()
            payload = resp.json()
            docs = payload.get("docs") if isinstance(payload, dict) else []
            if isinstance(docs, list):
                return [
                    {
                        "external_id": f"ol_author:{doc.get('key')}",
                        "asin": None,
                        "openlibrary_key": str(doc.get("key") or ""),
                        "name": str(doc.get("name") or cleaned).strip(),
                        "overview": "",
                        "image_url": None,
                        "source": "openlibrary",
                    }
                    for doc in docs
                    if isinstance(doc, dict) and doc.get("name")
                ]
        return []
