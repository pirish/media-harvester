"""Hardened defusedxml Torznab & Newznab protocol engine (caps, feeds, errors, query modes)."""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar
from urllib.parse import parse_qsl, urlencode, urljoin
from xml.etree.ElementTree import Element

import defusedxml.ElementTree as DefusedET
from pydantic import AnyHttpUrl, Field, SecretStr

from media_harvester.core.config import MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.indexers.bencode import normalize_info_hash
from media_harvester.core.indexers.models import BaseIndexerConfig, NabProtocolError
from media_harvester.core.indexers.payload import fetch_and_validate_descriptor
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    ConnectionTestResult,
    IndexerCapabilities,
    IndexerCategory,
    IndexerPlugin,
    IndexerProtocol,
    PluginContext,
    ReleaseCandidate,
    ReleasePayload,
    RssQuery,
    SearchQuery,
)
from media_harvester.core.plugins.http import PluginRateLimitError

_MAX_XML_BYTES = 10_485_760  # 10 MB ceiling on XML feed/caps responses

_AUTH_ERROR_CODES = frozenset({100, 101, 102})
_QUOTA_ERROR_CODES = frozenset({429, 500, 501})

_ERROR_CODE_HINTS: dict[int, str] = {
    100: "Invalid indexer API key or credentials.",
    101: "Indexer account is suspended.",
    102: "Insufficient indexer API permissions for this action.",
    200: "Missing required indexer query parameter.",
    201: "Incorrect indexer query parameter.",
    202: "Unsupported indexer function.",
    203: "Indexer function unavailable for this account.",
    300: "Requested item was not found on the indexer.",
    429: "Indexer rate limit exceeded (HTTP 429); backing off.",
    500: "Indexer daily API request limit reached; pausing until reset.",
    501: "Indexer daily download/grab limit reached; pausing until reset.",
}


class NabQuotaExceededError(PluginRateLimitError):
    """Raised on Newznab/Torznab quota error codes (429/500/501) for guard & quota backoff."""

    def __init__(
        self,
        error_code: int,
        description: str,
        *,
        retry_after_seconds: float = 3600.0,
    ) -> None:
        self.error_code = error_code
        self.description = redact_string(description)
        super().__init__(
            retry_after_seconds=retry_after_seconds,
            message=f"Indexer quota error {error_code}: {self.description}",
        )


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _parse_xml_safe(raw: bytes | str) -> Element:
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    if len(data) > _MAX_XML_BYTES:
        raise NabProtocolError(
            502,
            f"Indexer XML response size ({len(data)} bytes) exceeds safety limit.",
        )
    try:
        root: Element = DefusedET.fromstring(
            data,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except Exception as exc:
        raise NabProtocolError(
            502,
            f"Malformed or unsafe indexer XML response: {redact_string(str(exc))}",
        ) from exc
    return root


def raise_for_nab_error(root: Element) -> None:
    """Inspect XML root/children for <error code='...' description='...'/> and raise."""
    error_el: Element | None = None
    if _local_tag(root.tag) == "error":
        error_el = root
    else:
        for child in root:
            if _local_tag(child.tag) == "error":
                error_el = child
                break
    if error_el is None:
        return

    raw_code = (error_el.attrib.get("code") or "0").strip()
    try:
        code = int(raw_code)
    except ValueError:
        code = 0
    upstream_desc = (error_el.attrib.get("description") or "").strip()
    hint = _ERROR_CODE_HINTS.get(code, "")
    if hint and upstream_desc:
        message = f"{hint} ({upstream_desc})"
    else:
        message = upstream_desc or hint or "Unknown error"
    if code in _QUOTA_ERROR_CODES:
        raise NabQuotaExceededError(code, message)
    raise NabProtocolError(
        code,
        message,
        is_auth_error=code in _AUTH_ERROR_CODES,
        is_quota_error=False,
    )


def _parse_bool_attr(val: str | None) -> bool:
    return (val or "").strip().lower() in ("yes", "true", "1")


def _parse_params_attr(val: str | None) -> list[str]:
    if not val:
        return []
    return [p.strip().lower() for p in val.split(",") if p.strip()]


def parse_caps_xml(raw: bytes | str, *, cached_at: datetime | None = None) -> IndexerCapabilities:
    """Parse Torznab/Newznab ?t=caps XML response into IndexerCapabilities."""
    root = _parse_xml_safe(raw)
    raise_for_nab_error(root)

    default_limit = 100
    max_limit = 100
    supports_search = True
    supports_movie = False
    supports_tv = False
    supports_music = False
    supports_book = False
    supports_audio = False
    supported_params: dict[str, list[str]] = {}
    categories: list[IndexerCategory] = []

    for child in root:
        tag = _local_tag(child.tag)
        if tag == "limits":
            try:
                default_limit = max(1, int(child.attrib.get("default", "100")))
            except ValueError:
                default_limit = 100
            try:
                max_limit = max(default_limit, int(child.attrib.get("max", str(default_limit))))
            except ValueError:
                max_limit = default_limit
        elif tag == "searching":
            for mode_el in child:
                mode_tag = _local_tag(mode_el.tag)
                available = _parse_bool_attr(mode_el.attrib.get("available"))
                params = _parse_params_attr(mode_el.attrib.get("supportedParams"))
                if mode_tag == "search":
                    supports_search = available
                    if available:
                        supported_params["search"] = params or ["q"]
                elif mode_tag == "movie-search":
                    supports_movie = available
                    if available:
                        supported_params["movie"] = params or ["q"]
                elif mode_tag == "tv-search":
                    supports_tv = available
                    if available:
                        supported_params["tvsearch"] = params or ["q"]
                elif mode_tag == "music-search":
                    supports_music = available
                    if available:
                        supported_params["music"] = params or ["q"]
                elif mode_tag == "book-search":
                    supports_book = available
                    if available:
                        supported_params["book"] = params or ["q"]
                elif mode_tag == "audio-search":
                    supports_audio = available
                    if available:
                        supported_params["audio"] = params or ["q"]
        elif tag == "categories":
            for cat_el in child:
                if _local_tag(cat_el.tag) != "category":
                    continue
                cat_id = (cat_el.attrib.get("id") or "").strip()
                cat_name = (cat_el.attrib.get("name") or cat_id).strip()
                if not cat_id:
                    continue
                subcats: list[IndexerCategory] = []
                for sub_el in cat_el:
                    if _local_tag(sub_el.tag) != "subcat":
                        continue
                    sub_id = (sub_el.attrib.get("id") or "").strip()
                    sub_name = (sub_el.attrib.get("name") or sub_id).strip()
                    if sub_id:
                        subcats.append(IndexerCategory(id=sub_id, name=sub_name, parent_id=cat_id))
                categories.append(IndexerCategory(id=cat_id, name=cat_name, subcategories=subcats))

    return IndexerCapabilities(
        supports_search=supports_search,
        supports_movie_search=supports_movie,
        supports_tv_search=supports_tv,
        supports_music_search=supports_music,
        supports_book_search=supports_book,
        supports_audio_search=supports_audio,
        supported_params=supported_params,
        categories=categories,
        default_limit=default_limit,
        max_limit=max_limit,
        cached_at=cached_at or utcnow(),
    )


def _parse_datetime(raw: str | None) -> datetime | None:
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip()
    try:
        dt = parsedate_to_datetime(cleaned)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except (TypeError, ValueError):
        pass
    try:
        iso = cleaned.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except ValueError:
        return None


def _parse_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        parsed = int(float(str(val).strip()))
        return parsed if parsed >= 0 else None
    except (TypeError, ValueError):
        return None


def _parse_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        parsed = float(str(val).strip())
        return parsed if parsed >= 0.0 else None
    except (TypeError, ValueError):
        return None


def parse_feed_xml(
    raw: bytes | str,
    *,
    protocol: IndexerProtocol,
    indexer_id: str = "",
    indexer_name: str = "",
    indexer_priority: int = 25,
    now: datetime | None = None,
) -> list[ReleaseCandidate]:
    """Parse Torznab/Newznab RSS/search XML items into canonical ReleaseCandidate objects."""
    root = _parse_xml_safe(raw)
    raise_for_nab_error(root)

    current = now or utcnow()
    channel = root.find("channel")
    item_elements: list[Element] = []
    if channel is not None:
        item_elements = [el for el in channel if _local_tag(el.tag) == "item"]
    else:
        item_elements = [el for el in root.iter() if _local_tag(el.tag) == "item"]

    candidates: list[ReleaseCandidate] = []
    for item in item_elements:
        title = ""
        guid = ""
        link: str | None = None
        comments: str | None = None
        pub_date_raw: str | None = None
        size_bytes: int | None = None
        enclosure_url: str | None = None
        enclosure_length: int | None = None
        attrs: dict[str, list[str]] = {}

        for child in item:
            tag = _local_tag(child.tag)
            text = (child.text or "").strip()
            if tag == "title" and text:
                title = text
            elif tag == "guid" and text:
                guid = text
            elif tag == "link" and text:
                link = text
            elif tag == "comments" and text:
                comments = text
            elif tag == "pubdate" and text:
                pub_date_raw = text
            elif tag == "size" and text:
                size_bytes = _parse_int(text)
            elif tag == "enclosure":
                enclosure_url = (child.attrib.get("url") or "").strip() or None
                enclosure_length = _parse_int(child.attrib.get("length"))
            elif tag == "attr":
                name = (child.attrib.get("name") or "").strip().lower()
                val = (child.attrib.get("value") or "").strip()
                if name and val:
                    attrs.setdefault(name, []).append(val)

        if not title:
            continue

        def _first(key: str, _attrs: dict[str, list[str]] = attrs) -> str | None:
            vals = _attrs.get(key)
            return vals[0] if vals else None

        if size_bytes is None:
            size_bytes = _parse_int(_first("size")) or enclosure_length

        published_at = _parse_datetime(pub_date_raw or _first("usenetdate"))
        age_hours: float | None = None
        if published_at is not None:
            delta_hours = (current - published_at).total_seconds() / 3600.0
            age_hours = round(max(0.0, delta_hours), 2)

        # Resolve download_url & magnet_uri across Prowlarr/Jackett/Newznab variants
        magnet_uri: str | None = _first("magneturl")
        download_url: str | None = None
        for candidate_url in (enclosure_url, link):
            if not candidate_url:
                continue
            if candidate_url.lower().startswith("magnet:?"):
                magnet_uri = magnet_uri or candidate_url
            elif download_url is None:
                download_url = candidate_url

        info_hash = normalize_info_hash(_first("infohash"))
        fallback_info = (
            link
            if link and link != download_url and not link.lower().startswith("magnet:?")
            else None
        )
        info_url = comments or fallback_info

        categories: list[str] = []
        for cat_val in attrs.get("category", []):
            for part in cat_val.split(","):
                cleaned = part.strip()
                if cleaned and cleaned not in categories:
                    categories.append(cleaned)

        seeders = _parse_int(_first("seeders")) if protocol == "torrent" else None
        leechers: int | None = None
        if protocol == "torrent":
            explicit_leechers = _parse_int(_first("leechers"))
            peers = _parse_int(_first("peers"))
            if explicit_leechers is not None:
                leechers = explicit_leechers
            elif peers is not None and seeders is not None:
                leechers = max(0, peers - seeders)
            elif peers is not None:
                leechers = peers

        grabs = _parse_int(_first("grabs"))
        dl_factor = _parse_float(_first("downloadvolumefactor")) if protocol == "torrent" else None
        ul_factor = _parse_float(_first("uploadvolumefactor")) if protocol == "torrent" else None

        flags: list[str] = []
        if protocol == "torrent" and dl_factor is not None and dl_factor == 0.0:
            flags.append("freeleech")
        tag_vals = {t.lower() for t in attrs.get("tag", [])}
        if "freeleech" in tag_vals and "freeleech" not in flags:
            flags.append("freeleech")
        if "internal" in tag_vals or (_first("internal") or "").lower() in ("1", "true", "yes"):
            flags.append("internal")
        pw_val = (_first("password") or "").lower()
        if pw_val in ("1", "true", "yes"):
            flags.append("password_protected")
        flags.sort()

        effective_guid = guid or download_url or magnet_uri or title
        raw_attributes: dict[str, Any] = {k: (v[0] if len(v) == 1 else v) for k, v in attrs.items()}

        candidates.append(
            ReleaseCandidate(
                indexer_id=indexer_id,
                indexer_name=indexer_name,
                indexer_priority=indexer_priority,
                guid=effective_guid,
                title=title,
                protocol=protocol,
                size_bytes=size_bytes,
                published_at=published_at,
                age_hours=age_hours,
                download_url=download_url,
                magnet_uri=magnet_uri,
                info_hash=info_hash,
                info_url=info_url,
                categories=categories,
                seeders=seeders,
                leechers=leechers,
                grabs=grabs,
                download_volume_factor=dl_factor,
                upload_volume_factor=ul_factor,
                flags=flags,
                raw_attributes=raw_attributes,
            )
        )

    return candidates


def _clean_imdb(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.lower().startswith("tt") and cleaned[2:].isdigit():
        return cleaned[2:]
    return cleaned


def _fallback_text_query(query: SearchQuery) -> str:
    if query.query_text.strip():
        text = query.query_text.strip()
        if query.year and str(query.year) not in text:
            return f"{text} {query.year}"
        return text
    raw_parts = (query.artist, query.author, query.title, query.album)
    parts = [p.strip() for p in raw_parts if p and p.strip()]
    if query.year:
        parts.append(str(query.year))
    return " ".join(parts).strip()


def select_nab_query_params(
    *,
    media_type: MediaType,
    query: SearchQuery,
    categories: list[str],
    capabilities: IndexerCapabilities | None,
) -> dict[str, str]:
    """Select strongest supported Torznab/Newznab query mode with automatic text fallback."""
    caps = capabilities or IndexerCapabilities(
        supports_search=True, supported_params={"search": ["q"]}
    )
    params: dict[str, str] = {"extended": "1"}
    ext = {k.strip().lower(): v.strip() for k, v in query.external_ids.items() if v and v.strip()}

    mode = "search"
    used_structured = False

    if media_type == "movies" and caps.supports_movie_search:
        supported = set(caps.supported_params.get("movie", ["q"]))
        mode = "movie"
        if "imdbid" in supported and "imdb" in ext:
            params["imdbid"] = _clean_imdb(ext["imdb"])
            used_structured = True
        elif "tmdbid" in supported and "tmdb" in ext:
            params["tmdbid"] = ext["tmdb"]
            used_structured = True
        if not used_structured:
            q_val = _fallback_text_query(query)
            if q_val:
                params["q"] = q_val
                used_structured = True
    elif media_type == "tv" and caps.supports_tv_search:
        supported = set(caps.supported_params.get("tvsearch", ["q"]))
        mode = "tvsearch"
        if "tvdbid" in supported and "tvdb" in ext:
            params["tvdbid"] = ext["tvdb"]
            used_structured = True
        elif "imdbid" in supported and "imdb" in ext:
            params["imdbid"] = _clean_imdb(ext["imdb"])
            used_structured = True
        elif "tmdbid" in supported and "tmdb" in ext:
            params["tmdbid"] = ext["tmdb"]
            used_structured = True
        elif "rid" in supported and "rid" in ext:
            params["rid"] = ext["rid"]
            used_structured = True
        if query.season is not None and "season" in supported:
            params["season"] = str(query.season)
            used_structured = True
        if query.episode is not None and "ep" in supported:
            params["ep"] = str(query.episode)
            used_structured = True
        if not used_structured:
            q_val = _fallback_text_query(query)
            if q_val:
                params["q"] = q_val
                used_structured = True
    elif media_type == "music" and caps.supports_music_search:
        supported = set(caps.supported_params.get("music", ["q"]))
        mode = "music"
        mb_val = ext.get("musicbrainz_release_group") or ext.get("musicbrainz")
        if mb_val and "mbid" in supported:
            params["mbid"] = mb_val
            used_structured = True
        elif mb_val and "musicbrainz" in supported:
            params["musicbrainz"] = mb_val
            used_structured = True
        if query.artist and "artist" in supported:
            params["artist"] = query.artist.strip()
            used_structured = True
        if query.album and "album" in supported:
            params["album"] = query.album.strip()
            used_structured = True
        if query.year and "year" in supported and used_structured:
            params["year"] = str(query.year)
        if not used_structured:
            q_val = _fallback_text_query(query)
            if q_val:
                params["q"] = q_val
                used_structured = True
    elif media_type == "audiobooks" and (caps.supports_audio_search or caps.supports_book_search):
        if caps.supports_audio_search:
            mode = "audio"
            supported = set(caps.supported_params.get("audio", ["q"]))
        else:
            mode = "book"
            supported = set(caps.supported_params.get("book", ["q"]))
        if query.author and "author" in supported:
            params["author"] = query.author.strip()
            used_structured = True
        if query.title and "title" in supported:
            params["title"] = query.title.strip()
            used_structured = True
        if not used_structured:
            q_val = _fallback_text_query(query)
            if q_val:
                params["q"] = q_val
                used_structured = True
    elif media_type == "books" and caps.supports_book_search:
        supported = set(caps.supported_params.get("book", ["q"]))
        mode = "book"
        if "isbn" in supported and "isbn" in ext:
            params["isbn"] = ext["isbn"]
            used_structured = True
        if query.author and "author" in supported:
            params["author"] = query.author.strip()
            used_structured = True
        if query.title and "title" in supported:
            params["title"] = query.title.strip()
            used_structured = True
        if not used_structured:
            q_val = _fallback_text_query(query)
            if q_val:
                params["q"] = q_val
                used_structured = True

    if not used_structured:
        mode = "search"
        q_val = _fallback_text_query(query)
        if q_val:
            params["q"] = q_val

    params["t"] = mode
    if categories:
        params["cat"] = ",".join(categories)
    effective_limit = min(query.limit, caps.max_limit) if caps.max_limit else query.limit
    params["limit"] = str(max(1, effective_limit))
    if query.offset > 0:
        params["offset"] = str(query.offset)
    return params


class NabBaseConfig(BaseIndexerConfig):
    """Shared declarative configuration for Torznab and Newznab plugins."""

    base_url: AnyHttpUrl = Field(
        title="Indexer URL",
        description="Base URL of the Torznab/Newznab server (e.g., https://prowlarr.local/1).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "https://indexer.example.com"}},
    )
    api_path: str = Field(
        default="/api",
        min_length=1,
        max_length=128,
        title="API Path",
        description="Endpoint path appended to base URL (default: /api).",
        json_schema_extra={"x-ui": {"order": 2, "placeholder": "/api"}},
    )
    api_key: SecretStr = Field(
        title="API Key",
        description="Write-only Torznab/Newznab API key.",
        json_schema_extra={"x-ui": {"order": 3, "secret": True}},
    )
    additional_params: str = Field(
        default="",
        max_length=512,
        title="Additional Query Parameters",
        description="Optional extra URL query parameters (e.g., extended=1).",
        json_schema_extra={"x-ui": {"order": 10, "placeholder": "extended=1"}},
    )


TNabConfig = TypeVar("TNabConfig", bound=NabBaseConfig)


class NabIndexerBase(IndexerPlugin[TNabConfig]):
    """Shared async Torznab/Newznab IndexerPlugin implementation."""

    def _build_api_url(self, config: TNabConfig, params: dict[str, str]) -> str:
        base = str(config.base_url).rstrip("/")
        path = config.api_path.strip()
        if not path.startswith("/"):
            path = f"/{path}"
        endpoint = urljoin(f"{base}/", path.lstrip("/")) if not base.endswith(path) else base
        merged: dict[str, str] = {}
        if config.additional_params.strip():
            extra_qs = config.additional_params.strip().lstrip("?&")
            for k, v in parse_qsl(extra_qs, keep_blank_values=False):
                merged[k] = v
        merged.update(params)
        api_key = config.api_key.get_secret_value().strip()
        if api_key:
            merged["apikey"] = api_key
        return f"{endpoint}?{urlencode(merged)}"

    async def get_capabilities(
        self,
        config: TNabConfig,
        ctx: PluginContext,
    ) -> IndexerCapabilities:
        url = self._build_api_url(config, {"t": "caps"})
        resp = await ctx.http_client.get(url)
        if resp.status_code >= 400:
            raise NabProtocolError(
                resp.status_code,
                f"Indexer returned HTTP {resp.status_code} during capability discovery.",
            )
        return parse_caps_xml(resp.content)

    async def test_connection(
        self,
        config: TNabConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            caps = await self.get_capabilities(config, ctx)
            # Also execute a minimal authenticated probe (?t=search&limit=1) so invalid API keys
            # are caught even on servers that allow unauthenticated ?t=caps.
            probe_url = self._build_api_url(config, {"t": "search", "limit": "1"})
            probe_resp = await ctx.http_client.get(probe_url)
            if probe_resp.status_code >= 400:
                return ConnectionTestResult(
                    ok=False,
                    message=f"Indexer returned HTTP {probe_resp.status_code} validating API key.",
                    details={"status_code": probe_resp.status_code, "protocol": self.protocol},
                )
            raise_for_nab_error(_parse_xml_safe(probe_resp.content))
        except NabQuotaExceededError as exc:
            return ConnectionTestResult(
                ok=False,
                message=str(exc),
                details={
                    "error_code": exc.error_code,
                    "is_quota_error": True,
                    "protocol": self.protocol,
                },
            )
        except NabProtocolError as exc:
            return ConnectionTestResult(
                ok=False,
                message=str(exc),
                details={
                    "error_code": exc.error_code,
                    "is_auth_error": exc.is_auth_error,
                    "protocol": self.protocol,
                },
            )

        modes = [
            mode
            for mode, supported in (
                ("search", caps.supports_search),
                ("movie", caps.supports_movie_search),
                ("tv", caps.supports_tv_search),
                ("music", caps.supports_music_search),
                ("book", caps.supports_book_search),
                ("audio", caps.supports_audio_search),
            )
            if supported
        ]
        return ConnectionTestResult(
            ok=True,
            message=(
                f"Connected ({self.protocol}); discovered {len(caps.categories)} categories "
                f"and search modes: {', '.join(modes) or 'search'}."
            ),
            details={
                "protocol": self.protocol,
                "category_count": len(caps.categories),
                "search_modes": modes,
                "default_limit": caps.default_limit,
                "max_limit": caps.max_limit,
            },
        )

    async def search(
        self,
        config: TNabConfig,
        ctx: PluginContext,
        query: SearchQuery,
        *,
        capabilities: IndexerCapabilities | None = None,
    ) -> list[ReleaseCandidate]:
        media_type: MediaType = query.media_type or "movies"
        categories = list(query.categories) or config.categories_for_media_type(media_type)
        params = select_nab_query_params(
            media_type=media_type,
            query=query,
            categories=categories,
            capabilities=capabilities,
        )
        url = self._build_api_url(config, params)
        resp = await ctx.http_client.get(url)
        if resp.status_code >= 400:
            raise NabProtocolError(
                resp.status_code,
                f"Indexer returned HTTP {resp.status_code} during search.",
            )
        return parse_feed_xml(
            resp.content,
            protocol=self.protocol,
            indexer_id=ctx.instance_id,
        )

    async def fetch_rss(
        self,
        config: TNabConfig,
        ctx: PluginContext,
        query: RssQuery,
    ) -> list[ReleaseCandidate]:
        categories = list(query.categories) or config.categories_for_media_type(query.media_type)
        params: dict[str, str] = {
            "t": "search",
            "extended": "1",
            "limit": str(max(1, query.limit)),
        }
        if categories:
            params["cat"] = ",".join(categories)
        if query.offset > 0:
            params["offset"] = str(query.offset)
        url = self._build_api_url(config, params)
        resp = await ctx.http_client.get(url)
        if resp.status_code >= 400:
            raise NabProtocolError(
                resp.status_code,
                f"Indexer returned HTTP {resp.status_code} during RSS sync.",
            )
        return parse_feed_xml(
            resp.content,
            protocol=self.protocol,
            indexer_id=ctx.instance_id,
        )

    async def fetch_release_payload(
        self,
        config: TNabConfig,
        ctx: PluginContext,
        candidate: ReleaseCandidate,
        *,
        max_descriptor_bytes: int = 10_485_760,
    ) -> ReleasePayload:
        # Built-in Torznab/Newznab always fetch & validate locally so indexer API keys never leak
        return await fetch_and_validate_descriptor(
            http_client=ctx.http_client,
            candidate=candidate,
            max_descriptor_bytes=max_descriptor_bytes,
        )
