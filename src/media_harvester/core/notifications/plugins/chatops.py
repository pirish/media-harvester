"""Built-in Telegram, WhatsApp (Cloud API + Bridge), and IRC notification plugins (`013`)."""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from typing import Any, ClassVar, Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator

from media_harvester.core.chatops.irc_client import (
    IrcAuthMethod,
    IrcClient,
    IrcConnectionConfig,
    IrcStreamFactory,
    parse_channel_spec,
)
from media_harvester.core.chatops.models import (
    ChatInlineButton,
    normalize_whatsapp_phone,
    strip_crlf,
)
from media_harvester.core.logging import get_secret_registry, redact_string
from media_harvester.core.notifications.models import NotificationEvent
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    NotificationPlugin,
    NotificationTrigger,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)

IrcSessionResolver = Callable[[str], IrcClient | None]

_IRC_SESSION_RESOLVER: IrcSessionResolver | None = None
_IRC_STREAM_FACTORY: IrcStreamFactory | None = None

_MAX_CHAT_CHARS = 3900
_HTTP_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)
_MDV2_ESCAPE_RE = re.compile(r"([_*\[\]()~`>#+\-=|{}.!\\])")
_WHITESPACE_RUN_RE = re.compile(r"\s+")
WHATSAPP_TEMPLATE_PLACEHOLDERS: tuple[str, ...] = (
    "instance_name",
    "media_type",
    "trigger",
    "title",
    "quality",
    "message",
    "event_header",
    "summary_text",
    "item_count",
)
_WHATSAPP_TEMPLATE_PLACEHOLDER_SET: frozenset[str] = frozenset(WHATSAPP_TEMPLATE_PLACEHOLDERS)


def _sanitize_meta_template_param(value: str) -> str:
    """Meta Cloud API forbids newlines/tabs/4+ spaces in template text parameters."""
    cleaned = _WHITESPACE_RUN_RE.sub(" ", value).strip()
    return (cleaned[:1024] if cleaned else "-")


def _build_whatsapp_template_params(
    event: NotificationEvent,
    *,
    instance_name: str,
    param_keys: list[str],
) -> list[dict[str, str]]:
    prefix = f"[{instance_name}] " if instance_name else ""
    domain = event.media_type.upper()
    trigger_label = event.trigger.replace("_", " ").title()
    title = (
        event.item_summary.title
        or event.release_summary.release_title
        or event.message
        or trigger_label
    )
    year = f" ({event.item_summary.year})" if event.item_summary.year else ""
    quality = event.release_summary.quality_title or ""
    quality_tag = f" [{quality}]" if quality else ""
    burst = f" (+{event.coalesced_count - 1} more)" if event.coalesced_count > 1 else ""
    values: dict[str, str] = {
        "instance_name": instance_name or "Media Harvester",
        "media_type": domain,
        "trigger": trigger_label,
        "title": f"{title}{year}",
        "quality": quality or "Unknown",
        "message": event.message or f"{title}{year}",
        "event_header": f"{prefix}{domain} • {trigger_label}",
        "summary_text": f"{title}{year}{quality_tag}{burst}",
        "item_count": str(max(1, event.coalesced_count)),
    }
    return [
        {"type": "text", "text": _sanitize_meta_template_param(values.get(key, ""))}
        for key in param_keys
    ]


def _coerce_blank_secret(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, SecretStr) and not value.get_secret_value().strip():
        return None
    return value


def _truncate_chat_text(text: str, *, limit: int = _MAX_CHAT_CHARS) -> str:
    if len(text) <= limit:
        return text
    suffix = "\n... (truncated)"
    return text[: max(32, limit - len(suffix))] + suffix


def _format_notification_text(
    event: NotificationEvent,
    *,
    instance_name: str | None = None,
    compact_irc: bool = False,
) -> str:
    """Format a NotificationEvent cleanly for mobile chat or single/multi-line IRC."""
    prefix = f"[{instance_name}] " if instance_name else ""
    domain = event.media_type.upper()
    trigger = event.trigger.replace("_", " ").title()
    title = (
        event.item_summary.title
        or event.release_summary.release_title
        or event.message
        or trigger
    )
    year = f" ({event.item_summary.year})" if event.item_summary.year else ""
    quality = (
        f" [{event.release_summary.quality_title}]"
        if event.release_summary.quality_title
        else ""
    )
    burst = f" (+{event.coalesced_count - 1} more)" if event.coalesced_count > 1 else ""
    if compact_irc:
        base = f"{prefix}[{domain}] {trigger}: {title}{year}{quality}{burst}"
        if event.message and event.message != title:
            base = f"{base} — {event.message}"
        return strip_crlf(base)

    lines = [f"{prefix}{domain} • {trigger}", f"{title}{year}{quality}{burst}"]
    if event.coalesced_count > 1 and event.coalesced_titles:
        sample = ", ".join(event.coalesced_titles[:5])
        if len(event.coalesced_titles) > 5:
            sample += f" (+{len(event.coalesced_titles) - 5} more)"
        lines.append(f"Items: {sample}")
    if event.message and event.message != title:
        lines.append(event.message)
    return _truncate_chat_text("\n".join(lines))


def _escape_telegram_text(text: str, parse_mode: str) -> str:
    if parse_mode == "HTML":
        return html.escape(text, quote=False)
    if parse_mode == "MarkdownV2":
        return _MDV2_ESCAPE_RE.sub(r"\\\1", text)
    return text


def _build_telegram_reply_markup(buttons: list[ChatInlineButton]) -> dict[str, Any] | None:
    if not buttons:
        return None
    rows: list[list[dict[str, str]]] = []
    current_row: list[dict[str, str]] = []
    for btn in buttons:
        current_row.append({"text": btn.label, "callback_data": btn.callback_data})
        if len(current_row) == 3:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    return {"inline_keyboard": rows}


def _ensure_event(event: Any, trigger_fallback: str = "on_import") -> NotificationEvent:
    if isinstance(event, NotificationEvent):
        return event
    if isinstance(event, dict):
        data = dict(event)
        data.setdefault("trigger", trigger_fallback)
        return NotificationEvent.model_validate(data)
    return NotificationEvent(trigger="on_import", message=str(event))


# ---------------------------------------------------------------------------
# 1. Telegram Notification & Interactive Bot Plugin
# ---------------------------------------------------------------------------


class TelegramConfig(PluginConfigSchema):
    """Declarative configuration for built-in Telegram Bot notifications & ChatOps."""

    bot_token: SecretStr = Field(
        title="Bot Token",
        description="Write-only Telegram Bot API token obtained from @BotFather.",
        json_schema_extra={"x-ui": {"order": 1, "secret": True}},
    )
    chat_id: str = Field(
        min_length=1,
        max_length=128,
        title="Default Chat ID",
        description="Numeric chat/user/group ID or @channel username for outbound notifications.",
        json_schema_extra={"x-ui": {"order": 2, "placeholder": "123456789"}},
    )
    thread_id: int | None = Field(
        default=None,
        ge=1,
        title="Forum Topic Thread ID (Optional)",
        description="Optional Telegram forum topic message_thread_id.",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    parse_mode: Literal["HTML", "MarkdownV2", "plain"] = Field(
        default="HTML",
        title="Message Formatting",
        description="Telegram message parse mode.",
        json_schema_extra={"x-ui": {"order": 4}},
    )
    disable_notification: bool = Field(
        default=False,
        title="Silent Notifications",
        description="Deliver outbound alerts silently without push sound.",
        json_schema_extra={"x-ui": {"order": 5}},
    )
    api_base_url: AnyHttpUrl = Field(
        default=AnyHttpUrl("https://api.telegram.org"),
        title="Telegram Bot API Base URL",
        description="Override only when using a self-hosted Telegram Bot API server.",
        json_schema_extra={"x-ui": {"order": 6, "placeholder": "https://api.telegram.org"}},
    )
    enable_commands: bool = Field(
        default=False,
        title="Enable Interactive Slash Commands (Opt-In)",
        description="Allow authorized senders to control Media Harvester via Telegram commands.",
        json_schema_extra={"x-ui": {"order": 10}},
    )
    command_transport: Literal["polling", "webhook"] = Field(
        default="polling",
        title="Command Transport",
        description="Long-polling works off-network with zero open firewall ports.",
        json_schema_extra={
            "x-ui": {"order": 11, "visible_when": {"field": "enable_commands", "equals": True}}
        },
    )
    webhook_secret_token: SecretStr | None = Field(
        default=None,
        title="Webhook Secret Token",
        description="Secret verified via X-Telegram-Bot-Api-Secret-Token header.",
        json_schema_extra={
            "x-ui": {
                "order": 12,
                "secret": True,
                "visible_when": {"field": "command_transport", "equals": "webhook"},
            }
        },
    )
    auto_search_on_add: bool = Field(
        default=True,
        title="Auto-Search on /add",
        description="Immediately trigger a background search when adding media via chat.",
        json_schema_extra={
            "x-ui": {"order": 13, "visible_when": {"field": "enable_commands", "equals": True}}
        },
    )
    include_instance_name: bool = Field(
        default=True,
        title="Include Instance Name",
        description="Prefix alerts and command replies with this instance's display name.",
        json_schema_extra={"x-ui": {"order": 14}},
    )

    @field_validator("webhook_secret_token", mode="before")
    @classmethod
    def _clean_optional_secret(cls, value: Any) -> Any:
        return _coerce_blank_secret(value)

    @field_validator("thread_id", mode="before")
    @classmethod
    def _clean_thread_id(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @model_validator(mode="after")
    def _validate_webhook_secret(self) -> TelegramConfig:
        if (
            self.enable_commands
            and self.command_transport == "webhook"
            and (
                self.webhook_secret_token is None
                or not self.webhook_secret_token.get_secret_value()
            )
        ):
            raise ValueError(
                "webhook_secret_token is required when enable_commands=True and "
                "command_transport='webhook'"
            )
        return self


class TelegramNotificationPlugin(NotificationPlugin[TelegramConfig]):
    """Built-in Telegram Bot API notification & interactive ChatOps plugin."""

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
    requires_admin: ClassVar[bool] = False

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.telegram",
        name="Telegram",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester Core",
        description=(
            "Delivers formatted Telegram notifications and supports zero-port-forwarding "
            "long-polling or webhook slash commands with inline selection buttons."
        ),
        capabilities={
            "supports_commands": True,
            "supports_polling": True,
            "supports_inline_buttons": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = TelegramConfig

    def _endpoint(self, config: TelegramConfig, method: str) -> str:
        token = config.bot_token.get_secret_value().strip()
        get_secret_registry().register(token)
        base = str(config.api_base_url).rstrip("/")
        return f"{base}/bot{token}/{method}"

    async def send_chat_message(
        self,
        config: TelegramConfig,
        ctx: PluginContext,
        *,
        chat_id: str,
        text: str,
        buttons: list[ChatInlineButton] | None = None,
        thread_id: int | None = None,
        silent: bool = False,
    ) -> dict[str, Any]:
        safe_text = _truncate_chat_text(text)
        body: dict[str, Any] = {
            "chat_id": chat_id,
            "text": _escape_telegram_text(safe_text, config.parse_mode),
            "disable_notification": silent or config.disable_notification,
        }
        if config.parse_mode != "plain":
            body["parse_mode"] = config.parse_mode
        if thread_id is not None:
            body["message_thread_id"] = thread_id
        markup = _build_telegram_reply_markup(buttons or [])
        if markup is not None:
            body["reply_markup"] = markup

        resp = await ctx.http_client.post(self._endpoint(config, "sendMessage"), json=body)
        if resp.status_code >= 400:
            raise RuntimeError(
                redact_string(
                    f"Telegram sendMessage failed ({resp.status_code}): {resp.text[:200]}"
                )
            )
        data = resp.json()
        if not isinstance(data, dict) or not data.get("ok", False):
            desc = data.get("description", "unknown error") if isinstance(data, dict) else "invalid"
            raise RuntimeError(redact_string(f"Telegram API error: {desc}"))
        return data

    async def answer_callback_query(
        self,
        config: TelegramConfig,
        ctx: PluginContext,
        *,
        callback_query_id: str,
        text: str = "",
    ) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text[:180]
        await ctx.http_client.post(self._endpoint(config, "answerCallbackQuery"), json=payload)

    async def test_connection(
        self, config: TelegramConfig, ctx: PluginContext
    ) -> ConnectionTestResult:
        try:
            me_resp = await ctx.http_client.get(self._endpoint(config, "getMe"))
            if me_resp.status_code >= 400:
                return ConnectionTestResult(
                    ok=False,
                    message=redact_string(
                        f"Telegram getMe failed with HTTP {me_resp.status_code}"
                    ),
                )
            me_data = me_resp.json()
            if not isinstance(me_data, dict) or not me_data.get("ok"):
                return ConnectionTestResult(ok=False, message="Telegram getMe returned error.")
            bot_user = me_data.get("result", {})
            bot_username = bot_user.get("username", "unknown") if isinstance(bot_user, dict) else ""

            await self.send_chat_message(
                config,
                ctx,
                chat_id=config.chat_id,
                text="Media Harvester Telegram notification test succeeded.",
                thread_id=config.thread_id,
            )
            return ConnectionTestResult(
                ok=True,
                message=f"Connected to Telegram bot @{bot_username} and delivered test message.",
                details={
                    "bot_username": bot_username,
                    "commands_enabled": config.enable_commands,
                    "transport": config.command_transport if config.enable_commands else "disabled",
                },
            )
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=redact_string(str(exc)))

    async def send(
        self,
        config: TelegramConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        ev = _ensure_event(payload, trigger_fallback=event_name)
        await self.send_event(config, ctx, ev)

    async def send_event(
        self,
        config: TelegramConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _ensure_event(event)
        inst_name = (
            str(ev.details.get("instance_name") or "") if config.include_instance_name else ""
        )
        text = _format_notification_text(ev, instance_name=inst_name or None)
        await self.send_chat_message(
            config,
            ctx,
            chat_id=config.chat_id,
            text=text,
            thread_id=config.thread_id,
        )
        return {"ok": True, "platform": "telegram"}


# ---------------------------------------------------------------------------
# 2. WhatsApp Dual-Mode Notification & Interactive Bot Plugin
# ---------------------------------------------------------------------------


class WhatsAppConfig(PluginConfigSchema):
    """Dual-mode WhatsApp config: Official Meta Cloud API or Self-Hosted HTTP Bridge."""

    provider_mode: Literal["cloud_api", "bridge"] = Field(
        default="cloud_api",
        title="Provider Mode",
        description="Choose Meta WhatsApp Business Cloud API or a Self-Hosted HTTP Bridge.",
        json_schema_extra={"x-ui": {"order": 1}},
    )

    # --- Meta WhatsApp Cloud API settings ---
    cloud_api_base_url: str = Field(
        default="https://graph.facebook.com/v21.0",
        title="Meta Graph API Base URL",
        description="Meta Graph API endpoint (default: https://graph.facebook.com/v21.0).",
        json_schema_extra={
            "x-ui": {
                "order": 10,
                "placeholder": "https://graph.facebook.com/v21.0",
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )
    phone_number_id: str = Field(
        default="",
        title="Phone Number ID",
        description="Meta WhatsApp Business Phone Number ID.",
        json_schema_extra={
            "x-ui": {
                "order": 11,
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )
    access_token: SecretStr | None = Field(
        default=None,
        title="Cloud API Access Token",
        description="Write-only Meta permanent/system-user Bearer access token.",
        json_schema_extra={
            "x-ui": {
                "order": 12,
                "secret": True,
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )
    recipient_phone: str = Field(
        default="",
        title="Default Recipient Phone (E.164)",
        description="Default E.164 phone number for outbound alerts (e.g., +15551234567).",
        json_schema_extra={
            "x-ui": {
                "order": 13,
                "placeholder": "+15551234567",
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )
    app_secret: SecretStr | None = Field(
        default=None,
        title="Meta App Secret (Webhook HMAC)",
        description="Required for X-Hub-Signature-256 verification when commands are enabled.",
        json_schema_extra={
            "x-ui": {
                "order": 14,
                "secret": True,
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )
    webhook_verify_token: SecretStr | None = Field(
        default=None,
        title="Webhook Verify Token",
        description="Required for Meta GET hub.verify_token challenge handshake.",
        json_schema_extra={
            "x-ui": {
                "order": 15,
                "secret": True,
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )
    notification_template_name: str = Field(
        default="",
        max_length=512,
        title="Notification Message Template Name (Optional)",
        description=(
            "Pre-approved Meta Message Template name used for outbound lifecycle alerts "
            "outside Meta's 24-hour customer service window. Leave blank for free-form text."
        ),
        json_schema_extra={
            "x-ui": {
                "order": 16,
                "placeholder": "harvester_media_alert",
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )
    notification_template_language: str = Field(
        default="en_US",
        max_length=32,
        title="Notification Template Language",
        description="Meta template locale code (e.g., en_US) when using a message template.",
        json_schema_extra={
            "x-ui": {
                "order": 17,
                "placeholder": "en_US",
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )
    notification_template_parameters: list[str] = Field(
        default_factory=lambda: ["event_header", "summary_text"],
        title="Notification Template Body Parameters",
        description=(
            "Ordered placeholder keys mapped to template body parameters {{1}}, {{2}}, ... "
            "(valid keys: instance_name, media_type, trigger, title, quality, message, "
            "event_header, summary_text, item_count)."
        ),
        json_schema_extra={
            "x-ui": {
                "order": 18,
                "visible_when": {"field": "provider_mode", "equals": "cloud_api"},
            }
        },
    )

    # --- Self-Hosted HTTP Bridge settings (WAHA / Evolution API / Generic) ---
    bridge_preset: Literal["waha", "evolution", "generic"] = Field(
        default="waha",
        title="Bridge Preset",
        description="Select WAHA, Evolution API, or Generic JSON Bridge format.",
        json_schema_extra={
            "x-ui": {"order": 20, "visible_when": {"field": "provider_mode", "equals": "bridge"}}
        },
    )
    bridge_base_url: str = Field(
        default="",
        title="Bridge Base URL",
        description="Base URL of WAHA, Evolution API, or Generic JSON webhook endpoint.",
        json_schema_extra={
            "x-ui": {
                "order": 21,
                "placeholder": "http://waha:3000",
                "visible_when": {"field": "provider_mode", "equals": "bridge"},
            }
        },
    )
    bridge_session: str = Field(
        default="default",
        title="Bridge Session / Instance Name",
        description="WAHA session name or Evolution API instance name.",
        json_schema_extra={
            "x-ui": {"order": 22, "visible_when": {"field": "provider_mode", "equals": "bridge"}}
        },
    )
    bridge_api_key: SecretStr | None = Field(
        default=None,
        title="Bridge API Key (Optional)",
        description="Write-only API key header sent to the bridge (X-Api-Key / apikey).",
        json_schema_extra={
            "x-ui": {
                "order": 23,
                "secret": True,
                "visible_when": {"field": "provider_mode", "equals": "bridge"},
            }
        },
    )
    bridge_recipient: str = Field(
        default="",
        title="Default Bridge Recipient Phone / Chat ID",
        description="Default E.164 phone or WhatsApp JID for outbound bridge alerts.",
        json_schema_extra={
            "x-ui": {
                "order": 24,
                "placeholder": "+15551234567",
                "visible_when": {"field": "provider_mode", "equals": "bridge"},
            }
        },
    )
    bridge_webhook_secret: SecretStr | None = Field(
        default=None,
        title="Bridge Webhook Secret",
        description="Secret verified on inbound bridge webhooks when commands are enabled.",
        json_schema_extra={
            "x-ui": {
                "order": 25,
                "secret": True,
                "visible_when": {"field": "provider_mode", "equals": "bridge"},
            }
        },
    )

    # --- Interactive Command settings ---
    enable_commands: bool = Field(
        default=False,
        title="Enable Interactive Slash Commands (Opt-In)",
        description="Accept authenticated inbound WhatsApp webhooks for slash commands.",
        json_schema_extra={"x-ui": {"order": 30}},
    )
    auto_search_on_add: bool = Field(
        default=True,
        title="Auto-Search on /add",
        description="Immediately trigger a background search when adding media via chat.",
        json_schema_extra={
            "x-ui": {"order": 31, "visible_when": {"field": "enable_commands", "equals": True}}
        },
    )
    include_instance_name: bool = Field(
        default=True,
        title="Include Instance Name",
        description="Prefix alerts and replies with this instance's display name.",
        json_schema_extra={"x-ui": {"order": 32}},
    )

    @field_validator(
        "access_token",
        "app_secret",
        "webhook_verify_token",
        "bridge_api_key",
        "bridge_webhook_secret",
        mode="before",
    )
    @classmethod
    def _clean_optional_secrets(cls, value: Any) -> Any:
        return _coerce_blank_secret(value)

    @model_validator(mode="after")
    def _validate_mode_requirements(self) -> WhatsAppConfig:
        if self.provider_mode == "cloud_api":
            if not _HTTP_URL_RE.match(self.cloud_api_base_url.strip()):
                raise ValueError("cloud_api_base_url must be a valid HTTP(S) URL")
            if not self.phone_number_id.strip():
                raise ValueError("phone_number_id is required in cloud_api mode")
            if self.access_token is None or not self.access_token.get_secret_value().strip():
                raise ValueError("access_token is required in cloud_api mode")
            if not self.recipient_phone.strip():
                raise ValueError("recipient_phone is required in cloud_api mode")
            self.recipient_phone = normalize_whatsapp_phone(self.recipient_phone)
            if self.notification_template_name.strip():
                if not self.notification_template_language.strip():
                    raise ValueError(
                        "notification_template_language is required when "
                        "notification_template_name is set"
                    )
                invalid_keys = [
                    k
                    for k in self.notification_template_parameters
                    if k not in _WHATSAPP_TEMPLATE_PLACEHOLDER_SET
                ]
                if invalid_keys:
                    raise ValueError(
                        "Invalid notification_template_parameters key(s): "
                        + ", ".join(invalid_keys)
                    )
            if self.enable_commands:
                if self.app_secret is None or not self.app_secret.get_secret_value().strip():
                    raise ValueError(
                        "app_secret is required in cloud_api mode when enable_commands=True"
                    )
                if (
                    self.webhook_verify_token is None
                    or not self.webhook_verify_token.get_secret_value().strip()
                ):
                    raise ValueError(
                        "webhook_verify_token is required in cloud_api mode when "
                        "enable_commands=True"
                    )
        else:
            if not _HTTP_URL_RE.match(self.bridge_base_url.strip()):
                raise ValueError("bridge_base_url must be a valid HTTP(S) URL in bridge mode")
            if not self.bridge_recipient.strip():
                raise ValueError("bridge_recipient is required in bridge mode")
            if self.enable_commands and (
                self.bridge_webhook_secret is None
                or not self.bridge_webhook_secret.get_secret_value().strip()
            ):
                raise ValueError(
                    "bridge_webhook_secret is required in bridge mode when enable_commands=True"
                )
        return self


class WhatsAppNotificationPlugin(NotificationPlugin[WhatsAppConfig]):
    """Built-in dual-mode WhatsApp plugin (Meta Cloud API + WAHA/Evolution/Generic Bridge)."""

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
    requires_admin: ClassVar[bool] = False

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.whatsapp",
        name="WhatsApp",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester Core",
        description=(
            "Delivers WhatsApp notifications and handles slash commands via official Meta "
            "WhatsApp Cloud API or self-hosted bridges (WAHA, Evolution API, Generic JSON)."
        ),
        capabilities={
            "supports_commands": True,
            "provider_modes": ["cloud_api", "bridge"],
            "bridge_presets": ["waha", "evolution", "generic"],
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = WhatsAppConfig

    async def send_chat_message(
        self,
        config: WhatsAppConfig,
        ctx: PluginContext,
        *,
        recipient: str,
        text: str,
        instance_name: str = "",
    ) -> dict[str, Any]:
        safe_text = _truncate_chat_text(text)
        reg = get_secret_registry()

        if config.provider_mode == "cloud_api":
            assert config.access_token is not None
            token = config.access_token.get_secret_value().strip()
            reg.register(token)
            to_digits = normalize_whatsapp_phone(recipient).lstrip("+")
            base = config.cloud_api_base_url.rstrip("/")
            url = f"{base}/{config.phone_number_id.strip()}/messages"
            resp = await ctx.http_client.post(
                url,
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "messaging_product": "whatsapp",
                    "to": to_digits,
                    "type": "text",
                    "text": {"body": safe_text},
                },
            )
            if resp.status_code >= 400:
                raise RuntimeError(
                    redact_string(
                        f"WhatsApp Cloud API failed ({resp.status_code}): {resp.text[:200]}"
                    )
                )
            return {"ok": True, "mode": "cloud_api"}

        # Bridge mode (WAHA / Evolution API / Generic JSON)
        base = config.bridge_base_url.rstrip("/")
        headers: dict[str, str] = {}
        api_key = config.bridge_api_key.get_secret_value().strip() if config.bridge_api_key else ""
        if api_key:
            reg.register(api_key)

        if config.bridge_preset == "waha":
            if api_key:
                headers["X-Api-Key"] = api_key
            chat_id = (
                recipient
                if "@" in recipient
                else f"{normalize_whatsapp_phone(recipient).lstrip('+')}@c.us"
            )
            url = f"{base}/api/sendText"
            payload: dict[str, Any] = {
                "session": config.bridge_session or "default",
                "chatId": chat_id,
                "text": safe_text,
            }
        elif config.bridge_preset == "evolution":
            if api_key:
                headers["apikey"] = api_key
            number = (
                recipient
                if "@" in recipient
                else normalize_whatsapp_phone(recipient).lstrip("+")
            )
            url = f"{base}/message/sendText/{config.bridge_session or 'default'}"
            payload = {"number": number, "text": safe_text}
        else:
            if api_key:
                headers["X-Api-Key"] = api_key
                headers["Authorization"] = f"Bearer {api_key}"
            url = base
            payload = {
                "recipient": recipient,
                "text": safe_text,
                "instance_name": instance_name,
            }

        resp = await ctx.http_client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(
                redact_string(
                    f"WhatsApp bridge ({config.bridge_preset}) failed "
                    f"({resp.status_code}): {resp.text[:200]}"
                )
            )
        return {"ok": True, "mode": f"bridge:{config.bridge_preset}"}

    async def send_cloud_template_message(
        self,
        config: WhatsAppConfig,
        ctx: PluginContext,
        *,
        recipient: str,
        template_name: str,
        language_code: str,
        body_parameters: list[dict[str, str]],
    ) -> dict[str, Any]:
        assert config.access_token is not None
        token = config.access_token.get_secret_value().strip()
        get_secret_registry().register(token)
        to_digits = normalize_whatsapp_phone(recipient).lstrip("+")
        base = config.cloud_api_base_url.rstrip("/")
        url = f"{base}/{config.phone_number_id.strip()}/messages"
        template_obj: dict[str, Any] = {
            "name": template_name.strip(),
            "language": {"code": language_code.strip()},
        }
        if body_parameters:
            template_obj["components"] = [
                {"type": "body", "parameters": body_parameters}
            ]
        resp = await ctx.http_client.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json={
                "messaging_product": "whatsapp",
                "to": to_digits,
                "type": "template",
                "template": template_obj,
            },
        )
        if resp.status_code >= 400:
            raise RuntimeError(
                redact_string(
                    f"WhatsApp Cloud API template failed ({resp.status_code}): "
                    f"{resp.text[:200]}"
                )
            )
        return {"ok": True, "mode": "cloud_api:template"}

    async def test_connection(
        self, config: WhatsAppConfig, ctx: PluginContext
    ) -> ConnectionTestResult:
        try:
            default_rcpt = (
                config.recipient_phone
                if config.provider_mode == "cloud_api"
                else config.bridge_recipient
            )
            if (
                config.provider_mode == "cloud_api"
                and config.notification_template_name.strip()
            ):
                test_ev = NotificationEvent(
                    trigger="on_health_restored",
                    media_type="core",
                    message="Media Harvester WhatsApp notification test succeeded.",
                )
                params = _build_whatsapp_template_params(
                    test_ev,
                    instance_name="Media Harvester",
                    param_keys=config.notification_template_parameters,
                )
                result = await self.send_cloud_template_message(
                    config,
                    ctx,
                    recipient=default_rcpt,
                    template_name=config.notification_template_name,
                    language_code=config.notification_template_language,
                    body_parameters=params,
                )
            else:
                result = await self.send_chat_message(
                    config,
                    ctx,
                    recipient=default_rcpt,
                    text="Media Harvester WhatsApp notification test succeeded.",
                )
            return ConnectionTestResult(
                ok=True,
                message=f"WhatsApp ({result['mode']}) test message delivered.",
                details={
                    "provider_mode": config.provider_mode,
                    "bridge_preset": (
                        config.bridge_preset if config.provider_mode == "bridge" else None
                    ),
                    "template_name": (
                        config.notification_template_name.strip() or None
                        if config.provider_mode == "cloud_api"
                        else None
                    ),
                    "commands_enabled": config.enable_commands,
                },
            )
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=redact_string(str(exc)))

    async def send(
        self,
        config: WhatsAppConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        ev = _ensure_event(payload, trigger_fallback=event_name)
        await self.send_event(config, ctx, ev)

    async def send_event(
        self,
        config: WhatsAppConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _ensure_event(event)
        inst_name = (
            str(ev.details.get("instance_name") or "") if config.include_instance_name else ""
        )
        default_rcpt = (
            config.recipient_phone
            if config.provider_mode == "cloud_api"
            else config.bridge_recipient
        )
        if (
            config.provider_mode == "cloud_api"
            and config.notification_template_name.strip()
        ):
            params = _build_whatsapp_template_params(
                ev,
                instance_name=inst_name,
                param_keys=config.notification_template_parameters,
            )
            return await self.send_cloud_template_message(
                config,
                ctx,
                recipient=default_rcpt,
                template_name=config.notification_template_name,
                language_code=config.notification_template_language,
                body_parameters=params,
            )
        text = _format_notification_text(ev, instance_name=inst_name or None)
        return await self.send_chat_message(
            config,
            ctx,
            recipient=default_rcpt,
            text=text,
            instance_name=inst_name,
        )


# ---------------------------------------------------------------------------
# 3. Native Async IRC Notification & Persistent Bot Plugin
# ---------------------------------------------------------------------------


class IrcConfig(PluginConfigSchema):
    """Declarative configuration for built-in direct TLS IRC notifications & bot commands."""

    server_host: str = Field(
        min_length=1,
        max_length=255,
        title="IRC Server Host",
        description="Hostname or IP of the IRC server (e.g., irc.libera.chat).",
        json_schema_extra={"x-ui": {"order": 1, "placeholder": "irc.libera.chat"}},
    )
    server_port: int = Field(
        default=6697,
        ge=1,
        le=65535,
        title="IRC Server Port",
        description="TCP port (6697 for TLS, 6667 for plaintext).",
        json_schema_extra={"x-ui": {"order": 2}},
    )
    use_tls: bool = Field(
        default=True,
        title="Use TLS",
        description="Connect over TLS (recommended and enabled by default).",
        json_schema_extra={"x-ui": {"order": 3}},
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify TLS Certificate",
        description="Verify IRC server TLS certificates.",
        json_schema_extra={
            "x-ui": {"order": 4, "visible_when": {"field": "use_tls", "equals": True}}
        },
    )
    nickname: str = Field(
        default="MediaHarvester",
        min_length=1,
        max_length=64,
        title="Bot Nickname",
        json_schema_extra={"x-ui": {"order": 5}},
    )
    username: str = Field(
        default="harvester",
        min_length=1,
        max_length=64,
        title="IRC Username (Ident)",
        json_schema_extra={"x-ui": {"order": 6}},
    )
    realname: str = Field(
        default="Media Harvester Bot",
        min_length=1,
        max_length=128,
        title="IRC Realname (GECOS)",
        json_schema_extra={"x-ui": {"order": 7}},
    )
    server_password: SecretStr | None = Field(
        default=None,
        title="Server Password (Optional PASS)",
        description="Write-only server PASS secret for private IRC servers or ZNC bouncers.",
        json_schema_extra={"x-ui": {"order": 8, "secret": True}},
    )
    auth_method: IrcAuthMethod = Field(
        default="none",
        title="Authentication Method",
        description="Choose SASL PLAIN (recommended for public networks), NickServ, or none.",
        json_schema_extra={"x-ui": {"order": 9}},
    )
    sasl_username: str = Field(
        default="",
        max_length=128,
        title="SASL Account Username",
        json_schema_extra={
            "x-ui": {"order": 10, "visible_when": {"field": "auth_method", "equals": "sasl_plain"}}
        },
    )
    sasl_password: SecretStr | None = Field(
        default=None,
        title="SASL Password",
        description="Write-only SASL PLAIN account password.",
        json_schema_extra={
            "x-ui": {
                "order": 11,
                "secret": True,
                "visible_when": {"field": "auth_method", "equals": "sasl_plain"},
            }
        },
    )
    nickserv_password: SecretStr | None = Field(
        default=None,
        title="NickServ Password",
        description="Write-only password sent via PRIVMSG NickServ IDENTIFY.",
        json_schema_extra={
            "x-ui": {
                "order": 12,
                "secret": True,
                "visible_when": {"field": "auth_method", "equals": "nickserv"},
            }
        },
    )
    default_target: str = Field(
        min_length=1,
        max_length=128,
        title="Default Notification Target",
        description="Default IRC channel (#homelab-media) or user nick for outbound alerts.",
        json_schema_extra={"x-ui": {"order": 13, "placeholder": "#homelab-media"}},
    )
    channels: list[str] = Field(
        default_factory=list,
        title="Auto-Join Channels (Optional)",
        description="Extra channels to join; supports '#chan' or '#chan:key'.",
        json_schema_extra={"x-ui": {"order": 14, "placeholder": "#homelab-media, #ops:secret"}},
    )
    use_notice_for_notifications: bool = Field(
        default=False,
        title="Use NOTICE for Notifications",
        description="Send outbound notifications as IRC NOTICE instead of PRIVMSG.",
        json_schema_extra={"x-ui": {"order": 15}},
    )
    enable_commands: bool = Field(
        default=False,
        title="Enable Interactive Bot Commands (Opt-In)",
        description="Maintain a persistent IRC bot connection responding to authorized senders.",
        json_schema_extra={"x-ui": {"order": 20}},
    )
    command_prefix: str = Field(
        default="!",
        min_length=1,
        max_length=4,
        title="Command Prefix",
        description=(
            "Trigger prefix in IRC channels/DMs (default '!'; also accepts bot nick and '/')."
        ),
        json_schema_extra={
            "x-ui": {"order": 21, "visible_when": {"field": "enable_commands", "equals": True}}
        },
    )
    allow_nick_only_auth: bool = Field(
        default=False,
        title="Allow Bare Nick Auth (Private Networks Only)",
        description="Opt-in for trusted LAN/ZNC IRC servers without SASL/NickServ accounts.",
        json_schema_extra={
            "x-ui": {"order": 22, "visible_when": {"field": "enable_commands", "equals": True}}
        },
    )
    auto_search_on_add: bool = Field(
        default=True,
        title="Auto-Search on !add",
        description="Immediately trigger a background search when adding media via IRC.",
        json_schema_extra={
            "x-ui": {"order": 23, "visible_when": {"field": "enable_commands", "equals": True}}
        },
    )
    flood_delay_seconds: float = Field(
        default=0.7,
        ge=0.0,
        le=5.0,
        title="Outbound Flood Pacing (Seconds)",
        description="Delay between paced multi-line replies to avoid Excess Flood kicks.",
        json_schema_extra={"x-ui": {"order": 24}},
    )
    include_instance_name: bool = Field(
        default=True,
        title="Include Instance Name",
        description="Prefix alerts and replies with this instance's display name.",
        json_schema_extra={"x-ui": {"order": 25}},
    )

    @field_validator("server_password", "sasl_password", "nickserv_password", mode="before")
    @classmethod
    def _clean_optional_secrets(cls, value: Any) -> Any:
        return _coerce_blank_secret(value)

    @model_validator(mode="after")
    def _validate_irc_fields(self) -> IrcConfig:
        for field_name in (
            "server_host",
            "nickname",
            "username",
            "realname",
            "default_target",
            "command_prefix",
        ):
            val = getattr(self, field_name)
            if "\r" in val or "\n" in val or "\x00" in val:
                raise ValueError(f"{field_name} must not contain CR/LF/NUL characters")
        for chan in self.channels:
            if "\r" in chan or "\n" in chan or "\x00" in chan:
                raise ValueError("channels entries must not contain CR/LF/NUL characters")

        if self.auth_method == "sasl_plain":
            if not self.sasl_username.strip():
                raise ValueError("sasl_username is required when auth_method='sasl_plain'")
            if self.sasl_password is None or not self.sasl_password.get_secret_value().strip():
                raise ValueError("sasl_password is required when auth_method='sasl_plain'")
        elif self.auth_method == "nickserv" and (
            self.nickserv_password is None
            or not self.nickserv_password.get_secret_value().strip()
        ):
            raise ValueError("nickserv_password is required when auth_method='nickserv'")
        return self

    def to_connection_config(self, *, extra_channels: tuple[str, ...] = ()) -> IrcConnectionConfig:
        chans: list[str] = []
        for raw in (*self.channels, *extra_channels):
            cleaned = strip_crlf(raw).strip()
            if cleaned and cleaned not in chans:
                chans.append(cleaned)
        if self.default_target.startswith(("#", "&")):
            default_chan, _ = parse_channel_spec(self.default_target)
            if not any(parse_channel_spec(c)[0].lower() == default_chan.lower() for c in chans):
                chans.insert(0, self.default_target)
        return IrcConnectionConfig(
            host=self.server_host.strip(),
            port=self.server_port,
            use_tls=self.use_tls,
            verify_ssl=self.verify_ssl,
            nickname=self.nickname.strip(),
            username=self.username.strip(),
            realname=self.realname.strip(),
            server_password=(
                self.server_password.get_secret_value() if self.server_password else None
            ),
            auth_method=self.auth_method,
            sasl_username=self.sasl_username.strip(),
            sasl_password=self.sasl_password.get_secret_value() if self.sasl_password else None,
            nickserv_password=(
                self.nickserv_password.get_secret_value() if self.nickserv_password else None
            ),
            channels=tuple(chans),
            flood_delay_seconds=self.flood_delay_seconds,
        )


class IrcNotificationPlugin(NotificationPlugin[IrcConfig]):
    """Built-in direct TLS IRC notification & interactive bot plugin."""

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
    requires_admin: ClassVar[bool] = False

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.irc",
        name="IRC",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Media Harvester Core",
        description=(
            "Delivers paced TLS IRC notifications and maintains optional persistent bot "
            "sessions with SASL PLAIN / NickServ authentication and interactive commands."
        ),
        capabilities={
            "supports_commands": True,
            "supports_tls": True,
            "supports_sasl": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = IrcConfig

    @classmethod
    def configure_runtime_hooks(
        cls,
        *,
        session_resolver: IrcSessionResolver | None = None,
        stream_factory: IrcStreamFactory | None = None,
    ) -> None:
        global _IRC_SESSION_RESOLVER, _IRC_STREAM_FACTORY
        _IRC_SESSION_RESOLVER = session_resolver
        _IRC_STREAM_FACTORY = stream_factory

    async def _deliver_text(
        self,
        config: IrcConfig,
        ctx: PluginContext,
        *,
        target: str,
        text: str,
        use_notice: bool = False,
        allow_reuse: bool = True,
    ) -> int:
        target_name, _ = parse_channel_spec(target)
        if allow_reuse and _IRC_SESSION_RESOLVER is not None:
            active = _IRC_SESSION_RESOLVER(ctx.instance_id)
            if active is not None and active.connected:
                return await active.send_text(target_name, text, use_notice=use_notice)

        client = IrcClient(
            config.to_connection_config(),
            stream_factory=_IRC_STREAM_FACTORY,
        )
        await client.connect()
        try:
            return await client.send_text(target_name, text, use_notice=use_notice)
        finally:
            await client.close()

    async def test_connection(
        self, config: IrcConfig, ctx: PluginContext
    ) -> ConnectionTestResult:
        try:
            lines_sent = await self._deliver_text(
                config,
                ctx,
                target=config.default_target,
                text="Media Harvester IRC notification test succeeded.",
                use_notice=config.use_notice_for_notifications,
                allow_reuse=False,
            )
            return ConnectionTestResult(
                ok=True,
                message=(
                    f"Connected to {config.server_host}:{config.server_port} "
                    f"and delivered test message to {config.default_target}."
                ),
                details={
                    "tls": config.use_tls,
                    "auth_method": config.auth_method,
                    "lines_sent": lines_sent,
                    "commands_enabled": config.enable_commands,
                },
            )
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=redact_string(str(exc)))

    async def send(
        self,
        config: IrcConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        ev = _ensure_event(payload, trigger_fallback=event_name)
        await self.send_event(config, ctx, ev)

    async def send_event(
        self,
        config: IrcConfig,
        ctx: PluginContext,
        event: Any,
    ) -> dict[str, Any]:
        ev = _ensure_event(event)
        inst_name = (
            str(ev.details.get("instance_name") or "") if config.include_instance_name else ""
        )
        text = _format_notification_text(ev, instance_name=inst_name or None, compact_irc=True)
        lines_sent = await self._deliver_text(
            config,
            ctx,
            target=config.default_target,
            text=text,
            use_notice=config.use_notice_for_notifications,
            allow_reuse=True,
        )
        return {"ok": True, "platform": "irc", "lines_sent": lines_sent}
