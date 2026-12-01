"""Reference third-party DownloadClientPlugin (FR-013, SC-005).

Demonstrates wrapping a Transmission-compatible JSON-RPC daemon with:
  1. Declarative BaseDownloadClientConfig (rendered automatically by DynamicPluginForm).
  2. Capability declaration (`supports_seed_limits=False`, `supports_categories=False`,
     `supports_tags=True`) so core gracefully degrades unsupported options without errors.
  3. Transmission `X-Transmission-Session-Id` HTTP 409 CSRF handshake via `ctx.http_client`.
  4. Strictly delegated payload submission (`.torrent` base64 metainfo or magnet URI) —
     Media Harvester never downloads media bytes directly (Principle I).
"""

from __future__ import annotations

import base64
from collections.abc import Sequence
from typing import Any, ClassVar

import httpx
from pydantic import AnyHttpUrl, Field, SecretStr

from media_harvester.core.downloads.models import (
    BaseDownloadClientConfig,
    DownloadClientProtocolError,
)
from media_harvester.core.plugins import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    DownloadClientCapabilities,
    DownloadClientPlugin,
    DownloadHistoryItem,
    DownloadOptions,
    DownloadProtocol,
    DownloadQueueItem,
    DownloadSubmissionResult,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
    ReleasePayload,
)


class CustomTransmissionConfig(BaseDownloadClientConfig):
    """Declarative config for a Transmission-compatible RPC download client."""

    base_url: AnyHttpUrl = Field(
        title="Transmission URL",
        description="Base URL of the Transmission server (e.g., http://transmission:9091).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:9091"}},
    )
    rpc_path: str = Field(
        default="/transmission/rpc",
        min_length=1,
        title="RPC Path",
        description="JSON-RPC endpoint path on the Transmission host.",
        json_schema_extra={"x-ui": {"order": 2, "placeholder": "/transmission/rpc"}},
    )
    username: str = Field(
        default="",
        title="Username",
        description="Optional HTTP Basic Auth username.",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    password: SecretStr | None = Field(
        default=None,
        title="Password",
        description="Optional write-only HTTP Basic Auth password.",
        json_schema_extra={"x-ui": {"order": 4, "secret": True}},
    )


class CustomTransmissionClientPlugin(DownloadClientPlugin[CustomTransmissionConfig]):
    """Drop-in third-party Transmission-style DownloadClientPlugin without seed limits."""

    protocol: ClassVar[DownloadProtocol] = "torrent"
    client_capabilities: ClassVar[DownloadClientCapabilities] = DownloadClientCapabilities(
        supports_categories=False,
        supports_tags=True,
        supports_priority=True,
        supports_paused_start=True,
        supports_seed_limits=False,
        supports_remove_with_data=True,
        supports_history=False,
    )
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="custom-transmission-client",
        name="Custom Transmission Client (Reference)",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="download_clients",
        author="Media Harvester Community",
        description=(
            "Reference drop-in BitTorrent DownloadClientPlugin demonstrating Transmission "
            "JSON-RPC delegation and graceful capability degradation (no seed limits)."
        ),
        capabilities={
            "protocol": "torrent",
            "supports_categories": False,
            "supports_tags": True,
            "supports_priority": True,
            "supports_seed_limits": False,
            "supports_paused_start": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = CustomTransmissionConfig

    def _rpc_url(self, config: CustomTransmissionConfig) -> str:
        base = str(config.base_url).rstrip("/")
        path = config.rpc_path if config.rpc_path.startswith("/") else f"/{config.rpc_path}"
        return f"{base}{path}"

    async def _post_rpc(
        self,
        config: CustomTransmissionConfig,
        ctx: PluginContext,
        body: dict[str, Any],
        headers: dict[str, str],
    ) -> httpx.Response:
        url = self._rpc_url(config)
        if config.username:
            pwd = config.password.get_secret_value() if config.password is not None else ""
            return await ctx.http_client.post(
                url,
                json=body,
                headers=headers,
                auth=(config.username, pwd),
            )
        return await ctx.http_client.post(url, json=body, headers=headers)

    async def _rpc_call(
        self,
        config: CustomTransmissionConfig,
        ctx: PluginContext,
        method: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"method": method, "arguments": arguments or {}}
        headers: dict[str, str] = {"Accept": "application/json"}

        resp = await self._post_rpc(config, ctx, body, headers)
        if resp.status_code == 409:
            session_id = resp.headers.get("X-Transmission-Session-Id", "")
            if not session_id:
                raise DownloadClientProtocolError(
                    "Transmission returned 409 without X-Transmission-Session-Id header."
                )
            headers["X-Transmission-Session-Id"] = session_id
            resp = await self._post_rpc(config, ctx, body, headers)

        if resp.status_code in (401, 403):
            raise DownloadClientProtocolError(
                f"Transmission authentication failed (HTTP {resp.status_code})."
            )
        if resp.status_code >= 400:
            raise DownloadClientProtocolError(
                f"Transmission RPC error (HTTP {resp.status_code})."
            )

        data = resp.json()
        if not isinstance(data, dict) or data.get("result") != "success":
            raise DownloadClientProtocolError(
                f"Transmission RPC '{method}' failed: {data.get('result', 'unknown error')}"
            )
        args = data.get("arguments")
        return args if isinstance(args, dict) else {}

    async def test_connection(
        self,
        config: CustomTransmissionConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            args = await self._rpc_call(config, ctx, "session-get")
        except DownloadClientProtocolError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        version = str(args.get("version", "unknown"))
        return ConnectionTestResult(
            ok=True,
            message=f"Connected to Transmission RPC {version}.",
            details={
                "version": version,
                "protocol": "torrent",
                "supports_seed_limits": False,
            },
        )

    async def get_categories(
        self,
        config: CustomTransmissionConfig,
        ctx: PluginContext,
    ) -> list[str]:
        return []

    async def add_download(
        self,
        config: CustomTransmissionConfig,
        ctx: PluginContext,
        payload: ReleasePayload,
        options: DownloadOptions,
    ) -> DownloadSubmissionResult:
        if payload.kind not in ("torrent_bytes", "magnet_uri"):
            raise DownloadClientProtocolError(
                f"CustomTransmissionClientPlugin only accepts torrent payloads, "
                f"got '{payload.kind}'."
            )

        args: dict[str, Any] = {"paused": options.paused}
        if payload.content_bytes:
            args["metainfo"] = base64.b64encode(payload.content_bytes).decode("ascii")
        elif payload.magnet_uri:
            args["filename"] = payload.magnet_uri
        else:
            raise DownloadClientProtocolError(
                "Torrent payload requires content_bytes or magnet_uri."
            )

        labels: list[str] = []
        if options.category:
            labels.append(options.category)
        labels.extend(options.tags)
        if labels:
            args["labels"] = sorted(set(labels))

        # ratio_limit / seeding_time_limit_minutes are intentionally ignored because
        # client_capabilities.supports_seed_limits is False.
        result = await self._rpc_call(config, ctx, "torrent-add", args)
        torrent_obj = result.get("torrent-added") or result.get("torrent-duplicate") or {}
        if not isinstance(torrent_obj, dict):
            torrent_obj = {}
        ext_id = str(torrent_obj.get("hashString") or torrent_obj.get("id") or "")
        if not ext_id:
            raise DownloadClientProtocolError(
                "Transmission torrent-add response did not include hashString or id."
            )
        is_dup = "torrent-duplicate" in result
        return DownloadSubmissionResult(
            external_id=ext_id.lower(),
            status="duplicate" if is_dup else ("paused" if options.paused else "queued"),
            message="Attached to existing Transmission torrent." if is_dup else "Added to client.",
        )

    async def get_queue(
        self,
        config: CustomTransmissionConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[DownloadQueueItem]:
        result = await self._rpc_call(
            config,
            ctx,
            "torrent-get",
            {
                "fields": [
                    "id",
                    "hashString",
                    "name",
                    "status",
                    "percentDone",
                    "totalSize",
                    "leftUntilDone",
                    "eta",
                    "downloadDir",
                    "labels",
                    "error",
                    "errorString",
                ]
            },
        )
        torrents = result.get("torrents", [])
        if not isinstance(torrents, list):
            return []

        wanted = {c for c in categories if c}
        items: list[DownloadQueueItem] = []
        for raw in torrents:
            if not isinstance(raw, dict):
                continue
            labels = [str(lbl) for lbl in raw.get("labels", []) if lbl]
            if wanted and not wanted.intersection(labels):
                continue
            status_code = int(raw.get("status", 0))
            percent = float(raw.get("percentDone", 0.0))
            err_code = int(raw.get("error", 0))
            err_msg = str(raw.get("errorString") or "").strip() or None
            if err_code != 0:
                status = "failed"
            elif status_code == 0 and percent >= 1.0:
                status = "completed"
            elif status_code == 0:
                status = "paused"
            elif status_code in (5, 6):
                status = "seeding"
            else:
                status = "downloading"

            eta_val = int(raw.get("eta", -1))
            matched_cat = next((c for c in labels if c in wanted), labels[0] if labels else None)
            items.append(
                DownloadQueueItem(
                    external_id=str(raw.get("hashString") or raw.get("id") or "").lower(),
                    title=str(raw.get("name") or ""),
                    protocol="torrent",
                    status=status,
                    progress_percent=round(max(0.0, min(100.0, percent * 100.0)), 2),
                    size_bytes=int(raw.get("totalSize", 0)),
                    remaining_bytes=int(raw.get("leftUntilDone", 0)),
                    eta_seconds=eta_val if eta_val >= 0 else None,
                    category=matched_cat,
                    output_path=str(raw.get("downloadDir") or "") or None,
                    failure_reason=err_msg,
                    seeding_complete=(status == "completed"),
                )
            )
        return items

    async def get_history(
        self,
        config: CustomTransmissionConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[DownloadHistoryItem]:
        return []

    async def remove_download(
        self,
        config: CustomTransmissionConfig,
        ctx: PluginContext,
        external_id: str,
        *,
        delete_files: bool = False,
    ) -> bool:
        await self._rpc_call(
            config,
            ctx,
            "torrent-remove",
            {
                "ids": [external_id],
                "delete-local-data": delete_files,
            },
        )
        return True


PLUGIN_CLASSES = [CustomTransmissionClientPlugin]
