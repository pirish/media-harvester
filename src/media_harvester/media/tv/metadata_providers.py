"""Built-in Pluggable TV Metadata Provider Plugins (`FR-002`, Clarification Q1).

Provides two built-in `MetadataProviderPlugin` implementations exposed strictly via
`TvMediaModule.get_builtin_plugins()` when `tv` is enabled (Constitution Principle III):
1. `TmdbTvMetadataProviderPlugin` (`builtin.metadata.tmdb_tv`)
2. `TvdbV4MetadataProviderPlugin` (`builtin.metadata.tvdb_v4`)

Both declare write-only `SecretStr` credentials, normalize series/seasons/episodes into a
shared canonical dictionary structure (with UTC air dates, cross-IDs `tvdb_id`/`tmdb_id`/`imdb_id`,
and sequential `absolute_episode_number` values), and execute under `PluginExecutionGuard`.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, datetime
from typing import Any, ClassVar

import httpx
from pydantic import Field, SecretStr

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
from media_harvester.media.tv.schemas import SeriesStatus

_TMDB_IMG_BASE = "https://image.tmdb.org/t/p/w500"
_TMDB_FANART_BASE = "https://image.tmdb.org/t/p/w1280"
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2}|21\d{2})\b")


def _parse_air_date_utc(raw: Any) -> datetime | None:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        normalized = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except ValueError:
        pass
    m = _ISO_DATE_RE.match(text)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=UTC)
        except ValueError:
            return None
    return None


def _parse_year(raw: Any) -> int | None:
    if isinstance(raw, int) and 1900 <= raw <= 2199:
        return raw
    if not raw:
        return None
    m = _YEAR_RE.search(str(raw))
    return int(m.group(1)) if m else None


def _normalize_status(raw: Any) -> SeriesStatus:
    val = str(raw or "").strip().lower()
    if val in {"ended", "canceled", "cancelled"}:
        return "ended"
    if val in {"upcoming", "planned", "in production", "pilot"}:
        return "upcoming"
    return "continuing"


def _int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    return None


def _tmdb_image_url(path: Any, *, fanart: bool = False) -> str | None:
    if not path:
        return None
    text = str(path).strip()
    if not text:
        return None
    if text.startswith("http://") or text.startswith("https://"):
        return text
    base = _TMDB_FANART_BASE if fanart else _TMDB_IMG_BASE
    return f"{base}{text if text.startswith('/') else '/' + text}"


def _tvdb_image_url(path: Any) -> str | None:
    if not path:
        return None
    text = str(path).strip()
    if not text:
        return None
    if text.startswith("http://") or text.startswith("https://"):
        return text
    return f"https://artworks.thetvdb.com{text if text.startswith('/') else '/' + text}"


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    request_timeout: float = 12.0,
) -> httpx.Response:
    """Perform an HTTP GET with single-retry backoff on HTTP 429 rate limits."""
    resp = await client.get(url, headers=headers, params=params, timeout=request_timeout)
    if resp.status_code == 429:
        retry_after_raw = resp.headers.get("Retry-After", "0.2")
        try:
            wait_s = min(float(retry_after_raw), 2.0)
        except ValueError:
            wait_s = 0.2
        await asyncio.sleep(max(wait_s, 0.05))
        resp = await client.get(url, headers=headers, params=params, timeout=request_timeout)
    return resp


class TmdbTvConfig(PluginConfigSchema):
    """Declarative config schema for the built-in TMDB TV Metadata Provider."""

    api_key: SecretStr | None = Field(
        default=None,
        description="TMDB v3 API Key (write-only masked)",
        json_schema_extra={"x-ui": {"secret": True, "order": 10}},
    )
    read_access_token: SecretStr | None = Field(
        default=None,
        description="Optional TMDB v4 Bearer Read Access Token (preferred if set)",
        json_schema_extra={"x-ui": {"secret": True, "order": 20}},
    )
    base_url: str = Field(
        default="https://api.themoviedb.org/3",
        description="TMDB API base URL",
        json_schema_extra={"x-ui": {"order": 30}},
    )
    language: str = Field(
        default="en-US",
        description="Preferred metadata language (BCP-47)",
        json_schema_extra={"x-ui": {"order": 40}},
    )
    cache_ttl_hours: int = Field(
        default=24,
        ge=1,
        le=720,
        description="Local metadata cache TTL in hours",
        json_schema_extra={"x-ui": {"order": 50}},
    )


class TmdbTvMetadataProviderPlugin(MetadataProviderPlugin[TmdbTvConfig]):
    """Built-in TMDB TV Metadata Provider (`builtin.metadata.tmdb_tv`)."""

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="builtin.metadata.tmdb_tv",
        name="TMDB TV (TV Series)",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="metadata",
        author="Media Harvester",
        description=(
            "The Movie Database (TMDB) TV provider supporting series search, "
            "external TVDB/IMDB ID cross-references, seasons, episodes, and artwork."
        ),
        capabilities={
            "media_types": ["tv"],
            "supports_tvdb_id": True,
            "supports_tmdb_id": True,
            "supports_imdb_id": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = TmdbTvConfig

    @staticmethod
    def _auth(config: TmdbTvConfig) -> tuple[dict[str, str], dict[str, Any]]:
        headers: dict[str, str] = {"Accept": "application/json"}
        params: dict[str, Any] = {"language": config.language}
        token = (
            config.read_access_token.get_secret_value().strip() if config.read_access_token else ""
        )
        key = config.api_key.get_secret_value().strip() if config.api_key else ""
        if token:
            headers["Authorization"] = f"Bearer {token}"
        elif key:
            params["api_key"] = key
        else:
            raise ValueError("TMDB TV requires either api_key or read_access_token")
        return headers, params

    async def test_connection(
        self,
        config: TmdbTvConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            headers, params = self._auth(config)
        except ValueError as exc:
            return ConnectionTestResult(ok=False, message=str(exc), details={"provider": "tmdb_tv"})
        base = config.base_url.rstrip("/")
        try:
            resp = await _get_with_retry(
                ctx.http_client,
                f"{base}/configuration",
                headers=headers,
                params=params,
                request_timeout=8.0,
            )
            if resp.status_code == 200:
                return ConnectionTestResult(
                    ok=True,
                    message="Connected to TMDB TV API",
                    details={"provider": "tmdb_tv", "language": config.language},
                )
            return ConnectionTestResult(
                ok=False,
                message=f"TMDB TV returned HTTP {resp.status_code}",
                details={"provider": "tmdb_tv", "status_code": resp.status_code},
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"TMDB TV connection failed: {exc}",
                details={"provider": "tmdb_tv"},
            )

    async def search(
        self,
        config: TmdbTvConfig,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
        year: int | None = None,
    ) -> list[MetadataSearchResult]:
        _ = media_type
        headers, params = self._auth(config)
        base = config.base_url.rstrip("/")
        q = query.strip()

        # Direct ID lookup support: `tmdb:1399`, `tvdb:121361`, or `tt0944947`
        lower_q = q.lower()
        if lower_q.startswith("tmdb:") and lower_q[5:].strip().isdigit():
            detail = await self.get_by_id(
                config, ctx, external_id=lower_q[5:].strip(), media_type="tv"
            )
            if detail:
                return [self._detail_to_search_result(detail)]
            return []
        if lower_q.startswith("tvdb:") and lower_q[5:].strip().isdigit():
            find_params = {**params, "external_source": "tvdb_id"}
            resp = await _get_with_retry(
                ctx.http_client,
                f"{base}/find/{lower_q[5:].strip()}",
                headers=headers,
                params=find_params,
            )
            resp.raise_for_status()
            rows = resp.json().get("tv_results") or []
            return [self._row_to_search_result(r) for r in rows if isinstance(r, dict)]
        if lower_q.startswith("tt") and lower_q[2:].isdigit():
            find_params = {**params, "external_source": "imdb_id"}
            resp = await _get_with_retry(
                ctx.http_client,
                f"{base}/find/{q}",
                headers=headers,
                params=find_params,
            )
            resp.raise_for_status()
            rows = resp.json().get("tv_results") or []
            return [self._row_to_search_result(r) for r in rows if isinstance(r, dict)]

        search_params: dict[str, Any] = {**params, "query": q}
        if year is not None:
            search_params["first_air_date_year"] = year
        resp = await _get_with_retry(
            ctx.http_client,
            f"{base}/search/tv",
            headers=headers,
            params=search_params,
        )
        resp.raise_for_status()
        payload = resp.json()
        results: list[MetadataSearchResult] = []
        for row in payload.get("results") or []:
            if not isinstance(row, dict):
                continue
            results.append(self._row_to_search_result(row))
        return results

    @staticmethod
    def _row_to_search_result(row: dict[str, Any]) -> MetadataSearchResult:
        tmdb_id = _int_or_none(row.get("id"))
        title = str(row.get("name") or row.get("original_name") or "Unknown Series").strip()
        yr = _parse_year(row.get("first_air_date"))
        poster = _tmdb_image_url(row.get("poster_path"))
        fanart = _tmdb_image_url(row.get("backdrop_path"), fanart=True)
        return MetadataSearchResult(
            external_id=str(tmdb_id or title),
            media_type="tv",
            title=title,
            year=yr,
            overview=str(row.get("overview") or "").strip(),
            extra={
                "provider": "tmdb_tv",
                "tmdb_id": tmdb_id,
                "tvdb_id": _int_or_none(row.get("tvdb_id")),
                "imdb_id": row.get("imdb_id"),
                "title": title,
                "year": yr,
                "status": _normalize_status(row.get("status")),
                "network": str(row.get("network") or ""),
                "season_count": _int_or_none(row.get("number_of_seasons")) or 0,
                "poster_url": poster,
                "banner_url": fanart,
                "fanart_url": fanart,
            },
        )

    @staticmethod
    def _detail_to_search_result(detail: dict[str, Any]) -> MetadataSearchResult:
        tmdb_id = detail.get("tmdb_id")
        return MetadataSearchResult(
            external_id=str(tmdb_id or detail.get("title") or ""),
            media_type="tv",
            title=str(detail.get("title") or "Unknown Series"),
            year=_int_or_none(detail.get("year")),
            overview=str(detail.get("overview") or ""),
            extra=detail,
        )

    async def get_by_id(
        self,
        config: TmdbTvConfig,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None:
        _ = media_type
        headers, params = self._auth(config)
        base = config.base_url.rstrip("/")
        raw_id = external_id.strip()

        tmdb_id: int | None = None
        if raw_id.lower().startswith("tmdb:"):
            tmdb_id = _int_or_none(raw_id[5:])
        elif raw_id.lower().startswith("tvdb:"):
            find_resp = await _get_with_retry(
                ctx.http_client,
                f"{base}/find/{raw_id[5:].strip()}",
                headers=headers,
                params={**params, "external_source": "tvdb_id"},
            )
            if find_resp.status_code == 200:
                tv_hits = find_resp.json().get("tv_results") or []
                if tv_hits and isinstance(tv_hits[0], dict):
                    tmdb_id = _int_or_none(tv_hits[0].get("id"))
        elif raw_id.lower().startswith("tt"):
            find_resp = await _get_with_retry(
                ctx.http_client,
                f"{base}/find/{raw_id}",
                headers=headers,
                params={**params, "external_source": "imdb_id"},
            )
            if find_resp.status_code == 200:
                tv_hits = find_resp.json().get("tv_results") or []
                if tv_hits and isinstance(tv_hits[0], dict):
                    tmdb_id = _int_or_none(tv_hits[0].get("id"))
        else:
            tmdb_id = _int_or_none(raw_id)

        if tmdb_id is None:
            return None

        detail_resp = await _get_with_retry(
            ctx.http_client,
            f"{base}/tv/{tmdb_id}",
            headers=headers,
            params={**params, "append_to_response": "external_ids,alternative_titles"},
        )
        if detail_resp.status_code == 404:
            return None
        detail_resp.raise_for_status()
        data = detail_resp.json()

        ext_ids = data.get("external_ids") if isinstance(data.get("external_ids"), dict) else {}
        tvdb_id = _int_or_none(ext_ids.get("tvdb_id"))
        imdb_id = str(ext_ids.get("imdb_id") or "").strip() or None

        runtimes = data.get("episode_run_time") or []
        runtime_minutes = (
            _int_or_none(runtimes[0])
            if isinstance(runtimes, list) and runtimes
            else _int_or_none(data.get("runtime"))
        )
        networks = data.get("networks") or []
        network = (
            str(networks[0].get("name") or "").strip()
            if isinstance(networks, list) and networks and isinstance(networks[0], dict)
            else ""
        )
        genres = [
            str(g.get("name") or "").strip()
            for g in (data.get("genres") or [])
            if isinstance(g, dict) and str(g.get("name") or "").strip()
        ]
        alt_titles_block = data.get("alternative_titles") or {}
        alt_titles_raw = (
            alt_titles_block.get("results") if isinstance(alt_titles_block, dict) else []
        )
        alternate_titles = [
            str(item.get("title") or "").strip()
            for item in (alt_titles_raw or [])
            if isinstance(item, dict) and str(item.get("title") or "").strip()
        ]
        orig_name = str(data.get("original_name") or "").strip()
        title = str(data.get("name") or orig_name or f"Series {tmdb_id}").strip()
        if orig_name and orig_name != title and orig_name not in alternate_titles:
            alternate_titles.append(orig_name)

        raw_seasons = [
            s
            for s in (data.get("seasons") or [])
            if isinstance(s, dict) and s.get("season_number") is not None
        ]
        raw_seasons.sort(key=lambda s: int(s.get("season_number", 0)))

        seasons_out: list[dict[str, Any]] = []
        abs_counter = 0
        for s_summary in raw_seasons:
            s_num = int(s_summary["season_number"])
            season_resp = await _get_with_retry(
                ctx.http_client,
                f"{base}/tv/{tmdb_id}/season/{s_num}",
                headers=headers,
                params=params,
            )
            episodes_raw: list[dict[str, Any]] = []
            if season_resp.status_code == 200:
                s_json = season_resp.json()
                episodes_raw = [e for e in (s_json.get("episodes") or []) if isinstance(e, dict)]
            episodes_raw.sort(key=lambda e: int(e.get("episode_number", 0)))

            episodes_out: list[dict[str, Any]] = []
            for ep in episodes_raw:
                ep_num = int(ep.get("episode_number", 0))
                if ep_num <= 0:
                    continue
                abs_num = _int_or_none(ep.get("absolute_number"))
                if abs_num is None and s_num > 0:
                    abs_counter += 1
                    abs_num = abs_counter
                air_dt = _parse_air_date_utc(ep.get("air_date"))
                episodes_out.append(
                    {
                        "season_number": s_num,
                        "episode_number": ep_num,
                        "absolute_episode_number": abs_num,
                        "title": str(ep.get("name") or "TBA").strip() or "TBA",
                        "overview": str(ep.get("overview") or "").strip(),
                        "air_date_utc": air_dt.isoformat() if air_dt else None,
                        "runtime_minutes": _int_or_none(ep.get("runtime")) or runtime_minutes,
                    }
                )

            seasons_out.append(
                {
                    "season_number": s_num,
                    "title": str(s_summary.get("name") or f"Season {s_num}").strip(),
                    "overview": str(s_summary.get("overview") or "").strip(),
                    "poster_url": _tmdb_image_url(s_summary.get("poster_path")),
                    "episodes": episodes_out,
                }
            )

        poster_url = _tmdb_image_url(data.get("poster_path"))
        fanart_url = _tmdb_image_url(data.get("backdrop_path"), fanart=True)
        return {
            "provider": "tmdb_tv",
            "tvdb_id": tvdb_id,
            "tmdb_id": tmdb_id,
            "imdb_id": imdb_id,
            "title": title,
            "alternate_titles": alternate_titles,
            "year": _parse_year(data.get("first_air_date")),
            "status": _normalize_status(data.get("status")),
            "network": network,
            "runtime_minutes": runtime_minutes,
            "overview": str(data.get("overview") or "").strip(),
            "genres": genres,
            "poster_url": poster_url,
            "banner_url": fanart_url,
            "fanart_url": fanart_url,
            "seasons": seasons_out,
        }


class TvdbV4Config(PluginConfigSchema):
    """Declarative config schema for the built-in TheTVDB v4 Metadata Provider."""

    api_key: SecretStr = Field(
        description="TheTVDB v4 API Key (write-only masked)",
        json_schema_extra={"x-ui": {"secret": True, "order": 10}},
    )
    pin: SecretStr | None = Field(
        default=None,
        description="Optional TheTVDB v4 subscriber PIN (write-only masked)",
        json_schema_extra={"x-ui": {"secret": True, "order": 20}},
    )
    base_url: str = Field(
        default="https://api4.thetvdb.com/v4",
        description="TheTVDB v4 API base URL",
        json_schema_extra={"x-ui": {"order": 30}},
    )
    language: str = Field(
        default="eng",
        description="Preferred 3-letter ISO-639-2 language code (e.g., eng)",
        json_schema_extra={"x-ui": {"order": 40}},
    )
    cache_ttl_hours: int = Field(
        default=24,
        ge=1,
        le=720,
        description="Local metadata cache TTL in hours",
        json_schema_extra={"x-ui": {"order": 50}},
    )


class TvdbV4MetadataProviderPlugin(MetadataProviderPlugin[TvdbV4Config]):
    """Built-in TheTVDB v4 Metadata Provider (`builtin.metadata.tvdb_v4`)."""

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="builtin.metadata.tvdb_v4",
        name="TheTVDB v4 (TV Series & Anime)",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="metadata",
        author="Media Harvester",
        description=(
            "TheTVDB v4 API provider with JWT login caching, native Anime absolute episode "
            "numbering, cross-provider TMDB/IMDB IDs, seasons, episodes, and artwork."
        ),
        capabilities={
            "media_types": ["tv"],
            "supports_tvdb_id": True,
            "supports_tmdb_id": True,
            "supports_imdb_id": True,
            "supports_absolute_order": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = TvdbV4Config

    # Instance-scoped in-memory JWT cache: key=(base_url, instance_id) -> (token, expires_monotonic)
    _jwt_cache: ClassVar[dict[tuple[str, str], tuple[str, float]]] = {}

    async def _ensure_jwt(self, config: TvdbV4Config, ctx: PluginContext) -> str:
        base = config.base_url.rstrip("/")
        cache_key = (base, ctx.instance_id)
        cached = self._jwt_cache.get(cache_key)
        now = time.monotonic()
        if cached is not None and cached[1] > now:
            return cached[0]

        api_key = config.api_key.get_secret_value().strip()
        if not api_key:
            raise ValueError("TVDB v4 requires an api_key")
        body: dict[str, Any] = {"apikey": api_key}
        if config.pin is not None:
            pin_val = config.pin.get_secret_value().strip()
            if pin_val:
                body["pin"] = pin_val

        resp = await ctx.http_client.post(f"{base}/login", json=body, timeout=10.0)
        resp.raise_for_status()
        payload = resp.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        token = str((data or {}).get("token") or "").strip() if isinstance(data, dict) else ""
        if not token:
            raise ValueError("TVDB v4 login did not return a bearer token")
        # Cache for 20 hours (TVDB tokens last ~30 days)
        self._jwt_cache[cache_key] = (token, now + 72000.0)
        return token

    async def test_connection(
        self,
        config: TvdbV4Config,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            await self._ensure_jwt(config, ctx)
            return ConnectionTestResult(
                ok=True,
                message="Authenticated with TheTVDB v4 API",
                details={"provider": "tvdb_v4", "language": config.language},
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"TheTVDB v4 authentication failed: {exc}",
                details={"provider": "tvdb_v4"},
            )

    async def search(
        self,
        config: TvdbV4Config,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
        year: int | None = None,
    ) -> list[MetadataSearchResult]:
        _ = media_type
        token = await self._ensure_jwt(config, ctx)
        base = config.base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        q = query.strip()

        lower_q = q.lower()
        if lower_q.startswith("tvdb:") and lower_q[5:].strip().isdigit():
            detail = await self.get_by_id(
                config, ctx, external_id=lower_q[5:].strip(), media_type="tv"
            )
            if detail:
                return [
                    MetadataSearchResult(
                        external_id=str(detail.get("tvdb_id") or ""),
                        media_type="tv",
                        title=str(detail.get("title") or "Unknown Series"),
                        year=_int_or_none(detail.get("year")),
                        overview=str(detail.get("overview") or ""),
                        extra=detail,
                    )
                ]
            return []

        params: dict[str, Any] = {"query": q, "type": "series"}
        if year is not None:
            params["year"] = year
        resp = await _get_with_retry(
            ctx.http_client,
            f"{base}/search",
            headers=headers,
            params=params,
        )
        resp.raise_for_status()
        payload = resp.json()
        rows = payload.get("data") or []
        results: list[MetadataSearchResult] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            tvdb_id = _int_or_none(row.get("tvdb_id")) or _int_or_none(
                str(row.get("id") or "").replace("series-", "")
            )
            title = str(row.get("name") or "Unknown Series").strip()
            yr = _parse_year(row.get("year") or row.get("first_air_time"))
            poster = _tvdb_image_url(row.get("image_url") or row.get("thumbnail"))
            remote_ids = row.get("remote_ids") or []
            tmdb_id: int | None = None
            imdb_id: str | None = None
            if isinstance(remote_ids, list):
                for rid in remote_ids:
                    if not isinstance(rid, dict):
                        continue
                    src = str(rid.get("sourceName") or "").lower()
                    val = str(rid.get("id") or "").strip()
                    if "themoviedb" in src or src == "tmdb":
                        tmdb_id = _int_or_none(val)
                    elif src == "imdb" or val.startswith("tt"):
                        imdb_id = val or None
            results.append(
                MetadataSearchResult(
                    external_id=str(tvdb_id or title),
                    media_type="tv",
                    title=title,
                    year=yr,
                    overview=str(row.get("overview") or "").strip(),
                    extra={
                        "provider": "tvdb_v4",
                        "tvdb_id": tvdb_id,
                        "tmdb_id": tmdb_id,
                        "imdb_id": imdb_id,
                        "title": title,
                        "year": yr,
                        "status": _normalize_status(row.get("status")),
                        "network": str(row.get("network") or ""),
                        "season_count": 0,
                        "poster_url": poster,
                        "banner_url": None,
                        "fanart_url": None,
                    },
                )
            )
        return results

    async def get_by_id(
        self,
        config: TvdbV4Config,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None:
        _ = media_type
        token = await self._ensure_jwt(config, ctx)
        base = config.base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

        cleaned = external_id.strip()
        if cleaned.lower().startswith("tvdb:"):
            cleaned = cleaned[5:].strip()
        tvdb_id = _int_or_none(cleaned)
        if tvdb_id is None:
            return None

        ext_resp = await _get_with_retry(
            ctx.http_client,
            f"{base}/series/{tvdb_id}/extended",
            headers=headers,
        )
        if ext_resp.status_code == 404:
            return None
        ext_resp.raise_for_status()
        data = ext_resp.json().get("data") or {}
        if not isinstance(data, dict):
            return None

        # Extract cross-IDs (TMDB & IMDB)
        tmdb_id: int | None = None
        imdb_id: str | None = None
        for rid in data.get("remoteIds") or []:
            if not isinstance(rid, dict):
                continue
            src = str(rid.get("sourceName") or "").lower()
            val = str(rid.get("id") or "").strip()
            if "themoviedb" in src or src == "tmdb":
                tmdb_id = _int_or_none(val)
            elif src == "imdb" or val.startswith("tt"):
                imdb_id = val or None

        status_block = data.get("status")
        status_name = status_block.get("name") if isinstance(status_block, dict) else status_block
        network_block = data.get("originalNetwork") or data.get("latestNetwork")
        network = (
            str(network_block.get("name") or "").strip()
            if isinstance(network_block, dict)
            else str(network_block or "").strip()
        )
        genres = [
            str(g.get("name") or "").strip()
            for g in (data.get("genres") or [])
            if isinstance(g, dict) and str(g.get("name") or "").strip()
        ]
        alternate_titles = [
            str(a.get("name") or "").strip()
            for a in (data.get("aliases") or [])
            if isinstance(a, dict) and str(a.get("name") or "").strip()
        ]
        poster_url = _tvdb_image_url(data.get("image"))
        banner_url: str | None = None
        fanart_url: str | None = None
        for art in data.get("artworks") or []:
            if not isinstance(art, dict):
                continue
            art_type = _int_or_none(art.get("type"))
            img = _tvdb_image_url(art.get("image"))
            if not img:
                continue
            if art_type == 1 and banner_url is None:
                banner_url = img
            elif art_type == 3 and fanart_url is None:
                fanart_url = img
            elif art_type == 2 and poster_url is None:
                poster_url = img

        # Fetch default season/episode order + absolute order (for native anime absoluteNumber)
        ep_resp = await _get_with_retry(
            ctx.http_client,
            f"{base}/series/{tvdb_id}/episodes/default",
            headers=headers,
            params={"page": 0},
        )
        default_eps: list[dict[str, Any]] = []
        if ep_resp.status_code == 200:
            ep_data = ep_resp.json().get("data") or {}
            if isinstance(ep_data, dict):
                default_eps = [e for e in (ep_data.get("episodes") or []) if isinstance(e, dict)]

        abs_by_id: dict[int, int] = {}
        abs_resp = await _get_with_retry(
            ctx.http_client,
            f"{base}/series/{tvdb_id}/episodes/absolute",
            headers=headers,
            params={"page": 0},
        )
        if abs_resp.status_code == 200:
            abs_data = abs_resp.json().get("data") or {}
            if isinstance(abs_data, dict):
                for aep in abs_data.get("episodes") or []:
                    if not isinstance(aep, dict):
                        continue
                    eid = _int_or_none(aep.get("id"))
                    anum = _int_or_none(aep.get("number")) or _int_or_none(
                        aep.get("absoluteNumber")
                    )
                    if eid is not None and anum is not None and anum > 0:
                        abs_by_id[eid] = anum

        runtime_minutes = _int_or_none(data.get("averageRuntime"))
        seasons_by_num: dict[int, list[dict[str, Any]]] = {}
        default_eps.sort(key=lambda e: (int(e.get("seasonNumber", 0)), int(e.get("number", 0))))
        synth_abs = 0
        for ep in default_eps:
            s_num = int(ep.get("seasonNumber", 0))
            ep_num = int(ep.get("number", 0))
            if ep_num <= 0:
                continue
            eid = _int_or_none(ep.get("id"))
            abs_num = _int_or_none(ep.get("absoluteNumber")) or (
                abs_by_id.get(eid) if eid is not None else None
            )
            if abs_num is None and s_num > 0:
                synth_abs += 1
                abs_num = synth_abs
            air_dt = _parse_air_date_utc(ep.get("aired"))
            seasons_by_num.setdefault(s_num, []).append(
                {
                    "season_number": s_num,
                    "episode_number": ep_num,
                    "absolute_episode_number": abs_num,
                    "title": str(ep.get("name") or "TBA").strip() or "TBA",
                    "overview": str(ep.get("overview") or "").strip(),
                    "air_date_utc": air_dt.isoformat() if air_dt else None,
                    "runtime_minutes": _int_or_none(ep.get("runtime")) or runtime_minutes,
                }
            )

        seasons_out = [
            {
                "season_number": sn,
                "title": "Specials" if sn == 0 else f"Season {sn}",
                "overview": "",
                "poster_url": None,
                "episodes": eps,
            }
            for sn, eps in sorted(seasons_by_num.items())
        ]

        return {
            "provider": "tvdb_v4",
            "tvdb_id": tvdb_id,
            "tmdb_id": tmdb_id,
            "imdb_id": imdb_id,
            "title": str(data.get("name") or f"Series {tvdb_id}").strip(),
            "alternate_titles": alternate_titles,
            "year": _parse_year(data.get("year") or data.get("firstAired")),
            "status": _normalize_status(status_name),
            "network": network,
            "runtime_minutes": runtime_minutes,
            "overview": str(data.get("overview") or "").strip(),
            "genres": genres,
            "poster_url": poster_url,
            "banner_url": banner_url,
            "fanart_url": fanart_url,
            "seasons": seasons_out,
        }
