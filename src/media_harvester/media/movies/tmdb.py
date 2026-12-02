"""Built-in TMDB Metadata Provider plugin & local artwork cache (`006-media-movies`).

Dogfoods the public `MetadataProviderPlugin` contract (Constitution Principle V).
Artwork is cached strictly under `<data_dir>/media_cover/movies/` (Principle II).
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
import structlog
from pydantic import Field, SecretStr, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    ConnectionTestResult,
    MetadataProviderPlugin,
    MetadataSearchResult,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)
from media_harvester.media.movies.db_models import MoviesMetadataCache

logger = structlog.get_logger(__name__)

_YEAR_SUFFIX_RE = re.compile(r"^(.*?)\s*\(?((?:19|20)\d{2})\)?\s*$")
_TMDB_ID_RE = re.compile(r"^(?:tmdb|tmdbid)\s*[:=#-]?\s*(\d+)$", re.IGNORECASE)
_IMDB_ID_RE = re.compile(r"^(?:imdb\s*[:=#-]?\s*)?(tt\d{6,10})$", re.IGNORECASE)


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    part = raw.strip()[:10]
    try:
        return date.fromisoformat(part)
    except ValueError:
        return None


def _year_from_date(raw: str | None) -> int | None:
    parsed = _parse_iso_date(raw)
    return parsed.year if parsed is not None else None


def _build_image_url(base_url: str, size: str, path: str | None) -> str | None:
    if not path or not isinstance(path, str):
        return None
    if path.startswith("http://") or path.startswith("https://"):
        return path
    clean = path if path.startswith("/") else f"/{path}"
    return f"{base_url.rstrip('/')}/{size}{clean}"


class TmdbConfig(PluginConfigSchema):
    """Declarative configuration schema for the built-in TMDB Metadata Provider."""

    api_key: SecretStr | None = Field(
        default=None,
        description="TMDB v3 API Key (write-only masked). Provide either api_key or token.",
    )
    read_access_token: SecretStr | None = Field(
        default=None,
        description="TMDB v4 Read Access Bearer Token (write-only masked).",
    )
    language: str = Field(default="en-US", min_length=2, max_length=16)
    region: str = Field(default="US", min_length=2, max_length=4)
    include_adult: bool = Field(default=False)
    cache_ttl_hours: int = Field(default=24, ge=1, le=720)
    base_url: str = Field(default="https://api.themoviedb.org/3")
    image_base_url: str = Field(default="https://image.tmdb.org/t/p")

    @model_validator(mode="after")
    def _validate_credentials(self) -> TmdbConfig:
        has_key = bool(self.api_key and self.api_key.get_secret_value().strip())
        has_tok = bool(self.read_access_token and self.read_access_token.get_secret_value().strip())
        if not has_key and not has_tok:
            raise ValueError("Provide either api_key or read_access_token for TMDB.")
        return self


def _auth_params_headers(config: TmdbConfig) -> tuple[dict[str, str], dict[str, str]]:
    params: dict[str, str] = {}
    headers: dict[str, str] = {"Accept": "application/json"}
    if config.read_access_token and config.read_access_token.get_secret_value().strip():
        headers["Authorization"] = f"Bearer {config.read_access_token.get_secret_value().strip()}"
    elif config.api_key and config.api_key.get_secret_value().strip():
        params["api_key"] = config.api_key.get_secret_value().strip()
    return params, headers


def normalize_tmdb_movie_payload(
    raw: dict[str, Any],
    *,
    region: str = "US",
    image_base_url: str = "https://image.tmdb.org/t/p",
) -> dict[str, Any]:
    """Normalize a TMDB /movie/{id} response into canonical Movies metadata."""
    tmdb_id = int(raw["id"])
    title = str(raw.get("title") or raw.get("original_title") or f"TMDB #{tmdb_id}").strip()
    original_title = str(raw.get("original_title") or title).strip()
    release_date_str = raw.get("release_date")
    year = _year_from_date(release_date_str)

    external_ids = raw.get("external_ids") if isinstance(raw.get("external_ids"), dict) else {}
    imdb_id = raw.get("imdb_id") or (
        external_ids.get("imdb_id") if isinstance(external_ids, dict) else None
    )
    imdb_id = imdb_id.strip() or None if isinstance(imdb_id, str) else None

    alt_titles: list[str] = []
    alt_block = raw.get("alternative_titles")
    if isinstance(alt_block, dict):
        for entry in alt_block.get("titles", []):
            if isinstance(entry, dict) and entry.get("title"):
                val = str(entry["title"]).strip()
                if val and val not in alt_titles:
                    alt_titles.append(val)

    # Extract cinema (type 3), digital (type 4), physical (type 5) & certification
    in_cinemas: date | None = None
    digital_rel: date | None = None
    physical_rel: date | None = None
    certification = ""

    rd_block = raw.get("release_dates")
    if isinstance(rd_block, dict):
        results = rd_block.get("results", [])
        if isinstance(results, list):
            # Prefer configured region, fallback to US, then global
            preferred_regions = [region.upper(), "US"]
            ordered_entries = sorted(
                [r for r in results if isinstance(r, dict)],
                key=lambda r: (
                    preferred_regions.index(str(r.get("iso_3166_1", "")).upper())
                    if str(r.get("iso_3166_1", "")).upper() in preferred_regions
                    else len(preferred_regions)
                ),
            )
            for country_entry in ordered_entries:
                iso = str(country_entry.get("iso_3166_1", "")).upper()
                rd_list = country_entry.get("release_dates", [])
                if not isinstance(rd_list, list):
                    continue
                for rd_item in rd_list:
                    if not isinstance(rd_item, dict):
                        continue
                    cert = str(rd_item.get("certification") or "").strip()
                    if cert and not certification and iso in preferred_regions:
                        certification = cert
                    rtype = rd_item.get("type")
                    parsed_d = _parse_iso_date(rd_item.get("release_date"))
                    if parsed_d is None:
                        continue
                    if rtype in (2, 3) and (in_cinemas is None or parsed_d < in_cinemas):
                        in_cinemas = parsed_d
                    elif rtype == 4 and (digital_rel is None or parsed_d < digital_rel):
                        digital_rel = parsed_d
                    elif rtype == 5 and (physical_rel is None or parsed_d < physical_rel):
                        physical_rel = parsed_d

    if in_cinemas is None:
        in_cinemas = _parse_iso_date(release_date_str)

    genres: list[str] = []
    if isinstance(raw.get("genres"), list):
        for g in raw["genres"]:
            if isinstance(g, dict) and g.get("name"):
                genres.append(str(g["name"]).strip())
            elif isinstance(g, str) and g.strip():
                genres.append(g.strip())

    collection_info: dict[str, Any] | None = None
    btc = raw.get("belongs_to_collection")
    if isinstance(btc, dict) and btc.get("id"):
        collection_info = {
            "tmdb_collection_id": int(btc["id"]),
            "title": str(btc.get("name") or f"Collection #{btc['id']}").strip(),
            "poster_url": _build_image_url(image_base_url, "w500", btc.get("poster_path")),
            "backdrop_url": _build_image_url(image_base_url, "w1280", btc.get("backdrop_path")),
        }

    runtime_raw = raw.get("runtime")
    runtime_minutes = int(runtime_raw) if isinstance(runtime_raw, int) and runtime_raw > 0 else None

    return {
        "tmdb_id": tmdb_id,
        "imdb_id": imdb_id,
        "title": title,
        "original_title": original_title,
        "alternate_titles": alt_titles,
        "year": year,
        "overview": str(raw.get("overview") or "").strip(),
        "runtime_minutes": runtime_minutes,
        "certification": certification,
        "genres": genres,
        "ratings": {
            "tmdb_score": raw.get("vote_average"),
            "tmdb_votes": raw.get("vote_count"),
        },
        "tmdb_status": str(raw.get("status") or "Released").strip(),
        "in_cinemas_at": in_cinemas.isoformat() if in_cinemas else None,
        "digital_release_at": digital_rel.isoformat() if digital_rel else None,
        "physical_release_at": physical_rel.isoformat() if physical_rel else None,
        "collection": collection_info,
        "poster_url": _build_image_url(image_base_url, "w500", raw.get("poster_path")),
        "backdrop_url": _build_image_url(image_base_url, "w1280", raw.get("backdrop_path")),
    }


class TmdbMetadataProviderPlugin(MetadataProviderPlugin[TmdbConfig]):
    """Built-in TMDB Metadata Provider plugin dogfooding MetadataProviderPlugin (FR-002)."""

    metadata = PluginMetadata(
        plugin_id="core.metadata.tmdb",
        name="TMDB (The Movie Database)",
        version="1.0.0",
        category="metadata",
        description=(
            "Official TMDB v3/v4 movie metadata, release milestones, alternate titles, "
            "and franchise collections provider."
        ),
        author="Media Harvester",
        capabilities={"media_types": ["movies"], "builtin": True},
    )
    config_schema = TmdbConfig

    async def test_connection(
        self,
        config: TmdbConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        params, headers = _auth_params_headers(config)
        url = f"{config.base_url.rstrip('/')}/configuration"
        try:
            resp = await ctx.http_client.get(url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"TMDB connection failed: {redact_string(str(exc))}",
            )
        if resp.status_code == 200:
            return ConnectionTestResult(
                ok=True,
                message="Connected to TMDB API successfully.",
                details={"language": config.language, "region": config.region},
            )
        if resp.status_code in (401, 403):
            return ConnectionTestResult(
                ok=False,
                message="TMDB rejected credentials (HTTP 401/403). Verify API key or token.",
            )
        return ConnectionTestResult(
            ok=False,
            message=f"TMDB returned HTTP {resp.status_code}.",
        )

    async def search(
        self,
        config: TmdbConfig,
        ctx: PluginContext,
        query: str,
        media_type: MediaType,
    ) -> list[MetadataSearchResult]:
        if media_type != "movies":
            return []
        q = query.strip()
        if not q:
            return []

        params, headers = _auth_params_headers(config)
        base = config.base_url.rstrip("/")

        # Direct TMDB ID lookup (`tmdb:603`)
        tmdb_match = _TMDB_ID_RE.match(q)
        if tmdb_match:
            detail = await self.get_by_id(config, ctx, tmdb_match.group(1), "movies")
            if detail is None:
                return []
            return [
                MetadataSearchResult(
                    external_id=str(detail["tmdb_id"]),
                    title=str(detail["title"]),
                    year=detail.get("year"),
                    media_type="movies",
                    overview=str(detail.get("overview") or ""),
                    extra=detail,
                )
            ]

        # Direct IMDB ID lookup (`tt0133093` or `imdb:tt0133093`)
        imdb_match = _IMDB_ID_RE.match(q)
        if imdb_match:
            imdb_id = imdb_match.group(1).lower()
            resp = await ctx.http_client.get(
                f"{base}/find/{imdb_id}",
                params={**params, "external_source": "imdb_id", "language": config.language},
                headers=headers,
            )
            resp.raise_for_status()
            payload = resp.json()
            results: list[MetadataSearchResult] = []
            for item in payload.get("movie_results", []):
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                results.append(self._search_item_to_result(item, config, imdb_id=imdb_id))
            return results

        # Standard title (with optional trailing year) search
        search_params: dict[str, Any] = {
            **params,
            "query": q,
            "language": config.language,
            "include_adult": str(config.include_adult).lower(),
            "page": 1,
        }
        ym = _YEAR_SUFFIX_RE.match(q)
        if ym and ym.group(1).strip():
            search_params["query"] = ym.group(1).strip()
            search_params["year"] = ym.group(2)

        resp = await ctx.http_client.get(
            f"{base}/search/movie",
            params=search_params,
            headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()
        out: list[MetadataSearchResult] = []
        for item in data.get("results", []):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            out.append(self._search_item_to_result(item, config))
        return out

    async def get_by_id(
        self,
        config: TmdbConfig,
        ctx: PluginContext,
        external_id: str,
        media_type: MediaType,
    ) -> dict[str, Any] | None:
        if media_type != "movies":
            return None
        params, headers = _auth_params_headers(config)
        base = config.base_url.rstrip("/")
        resp = await ctx.http_client.get(
            f"{base}/movie/{external_id}",
            params={
                **params,
                "language": config.language,
                "append_to_response": "release_dates,alternative_titles,external_ids",
            },
            headers=headers,
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return normalize_tmdb_movie_payload(
            resp.json(),
            region=config.region,
            image_base_url=config.image_base_url,
        )

    async def get_collection(
        self,
        config: TmdbConfig,
        ctx: PluginContext,
        tmdb_collection_id: int,
    ) -> dict[str, Any] | None:
        params, headers = _auth_params_headers(config)
        base = config.base_url.rstrip("/")
        resp = await ctx.http_client.get(
            f"{base}/collection/{tmdb_collection_id}",
            params={**params, "language": config.language},
            headers=headers,
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        raw = resp.json()
        parts: list[dict[str, Any]] = []
        for p in raw.get("parts", []):
            if not isinstance(p, dict) or not p.get("id"):
                continue
            parts.append(
                {
                    "tmdb_id": int(p["id"]),
                    "title": str(p.get("title") or p.get("original_title") or "").strip(),
                    "year": _year_from_date(p.get("release_date")),
                    "overview": str(p.get("overview") or "").strip(),
                    "poster_url": _build_image_url(
                        config.image_base_url, "w500", p.get("poster_path")
                    ),
                    "release_date": p.get("release_date"),
                }
            )
        return {
            "tmdb_collection_id": int(raw["id"]),
            "title": str(raw.get("name") or f"Collection #{raw['id']}").strip(),
            "overview": str(raw.get("overview") or "").strip(),
            "poster_url": _build_image_url(config.image_base_url, "w500", raw.get("poster_path")),
            "backdrop_url": _build_image_url(
                config.image_base_url, "w1280", raw.get("backdrop_path")
            ),
            "parts": parts,
        }

    def _search_item_to_result(
        self,
        item: dict[str, Any],
        config: TmdbConfig,
        *,
        imdb_id: str | None = None,
    ) -> MetadataSearchResult:
        tmdb_id = int(item["id"])
        title = str(item.get("title") or item.get("original_title") or f"TMDB #{tmdb_id}").strip()
        year = _year_from_date(item.get("release_date"))
        return MetadataSearchResult(
            external_id=str(tmdb_id),
            title=title,
            year=year,
            media_type="movies",
            overview=str(item.get("overview") or "").strip(),
            extra={
                "tmdb_id": tmdb_id,
                "imdb_id": imdb_id or item.get("imdb_id"),
                "original_title": str(item.get("original_title") or title).strip(),
                "poster_url": _build_image_url(
                    config.image_base_url, "w500", item.get("poster_path")
                ),
                "backdrop_url": _build_image_url(
                    config.image_base_url, "w1280", item.get("backdrop_path")
                ),
                "runtime_minutes": item.get("runtime"),
                "vote_average": item.get("vote_average"),
            },
        )


# --- Local TTL Metadata Cache Helpers ---


async def get_cached_metadata(
    session: AsyncSession,
    cache_key: str,
) -> dict[str, Any] | None:
    row = await session.get(MoviesMetadataCache, cache_key)
    if row is None:
        return None
    expires = row.expires_at
    now = utcnow()
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=now.tzinfo)
    if expires < now:
        return None
    try:
        parsed = json.loads(row.payload_json)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


async def put_cached_metadata(
    session: AsyncSession,
    cache_key: str,
    payload: dict[str, Any],
    *,
    ttl_hours: int = 24,
) -> None:
    now = utcnow()
    expires = now + timedelta(hours=max(1, ttl_hours))
    row = await session.get(MoviesMetadataCache, cache_key)
    serialized = json.dumps(payload)
    if row is None:
        session.add(
            MoviesMetadataCache(
                cache_key=cache_key,
                payload_json=serialized,
                expires_at=expires,
                updated_at=now,
            )
        )
    else:
        row.payload_json = serialized
        row.expires_at = expires
        row.updated_at = now
    await session.flush()


# --- Local Artwork Cache strictly inside <data_dir>/media_cover/movies/ (Q5 & Principle II) ---


class MoviesArtworkCache:
    """Stores movie & collection cover art strictly inside application data_dir."""

    def __init__(self, data_dir: Path) -> None:
        self._root = (data_dir / "media_cover" / "movies").resolve()

    def cover_path(
        self,
        entity_type: Literal["movies", "collections"],
        tmdb_id: int,
        kind: Literal["poster", "backdrop"],
    ) -> Path:
        if entity_type not in ("movies", "collections") or kind not in ("poster", "backdrop"):
            raise ValueError("Invalid media cover target")
        if tmdb_id <= 0:
            raise ValueError("Invalid TMDB ID")
        target = (self._root / entity_type / str(tmdb_id) / f"{kind}.jpg").resolve()
        if self._root not in target.parents:
            raise ValueError("Invalid media cover path traversal")
        return target

    async def cache_image(
        self,
        *,
        entity_type: Literal["movies", "collections"],
        tmdb_id: int,
        kind: Literal["poster", "backdrop"],
        url: str | None,
        http_client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> bool:
        if not url or not url.strip():
            return False
        dest = self.cover_path(entity_type, tmdb_id, kind)
        try:
            if http_client is not None:
                resp = await http_client.get(url)
            else:
                async with httpx.AsyncClient(
                    timeout=10.0,
                    follow_redirects=True,
                    transport=transport,
                ) as client:
                    resp = await client.get(url)
            if resp.status_code != 200 or not resp.content:
                return False

            def _write_bytes() -> None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(resp.content)

            await asyncio.to_thread(_write_bytes)
            return True
        except Exception as exc:
            logger.debug(
                "movies_artwork_cache_skipped",
                entity_type=entity_type,
                tmdb_id=tmdb_id,
                kind=kind,
                error=redact_string(str(exc)),
            )
            return False
