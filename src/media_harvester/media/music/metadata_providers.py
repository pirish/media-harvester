"""Built-in Zero-Key MusicBrainz & Cover Art Archive Metadata Provider (`FR-002`, `SC-003`).

Exposed strictly via `MusicMediaModule.get_builtin_plugins()` when `music` is enabled
(Constitution Principle III & V). Supports:
- Zero API key required out of the box
- Configurable custom MusicBrainz mirror URL and Cover Art Archive URL
- Strictly enforced configurable rate limit (default 1.0 req/sec)
- Artist search, Release Group (Album) search, Artist discography + paginated release groups,
  Release Group releases with per-disc tracklists & per-track artist credits
- Cover Art Archive artwork bytes fetched strictly for internal app-data caching
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import date
from typing import Any, ClassVar, Literal

import httpx
from pydantic import Field, field_validator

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

CANONICAL_VARIOUS_ARTISTS_MBID = "89ad4ac3-39f7-470e-963a-56509c546377"
DEFAULT_MUSICBRAINZ_BASE_URL = "https://musicbrainz.org/ws/2"
DEFAULT_COVER_ART_BASE_URL = "https://coverartarchive.org"
DEFAULT_USER_AGENT = "MediaHarvester/0.1.0 (+https://github.com/media-harvester/media-harvester)"

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?")


class _AsyncRateLimiter:
    """Per-host monotonic async rate limiter enforcing >= 1/rps spacing between requests."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._last_request_at: float | None = None

    async def wait(self, rate_limit_per_second: float) -> None:
        if rate_limit_per_second <= 0:
            return
        min_interval = 1.0 / rate_limit_per_second
        async with self._lock:
            now = time.monotonic()
            if self._last_request_at is not None:
                elapsed = now - self._last_request_at
                if elapsed < min_interval:
                    await asyncio.sleep(min_interval - elapsed)
            self._last_request_at = time.monotonic()


class MusicBrainzConfig(PluginConfigSchema):
    """Declarative configuration schema for the zero-key MusicBrainz provider."""

    base_url: str = Field(
        default=DEFAULT_MUSICBRAINZ_BASE_URL,
        title="MusicBrainz API Base URL",
        description=(
            "MusicBrainz WS/2 endpoint. Change this to point at a local or private "
            "MusicBrainz mirror (e.g., http://musicbrainz-mirror:5000/ws/2)."
        ),
        json_schema_extra={"x-ui": {"order": 10}},
    )
    cover_art_base_url: str = Field(
        default=DEFAULT_COVER_ART_BASE_URL,
        title="Cover Art Archive Base URL",
        description="Base URL for fetching cover artwork cached strictly inside app data storage.",
        json_schema_extra={"x-ui": {"order": 20}},
    )
    rate_limit_per_second: float = Field(
        default=1.0,
        gt=0.0,
        le=100.0,
        title="Rate Limit (requests/sec)",
        description="Public MusicBrainz API requires <= 1.0 req/sec; raise for private mirrors.",
        json_schema_extra={"x-ui": {"order": 30}},
    )
    user_agent: str = Field(
        default=DEFAULT_USER_AGENT,
        min_length=5,
        max_length=256,
        title="User-Agent Header",
        description="Descriptive application User-Agent required by MusicBrainz API etiquette.",
        json_schema_extra={"x-ui": {"order": 40}},
    )
    timeout_seconds: float = Field(
        default=15.0,
        ge=1.0,
        le=60.0,
        title="Request Timeout (seconds)",
        json_schema_extra={"x-ui": {"order": 50}},
    )
    fetch_cover_art: bool = Field(
        default=True,
        title="Cache Cover Art Internally",
        description=(
            "Fetch Cover Art Archive artwork into Media Harvester's internal cache "
            "(never writes cover files into user Music folders)."
        ),
        json_schema_extra={"x-ui": {"order": 60}},
    )

    @field_validator("base_url", "cover_art_base_url")
    @classmethod
    def _validate_http_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return cleaned


def _parse_partial_date(raw: Any) -> tuple[date | None, int | None]:
    if not raw:
        return (None, None)
    text = str(raw).strip()
    m = _ISO_DATE_RE.match(text)
    if not m:
        return (None, None)
    year = int(m.group(1))
    month = int(m.group(2)) if m.group(2) else 1
    day = int(m.group(3)) if m.group(3) else 1
    try:
        parsed = date(
            year, max(1, min(12, month)), max(1, min(28 if month == 2 and day > 28 else 31, day))
        )
    except ValueError:
        try:
            parsed = date(year, max(1, min(12, month)), 1)
        except ValueError:
            parsed = date(year, 1, 1)
    return (parsed, year)


def _format_artist_credit(credits_raw: Any) -> tuple[str, str | None]:
    if not isinstance(credits_raw, list) or not credits_raw:
        return ("", None)
    parts: list[str] = []
    first_mbid: str | None = None
    for entry in credits_raw:
        if not isinstance(entry, dict):
            continue
        raw_artist = entry.get("artist")
        artist_obj: dict[str, Any] = raw_artist if isinstance(raw_artist, dict) else {}
        if first_mbid is None and artist_obj.get("id"):
            first_mbid = str(artist_obj["id"])
        name = str(entry.get("name") or artist_obj.get("name") or "")
        joinphrase = str(entry.get("joinphrase") or "")
        parts.append(f"{name}{joinphrase}")
    return ("".join(parts).strip(), first_mbid)


def _extract_genres(obj: dict[str, Any]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for field in ("genres", "tags"):
        items = obj.get(field)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and item.get("name"):
                name = str(item["name"]).strip()
                key = name.lower()
                if name and key not in seen:
                    seen.add(key)
                    names.append(name)
    return names[:12]


def _normalize_release_group(rg: dict[str, Any], cover_base: str) -> dict[str, Any]:
    mbid = str(rg.get("id") or "").strip()
    title = str(rg.get("title") or "Untitled Album").strip()
    primary_type = str(rg.get("primary-type") or "Album").strip() or "Album"
    sec_raw = rg.get("secondary-types")
    secondary_types = [str(s).strip() for s in sec_raw] if isinstance(sec_raw, list) else []
    rel_date, rel_year = _parse_partial_date(rg.get("first-release-date"))
    artist_name, artist_mbid = _format_artist_credit(rg.get("artist-credit"))
    return {
        "musicbrainz_release_group_id": mbid,
        "title": title,
        "sort_title": title,
        "disambiguation": str(rg.get("disambiguation") or "").strip(),
        "primary_type": primary_type,
        "secondary_types": secondary_types,
        "release_date": rel_date.isoformat() if rel_date else None,
        "release_year": rel_year,
        "genres": _extract_genres(rg),
        "artist_name": artist_name,
        "artist_mbid": artist_mbid,
        "cover_art_url": f"{cover_base}/release-group/{mbid}/front-500" if mbid else None,
    }


def _normalize_release(rel: dict[str, Any]) -> dict[str, Any]:
    rel_mbid = str(rel.get("id") or "").strip()
    rel_title = str(rel.get("title") or "Untitled Release").strip()
    rel_date, _ = _parse_partial_date(rel.get("date"))
    media_raw = rel.get("media")
    media_list = media_raw if isinstance(media_raw, list) else []
    medium_count = max(1, len(media_list))
    formats: list[str] = []
    tracks: list[dict[str, Any]] = []

    for m_idx, medium in enumerate(media_list, start=1):
        if not isinstance(medium, dict):
            continue
        med_num = int(medium.get("position") or m_idx)
        med_fmt = str(medium.get("format") or "Digital Media").strip() or "Digital Media"
        med_title = str(medium.get("title") or "").strip()
        if med_fmt not in formats:
            formats.append(med_fmt)
        track_list = medium.get("tracks")
        if not isinstance(track_list, list):
            continue
        for t_idx, trk in enumerate(track_list, start=1):
            if not isinstance(trk, dict):
                continue
            pos = int(trk.get("position") or t_idx)
            raw_rec = trk.get("recording")
            rec: dict[str, Any] = raw_rec if isinstance(raw_rec, dict) else {}
            t_title = str(trk.get("title") or rec.get("title") or f"Track {pos}").strip()
            length_raw = trk.get("length") or rec.get("length") or 0
            try:
                duration_ms = max(0, int(length_raw))
            except (TypeError, ValueError):
                duration_ms = 0
            t_artist, _ = _format_artist_credit(
                trk.get("artist-credit") or rec.get("artist-credit")
            )
            tracks.append(
                {
                    "musicbrainz_track_id": str(trk.get("id") or "").strip() or None,
                    "musicbrainz_recording_id": str(rec.get("id") or "").strip() or None,
                    "medium_number": med_num,
                    "medium_format": med_fmt,
                    "medium_title": med_title,
                    "track_number": pos,
                    "title": t_title,
                    "track_artist": t_artist,
                    "duration_ms": duration_ms,
                }
            )

    label_name = ""
    catalog_num = ""
    label_info = rel.get("label-info")
    if isinstance(label_info, list) and label_info:
        first_li = label_info[0]
        if isinstance(first_li, dict):
            catalog_num = str(first_li.get("catalog-number") or "").strip()
            lbl = first_li.get("label")
            if isinstance(lbl, dict):
                label_name = str(lbl.get("name") or "").strip()

    return {
        "musicbrainz_release_id": rel_mbid,
        "title": rel_title,
        "status": str(rel.get("status") or "Official").strip() or "Official",
        "country": str(rel.get("country") or "").strip(),
        "media_format": " + ".join(formats) if formats else "Digital Media",
        "label": label_name,
        "catalog_number": catalog_num,
        "release_date": rel_date.isoformat() if rel_date else None,
        "medium_count": medium_count,
        "track_count": len(tracks),
        "tracks": tracks,
    }


class MusicBrainzMetadataProviderPlugin(MetadataProviderPlugin[MusicBrainzConfig]):
    """Zero-key built-in MusicBrainz WS/2 + Cover Art Archive metadata provider."""

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="musicbrainz",
        name="MusicBrainz",
        version="1.0.0",
        category="metadata",
        supported_media_types=("music",),
        description=(
            "Zero-key MusicBrainz WS/2 metadata provider with Cover Art Archive internal "
            "caching, polite configurable rate limiting, and custom mirror URL support."
        ),
        api_version=PLUGIN_API_VERSION,
        author="Media Harvester",
    )
    config_schema: ClassVar[type[MusicBrainzConfig]] = MusicBrainzConfig

    def __init__(self) -> None:
        self._limiters: dict[str, _AsyncRateLimiter] = {}

    def _limiter_for(self, base_url: str) -> _AsyncRateLimiter:
        key = base_url.strip().rstrip("/").lower()
        limiter = self._limiters.get(key)
        if limiter is None:
            limiter = _AsyncRateLimiter()
            self._limiters[key] = limiter
        return limiter

    async def _get_json(
        self,
        config: MusicBrainzConfig,
        ctx: PluginContext,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        await self._limiter_for(config.base_url).wait(config.rate_limit_per_second)
        url = f"{config.base_url.rstrip('/')}/{path.lstrip('/')}"
        query_params: dict[str, Any] = {"fmt": "json"}
        if params:
            query_params.update(params)
        headers = {
            "User-Agent": config.user_agent,
            "Accept": "application/json",
        }
        client = ctx.http_client
        if client is None:
            async with httpx.AsyncClient(timeout=config.timeout_seconds) as temp_client:
                response = await temp_client.get(url, params=query_params, headers=headers)
        else:
            response = await client.get(
                url,
                params=query_params,
                headers=headers,
                timeout=config.timeout_seconds,
            )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError(f"Unexpected non-object MusicBrainz response for {path}")
        return payload

    async def test_connection(
        self,
        config: MusicBrainzConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            data = await self._get_json(
                config,
                ctx,
                f"artist/{CANONICAL_VARIOUS_ARTISTS_MBID}",
            )
            artist_name = str(data.get("name") or "Various Artists")
            return ConnectionTestResult(
                ok=True,
                message=f"Connected to MusicBrainz ({config.base_url}) — verified '{artist_name}'",
                details={
                    "base_url": config.base_url,
                    "rate_limit_per_second": config.rate_limit_per_second,
                },
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"MusicBrainz connection failed ({config.base_url}): {exc}",
            )

    async def search(
        self,
        config: MusicBrainzConfig,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
        *,
        entity: Literal["artist", "album"] = "artist",
    ) -> list[MetadataSearchResult]:
        if media_type != "music":
            return []
        cleaned = query.strip()
        if not cleaned:
            return []

        effective_entity = entity
        if cleaned.lower().startswith("album:"):
            effective_entity = "album"
            cleaned = cleaned[6:].strip()
        elif cleaned.lower().startswith("artist:"):
            effective_entity = "artist"
            cleaned = cleaned[7:].strip()

        if not cleaned:
            return []

        if effective_entity == "album":
            return await self.search_albums(config, ctx, cleaned)

        # Direct MBID lookup
        if _UUID_RE.match(cleaned):
            try:
                art = await self._get_json(config, ctx, f"artist/{cleaned}", {"inc": "tags+genres"})
                return [self._artist_to_search_result(art, score=100)]
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    return []
                raise

        payload = await self._get_json(
            config,
            ctx,
            "artist",
            {"query": cleaned, "limit": 25},
        )
        artists = payload.get("artists")
        if not isinstance(artists, list):
            return []
        return [
            self._artist_to_search_result(item, score=int(item.get("score") or 0))
            for item in artists
            if isinstance(item, dict) and item.get("id")
        ]

    async def search_albums(
        self,
        config: MusicBrainzConfig,
        ctx: PluginContext,
        query: str,
    ) -> list[MetadataSearchResult]:
        cleaned = query.strip()
        if not cleaned:
            return []

        if _UUID_RE.match(cleaned):
            try:
                rg = await self._get_json(
                    config,
                    ctx,
                    f"release-group/{cleaned}",
                    {"inc": "artist-credits+tags+genres"},
                )
                return [self._rg_to_search_result(rg, config.cover_art_base_url, score=100)]
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    return []
                raise

        payload = await self._get_json(
            config,
            ctx,
            "release-group",
            {"query": cleaned, "limit": 25},
        )
        rgs = payload.get("release-groups")
        if not isinstance(rgs, list):
            return []
        return [
            self._rg_to_search_result(
                item, config.cover_art_base_url, score=int(item.get("score") or 0)
            )
            for item in rgs
            if isinstance(item, dict) and item.get("id")
        ]

    async def get_by_id(
        self,
        config: MusicBrainzConfig,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None:
        if media_type != "music":
            return None
        cleaned = external_id.strip()
        if not cleaned:
            return None

        if cleaned.startswith("release-group:"):
            rg_mbid = cleaned.split(":", 1)[1].strip()
            return await self.get_release_group_details(config, ctx, rg_mbid)

        try:
            art = await self._get_json(
                config,
                ctx,
                f"artist/{cleaned}",
                {"inc": "release-groups+tags+genres"},
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise

        raw_rgs = art.get("release-groups")
        release_groups = (
            [
                _normalize_release_group(rg, config.cover_art_base_url)
                for rg in raw_rgs
                if isinstance(rg, dict)
            ]
            if isinstance(raw_rgs, list)
            else []
        )

        # Paginate additional release groups if artist has > 100
        rg_count = int(art.get("release-group-count") or len(release_groups))
        if rg_count > len(release_groups) and len(release_groups) > 0:
            offset = len(release_groups)
            while offset < rg_count and offset < 500:
                page = await self._get_json(
                    config,
                    ctx,
                    "release-group",
                    {"artist": cleaned, "limit": 100, "offset": offset},
                )
                page_rgs = page.get("release-groups")
                if not isinstance(page_rgs, list) or not page_rgs:
                    break
                for rg in page_rgs:
                    if isinstance(rg, dict):
                        release_groups.append(
                            _normalize_release_group(rg, config.cover_art_base_url)
                        )
                offset += len(page_rgs)

        raw_ls = art.get("life-span")
        life_span: dict[str, Any] = raw_ls if isinstance(raw_ls, dict) else {}
        ended = bool(life_span.get("ended"))
        mbid = str(art.get("id") or cleaned)
        name = str(art.get("name") or "Unknown Artist").strip()
        return {
            "musicbrainz_artist_id": mbid,
            "name": name,
            "sort_name": str(art.get("sort-name") or name).strip(),
            "disambiguation": str(art.get("disambiguation") or "").strip(),
            "artist_type": str(art.get("type") or "").strip(),
            "status": "ended" if ended else "continuing",
            "overview": str(art.get("disambiguation") or "").strip(),
            "genres": _extract_genres(art),
            "is_various_artists": mbid.lower() == CANONICAL_VARIOUS_ARTISTS_MBID,
            "release_groups": release_groups,
        }

    async def get_release_group_details(
        self,
        config: MusicBrainzConfig,
        ctx: PluginContext,
        release_group_mbid: str,
    ) -> dict[str, Any] | None:
        try:
            rg = await self._get_json(
                config,
                ctx,
                f"release-group/{release_group_mbid}",
                {"inc": "artist-credits+tags+genres"},
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise

        normalized = _normalize_release_group(rg, config.cover_art_base_url)
        releases_payload = await self._get_json(
            config,
            ctx,
            "release",
            {
                "release-group": release_group_mbid,
                "inc": "media+recordings+artist-credits+labels",
                "limit": 100,
            },
        )
        raw_releases = releases_payload.get("releases")
        releases = (
            [_normalize_release(r) for r in raw_releases if isinstance(r, dict)]
            if isinstance(raw_releases, list)
            else []
        )
        normalized["releases"] = releases
        return normalized

    async def fetch_cover_art(
        self,
        config: MusicBrainzConfig,
        ctx: PluginContext,
        release_group_mbid: str,
    ) -> tuple[bytes, str] | None:
        if not config.fetch_cover_art or not release_group_mbid:
            return None
        url = (
            f"{config.cover_art_base_url.rstrip('/')}/release-group/{release_group_mbid}/front-500"
        )
        headers = {"User-Agent": config.user_agent}
        try:
            client = ctx.http_client
            if client is None:
                async with httpx.AsyncClient(
                    timeout=config.timeout_seconds, follow_redirects=True
                ) as temp_client:
                    resp = await temp_client.get(url, headers=headers)
            else:
                resp = await client.get(
                    url,
                    headers=headers,
                    timeout=config.timeout_seconds,
                    follow_redirects=True,
                )
            if resp.status_code == 404 or resp.status_code >= 400 or not resp.content:
                return None
            ctype = resp.headers.get("content-type", "image/jpeg").lower()
            ext = ".png" if "png" in ctype else (".webp" if "webp" in ctype else ".jpg")
            return (resp.content, ext)
        except Exception:
            return None

    def _artist_to_search_result(
        self, art: dict[str, Any], *, score: int = 0
    ) -> MetadataSearchResult:
        mbid = str(art.get("id") or "")
        name = str(art.get("name") or "Unknown Artist").strip()
        disambig = str(art.get("disambiguation") or "").strip()
        raw_ls = art.get("life-span")
        life_span: dict[str, Any] = raw_ls if isinstance(raw_ls, dict) else {}
        _, begin_year = _parse_partial_date(life_span.get("begin"))
        return MetadataSearchResult(
            external_id=mbid,
            title=name,
            year=begin_year,
            media_type="music",
            overview=disambig,
            extra={
                "entity": "artist",
                "sort_name": str(art.get("sort-name") or name).strip(),
                "disambiguation": disambig,
                "artist_type": str(art.get("type") or "").strip(),
                "genres": _extract_genres(art),
                "score": score,
            },
        )

    def _rg_to_search_result(
        self, rg: dict[str, Any], cover_base: str, *, score: int = 0
    ) -> MetadataSearchResult:
        norm = _normalize_release_group(rg, cover_base)
        return MetadataSearchResult(
            external_id=str(norm["musicbrainz_release_group_id"]),
            title=str(norm["title"]),
            year=norm["release_year"],
            media_type="music",
            overview=str(norm["disambiguation"]),
            extra={
                "entity": "album",
                "sort_name": norm["sort_title"],
                "disambiguation": norm["disambiguation"],
                "artist_name": norm["artist_name"],
                "artist_mbid": norm["artist_mbid"],
                "primary_type": norm["primary_type"],
                "secondary_types": norm["secondary_types"],
                "genres": norm["genres"],
                "cover_art_url": norm["cover_art_url"],
                "score": score,
            },
        )
