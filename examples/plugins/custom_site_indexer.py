"""Reference Custom Website IndexerPlugin (FR-010).

Demonstrates wrapping a non-Torznab/non-Newznab private torrent website with:
  1. Declarative BaseIndexerConfig (dynamic UI form via Feature 002, zero custom frontend code).
  2. Custom session/token authentication (write-only masked SecretStr cookie/token).
  3. Custom JSON search & RSS endpoint normalization into canonical ReleaseCandidate items.
  4. Authenticated .torrent descriptor retrieval via fetch_and_validate_descriptor (Principle I).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar

from pydantic import AnyHttpUrl, Field, SecretStr

from media_harvester.core.indexers import BaseIndexerConfig, fetch_and_validate_descriptor
from media_harvester.core.plugins import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    IndexerCapabilities,
    IndexerCategory,
    IndexerPlugin,
    IndexerProtocol,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
    ReleaseCandidate,
    ReleasePayload,
    RssQuery,
    SearchQuery,
)


class CustomSiteIndexerConfig(BaseIndexerConfig):
    """Declarative config rendered automatically by Media Harvester's DynamicPluginForm."""

    base_url: AnyHttpUrl = Field(
        title="Site Base URL",
        description="Base URL of the custom tracker website (e.g., https://private-site.example).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "https://private-site.example"}},
    )
    session_cookie: SecretStr = Field(
        title="Session Cookie / Auth Token",
        description="Write-only site authentication cookie or bearer token.",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    freeleech_only: bool = Field(
        default=False,
        title="Freeleech Only",
        description="Request only freeleech releases from the custom site API.",
        json_schema_extra={"x-ui": {"order": 5}},
    )


class CustomSiteIndexerPlugin(IndexerPlugin[CustomSiteIndexerConfig]):
    """Documented reference custom website IndexerPlugin (non-Torznab/non-Newznab)."""

    protocol: ClassVar[IndexerProtocol] = "torrent"
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="custom-site-indexer",
        name="Custom Site Reference Indexer",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="indexers",
        author="Media Harvester Core",
        description=(
            "Reference example wrapping a custom JSON torrent website with authenticated "
            "session cookies and strictly validated .torrent descriptor fetching."
        ),
        capabilities={"protocol": "torrent", "supports_search": True, "supports_rss": True},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = CustomSiteIndexerConfig

    def _auth_headers(self, config: CustomSiteIndexerConfig) -> dict[str, str]:
        token = config.session_cookie.get_secret_value().strip()
        return {
            "Cookie": f"mh_session={token}",
            "X-Site-Session": token,
            "Accept": "application/json",
        }

    async def get_capabilities(
        self,
        config: CustomSiteIndexerConfig,
        ctx: PluginContext,
    ) -> IndexerCapabilities:
        return IndexerCapabilities(
            supports_search=True,
            supports_movie_search=True,
            supports_tv_search=True,
            supports_book_search=True,
            supported_params={
                "search": ["q"],
                "movie": ["q", "imdbid"],
                "tvsearch": ["q", "tvdbid"],
                "book": ["q", "author", "title"],
            },
            categories=[
                IndexerCategory(id="2000", name="Movies"),
                IndexerCategory(id="5000", name="TV"),
                IndexerCategory(id="7020", name="Books/EBook"),
            ],
            default_limit=50,
            max_limit=100,
        )

    async def test_connection(
        self,
        config: CustomSiteIndexerConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        url = f"{str(config.base_url).rstrip('/')}/api/account"
        resp = await ctx.http_client.get(url, headers=self._auth_headers(config))
        if resp.status_code == 401 or resp.status_code == 403:
            return ConnectionTestResult(
                ok=False,
                message="Custom site rejected session credentials (HTTP 401/403).",
                details={"status_code": resp.status_code},
            )
        if resp.status_code >= 400:
            return ConnectionTestResult(
                ok=False,
                message=f"Custom site returned HTTP {resp.status_code}.",
                details={"status_code": resp.status_code},
            )
        data = resp.json()
        return ConnectionTestResult(
            ok=True,
            message=f"Authenticated to custom site as {data.get('username', 'member')}.",
            details={"protocol": "torrent", "status_code": resp.status_code},
        )

    def _parse_items(
        self,
        config: CustomSiteIndexerConfig,
        ctx: PluginContext,
        payload: dict[str, Any],
    ) -> list[ReleaseCandidate]:
        base = str(config.base_url).rstrip("/")
        out: list[ReleaseCandidate] = []
        for raw in payload.get("results", []):
            pub_raw = raw.get("published_at")
            pub_dt = (
                datetime.fromisoformat(str(pub_raw).replace("Z", "+00:00")).astimezone(UTC)
                if pub_raw
                else None
            )
            is_fl = bool(raw.get("freeleech", False))
            flags = ["freeleech"] if is_fl else []
            out.append(
                ReleaseCandidate(
                    indexer_id=ctx.instance_id,
                    guid=str(raw["id"]),
                    title=str(raw["title"]),
                    protocol="torrent",
                    size_bytes=(
                        int(raw["size_bytes"]) if raw.get("size_bytes") is not None else None
                    ),
                    published_at=pub_dt,
                    download_url=f"{base}/download/{raw['id']}.torrent",
                    info_hash=str(raw["info_hash"]).lower() if raw.get("info_hash") else None,
                    info_url=f"{base}/torrents/{raw['id']}",
                    categories=[str(c) for c in raw.get("categories", [])],
                    seeders=int(raw["seeders"]) if raw.get("seeders") is not None else None,
                    leechers=int(raw["leechers"]) if raw.get("leechers") is not None else None,
                    grabs=int(raw["grabs"]) if raw.get("grabs") is not None else None,
                    download_volume_factor=0.0 if is_fl else 1.0,
                    upload_volume_factor=1.0,
                    flags=flags,
                    raw_attributes=dict(raw),
                )
            )
        return out

    async def search(
        self,
        config: CustomSiteIndexerConfig,
        ctx: PluginContext,
        query: SearchQuery,
        *,
        capabilities: IndexerCapabilities | None = None,
    ) -> list[ReleaseCandidate]:
        params: dict[str, str] = {"q": query.query_text or query.title or ""}
        if "imdb" in query.external_ids:
            params["imdb"] = query.external_ids["imdb"]
        if config.freeleech_only:
            params["freeleech"] = "1"
        url = f"{str(config.base_url).rstrip('/')}/api/search"
        resp = await ctx.http_client.get(url, params=params, headers=self._auth_headers(config))
        resp.raise_for_status()
        return self._parse_items(config, ctx, resp.json())

    async def fetch_rss(
        self,
        config: CustomSiteIndexerConfig,
        ctx: PluginContext,
        query: RssQuery,
    ) -> list[ReleaseCandidate]:
        params: dict[str, str] = {
            "limit": str(query.limit),
            "offset": str(query.offset),
        }
        if query.categories:
            params["categories"] = ",".join(query.categories)
        url = f"{str(config.base_url).rstrip('/')}/api/latest"
        resp = await ctx.http_client.get(url, params=params, headers=self._auth_headers(config))
        resp.raise_for_status()
        return self._parse_items(config, ctx, resp.json())

    async def fetch_release_payload(
        self,
        config: CustomSiteIndexerConfig,
        ctx: PluginContext,
        candidate: ReleaseCandidate,
        *,
        max_descriptor_bytes: int = 10_485_760,
    ) -> ReleasePayload:
        # Authenticate with the custom site session to fetch ONLY the small validated .torrent
        return await fetch_and_validate_descriptor(
            http_client=ctx.http_client,
            candidate=candidate,
            max_descriptor_bytes=max_descriptor_bytes,
            headers=self._auth_headers(config),
        )


PLUGIN_CLASSES = [CustomSiteIndexerPlugin]
