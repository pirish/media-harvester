"""Built-in SABnzbd REST API DownloadClientPlugin (delegation-only)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, ClassVar

from pydantic import AnyHttpUrl, Field, SecretStr

from media_harvester.core.downloads.models import (
    BaseDownloadClientConfig,
    DownloadClientProtocolError,
)
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    DownloadClientCapabilities,
    DownloadClientPlugin,
    DownloadHistoryItem,
    DownloadOptions,
    DownloadPriority,
    DownloadProtocol,
    DownloadQueueItem,
    DownloadSubmissionResult,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
    ReleasePayload,
)

_MIN_SAB_VERSION = (3, 0, 0)

_PRIORITY_MAP: dict[DownloadPriority, str] = {
    "low": "-1",
    "normal": "0",
    "high": "1",
    "force": "2",
}


def _parse_version_tuple(raw: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in raw.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        if digits:
            parts.append(int(digits))
        else:
            break
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _parse_timeleft(raw: Any) -> int | None:
    if not raw or not isinstance(raw, str):
        return None
    parts = raw.strip().split(":")
    if len(parts) != 3:
        return None
    try:
        hours, mins, secs = int(parts[0]), int(parts[1]), int(parts[2])
        total = hours * 3600 + mins * 60 + secs
        return total if total >= 0 else None
    except ValueError:
        return None


def _parse_mb_to_bytes(raw: Any) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        mb = float(raw)
        return int(mb * 1024 * 1024) if mb >= 0.0 else None
    except (TypeError, ValueError):
        return None


class SabnzbdConfig(BaseDownloadClientConfig):
    """Declarative configuration for built-in SABnzbd Usenet download clients."""

    base_url: AnyHttpUrl = Field(
        title="SABnzbd URL",
        description="Base URL of the SABnzbd server (e.g., http://sabnzbd:8080).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:8080"}},
    )
    api_key: SecretStr = Field(
        title="API Key",
        description="Write-only SABnzbd API key.",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )


class SabnzbdClientPlugin(DownloadClientPlugin[SabnzbdConfig]):
    """Built-in SABnzbd REST API client dogfooding DownloadClientPlugin."""

    protocol: ClassVar[DownloadProtocol] = "usenet"
    client_capabilities: ClassVar[DownloadClientCapabilities] = DownloadClientCapabilities(
        supports_categories=True,
        supports_tags=False,
        supports_priority=True,
        supports_paused_start=True,
        supports_seed_limits=False,
        supports_remove_with_data=True,
        supports_history=True,
    )
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="sabnzbd",
        name="SABnzbd (Usenet)",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="download_clients",
        author="Media Harvester Core",
        description=(
            "Built-in SABnzbd Usenet download client with version/category validation, "
            "NZB upload, priority mapping, combined queue+history polling, and failure extraction."
        ),
        capabilities={
            "protocol": "usenet",
            "supports_categories": True,
            "supports_history": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = SabnzbdConfig

    def _api_url(self, config: SabnzbdConfig) -> str:
        base = str(config.base_url).rstrip("/")
        return base if base.endswith("/api") else f"{base}/api"

    async def _call(
        self,
        config: SabnzbdConfig,
        ctx: PluginContext,
        *,
        method: str = "GET",
        params: dict[str, Any],
        files: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        merged = dict(params)
        merged["apikey"] = config.api_key.get_secret_value().strip()
        merged["output"] = "json"
        resp = await ctx.http_client.request(
            method,
            self._api_url(config),
            params=merged,
            files=files,
        )
        if resp.status_code >= 400:
            raise DownloadClientProtocolError(
                f"SABnzbd returned HTTP {resp.status_code}.",
                code="SAB_HTTP_ERROR",
            )
        try:
            data = resp.json()
        except Exception as exc:
            raise DownloadClientProtocolError(
                "SABnzbd returned invalid JSON response.",
                code="SAB_INVALID_JSON",
            ) from exc
        if not isinstance(data, dict):
            raise DownloadClientProtocolError(
                "SABnzbd returned unexpected response structure.",
                code="SAB_INVALID_JSON",
            )
        if data.get("status") is False and data.get("error"):
            err_text = str(data["error"])
            code = "SAB_AUTH_FAILED" if "api key" in err_text.lower() else "SAB_API_ERROR"
            raise DownloadClientProtocolError(f"SABnzbd error: {err_text}", code=code)
        return data

    async def get_categories(
        self,
        config: SabnzbdConfig,
        ctx: PluginContext,
    ) -> list[str]:
        data = await self._call(
            config, ctx, params={"mode": "get_config", "section": "categories"}
        )
        cfg_block = data.get("config", data)
        raw_cats = cfg_block.get("categories", []) if isinstance(cfg_block, dict) else []
        names: list[str] = []
        if isinstance(raw_cats, list):
            for entry in raw_cats:
                if isinstance(entry, dict) and entry.get("name"):
                    name = str(entry["name"]).strip()
                    if name and name != "*" and name not in names:
                        names.append(name)
                elif isinstance(entry, str) and entry.strip() and entry.strip() != "*":
                    names.append(entry.strip())
        return sorted(names)

    async def test_connection(
        self,
        config: SabnzbdConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            ver_data = await self._call(config, ctx, params={"mode": "version"})
            version_str = str(ver_data.get("version") or "").strip()
            if not version_str:
                return ConnectionTestResult(
                    ok=False,
                    message="SABnzbd did not return a version string.",
                    details={"protocol": "usenet"},
                )
            if _parse_version_tuple(version_str) < _MIN_SAB_VERSION:
                min_s = ".".join(str(x) for x in _MIN_SAB_VERSION)
                return ConnectionTestResult(
                    ok=False,
                    message=f"SABnzbd v{version_str} is below minimum supported version {min_s}.",
                    details={"version": version_str, "protocol": "usenet"},
                )
            categories = await self.get_categories(config, ctx)
        except DownloadClientProtocolError as exc:
            return ConnectionTestResult(
                ok=False,
                message=str(exc),
                details={"code": exc.code, "protocol": "usenet"},
            )

        return ConnectionTestResult(
            ok=True,
            message=(
                f"Connected to SABnzbd v{version_str}; "
                f"{len(categories)} category(s) discovered."
            ),
            details={
                "version": version_str,
                "protocol": "usenet",
                "categories": categories,
            },
        )

    async def add_download(
        self,
        config: SabnzbdConfig,
        ctx: PluginContext,
        payload: ReleasePayload,
        options: DownloadOptions,
    ) -> DownloadSubmissionResult:
        pri = _PRIORITY_MAP.get(options.priority or config.default_priority, "0")
        params: dict[str, Any] = {
            "priority": "-2" if (options.paused or config.add_paused) else pri,
            "nzbname": options.title,
        }
        if options.category:
            params["cat"] = options.category

        files: dict[str, Any] | None = None
        if payload.kind == "nzb_bytes" and payload.content_bytes is not None:
            params["mode"] = "addfile"
            fname = payload.filename or "release.nzb"
            files = {"nzbfile": (fname, payload.content_bytes, "application/x-nzb")}
            method = "POST"
        elif payload.kind == "remote_url" and payload.remote_url:
            params["mode"] = "addurl"
            params["name"] = payload.remote_url
            method = "POST"
        else:
            raise DownloadClientProtocolError(
                f"Unsupported payload kind '{payload.kind}' for SABnzbd.",
                code="SAB_INVALID_PAYLOAD",
            )

        data = await self._call(config, ctx, method=method, params=params, files=files)
        nzo_ids = data.get("nzo_ids")
        if not isinstance(nzo_ids, list) or not nzo_ids:
            raise DownloadClientProtocolError(
                "SABnzbd did not return an nzo_id after NZB submission.",
                code="SAB_ADD_FAILED",
            )
        return DownloadSubmissionResult(
            external_id=str(nzo_ids[0]).strip(),
            status="queued",
            message="Submitted NZB to SABnzbd.",
        )

    async def get_queue(
        self,
        config: SabnzbdConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[DownloadQueueItem]:
        wanted = {c.strip().lower() for c in categories if c and c.strip()}
        data = await self._call(config, ctx, params={"mode": "queue"})
        queue_block = data.get("queue", {})
        slots = queue_block.get("slots", []) if isinstance(queue_block, dict) else []

        results: list[DownloadQueueItem] = []
        if not isinstance(slots, list):
            return results

        for slot in slots:
            if not isinstance(slot, dict):
                continue
            cat = str(slot.get("cat") or "").strip()
            if wanted and cat.lower() not in wanted:
                continue
            nzo_id = str(slot.get("nzo_id") or "").strip()
            if not nzo_id:
                continue

            raw_status = str(slot.get("status") or "").strip()
            st_lower = raw_status.lower()
            if st_lower == "paused":
                status = "paused"
            elif st_lower in ("downloading", "fetching", "grabbing"):
                status = "downloading"
            else:
                status = "queued"

            try:
                pct = round(min(100.0, max(0.0, float(slot.get("percentage") or 0.0))), 2)
            except (TypeError, ValueError):
                pct = 0.0

            results.append(
                DownloadQueueItem(
                    external_id=nzo_id,
                    title=str(slot.get("filename") or nzo_id),
                    protocol="usenet",
                    status=status,
                    progress_percent=pct,
                    category=cat or None,
                    output_path=None,
                    size_bytes=_parse_mb_to_bytes(slot.get("mb")),
                    remaining_bytes=_parse_mb_to_bytes(slot.get("mbleft")),
                    eta_seconds=_parse_timeleft(slot.get("timeleft")),
                    seeding_complete=True,
                    raw_state=raw_status,
                )
            )
        return results

    async def get_history(
        self,
        config: SabnzbdConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[DownloadHistoryItem]:
        wanted = {c.strip().lower() for c in categories if c and c.strip()}
        data = await self._call(config, ctx, params={"mode": "history", "limit": "100"})
        hist_block = data.get("history", {})
        slots = hist_block.get("slots", []) if isinstance(hist_block, dict) else []

        results: list[DownloadHistoryItem] = []
        if not isinstance(slots, list):
            return results

        for slot in slots:
            if not isinstance(slot, dict):
                continue
            cat = str(slot.get("category") or slot.get("cat") or "").strip()
            if wanted and cat.lower() not in wanted:
                continue
            nzo_id = str(slot.get("nzo_id") or "").strip()
            if not nzo_id:
                continue

            raw_status = str(slot.get("status") or "").strip().lower()
            if raw_status == "failed":
                status = "failed"
            elif raw_status == "completed":
                status = "completed"
            else:
                # Ignore still-unpacking/verifying/extracting intermediate history states
                continue

            fail_msg = str(slot.get("fail_message") or "").strip() or None
            if status == "failed" and not fail_msg:
                fail_msg = "SABnzbd reported download/unpack failure."

            storage = str(slot.get("storage") or "").strip() or None
            size_raw = slot.get("bytes")
            size_bytes = (
                int(size_raw) if isinstance(size_raw, (int, float)) and size_raw >= 0 else None
            )
            completed_raw = slot.get("completed")
            completed_at: datetime | None = None
            if isinstance(completed_raw, (int, float)) and completed_raw > 0:
                completed_at = datetime.fromtimestamp(float(completed_raw), tz=UTC)

            results.append(
                DownloadHistoryItem(
                    external_id=nzo_id,
                    title=str(slot.get("name") or nzo_id),
                    protocol="usenet",
                    status=status,
                    category=cat or None,
                    output_path=storage,
                    size_bytes=size_bytes,
                    failure_reason=fail_msg,
                    seeding_complete=True,
                    completed_at=completed_at,
                )
            )
        return results

    async def remove_download(
        self,
        config: SabnzbdConfig,
        ctx: PluginContext,
        external_id: str,
        *,
        delete_files: bool = False,
    ) -> bool:
        del_flag = "1" if delete_files else "0"
        await self._call(
            config,
            ctx,
            params={
                "mode": "queue",
                "name": "delete",
                "value": external_id,
                "del_files": del_flag,
            },
        )
        await self._call(
            config,
            ctx,
            params={
                "mode": "history",
                "name": "delete",
                "value": external_id,
                "del_files": del_flag,
            },
        )
        return True
