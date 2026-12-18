"""Typed DTOs and identity normalizers for Telegram, WhatsApp & IRC ChatOps (`013`)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from media_harvester.core.config import MediaType, Role

ChatPlatform = Literal["telegram", "whatsapp", "irc"]
ChatCommandStatus = Literal["succeeded", "denied", "throttled", "error", "ignored", "duplicate"]

CHATOPS_PLUGIN_PLATFORMS: dict[str, ChatPlatform] = {
    "notifications.telegram": "telegram",
    "notifications.whatsapp": "whatsapp",
    "notifications.irc": "irc",
}

_TELEGRAM_ID_RE = re.compile(r"^-?\d{1,32}$")
_NON_DIGIT_RE = re.compile(r"[^\d]")
_CRLF_RE = re.compile(r"[\r\n\x00]")


def strip_crlf(value: str) -> str:
    """Remove CR, LF, and NUL characters to prevent protocol injection."""
    return _CRLF_RE.sub("", value)


def normalize_whatsapp_phone(raw: str) -> str:
    """Normalize WhatsApp phone numbers or JIDs (e.g., `15551234567@c.us`) to `+<digits>`."""
    cleaned = raw.strip()
    if "@" in cleaned:
        cleaned = cleaned.split("@", 1)[0]
    digits = _NON_DIGIT_RE.sub("", cleaned)
    if len(digits) < 6 or len(digits) > 15:
        raise ValueError(
            "WhatsApp phone number must contain 6 to 15 digits (E.164 format, e.g. +15551234567)"
        )
    return f"+{digits}"


def normalize_external_user_id(platform: ChatPlatform, raw: str) -> str:
    """Normalize platform-specific sender identity for allowlist storage and lookup."""
    cleaned = strip_crlf(raw).strip()
    if not cleaned:
        raise ValueError("external_user_id cannot be empty")
    if platform == "telegram":
        if not _TELEGRAM_ID_RE.match(cleaned):
            raise ValueError("Telegram user ID must be a numeric identifier (e.g. 123456789)")
        return cleaned
    if platform == "whatsapp":
        return normalize_whatsapp_phone(cleaned)
    # IRC supports `account:<name>`, `nick!user@host`, or bare `nick` (opt-in private servers)
    if " " in cleaned:
        raise ValueError("IRC sender identity cannot contain whitespace")
    return cleaned.lower()


def mask_sender_ref(platform: ChatPlatform, raw: str) -> str:
    """Mask unknown sender phone numbers for privacy in audit logs."""
    cleaned = strip_crlf(raw).strip()
    if platform == "whatsapp" and len(cleaned) >= 6:
        return f"{cleaned[:3]}***{cleaned[-4:]}"
    return cleaned[:128]


class ChatInlineButton(BaseModel):
    label: str = Field(min_length=1, max_length=64)
    callback_data: str = Field(min_length=1, max_length=64)


class InboundChatMessage(BaseModel):
    """Normalized inbound chat message or callback from Telegram, WhatsApp, or IRC."""

    platform: ChatPlatform
    instance_id: str
    update_id: str
    sender_id: str
    chat_id: str
    is_group: bool = False
    text: str = ""
    callback_data: str | None = None
    # IRC-specific identity fields for account-tag / hostmask verification
    irc_account: str | None = None
    irc_hostmask: str | None = None
    irc_nick: str | None = None
    bot_nick: str | None = None
    command_prefix: str = "!"
    allow_nick_only_auth: bool = False
    auto_search_on_add: bool = True
    include_instance_name: bool = True


class ChatCommandReply(BaseModel):
    """Structured platform-agnostic reply produced by ChatCommandService."""

    status: ChatCommandStatus
    text: str = ""
    should_reply: bool = True
    buttons: list[ChatInlineButton] = Field(default_factory=list)
    callback_toast: str | None = None
    command: str = ""
    media_type: str | None = None


class AuthorizedChatSenderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instance_id: str = Field(min_length=1, max_length=36)
    external_user_id: str = Field(min_length=1, max_length=128)
    allowed_chat_id: str | None = Field(default=None, max_length=128)
    display_label: str = Field(default="", max_length=128)
    role: Role = "readonly"
    allowed_media_types: list[MediaType] = Field(default_factory=list)
    enabled: bool = True

    @field_validator("allowed_chat_id", mode="before")
    @classmethod
    def _clean_chat_id(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = strip_crlf(str(value)).strip()
        return cleaned or None


class AuthorizedChatSenderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed_chat_id: str | None = Field(default=None, max_length=128)
    display_label: str | None = Field(default=None, max_length=128)
    role: Role | None = None
    allowed_media_types: list[MediaType] | None = None
    enabled: bool | None = None

    @field_validator("allowed_chat_id", mode="before")
    @classmethod
    def _clean_chat_id(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = strip_crlf(str(value)).strip()
        return cleaned or None


class AuthorizedChatSenderDTO(BaseModel):
    sender_id: str
    instance_id: str
    platform: ChatPlatform
    external_user_id: str
    allowed_chat_id: str | None = None
    display_label: str = ""
    role: Role
    allowed_media_types: list[MediaType] = Field(default_factory=list)
    enabled: bool = True
    created_at: datetime
    updated_at: datetime


class ChatCommandAuditDTO(BaseModel):
    audit_id: str
    instance_id: str
    platform: ChatPlatform
    sender_ref: str
    chat_ref: str
    role: str | None = None
    command: str
    media_type: str | None = None
    status: str
    summary: str
    latency_ms: int
    created_at: datetime


class ChatOpsInstanceStatusDTO(BaseModel):
    instance_id: str
    display_name: str
    platform: ChatPlatform
    enabled: bool
    enable_commands: bool
    transport: str
    webhook_path: str | None = None
    authorized_sender_count: int = 0
    listener_active: bool = False
    last_activity_at: datetime | None = None
    last_error: str | None = None


class ChatOpsStatusDTO(BaseModel):
    process_role: str
    enabled_media_types: list[MediaType]
    instances: list[ChatOpsInstanceStatusDTO] = Field(default_factory=list)
