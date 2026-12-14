"""Built-in qBittorrent WebUI API v2 DownloadClientPlugin (delegation-only)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar, Literal

import httpx
from pydantic import AnyHttpUrl, Field, SecretStr, field_validator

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

# In-memory session cookie cache keyed by plugin instance_id ("SID=..." or "QBT_SID_<port>=...")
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


def _extract_session_cookie(resp: httpx.Response, http_client: httpx.AsyncClient) -> str:
    """Extract qBittorrent session cookie (`SID` or v5.2+ `QBT_SID_<port>`) as `name=value`."""
    for cookie_store in (resp.cookies, http_client.cookies):
        for name, value in cookie_store.items():
            upper = name.upper()
            if value and (upper == "SID" or upper.startswith("QBT_SID")):
                return f"{name}={value}"
    for name, value in resp.cookies.items():
        if value:
            return f"{name}={value}"
    return ""


def _clear_client_session_cookies(http_client: httpx.AsyncClient) -> None:
    stale_names = [
        name
        for name, _ in http_client.cookies.items()
        if name.upper() == "SID" or name.upper().startswith("QBT_SID")
    ]
    for name in stale_names:
        http_client.cookies.delete(name)


def _safe_json(resp: httpx.Response) -> Any:
    if resp.status_code == 204 or not resp.content:
        return None
    return resp.json()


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
    api_key: SecretStr | None = Field(
        default=None,
        title="API Key (Optional)",
        description=(
            "Write-only qBittorrent v5.2+ WebUI API key (sent via Authorization: Bearer). "
            "Takes precedence over username/password; leave blank when unused."
        ),
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    username: str = Field(
        default="",
        max_length=128,
        title="Username (Optional)",
        description=(
            "Optional qBittorrent WebUI username. Leave blank when authentication is "
            "disabled on local services or when using an API key."
        ),
        json_schema_extra={"x-ui": {"order": 3}},
    )
    password: SecretStr | None = Field(
        default=None,
        title="Password (Optional)",
        description=(
            "Optional write-only qBittorrent WebUI password. Leave blank when authentication "
            "is disabled on local services or when using an API key."
        ),
        json_schema_extra={"x-ui": {"order": 4, "secret": True}},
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

    @field_validator("api_key", mode="before")
    @classmethod
    def _empty_api_key_to_none(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            return value if value.get_secret_value().strip() else None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("password", mode="before")
    @classmethod
    def _empty_password_to_none(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            return value if value.get_secret_value() != "" else None
        if isinstance(value, str) and value == "":
            return None
        return value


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
            "Built-in qBittorrent WebUI API v2 download client with optional authentication "
            "(API key, username/password with transparent session re-authentication, or "
            "unauthenticated local access), category/tag assignment, seed limits, and "
            "seeding-safe removal."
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

    def _get_api_key(self, config: QBittorrentConfig) -> str | None:
        if config.api_key is None:
            return None
        raw = config.api_key.get_secret_value().strip()
        if not raw:
            return None
        if raw.lower().startswith("bearer "):
            raw = raw[7:].strip()
        return raw or None

    def _auth_mode(self, config: QBittorrentConfig) -> Literal["api_key", "credentials", "none"]:
        if self._get_api_key(config) is not None:
            return "api_key"
        if config.username.strip():
            return "credentials"
        return "none"

    async def _login(
        self,
        config: QBittorrentConfig,
        ctx: PluginContext,
    ) -> str:
        _clear_client_session_cookies(ctx.http_client)
        password_val = config.password.get_secret_value() if config.password is not None else ""
        resp = await ctx.http_client.post(
            self._endpoint(config, "/api/v2/auth/login"),
            data={
                "username": config.username,
                "password": password_val,
            },
        )
        # qBittorrent <5.2 returns HTTP 200 with "Ok." (or "Fails." on bad credentials).
        # qBittorrent >=5.2 returns HTTP 204 No Content on success, 401 on bad credentials,
        # and 403 when IP-banned.
        if resp.status_code == 204:
            login_ok = True
        elif 200 <= resp.status_code < 300:
            body = resp.text.strip().lower()
            login_ok = body in ("ok.", "")
        else:
            login_ok = False

        if not login_ok:
            raise DownloadClientProtocolError(
                f"qBittorrent authentication failed (HTTP {resp.status_code}).",
                code="QBIT_AUTH_FAILED",
            )
        cookie = _extract_session_cookie(resp, ctx.http_client)
        if cookie:
            _SESSION_SID_CACHE[ctx.instance_id] = cookie
        return cookie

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
        mode = self._auth_mode(config)
        headers: dict[str, str] | None = None

        if mode == "api_key":
            api_key = self._get_api_key(config)
            assert api_key is not None
            headers = {"Authorization": f"Bearer {api_key}"}
        elif mode == "credentials":
            cookie = _SESSION_SID_CACHE.get(ctx.instance_id)
            if not cookie:
                cookie = await self._login(config, ctx)
            if cookie:
                headers = {"Cookie": cookie}

        resp = await ctx.http_client.request(
            method,
            self._endpoint(config, path),
            params=params,
            data=data,
            files=files,
            headers=headers,
        )
        if resp.status_code in (401, 403):
            if mode == "credentials":
                # Session cookie expired — re-authenticate transparently and retry once
                _SESSION_SID_CACHE.pop(ctx.instance_id, None)
                cookie = await self._login(config, ctx)
                retry_headers = {"Cookie": cookie} if cookie else None
                resp = await ctx.http_client.request(
                    method,
                    self._endpoint(config, path),
                    params=params,
                    data=data,
                    files=files,
                    headers=retry_headers,
                )
            elif mode == "api_key":
                raise DownloadClientProtocolError(
                    f"qBittorrent API key authentication failed (HTTP {resp.status_code}).",
                    code="QBIT_AUTH_FAILED",
                )
            else:
                raise DownloadClientProtocolError(
                    f"qBittorrent requires authentication (HTTP {resp.status_code}). "
                    "Configure an API key or username/password, or enable local auth bypass.",
                    code="QBIT_AUTH_FAILED",
                )

        if resp.status_code in (401, 403):
            raise DownloadClientProtocolError(
                f"qBittorrent authentication failed (HTTP {resp.status_code}).",
                code="QBIT_AUTH_FAILED",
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
        payload = _safe_json(resp)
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
            _clear_client_session_cookies(ctx.http_client)
            auth_mode = self._auth_mode(config)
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
                "auth_mode": auth_mode,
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
            existing_items = _safe_json(existing_resp)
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
            items = _safe_json(info_resp)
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
                data = _safe_json(resp)
                if isinstance(data, list):
                    raw_items.extend(x for x in data if isinstance(x, dict))
        else:
            resp = await self._request(config, ctx, "GET", "/api/v2/torrents/info")
            data = _safe_json(resp)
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
