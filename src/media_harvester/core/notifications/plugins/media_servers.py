"""Built-in read-only media server library refresh hook plugins.

All 6 plugins strictly trigger targeted or library-scoped scan refreshes and NEVER
mutate user watch history, ratings, playlists, or server database metadata.
"""

from __future__ import annotations

import hashlib
import secrets
from typing import Any, ClassVar, Literal

import httpx
from pydantic import AnyHttpUrl, Field, SecretStr

from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.models import (
    MEDIA_SERVER_DEFAULT_TRIGGERS,
    NotificationEvent,
)
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    NotificationPlugin,
    NotificationTrigger,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)


def _coerce_event(event: Any) -> NotificationEvent:
    if isinstance(event, NotificationEvent):
        return event
    if isinstance(event, dict):
        return NotificationEvent.model_validate(event)
    raise ValueError(f"Unsupported notification event payload: {type(event).__name__}")


def _extract_scan_folders(event: NotificationEvent) -> list[str]:
    folders: list[str] = []
    for folder in event.folder_paths:
        if folder and folder not in folders:
            folders.append(folder)
    for path in event.file_paths:
        if path and path not in folders:
            folders.append(path)
    return folders


def _normalize_base_url(url: AnyHttpUrl) -> str:
    return str(url).rstrip("/")


def _raise_for_status_redacted(resp: httpx.Response, label: str) -> None:
    if resp.status_code >= 400:
        snippet = redact_string(resp.text[:300])
        raise RuntimeError(f"{label} returned HTTP {resp.status_code}: {snippet}")


# ---------------------------------------------------------------------------
# 1. Plex Media Server
# ---------------------------------------------------------------------------


class PlexNotificationConfig(PluginConfigSchema):
    base_url: AnyHttpUrl = Field(
        title="Plex Server URL",
        description="Base URL of your Plex Media Server (e.g., http://plex:32400).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:32400"}},
    )
    plex_token: SecretStr = Field(
        title="X-Plex-Token",
        description="Write-only Plex authentication token.",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    section_ids: list[str] = Field(
        default_factory=list,
        title="Library Section Keys (Optional)",
        description="Leave empty to auto-discover sections matching refreshed paths.",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify SSL Certificate",
        json_schema_extra={"x-ui": {"order": 4}},
    )


class PlexNotificationPlugin(NotificationPlugin[PlexNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.plex",
        name="Plex Media Server",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Triggers read-only targeted Plex library section scans on file updates.",
        capabilities={"read_only_scan": True, "targeted_path_refresh": True},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = PlexNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = True

    def _headers(self, config: PlexNotificationConfig) -> dict[str, str]:
        return {
            "X-Plex-Token": config.plex_token.get_secret_value(),
            "Accept": "application/json",
        }

    async def _fetch_sections(
        self,
        config: PlexNotificationConfig,
        ctx: PluginContext,
    ) -> list[dict[str, Any]]:
        url = f"{_normalize_base_url(config.base_url)}/library/sections"
        resp = await ctx.http_client.get(url, headers=self._headers(config))
        _raise_for_status_redacted(resp, "Plex")
        data = resp.json()
        container = data.get("MediaContainer", {}) if isinstance(data, dict) else {}
        raw_dirs = container.get("Directory", [])
        return raw_dirs if isinstance(raw_dirs, list) else []

    async def test_connection(
        self,
        config: PlexNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            sections = await self._fetch_sections(config, ctx)
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Plex connection failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Connected to Plex ({len(sections)} library section(s) found).",
            details={"section_count": len(sections)},
        )

    async def send(
        self,
        config: PlexNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        event = _coerce_event(payload)
        await self.send_event(config, ctx, event)

    async def send_event(
        self,
        config: PlexNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        base = _normalize_base_url(config.base_url)
        headers = self._headers(config)
        folders = _extract_scan_folders(ev)
        target_path = ev.folder_paths[0] if ev.folder_paths else (folders[0] if folders else None)

        section_keys: list[str] = [s.strip() for s in config.section_ids if s.strip()]
        if not section_keys:
            sections = await self._fetch_sections(config, ctx)
            matched: list[str] = []
            for sec in sections:
                key = str(sec.get("key") or "").strip()
                if not key:
                    continue
                locations = sec.get("Location", [])
                if target_path and isinstance(locations, list):
                    for loc in locations:
                        loc_path = str(loc.get("path") or "").rstrip("/")
                        if loc_path and (
                            target_path == loc_path or target_path.startswith(loc_path + "/")
                        ):
                            matched.append(key)
                            break
            if matched:
                section_keys = list(dict.fromkeys(matched))
            else:
                section_keys = [
                    str(sec.get("key")).strip() for sec in sections if sec.get("key") is not None
                ]

        refreshed: list[str] = []
        for key in section_keys:
            params: dict[str, str] = {}
            if target_path:
                params["path"] = target_path
            resp = await ctx.http_client.get(
                f"{base}/library/sections/{key}/refresh",
                headers=headers,
                params=params,
            )
            _raise_for_status_redacted(resp, f"Plex section {key} refresh")
            refreshed.append(key)

        return {"refreshed_sections": refreshed, "target_path": target_path}


# ---------------------------------------------------------------------------
# 2. Jellyfin / Emby
# ---------------------------------------------------------------------------


class JellyfinEmbyNotificationConfig(PluginConfigSchema):
    server_flavor: Literal["jellyfin", "emby"] = Field(
        default="jellyfin",
        title="Server Flavor",
        description="Select whether the target server is Jellyfin or Emby.",
        json_schema_extra={"x-ui": {"order": 1}},
    )
    base_url: AnyHttpUrl = Field(
        title="Server URL",
        description="Base URL of Jellyfin or Emby (e.g., http://jellyfin:8096).",
        json_schema_extra={"x-ui": {"order": 2, "placeholder": "http://localhost:8096"}},
    )
    api_key: SecretStr = Field(
        title="API Key",
        description="Write-only Jellyfin/Emby API key.",
        json_schema_extra={"x-ui": {"order": 3, "secret": True}},
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify SSL Certificate",
        json_schema_extra={"x-ui": {"order": 4}},
    )


class JellyfinEmbyNotificationPlugin(NotificationPlugin[JellyfinEmbyNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.jellyfin_emby",
        name="Jellyfin / Emby",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Triggers read-only Jellyfin or Emby library media update notifications.",
        capabilities={"read_only_scan": True, "targeted_path_refresh": True},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = JellyfinEmbyNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = True

    def _headers(self, config: JellyfinEmbyNotificationConfig) -> dict[str, str]:
        return {
            "X-Emby-Token": config.api_key.get_secret_value(),
            "Accept": "application/json",
        }

    async def test_connection(
        self,
        config: JellyfinEmbyNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        label = config.server_flavor.title()
        url = f"{_normalize_base_url(config.base_url)}/System/Info"
        try:
            resp = await ctx.http_client.get(url, headers=self._headers(config))
            _raise_for_status_redacted(resp, label)
            info = resp.json() if resp.content else {}
            server_name = info.get("ServerName") or label
            version = info.get("Version") or "unknown"
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"{label} connection failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Connected to {server_name} ({label} {version}).",
            details={"server_name": server_name, "version": version},
        )

    async def send(
        self,
        config: JellyfinEmbyNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: JellyfinEmbyNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        base = _normalize_base_url(config.base_url)
        headers = self._headers(config)
        label = config.server_flavor.title()

        update_type = "Created"
        if ev.trigger == "on_delete":
            update_type = "Deleted"
        elif ev.trigger in ("on_upgrade", "on_rename"):
            update_type = "Modified"

        paths = list(ev.file_paths)
        if not paths and ev.folder_paths:
            paths = list(ev.folder_paths)

        if paths:
            body = {"Updates": [{"Path": p, "UpdateType": update_type} for p in paths]}
            resp = await ctx.http_client.post(
                f"{base}/Library/Media/Updated",
                headers=headers,
                json=body,
            )
            _raise_for_status_redacted(resp, f"{label} Media/Updated")
            return {"endpoint": "/Library/Media/Updated", "updated_paths": paths}

        resp = await ctx.http_client.post(f"{base}/Library/Refresh", headers=headers)
        _raise_for_status_redacted(resp, f"{label} Library/Refresh")
        return {"endpoint": "/Library/Refresh", "updated_paths": []}


# ---------------------------------------------------------------------------
# 3. Navidrome (Subsonic API)
# ---------------------------------------------------------------------------


class NavidromeNotificationConfig(PluginConfigSchema):
    base_url: AnyHttpUrl = Field(
        title="Navidrome URL",
        description="Base URL of your Navidrome server (e.g., http://navidrome:4533).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:4533"}},
    )
    username: str = Field(
        min_length=1,
        title="Username",
        description="Navidrome / Subsonic API username.",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    password: SecretStr = Field(
        title="Password",
        description="Write-only Navidrome password used for salted Subsonic MD5 auth.",
        json_schema_extra={"x-ui": {"order": 3, "secret": True}},
    )
    client_name: str = Field(
        default="MediaHarvester",
        min_length=1,
        title="Subsonic Client Name",
        json_schema_extra={"x-ui": {"order": 4}},
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify SSL Certificate",
        json_schema_extra={"x-ui": {"order": 5}},
    )


class NavidromeNotificationPlugin(NotificationPlugin[NavidromeNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.navidrome",
        name="Navidrome",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Triggers read-only Navidrome music library scans via Subsonic startScan.",
        capabilities={"read_only_scan": True, "targeted_path_refresh": False},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = NavidromeNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = True

    def _auth_params(self, config: NavidromeNotificationConfig) -> dict[str, str]:
        salt = secrets.token_hex(6)
        raw = f"{config.password.get_secret_value()}{salt}".encode()
        # Subsonic API v1.16.1 mandates salted MD5 token authentication
        token = hashlib.md5(raw).hexdigest()
        return {
            "u": config.username,
            "t": token,
            "s": salt,
            "v": "1.16.1",
            "c": config.client_name,
            "f": "json",
        }

    def _validate_subsonic_payload(self, resp: httpx.Response, label: str) -> dict[str, Any]:
        _raise_for_status_redacted(resp, label)
        data = resp.json()
        sub = data.get("subsonic-response", {}) if isinstance(data, dict) else {}
        if sub.get("status") != "ok":
            err = sub.get("error", {})
            msg = err.get("message") if isinstance(err, dict) else str(sub)
            raise RuntimeError(f"Navidrome Subsonic error: {redact_string(str(msg))}")
        return sub

    async def test_connection(
        self,
        config: NavidromeNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        url = f"{_normalize_base_url(config.base_url)}/rest/ping.view"
        try:
            resp = await ctx.http_client.get(url, params=self._auth_params(config))
            sub = self._validate_subsonic_payload(resp, "Navidrome ping")
            version = sub.get("serverVersion") or sub.get("version") or "unknown"
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Navidrome connection failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Connected to Navidrome (Subsonic {version}).",
            details={"version": version},
        )

    async def send(
        self,
        config: NavidromeNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: NavidromeNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        _coerce_event(event)
        url = f"{_normalize_base_url(config.base_url)}/rest/startScan.view"
        resp = await ctx.http_client.get(url, params=self._auth_params(config))
        sub = self._validate_subsonic_payload(resp, "Navidrome startScan")
        return {"scan_status": sub.get("scanStatus", {})}


# ---------------------------------------------------------------------------
# 4. Audiobookshelf
# ---------------------------------------------------------------------------


class AudiobookshelfNotificationConfig(PluginConfigSchema):
    base_url: AnyHttpUrl = Field(
        title="Audiobookshelf URL",
        description="Base URL of Audiobookshelf (e.g., http://audiobookshelf:13378).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:13378"}},
    )
    api_token: SecretStr = Field(
        title="API Token",
        description="Write-only Audiobookshelf Bearer API token.",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    library_id: str = Field(
        default="",
        title="Library ID (Optional)",
        description="Specific Audiobookshelf library ID to scan; leave blank to scan all.",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify SSL Certificate",
        json_schema_extra={"x-ui": {"order": 4}},
    )


class AudiobookshelfNotificationPlugin(NotificationPlugin[AudiobookshelfNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.audiobookshelf",
        name="Audiobookshelf",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Triggers read-only Audiobookshelf library scans after audiobook/book imports.",
        capabilities={"read_only_scan": True, "targeted_path_refresh": False},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = AudiobookshelfNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = True

    def _headers(self, config: AudiobookshelfNotificationConfig) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {config.api_token.get_secret_value()}",
            "Accept": "application/json",
        }

    async def _fetch_libraries(
        self,
        config: AudiobookshelfNotificationConfig,
        ctx: PluginContext,
    ) -> list[dict[str, Any]]:
        url = f"{_normalize_base_url(config.base_url)}/api/libraries"
        resp = await ctx.http_client.get(url, headers=self._headers(config))
        _raise_for_status_redacted(resp, "Audiobookshelf")
        data = resp.json() if resp.content else {}
        libs = data.get("libraries", []) if isinstance(data, dict) else []
        return libs if isinstance(libs, list) else []

    async def test_connection(
        self,
        config: AudiobookshelfNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            libs = await self._fetch_libraries(config, ctx)
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Audiobookshelf connection failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Connected to Audiobookshelf ({len(libs)} library/libraries found).",
            details={"library_count": len(libs)},
        )

    async def send(
        self,
        config: AudiobookshelfNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: AudiobookshelfNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        _coerce_event(event)
        base = _normalize_base_url(config.base_url)
        headers = self._headers(config)
        lib_ids: list[str] = [config.library_id.strip()] if config.library_id.strip() else []
        if not lib_ids:
            libs = await self._fetch_libraries(config, ctx)
            lib_ids = [str(lib["id"]) for lib in libs if lib.get("id")]

        scanned: list[str] = []
        for lib_id in lib_ids:
            resp = await ctx.http_client.post(
                f"{base}/api/libraries/{lib_id}/scan",
                headers=headers,
            )
            _raise_for_status_redacted(resp, f"Audiobookshelf scan {lib_id}")
            scanned.append(lib_id)

        return {"scanned_libraries": scanned}


# ---------------------------------------------------------------------------
# 5. Kavita
# ---------------------------------------------------------------------------


class KavitaNotificationConfig(PluginConfigSchema):
    base_url: AnyHttpUrl = Field(
        title="Kavita URL",
        description="Base URL of your Kavita server (e.g., http://kavita:5000).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:5000"}},
    )
    api_key: SecretStr = Field(
        title="OPDS / Plugin API Key",
        description="Write-only Kavita API key exchanged for a short-lived JWT.",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    library_id: int | None = Field(
        default=None,
        ge=1,
        title="Library ID (Optional)",
        description="Fallback Kavita library ID when targeted folder scan is unavailable.",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify SSL Certificate",
        json_schema_extra={"x-ui": {"order": 4}},
    )


class KavitaNotificationPlugin(NotificationPlugin[KavitaNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.kavita",
        name="Kavita",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Triggers read-only Kavita folder or library scans for eBooks and comics.",
        capabilities={"read_only_scan": True, "targeted_path_refresh": True},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = KavitaNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = True

    async def _authenticate(
        self,
        config: KavitaNotificationConfig,
        ctx: PluginContext,
    ) -> str:
        url = f"{_normalize_base_url(config.base_url)}/api/Plugin/authenticate"
        resp = await ctx.http_client.post(
            url,
            params={
                "apiKey": config.api_key.get_secret_value(),
                "pluginName": "MediaHarvester",
            },
        )
        _raise_for_status_redacted(resp, "Kavita authenticate")
        data = resp.json() if resp.content else {}
        token = data.get("token") if isinstance(data, dict) else None
        if not token or not isinstance(token, str):
            raise RuntimeError("Kavita authenticate did not return a JWT token.")
        return str(token)

    async def test_connection(
        self,
        config: KavitaNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            jwt = await self._authenticate(config, ctx)
            resp = await ctx.http_client.get(
                f"{_normalize_base_url(config.base_url)}/api/Library/libraries",
                headers={"Authorization": f"Bearer {jwt}", "Accept": "application/json"},
            )
            _raise_for_status_redacted(resp, "Kavita libraries")
            libs = resp.json() if resp.content else []
            count = len(libs) if isinstance(libs, list) else 0
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Kavita connection failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Connected to Kavita ({count} library/libraries found).",
            details={"library_count": count},
        )

    async def send(
        self,
        config: KavitaNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: KavitaNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        base = _normalize_base_url(config.base_url)
        jwt = await self._authenticate(config, ctx)
        headers = {"Authorization": f"Bearer {jwt}", "Accept": "application/json"}

        folder_path = ev.folder_paths[0] if ev.folder_paths else None
        if folder_path:
            resp = await ctx.http_client.post(
                f"{base}/api/Library/scan-folder",
                headers=headers,
                json={
                    "folderPath": folder_path,
                    "apiKey": config.api_key.get_secret_value(),
                },
            )
            _raise_for_status_redacted(resp, "Kavita scan-folder")
            return {"endpoint": "/api/Library/scan-folder", "folder_path": folder_path}

        if config.library_id is not None:
            resp = await ctx.http_client.post(
                f"{base}/api/Library/scan",
                headers=headers,
                params={"libraryId": str(config.library_id)},
            )
            _raise_for_status_redacted(resp, "Kavita library scan")
            return {"endpoint": "/api/Library/scan", "library_id": config.library_id}

        resp = await ctx.http_client.post(f"{base}/api/Library/scan-all", headers=headers)
        _raise_for_status_redacted(resp, "Kavita scan-all")
        return {"endpoint": "/api/Library/scan-all"}


# ---------------------------------------------------------------------------
# 6. Komga
# ---------------------------------------------------------------------------


class KomgaNotificationConfig(PluginConfigSchema):
    base_url: AnyHttpUrl = Field(
        title="Komga URL",
        description="Base URL of your Komga server (e.g., http://komga:25600).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:25600"}},
    )
    api_key: SecretStr | None = Field(
        default=None,
        title="API Key (Recommended)",
        description="Write-only Komga X-API-Key header token.",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    username: str = Field(
        default="",
        title="Username (Optional Basic Auth)",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    password: SecretStr | None = Field(
        default=None,
        title="Password (Optional Basic Auth)",
        json_schema_extra={"x-ui": {"order": 4, "secret": True}},
    )
    library_id: str = Field(
        default="",
        title="Library ID (Optional)",
        description="Specific Komga library ID to scan; leave blank to scan all.",
        json_schema_extra={"x-ui": {"order": 5}},
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify SSL Certificate",
        json_schema_extra={"x-ui": {"order": 6}},
    )


class KomgaNotificationPlugin(NotificationPlugin[KomgaNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.komga",
        name="Komga",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Triggers read-only Komga library scans for eBooks, manga, and comics.",
        capabilities={"read_only_scan": True, "targeted_path_refresh": False},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = KomgaNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = MEDIA_SERVER_DEFAULT_TRIGGERS
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = True

    def _request_auth(
        self,
        config: KomgaNotificationConfig,
    ) -> tuple[dict[str, str], tuple[str, str] | None]:
        headers = {"Accept": "application/json"}
        if config.api_key and config.api_key.get_secret_value():
            headers["X-API-Key"] = config.api_key.get_secret_value()
            return headers, None
        if config.username and config.password:
            return headers, (config.username, config.password.get_secret_value())
        return headers, None

    async def _fetch_libraries(
        self,
        config: KomgaNotificationConfig,
        ctx: PluginContext,
    ) -> list[dict[str, Any]]:
        headers, auth = self._request_auth(config)
        kwargs: dict[str, Any] = {"headers": headers}
        if auth is not None:
            kwargs["auth"] = auth
        resp = await ctx.http_client.get(
            f"{_normalize_base_url(config.base_url)}/api/v1/libraries",
            **kwargs,
        )
        _raise_for_status_redacted(resp, "Komga")
        data = resp.json() if resp.content else []
        return data if isinstance(data, list) else []

    async def test_connection(
        self,
        config: KomgaNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            libs = await self._fetch_libraries(config, ctx)
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Komga connection failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Connected to Komga ({len(libs)} library/libraries found).",
            details={"library_count": len(libs)},
        )

    async def send(
        self,
        config: KomgaNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: KomgaNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        _coerce_event(event)
        base = _normalize_base_url(config.base_url)
        headers, auth = self._request_auth(config)
        lib_ids: list[str] = [config.library_id.strip()] if config.library_id.strip() else []
        if not lib_ids:
            libs = await self._fetch_libraries(config, ctx)
            lib_ids = [str(lib["id"]) for lib in libs if lib.get("id")]

        scanned: list[str] = []
        kwargs: dict[str, Any] = {"headers": headers}
        if auth is not None:
            kwargs["auth"] = auth
        for lib_id in lib_ids:
            resp = await ctx.http_client.post(
                f"{base}/api/v1/libraries/{lib_id}/scan",
                **kwargs,
            )
            _raise_for_status_redacted(resp, f"Komga scan {lib_id}")
            scanned.append(lib_id)

        return {"scanned_libraries": scanned}
