"""Minimal < 100-line delegation-only DownloadClientPlugin for Media Harvester (API v1)."""

from __future__ import annotations

from typing import ClassVar

from pydantic import AnyHttpUrl, Field, SecretStr

from media_harvester.core.plugins import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    DownloadClientPlugin,
    DownloadQueueItem,
    DownloadSubmissionResult,
    DownloadSubmitRequest,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)


class SampleDownloadClientConfig(PluginConfigSchema):
    host_url: AnyHttpUrl = Field(
        title="Client URL",
        description="External download client API URL (Media Harvester never downloads directly).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:8080"}},
    )
    username: str = Field(
        default="admin",
        min_length=1,
        title="Username",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    password: SecretStr = Field(
        title="Password",
        description="Write-only external download client password.",
        json_schema_extra={"x-ui": {"order": 3, "secret": True}},
    )
    default_category: str = Field(
        default="harvester",
        title="Default Category",
        json_schema_extra={"x-ui": {"order": 4}},
    )


class SampleDownloadClientPlugin(DownloadClientPlugin[SampleDownloadClientConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="sample-download-client",
        name="Sample Reference Download Client",
        version="0.1.0",
        api_version=PLUGIN_API_VERSION,
        category="download_clients",
        author="Media Harvester Team",
        description="Minimal delegation-only DownloadClientPlugin reference implementation.",
        capabilities={"protocols": ["torrent", "usenet"], "supports_categories": True},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = SampleDownloadClientConfig

    async def test_connection(
        self, config: SampleDownloadClientConfig, ctx: PluginContext
    ) -> ConnectionTestResult:
        resp = await ctx.http_client.get(
            f"{str(config.host_url).rstrip('/')}/api/version",
            auth=(config.username, config.password.get_secret_value()),
        )
        ok = resp.status_code < 400
        return ConnectionTestResult(
            ok=ok,
            message="Download client reachable"
            if ok
            else f"Client returned HTTP {resp.status_code}",
            details={"status_code": resp.status_code},
        )

    async def submit_grab(
        self, config: SampleDownloadClientConfig, ctx: PluginContext, request: DownloadSubmitRequest
    ) -> DownloadSubmissionResult:
        return DownloadSubmissionResult(
            external_id=f"sample-{request.title[:16]}",
            status="queued",
            message=f"Delegated to {config.host_url}",
        )

    async def list_queue(
        self, config: SampleDownloadClientConfig, ctx: PluginContext, category: str | None = None
    ) -> list[DownloadQueueItem]:
        return []

    async def remove_item(
        self,
        config: SampleDownloadClientConfig,
        ctx: PluginContext,
        external_id: str,
        *,
        delete_files: bool = False,
    ) -> bool:
        return True


PLUGIN_CLASSES = [SampleDownloadClientPlugin]
