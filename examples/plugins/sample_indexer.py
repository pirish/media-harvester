"""Minimal < 100-line reference IndexerPlugin for Media Harvester (API v1)."""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import AnyHttpUrl, Field, SecretStr

from media_harvester.core.plugins import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    IndexerCapabilities,
    IndexerPlugin,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
    ReleaseCandidate,
    RssQuery,
    SearchQuery,
)


class SampleIndexerConfig(PluginConfigSchema):
    base_url: AnyHttpUrl = Field(
        title="Indexer URL",
        description="Base URL of the custom indexer endpoint.",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "https://indexer.example.com"}},
    )
    api_key: SecretStr = Field(
        title="API Key",
        description="Write-only indexer credential.",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    protocol: Literal["torrent", "usenet"] = Field(
        default="torrent",
        title="Protocol",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    use_custom_timeout: bool = Field(
        default=False, title="Custom Request Timeout", json_schema_extra={"x-ui": {"order": 4}}
    )
    timeout_seconds: int = Field(
        default=15,
        ge=1,
        le=120,
        title="Timeout (seconds)",
        json_schema_extra={
            "x-ui": {"order": 5, "visible_when": {"field": "use_custom_timeout", "equals": True}}
        },
    )


class SampleIndexerPlugin(IndexerPlugin[SampleIndexerConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="sample-indexer",
        name="Sample Reference Indexer",
        version="0.1.0",
        api_version=PLUGIN_API_VERSION,
        category="indexers",
        author="Media Harvester Team",
        description="Minimal reference IndexerPlugin with schema hints and connection tests.",
        capabilities={"supports_search": True, "supports_rss": True},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = SampleIndexerConfig

    async def test_connection(
        self, config: SampleIndexerConfig, ctx: PluginContext
    ) -> ConnectionTestResult:
        resp = await ctx.http_client.get(
            f"{str(config.base_url).rstrip('/')}/api/ping",
            headers={"X-Indexer-Key": config.api_key.get_secret_value()},
        )
        ok = resp.status_code < 400
        return ConnectionTestResult(
            ok=ok,
            message="Indexer reachable" if ok else f"Indexer returned HTTP {resp.status_code}",
            details={"status_code": resp.status_code, "protocol": config.protocol},
        )

    async def search(
        self,
        config: SampleIndexerConfig,
        ctx: PluginContext,
        query: SearchQuery,
        *,
        capabilities: IndexerCapabilities | None = None,
    ) -> list[ReleaseCandidate]:
        q, p = query.query_text or "latest", config.protocol
        url = f"{str(config.base_url).rstrip('/')}/download/1"
        return [ReleaseCandidate(guid=f"sample-{q}", title=q, download_url=url, protocol=p)]

    async def fetch_rss(
        self, config: SampleIndexerConfig, ctx: PluginContext, query: RssQuery
    ) -> list[ReleaseCandidate]:
        q = SearchQuery(media_type=query.media_type, categories=list(query.categories))
        return await self.search(config, ctx, q)


PLUGIN_CLASSES = [SampleIndexerPlugin]
