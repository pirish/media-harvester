"""Built-in messaging, webhook, email, and boot-opt-in custom script notification plugins."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any, ClassVar, Literal

import httpx
from pydantic import AnyHttpUrl, Field, SecretStr, field_validator

from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.models import NotificationEvent
from media_harvester.core.plugins.contracts import (
    ALL_NOTIFICATION_TRIGGERS,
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


def _raise_for_status_redacted(resp: httpx.Response, label: str) -> None:
    if resp.status_code >= 400:
        snippet = redact_string(resp.text[:300])
        raise RuntimeError(f"{label} returned HTTP {resp.status_code}: {snippet}")


def _format_event_title(ev: NotificationEvent) -> str:
    label = ev.trigger.replace("on_", "").replace("_", " ").title()
    prefix = f"[{ev.media_type.upper()}] {label}"
    if ev.coalesced_count > 1:
        return f"{prefix} ({ev.coalesced_count} items)"
    if ev.item_summary.title:
        return f"{prefix}: {ev.item_summary.title}"
    if ev.health_check_key:
        return f"{prefix}: {ev.health_check_key}"
    return prefix


def _format_event_body(ev: NotificationEvent) -> str:
    lines: list[str] = []
    if ev.message:
        lines.append(ev.message)
    if ev.release_summary.release_title and ev.release_summary.release_title not in ev.message:
        lines.append(f"Release: {ev.release_summary.release_title}")
    quality_label = ev.release_summary.quality_title or ev.release_summary.quality_id
    if quality_label:
        lines.append(f"Quality: {quality_label}")
    if ev.folder_paths:
        lines.append(f"Folder: {ev.folder_paths[0]}")
    if ev.coalesced_count > 1:
        lines.append(f"Coalesced Events: {ev.coalesced_count}")
    if ev.health_check_key:
        lines.append(f"Check: {ev.health_check_key} ({ev.health_severity or 'unknown'})")
    if ev.tags:
        lines.append(f"Tags: {', '.join(ev.tags)}")
    return "\n".join(lines) if lines else f"{ev.trigger} ({ev.media_type})"


def _trigger_color(trigger: str) -> int:
    if trigger in ("on_import", "on_upgrade", "on_health_restored"):
        return 0x16A34A  # green
    if trigger in ("on_download_failed", "on_health_issue"):
        return 0xDC2626  # red
    if trigger in ("on_manual_interaction_required", "on_delete"):
        return 0xD97706  # amber
    return 0x2563EB  # blue


# ---------------------------------------------------------------------------
# 1. Generic HTTP Webhook
# ---------------------------------------------------------------------------


class WebhookNotificationConfig(PluginConfigSchema):
    url: AnyHttpUrl = Field(
        title="Webhook URL",
        description="Destination HTTP(S) endpoint receiving JSON notification payloads.",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "https://example.com/hook"}},
    )
    method: Literal["POST", "PUT"] = Field(
        default="POST",
        title="HTTP Method",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    custom_headers: dict[str, str] = Field(
        default_factory=dict,
        title="Custom Headers (JSON Object)",
        description="Optional extra HTTP headers sent with each webhook request.",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    hmac_secret: SecretStr | None = Field(
        default=None,
        title="HMAC-SHA256 Secret (Optional)",
        description="Signs raw JSON payload in X-Harvester-Signature: sha256=<digest>.",
        json_schema_extra={"x-ui": {"order": 4, "secret": True}},
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify SSL Certificate",
        json_schema_extra={"x-ui": {"order": 5}},
    )

    @field_validator("custom_headers", mode="before")
    @classmethod
    def _coerce_custom_headers(cls, value: Any) -> dict[str, str]:
        if value is None or value == "":
            return {}
        if isinstance(value, str):
            loaded = json.loads(value)
            if not isinstance(loaded, dict):
                raise ValueError("custom_headers must be a JSON object of string key-value pairs")
            return {str(k): str(v) for k, v in loaded.items()}
        if isinstance(value, dict):
            return {str(k): str(v) for k, v in value.items()}
        raise ValueError("custom_headers must be a mapping of header names to values")


class WebhookNotificationPlugin(NotificationPlugin[WebhookNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.webhook",
        name="Generic HTTP Webhook",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Sends structured JSON payloads with optional HMAC-SHA256 signing.",
        capabilities={"supports_hmac": True},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = WebhookNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ALL_NOTIFICATION_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = (
        "on_import",
        "on_upgrade",
        "on_download_failed",
        "on_health_issue",
    )
    default_debounce_seconds: ClassVar[float] = 0.0
    supports_path_mapping: ClassVar[bool] = False

    async def _post_payload(
        self,
        config: WebhookNotificationConfig,
        ctx: PluginContext,
        trigger: str,
        body_dict: dict[str, Any],
    ) -> httpx.Response:
        raw_bytes = json.dumps(body_dict, separators=(",", ":"), sort_keys=True).encode("utf-8")
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "X-Harvester-Event": trigger,
        }
        for k, v in config.custom_headers.items():
            if k.strip():
                headers[k.strip()] = str(v)
        if config.hmac_secret and config.hmac_secret.get_secret_value():
            digest = hmac.new(
                config.hmac_secret.get_secret_value().encode("utf-8"),
                raw_bytes,
                hashlib.sha256,
            ).hexdigest()
            headers["X-Harvester-Signature"] = f"sha256={digest}"

        resp = await ctx.http_client.request(
            config.method,
            str(config.url),
            content=raw_bytes,
            headers=headers,
        )
        _raise_for_status_redacted(resp, "Webhook")
        return resp

    async def test_connection(
        self,
        config: WebhookNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            resp = await self._post_payload(
                config,
                ctx,
                "test",
                {
                    "event": "test",
                    "source": "media-harvester",
                    "message": "Media Harvester webhook connectivity test.",
                },
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Webhook test failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Webhook test succeeded (HTTP {resp.status_code}).",
            details={"status_code": resp.status_code},
        )

    async def send(
        self,
        config: WebhookNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self._post_payload(config, ctx, event_name, payload)

    async def send_event(
        self,
        config: WebhookNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        resp = await self._post_payload(config, ctx, ev.trigger, ev.model_dump(mode="json"))
        return {"status_code": resp.status_code}


# ---------------------------------------------------------------------------
# 2. Discord Webhook
# ---------------------------------------------------------------------------


class DiscordNotificationConfig(PluginConfigSchema):
    webhook_url: SecretStr = Field(
        title="Discord Webhook URL",
        description="Write-only Discord channel webhook URL.",
        json_schema_extra={"x-ui": {"order": 1, "secret": True}},
    )
    username: str = Field(
        default="Media Harvester",
        min_length=1,
        max_length=80,
        title="Bot Display Name",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    avatar_url: str = Field(
        default="",
        title="Avatar URL (Optional)",
        json_schema_extra={"x-ui": {"order": 3}},
    )


class DiscordNotificationPlugin(NotificationPlugin[DiscordNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.discord",
        name="Discord",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Posts rich formatted embeds to a Discord channel webhook.",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = DiscordNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ALL_NOTIFICATION_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = (
        "on_import",
        "on_upgrade",
        "on_download_failed",
        "on_manual_interaction_required",
        "on_health_issue",
        "on_health_restored",
    )
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = False

    def _build_payload(
        self,
        config: DiscordNotificationConfig,
        *,
        title: str,
        description: str,
        color: int,
        fields: list[dict[str, Any]],
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        embed: dict[str, Any] = {
            "title": title[:256],
            "description": description[:2000],
            "color": color,
            "fields": fields[:10],
        }
        if timestamp:
            embed["timestamp"] = timestamp
        payload: dict[str, Any] = {
            "username": config.username,
            "embeds": [embed],
        }
        if config.avatar_url.strip():
            payload["avatar_url"] = config.avatar_url.strip()
        return payload

    async def test_connection(
        self,
        config: DiscordNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        url = config.webhook_url.get_secret_value().strip()
        if not url.startswith(("https://", "http://")):
            return ConnectionTestResult(ok=False, message="Discord webhook URL must be HTTP(S).")
        body = self._build_payload(
            config,
            title="Media Harvester Test Notification",
            description="Discord webhook connectivity test succeeded.",
            color=0x2563EB,
            fields=[{"name": "Status", "value": "OK", "inline": True}],
        )
        try:
            resp = await ctx.http_client.post(url, json=body)
            _raise_for_status_redacted(resp, "Discord")
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Discord test failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Discord test message delivered (HTTP {resp.status_code}).",
            details={"status_code": resp.status_code},
        )

    async def send(
        self,
        config: DiscordNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: DiscordNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        fields: list[dict[str, Any]] = [
            {"name": "Media Type", "value": ev.media_type, "inline": True},
            {"name": "Trigger", "value": ev.trigger, "inline": True},
        ]
        if ev.release_summary.quality_title or ev.release_summary.quality_id:
            fields.append(
                {
                    "name": "Quality",
                    "value": str(ev.release_summary.quality_title or ev.release_summary.quality_id),
                    "inline": True,
                }
            )
        if ev.coalesced_count > 1:
            fields.append(
                {"name": "Items", "value": str(ev.coalesced_count), "inline": True}
            )
        if ev.folder_paths:
            fields.append({"name": "Folder", "value": ev.folder_paths[0][:1000], "inline": False})

        body = self._build_payload(
            config,
            title=_format_event_title(ev),
            description=_format_event_body(ev),
            color=_trigger_color(ev.trigger),
            fields=fields,
            timestamp=ev.timestamp.isoformat(),
        )
        resp = await ctx.http_client.post(config.webhook_url.get_secret_value().strip(), json=body)
        _raise_for_status_redacted(resp, "Discord")
        return {"status_code": resp.status_code}


# ---------------------------------------------------------------------------
# 3. Ntfy
# ---------------------------------------------------------------------------


class NtfyNotificationConfig(PluginConfigSchema):
    server_url: AnyHttpUrl = Field(
        default=AnyHttpUrl("https://ntfy.sh"),
        title="Ntfy Server URL",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "https://ntfy.sh"}},
    )
    topic: str = Field(
        min_length=1,
        max_length=128,
        title="Topic",
        description="Ntfy topic name to publish notifications to.",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    access_token: SecretStr | None = Field(
        default=None,
        title="Access Token (Optional)",
        description="Write-only Ntfy Bearer access token for protected topics.",
        json_schema_extra={"x-ui": {"order": 3, "secret": True}},
    )
    priority: Literal["min", "low", "default", "high", "urgent"] = Field(
        default="default",
        title="Priority",
        json_schema_extra={"x-ui": {"order": 4}},
    )
    tags: list[str] = Field(
        default_factory=list,
        title="Emoji / Header Tags (Optional)",
        json_schema_extra={"x-ui": {"order": 5}},
    )


class NtfyNotificationPlugin(NotificationPlugin[NtfyNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.ntfy",
        name="Ntfy",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Publishes push notifications to a self-hosted or public Ntfy topic.",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = NtfyNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ALL_NOTIFICATION_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = (
        "on_import",
        "on_upgrade",
        "on_download_failed",
        "on_health_issue",
        "on_health_restored",
    )
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = False

    async def _publish(
        self,
        config: NtfyNotificationConfig,
        ctx: PluginContext,
        *,
        title: str,
        message: str,
    ) -> httpx.Response:
        url = f"{str(config.server_url).rstrip('/')}/{config.topic.strip().lstrip('/')}"
        headers: dict[str, str] = {
            "Title": title[:250],
            "Priority": config.priority,
        }
        if config.tags:
            headers["Tags"] = ",".join(t.strip() for t in config.tags if t.strip())
        if config.access_token and config.access_token.get_secret_value():
            headers["Authorization"] = f"Bearer {config.access_token.get_secret_value()}"
        resp = await ctx.http_client.post(url, content=message.encode("utf-8"), headers=headers)
        _raise_for_status_redacted(resp, "Ntfy")
        return resp

    async def test_connection(
        self,
        config: NtfyNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            resp = await self._publish(
                config,
                ctx,
                title="Media Harvester Test",
                message="Ntfy notification connectivity test succeeded.",
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Ntfy test failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Ntfy test notification published (HTTP {resp.status_code}).",
            details={"status_code": resp.status_code},
        )

    async def send(
        self,
        config: NtfyNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: NtfyNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        resp = await self._publish(
            config,
            ctx,
            title=_format_event_title(ev),
            message=_format_event_body(ev),
        )
        return {"status_code": resp.status_code}


# ---------------------------------------------------------------------------
# 4. Gotify
# ---------------------------------------------------------------------------


class GotifyNotificationConfig(PluginConfigSchema):
    server_url: AnyHttpUrl = Field(
        title="Gotify Server URL",
        description="Base URL of your Gotify server (e.g., http://gotify:80).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "http://localhost:8080"}},
    )
    app_token: SecretStr = Field(
        title="Application Token",
        description="Write-only Gotify application token (sent via X-Gotify-Key).",
        json_schema_extra={"x-ui": {"order": 2, "secret": True}},
    )
    priority: int = Field(
        default=5,
        ge=0,
        le=10,
        title="Priority (0-10)",
        json_schema_extra={"x-ui": {"order": 3}},
    )


class GotifyNotificationPlugin(NotificationPlugin[GotifyNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.gotify",
        name="Gotify",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Sends push alerts to a self-hosted Gotify server.",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = GotifyNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ALL_NOTIFICATION_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = (
        "on_import",
        "on_upgrade",
        "on_download_failed",
        "on_health_issue",
        "on_health_restored",
    )
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = False

    async def _send_message(
        self,
        config: GotifyNotificationConfig,
        ctx: PluginContext,
        *,
        title: str,
        message: str,
    ) -> httpx.Response:
        url = f"{str(config.server_url).rstrip('/')}/message"
        headers = {
            "X-Gotify-Key": config.app_token.get_secret_value(),
            "Accept": "application/json",
        }
        resp = await ctx.http_client.post(
            url,
            headers=headers,
            json={"title": title[:250], "message": message, "priority": config.priority},
        )
        _raise_for_status_redacted(resp, "Gotify")
        return resp

    async def test_connection(
        self,
        config: GotifyNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            resp = await self._send_message(
                config,
                ctx,
                title="Media Harvester Test",
                message="Gotify connectivity test succeeded.",
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Gotify test failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Gotify test message delivered (HTTP {resp.status_code}).",
            details={"status_code": resp.status_code},
        )

    async def send(
        self,
        config: GotifyNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: GotifyNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        resp = await self._send_message(
            config,
            ctx,
            title=_format_event_title(ev),
            message=_format_event_body(ev),
        )
        return {"status_code": resp.status_code}


# ---------------------------------------------------------------------------
# 5. SMTP Email
# ---------------------------------------------------------------------------


class SmtpEmailNotificationConfig(PluginConfigSchema):
    host: str = Field(
        min_length=1,
        title="SMTP Host",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "smtp.example.com"}},
    )
    port: int = Field(
        default=587,
        ge=1,
        le=65535,
        title="SMTP Port",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    security: Literal["starttls", "ssl", "none"] = Field(
        default="starttls",
        title="Encryption",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    username: str = Field(
        default="",
        title="Username (Optional)",
        json_schema_extra={"x-ui": {"order": 4}},
    )
    password: SecretStr | None = Field(
        default=None,
        title="Password (Optional)",
        json_schema_extra={"x-ui": {"order": 5, "secret": True}},
    )
    from_address: str = Field(
        min_length=3,
        title="From Address",
        json_schema_extra={"x-ui": {"order": 6, "placeholder": "harvester@example.com"}},
    )
    to_addresses: list[str] = Field(
        min_length=1,
        title="Recipient Addresses",
        description="One or more recipient email addresses.",
        json_schema_extra={"x-ui": {"order": 7}},
    )


def _send_smtp_sync(
    config: SmtpEmailNotificationConfig,
    *,
    subject: str,
    body: str,
) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = config.from_address
    msg["To"] = ", ".join(config.to_addresses)
    msg.set_content(body)

    if config.security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(config.host, config.port, timeout=15)
    else:
        server = smtplib.SMTP(config.host, config.port, timeout=15)

    with server:
        server.ehlo()
        if config.security == "starttls":
            server.starttls()
            server.ehlo()
        if config.username and config.password:
            server.login(config.username, config.password.get_secret_value())
        server.send_message(msg)


class SmtpEmailNotificationPlugin(NotificationPlugin[SmtpEmailNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.smtp",
        name="SMTP Email",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description="Delivers email alerts over SMTP with STARTTLS or implicit SSL.",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = SmtpEmailNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ALL_NOTIFICATION_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = (
        "on_download_failed",
        "on_manual_interaction_required",
        "on_health_issue",
        "on_health_restored",
    )
    default_debounce_seconds: ClassVar[float] = 5.0
    supports_path_mapping: ClassVar[bool] = False

    async def test_connection(
        self,
        config: SmtpEmailNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            await asyncio.to_thread(
                _send_smtp_sync,
                config,
                subject="Media Harvester SMTP Test",
                body="This is a test email from Media Harvester confirming SMTP delivery.",
            )
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"SMTP test failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message=f"Test email sent to {len(config.to_addresses)} recipient(s).",
            details={"recipients": len(config.to_addresses)},
        )

    async def send(
        self,
        config: SmtpEmailNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: SmtpEmailNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        await asyncio.to_thread(
            _send_smtp_sync,
            config,
            subject=_format_event_title(ev),
            body=_format_event_body(ev),
        )
        return {"recipients": len(config.to_addresses)}


# ---------------------------------------------------------------------------
# 6. Custom Script (Boot-Opt-In, Admin-Only, shell=False)
# ---------------------------------------------------------------------------


class CustomScriptNotificationConfig(PluginConfigSchema):
    executable_path: str = Field(
        min_length=1,
        title="Executable Path",
        description="Absolute path to a local executable script or binary (invoked without shell).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "/scripts/on-import.sh"}},
    )
    arguments: list[str] = Field(
        default_factory=list,
        title="Arguments (Optional)",
        description="Optional fixed command-line arguments passed directly via argv.",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    timeout_seconds: float = Field(
        default=30.0,
        gt=0.0,
        le=300.0,
        title="Execution Timeout (Seconds)",
        json_schema_extra={"x-ui": {"order": 3}},
    )


def _validate_executable_sync(raw_path: str) -> str:
    path = Path(raw_path)
    if not path.is_absolute():
        raise ValueError("executable_path must be an absolute filesystem path.")
    if not path.exists():
        raise FileNotFoundError(f"Executable does not exist: {raw_path}")
    if not path.is_file():
        raise ValueError(f"Executable path is not a regular file: {raw_path}")
    if not os.access(str(path), os.X_OK):
        raise PermissionError(f"Executable does not have execute permission: {raw_path}")
    return str(path)


def _build_script_env(
    ev: NotificationEvent | None,
    *,
    trigger_override: str | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    if ev is None:
        env.update(
            {
                "HARVESTER_EVENT_ID": "test",
                "HARVESTER_TRIGGER": trigger_override or "test",
                "HARVESTER_MEDIA_TYPE": "core",
                "HARVESTER_IS_UPGRADE": "false",
                "HARVESTER_COALESCED_COUNT": "1",
                "HARVESTER_MESSAGE": "Media Harvester custom script connectivity test.",
            }
        )
        return env

    env.update(
        {
            "HARVESTER_EVENT_ID": ev.event_id,
            "HARVESTER_TRIGGER": ev.trigger,
            "HARVESTER_MEDIA_TYPE": ev.media_type,
            "HARVESTER_OCCURRED_AT": ev.timestamp.isoformat(),
            "HARVESTER_IS_UPGRADE": "true" if ev.is_upgrade else "false",
            "HARVESTER_COALESCED_COUNT": str(ev.coalesced_count),
            "HARVESTER_ITEM_ID": ev.item_summary.item_id or "",
            "HARVESTER_ITEM_TITLE": ev.item_summary.title,
            "HARVESTER_ITEM_YEAR": (
                str(ev.item_summary.year) if ev.item_summary.year is not None else ""
            ),
            "HARVESTER_PARENT_FOLDER": ev.folder_paths[0] if ev.folder_paths else "",
            "HARVESTER_DESTINATION_PATHS": os.pathsep.join(ev.file_paths),
            "HARVESTER_FOLDER_PATHS": os.pathsep.join(ev.folder_paths),
            "HARVESTER_RELEASE_TITLE": ev.release_summary.release_title or "",
            "HARVESTER_QUALITY": (
                ev.release_summary.quality_title or ev.release_summary.quality_id or ""
            ),
            "HARVESTER_TAGS": ",".join(ev.tags),
            "HARVESTER_MESSAGE": ev.message,
            "HARVESTER_HEALTH_CHECK_KEY": ev.health_check_key or "",
            "HARVESTER_HEALTH_SEVERITY": ev.health_severity or "",
        }
    )
    return env


class CustomScriptNotificationPlugin(NotificationPlugin[CustomScriptNotificationConfig]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.custom_script",
        name="Custom Script",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester",
        description=(
            "Admin-only boot-opt-in local executable runner (shell=False) passing "
            "normalized HARVESTER_* environment variables."
        ),
        capabilities={"requires_admin": True, "requires_opt_in_flag": "allow_custom_scripts"},
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = CustomScriptNotificationConfig
    supported_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ALL_NOTIFICATION_TRIGGERS
    default_triggers: ClassVar[tuple[NotificationTrigger, ...]] = ("on_import", "on_upgrade")
    default_debounce_seconds: ClassVar[float] = 0.0
    supports_path_mapping: ClassVar[bool] = True
    requires_admin: ClassVar[bool] = True

    async def _run_script(
        self,
        config: CustomScriptNotificationConfig,
        env: dict[str, str],
    ) -> dict[str, Any]:
        exe = await asyncio.to_thread(_validate_executable_sync, config.executable_path)
        proc = await asyncio.create_subprocess_exec(
            exe,
            *config.arguments,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(),
                timeout=config.timeout_seconds,
            )
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise RuntimeError(
                f"Custom script timed out after {config.timeout_seconds}s."
            ) from exc

        stdout = redact_string(stdout_b.decode("utf-8", errors="replace").strip()[:500])
        stderr = redact_string(stderr_b.decode("utf-8", errors="replace").strip()[:500])
        if proc.returncode != 0:
            raise RuntimeError(
                f"Custom script exited with code {proc.returncode}: {stderr or stdout}"
            )
        return {"returncode": proc.returncode, "stdout": stdout}

    async def test_connection(
        self,
        config: CustomScriptNotificationConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        try:
            res = await self._run_script(config, _build_script_env(None, trigger_override="test"))
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Custom script test failed: {redact_string(str(exc))}",
            )
        return ConnectionTestResult(
            ok=True,
            message="Custom script test executed with exit code 0.",
            details=res,
        )

    async def send(
        self,
        config: CustomScriptNotificationConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        await self.send_event(config, ctx, _coerce_event(payload))

    async def send_event(
        self,
        config: CustomScriptNotificationConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _coerce_event(event)
        return await self._run_script(config, _build_script_env(ev))
