"""Built-in qBittorrent WebUI API v2 DownloadClientPlugin (delegation-only)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

import httpx
from pydantic import AnyHttpUrl, Field, SecretStr

from media_harvester.core.downloads.models import (
    BaseDownloadClientConfig,
    DownloadClientProtocolError,
)
from media_harvester.core.indexers.bencode import normalize_info_hash
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    DownloadClientCapabilities,
    DownloadClientPlugin,
    DownloadOptions,
    DownloadProtocol,
    DownloadQueueItem,
    DownloadSubmissionResult,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
    ReleasePayload,
)

_MIN_WEBAPI_VERSION = (2, 8, 3)

# In-memory SID session cache keyed by plugin instance_id
_SESSION_SID_CACHE: dict[str, str] = {}

_DOWNLOADING_STATES = frozenset(
    {
        "downloading",
        "metadl",
        "forceddl",
        "allocating",
        "checkingdl",
        "queueddl",
        "stalleddl",
        "checkingresumedata",
        "moving",
    }
)
_PAUSED_STATES = frozenset({"pauseddl", "stoppeddl"})
_SEEDING_ACTIVE_STATES = frozenset(
    {"uploading", "forcedup", "stalledup", "queuedup", "checkingup"}
)
_SEEDING_COMPLETE_STATES = frozenset({"pausedup", "stoppedup"})
_FAILED_STATES = frozenset({"error", "missingfiles"})


def clear_qbittorrent_session_cache(instance_id: str | None = None) -> None:
    if instance_id is None:
        _SESSION_SID_CACHE.clear()
    else:
        _SESSION_SID_CACHE.pop(instance_id, None)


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


class QBittorrentConfig(BaseDownloadClientConfig):
    """Declarative configuration for built-in qBittorrent WebUI API v2 download clients."""

    base_url: AnyHttpUrl = Field(
        title="qBittorrent URL",
        description="Base URL of the qBittorrent WebUI (e.g., http://qbittorrent:8080).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:8080"}},
    )
    username: str = Field(
        default="admin",
        max_length=128,
        title="Username",
        description="qBittorrent WebUI username.",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    password: SecretStr = Field(
        title="Password",
        description="Write-only qBittorrent WebUI password.",
        json_schema_extra={"x-ui": {"order": 3, "secret": True}},
    )
    sequential_download: bool = Field(
        default=False,
        title="Sequential Download",
        description="Request sequential piece downloading by default.",
        json_schema_extra={"x-ui": {"order": 35}},
    )
    first_last_piece_prio: bool = Field(
        default=False,
        title="Prioritize First & Last Pieces",
        description="Request first and last piece priority by default.",
        json_schema_extra={"x-ui": {"order": 36}},
    )


class QBittorrentClientPlugin(DownloadClientPlugin[QBittorrentConfig]):
    """Built-in qBittorrent WebUI API v2 client dogfooding DownloadClientPlugin."""

    protocol: ClassVar[DownloadProtocol] = "torrent"
    client_capabilities: ClassVar[DownloadClientCapabilities] = DownloadClientCapabilities(
        supports_categories=True,
        supports_tags=True,
        supports_priority=False,
        supports_paused_start=True,
        supports_seed_limits=True,
        supports_remove_with_data=True,
        supports_history=False,
    )
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="qbittorrent",
        name="qBittorrent (Torrent)",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="download_clients",
        author="Media Harvester Core",
        description=(
            "Built-in qBittorrent WebUI API v2 download client with transparent session "
            "re-authentication, category/tag assignment, seed limits, and seeding-safe removal."
        ),
        capabilities={
            "protocol": "torrent",
            "supports_categories": True,
            "supports_seed_limits": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = QBittorrentConfig

    def _endpoint(self, config: QBittorrentConfig, path: str) -> str:
        return f"{str(config.base_url).rstrip('/')}/{path.lstrip('/')}"

    async def _login(
        self,
        config: QBittorrentConfig,
        ctx: PluginContext,
    ) -> str:
        resp = await ctx.http_client.post(
            self._endpoint(config, "/api/v2/auth/login"),
            data={
                "username": config.username,
                "password": config.password.get_secret_value(),
            },
        )
        if resp.status_code == 403 or resp.text.strip().lower() != "ok.":
            raise DownloadClientProtocolError(
                f"qBittorrent authentication failed (HTTP {resp.status_code}).",
                code="QBIT_AUTH_FAILED",
            )
        sid = resp.cookies.get("SID") or ctx.http_client.cookies.get("SID") or ""
        if sid:
            _SESSION_SID_CACHE[ctx.instance_id] = sid
        return sid

    async def _request(
        self,
        config: QBittorrentConfig,
        ctx: PluginContext,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> httpx.Response:
        sid = _SESSION_SID_CACHE.get(ctx.instance_id)
        if not sid:
            sid = await self._login(config, ctx)

        headers = {"Cookie": f"SID={sid}"} if sid else None
        resp = await ctx.http_client.request(
            method,
            self._endpoint(config, path),
            params=params,
            data=data,
            files=files,
            headers=headers,
        )
        if resp.status_code == 403:
            # Session SID expired — re-authenticate transparently and retry once
            _SESSION_SID_CACHE.pop(ctx.instance_id, None)
            sid = await self._login(config, ctx)
            headers = {"Cookie": f"SID={sid}"} if sid else None
            resp = await ctx.http_client.request(
                method,
                self._endpoint(config, path),
                params=params,
                data=data,
                files=files,
                headers=headers,
            )

        if resp.status_code >= 400:
            raise DownloadClientProtocolError(
                f"qBittorrent {path} returned HTTP {resp.status_code}.",
                code="QBIT_HTTP_ERROR",
            )
        return resp

    async def get_categories(
        self,
        config: QBittorrentConfig,
        ctx: PluginContext,
    ) -> list[str]:
        resp = await self._request(config, ctx, "GET", "/api/v2/torrents/categories")
        payload = resp.json()
        if isinstance(payload, dict):
            return sorted(str(k) for k in payload)
        return []

    async def test_connection(
        self,
        config: QBittorrentConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            _SESSION_SID_CACHE.pop(ctx.instance_id, None)
            await self._login(config, ctx)
            ver_resp = await self._request(config, ctx, "GET", "/api/v2/app/webapiVersion")
            version_str = ver_resp.text.strip()
            parsed = _parse_version_tuple(version_str)
            if parsed < _MIN_WEBAPI_VERSION:
                min_s = ".".join(str(x) for x in _MIN_WEBAPI_VERSION)
                return ConnectionTestResult(
                    ok=False,
                    message=(
                        f"qBittorrent WebUI API v{version_str} is below minimum "
                        f"supported version {min_s}."
                    ),
                    details={"webapi_version": version_str, "protocol": "torrent"},
                )
            categories = await self.get_categories(config, ctx)
        except DownloadClientProtocolError as exc:
            return ConnectionTestResult(
                ok=False,
                message=str(exc),
                details={"code": exc.code, "protocol": "torrent"},
            )

        return ConnectionTestResult(
            ok=True,
            message=(
                f"Connected to qBittorrent (WebUI API v{version_str}); "
                f"{len(categories)} category(s) discovered."
            ),
            details={
                "webapi_version": version_str,
                "protocol": "torrent",
                "categories": categories,
            },
        )

    async def add_download(
        self,
        config: QBittorrentConfig,
        ctx: PluginContext,
        payload: ReleasePayload,
        options: DownloadOptions,
    ) -> DownloadSubmissionResult:
        expected_hash = normalize_info_hash(payload.info_hash)

        # Duplicate torrent check: attach cleanly if info_hash already exists in qBittorrent
        if expected_hash:
            existing_resp = await self._request(
                config,
                ctx,
                "GET",
                "/api/v2/torrents/info",
                params={"hashes": expected_hash},
            )
            existing_items = existing_resp.json()
            if isinstance(existing_items, list) and existing_items:
                return DownloadSubmissionResult(
                    external_id=expected_hash,
                    status="attached_existing",
                    message="Torrent already exists in qBittorrent; attached tracking cleanly.",
                )

        form_data: dict[str, Any] = {}
        if options.category:
            form_data["category"] = options.category
        if options.tags:
            form_data["tags"] = ",".join(options.tags)
        if options.paused or config.add_paused:
            form_data["paused"] = "true"
        if options.sequential or config.sequential_download:
            form_data["sequentialDownload"] = "true"
        if options.first_last_piece_prio or config.first_last_piece_prio:
            form_data["firstLastPiecePrio"] = "true"
        if options.ratio_limit is not None:
            form_data["ratioLimit"] = str(options.ratio_limit)
        if options.seeding_time_limit_minutes is not None:
            form_data["seedingTimeLimit"] = str(options.seeding_time_limit_minutes)

        files: dict[str, Any] | None = None
        if payload.kind == "torrent_bytes" and payload.content_bytes is not None:
            fname = payload.filename or "release.torrent"
            files = {"torrents": (fname, payload.content_bytes, "application/x-bittorrent")}
        elif payload.kind == "magnet_uri" and payload.magnet_uri:
            form_data["urls"] = payload.magnet_uri
        elif payload.kind == "remote_url" and payload.remote_url:
            form_data["urls"] = payload.remote_url
        else:
            raise DownloadClientProtocolError(
                f"Unsupported payload kind '{payload.kind}' for qBittorrent.",
                code="QBIT_INVALID_PAYLOAD",
            )

        add_resp = await self._request(
            config,
            ctx,
            "POST",
            "/api/v2/torrents/add",
            data=form_data,
            files=files,
        )
        if add_resp.text.strip().lower().startswith("fail"):
            raise DownloadClientProtocolError(
                f"qBittorrent rejected torrent submission: {add_resp.text.strip()}",
                code="QBIT_ADD_FAILED",
            )

        external_id = expected_hash
        if not external_id:
            # Fallback: look up newest torrent in category
            info_params = {"category": options.category} if options.category else None
            info_resp = await self._request(
                config, ctx, "GET", "/api/v2/torrents/info", params=info_params
            )
            items = info_resp.json()
            if isinstance(items, list) and items:
                raw_hash = str(items[0].get("hash") or "").strip().lower()
                external_id = raw_hash or f"qbit-{options.title[:32]}"
            else:
                external_id = f"qbit-{options.title[:32]}"

        return DownloadSubmissionResult(
            external_id=external_id,
            status="queued",
            message="Submitted torrent to qBittorrent.",
        )

    async def get_queue(
        self,
        config: QBittorrentConfig,
        ctx: PluginContext,
        categories: Sequence[str] = (),
    ) -> list[DownloadQueueItem]:
        cat_list = [c.strip() for c in categories if c and c.strip()]
        raw_items: list[dict[str, Any]] = []
        if cat_list:
            for cat in cat_list:
                resp = await self._request(
                    config, ctx, "GET", "/api/v2/torrents/info", params={"category": cat}
                )
                data = resp.json()
                if isinstance(data, list):
                    raw_items.extend(x for x in data if isinstance(x, dict))
        else:
            resp = await self._request(config, ctx, "GET", "/api/v2/torrents/info")
            data = resp.json()
            if isinstance(data, list):
                raw_items.extend(x for x in data if isinstance(x, dict))

        seen_hashes: set[str] = set()
        results: list[DownloadQueueItem] = []
        for item in raw_items:
            ext_id = str(item.get("hash") or "").strip().lower()
            if not ext_id or ext_id in seen_hashes:
                continue
            seen_hashes.add(ext_id)

            raw_state = str(item.get("state") or "").strip()
            state_lower = raw_state.lower()
            progress_raw = float(item.get("progress") or 0.0)
            progress_pct = round(min(100.0, max(0.0, progress_raw * 100.0)), 2)

            warnings: list[str] = []
            failure_reason: str | None = None
            seeding_complete = False

            if state_lower in _FAILED_STATES:
                status = "failed"
                failure_reason = (
                    "qBittorrent reports missing torrent files."
                    if state_lower == "missingfiles"
                    else f"qBittorrent reported torrent error state ({raw_state})."
                )
                warnings.append(failure_reason)
            elif state_lower in _SEEDING_COMPLETE_STATES and progress_pct >= 99.9:
                status = "completed"
                seeding_complete = True
            elif state_lower in _SEEDING_ACTIVE_STATES or progress_pct >= 99.9:
                status = "completed"
                seeding_complete = False
            elif state_lower in _PAUSED_STATES:
                status = "paused"
            elif state_lower in _DOWNLOADING_STATES:
                status = "downloading"
                if state_lower == "stalleddl":
                    warnings.append("Torrent download is stalled (no active peers).")
            else:
                status = "queued"

            size_val = item.get("total_size") or item.get("size")
            size_bytes = (
                int(size_val)
                if isinstance(size_val, (int, float)) and size_val >= 0
                else None
            )
            rem_val = item.get("amount_left")
            remaining_bytes = (
                int(rem_val) if isinstance(rem_val, (int, float)) and rem_val >= 0 else None
            )
            eta_raw = item.get("eta")
            eta_seconds = (
                int(eta_raw)
                if isinstance(eta_raw, (int, float)) and 0 <= int(eta_raw) < 8_640_000
                else None
            )
            raw_out = str(item.get("content_path") or item.get("save_path") or "").strip()
            output_path = raw_out or None
            cat_val = str(item.get("category") or "").strip() or None

            results.append(
                DownloadQueueItem(
                    external_id=ext_id,
                    title=str(item.get("name") or ext_id),
                    protocol="torrent",
                    status=status,
                    progress_percent=progress_pct,
                    category=cat_val,
                    output_path=output_path,
                    size_bytes=size_bytes,
                    remaining_bytes=remaining_bytes,
                    eta_seconds=eta_seconds,
                    seeding_complete=seeding_complete,
                    failure_reason=failure_reason,
                    warnings=warnings,
                    raw_state=raw_state,
                )
            )
        return results

    async def remove_download(
        self,
        config: QBittorrentConfig,
        ctx: PluginContext,
        external_id: str,
        *,
        delete_files: bool = False,
    ) -> bool:
        await self._request(
            config,
            ctx,
            "POST",
            "/api/v2/torrents/delete",
            data={
                "hashes": external_id.strip().lower(),
                "deleteFiles": "true" if delete_files else "false",
            },
        )
        return True
