"""ChatOps management service: sender allowlists, audit logs, status & webhook dispatch (`013`)."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
from collections.abc import Callable
from typing import Any, cast

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.chatops.commands import ChatCommandService
from media_harvester.core.chatops.models import (
    CHATOPS_PLUGIN_PLATFORMS,
    AuthorizedChatSenderCreate,
    AuthorizedChatSenderDTO,
    AuthorizedChatSenderUpdate,
    ChatCommandAuditDTO,
    ChatOpsInstanceStatusDTO,
    ChatOpsStatusDTO,
    ChatPlatform,
    InboundChatMessage,
    normalize_external_user_id,
    normalize_whatsapp_phone,
)
from media_harvester.core.chatops.poller import extract_telegram_update
from media_harvester.core.config import VALID_MEDIA_TYPE_SET, InstanceConfig, MediaType, Role
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    ChatAuthorizedSender,
    ChatCommandAuditLog,
    ChatPollerState,
    PluginInstance,
)
from media_harvester.core.notifications.plugins.chatops import (
    IrcConfig,
    TelegramConfig,
    TelegramNotificationPlugin,
    WhatsAppConfig,
    WhatsAppNotificationPlugin,
)
from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.core.plugins.http import create_plugin_http_client
from media_harvester.core.plugins.service import PluginInstanceService

logger = structlog.get_logger(__name__)


class ChatOpsNotFoundError(LookupError):
    """Raised when a ChatOps target or authorized sender is missing (HTTP 404)."""


class ChatOpsConflictError(ValueError):
    """Raised on duplicate authorized sender mappings (HTTP 409)."""


class ChatOpsForbiddenError(PermissionError):
    """Raised on invalid webhook secret/HMAC signatures (HTTP 403)."""


class ChatOpsValidationError(ValueError):
    """Raised on invalid ChatOps sender payload or target type (HTTP 422)."""


def _sender_row_to_dto(row: ChatAuthorizedSender) -> AuthorizedChatSenderDTO:
    raw_mts = json.loads(row.allowed_media_types_json or "[]")
    mts = (
        [cast(MediaType, m) for m in raw_mts if m in VALID_MEDIA_TYPE_SET]
        if isinstance(raw_mts, list)
        else []
    )
    return AuthorizedChatSenderDTO(
        sender_id=row.sender_id,
        instance_id=row.instance_id,
        platform=cast(ChatPlatform, row.platform),
        external_user_id=row.external_user_id,
        allowed_chat_id=row.allowed_chat_id,
        display_label=row.display_label,
        role=cast(Role, row.role),
        allowed_media_types=mts,
        enabled=row.enabled,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _audit_row_to_dto(row: ChatCommandAuditLog) -> ChatCommandAuditDTO:
    return ChatCommandAuditDTO(
        audit_id=row.audit_id,
        instance_id=row.instance_id,
        platform=cast(ChatPlatform, row.platform),
        sender_ref=row.sender_ref,
        chat_ref=row.chat_ref,
        role=row.role,
        command=row.command,
        media_type=row.media_type,
        status=row.status,
        summary=row.summary,
        latency_ms=row.latency_ms,
        created_at=row.created_at,
    )


def _verify_hmac_sha256(secret: str, raw_body: bytes, signature_header: str) -> bool:
    cleaned = signature_header.strip()
    if cleaned.lower().startswith("sha256="):
        cleaned = cleaned[7:]
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.lower(), cleaned.lower())


def extract_whatsapp_messages(
    *,
    instance_id: str,
    config: WhatsAppConfig,
    payload: dict[str, Any],
) -> list[InboundChatMessage]:
    """Extract normalized inbound WhatsApp commands across Cloud API, WAHA, Evolution, & Generic."""
    messages: list[InboundChatMessage] = []

    if config.provider_mode == "cloud_api":
        entries = payload.get("entry", [])
        if not isinstance(entries, list):
            return []
        for entry in entries:
            changes = entry.get("changes", []) if isinstance(entry, dict) else []
            for change in changes:
                val = change.get("value", {}) if isinstance(change, dict) else {}
                msgs = val.get("messages", []) if isinstance(val, dict) else []
                for m in msgs:
                    if not isinstance(m, dict):
                        continue
                    msg_type = str(m.get("type", ""))
                    if msg_type != "text":
                        continue
                    raw_from = str(m.get("from", "")).strip()
                    msg_id = str(m.get("id", "")).strip()
                    text_obj = m.get("text", {})
                    text = str(text_obj.get("body", "")) if isinstance(text_obj, dict) else ""
                    if not raw_from or not msg_id or not text:
                        continue
                    try:
                        norm_phone = normalize_whatsapp_phone(raw_from)
                    except ValueError:
                        continue
                    messages.append(
                        InboundChatMessage(
                            platform="whatsapp",
                            instance_id=instance_id,
                            update_id=f"wa:{msg_id}",
                            sender_id=norm_phone,
                            chat_id=norm_phone,
                            is_group=False,
                            text=text,
                            auto_search_on_add=config.auto_search_on_add,
                            include_instance_name=config.include_instance_name,
                        )
                    )
        return messages

    # Self-hosted bridge presets
    if config.bridge_preset == "waha":
        event_name = str(payload.get("event", "message"))
        if event_name not in {"message", "message.any"}:
            return []
        inner = payload.get("payload", payload)
        if not isinstance(inner, dict) or inner.get("fromMe") is True:
            return []
        chat_jid = str(inner.get("from", "")).strip()
        is_group = chat_jid.endswith("@g.us")
        raw_sender = str(inner.get("author") or chat_jid).strip() if is_group else chat_jid
        msg_id = str(inner.get("id", "")).strip()
        text = str(inner.get("body", ""))
        if not raw_sender or not msg_id or not text:
            return []
        try:
            norm_sender = normalize_whatsapp_phone(raw_sender)
        except ValueError:
            return []
        messages.append(
            InboundChatMessage(
                platform="whatsapp",
                instance_id=instance_id,
                update_id=f"waha:{msg_id}",
                sender_id=norm_sender,
                chat_id=chat_jid or norm_sender,
                is_group=is_group,
                text=text,
                auto_search_on_add=config.auto_search_on_add,
                include_instance_name=config.include_instance_name,
            )
        )
        return messages

    if config.bridge_preset == "evolution":
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            return []
        key = data.get("key", {})
        if not isinstance(key, dict) or key.get("fromMe") is True:
            return []
        remote_jid = str(key.get("remoteJid", "")).strip()
        is_group = remote_jid.endswith("@g.us")
        raw_sender = str(key.get("participant") or remote_jid).strip() if is_group else remote_jid
        msg_id = str(key.get("id", "")).strip()
        msg_body = data.get("message", {})
        text = ""
        if isinstance(msg_body, dict):
            text = str(
                msg_body.get("conversation")
                or (msg_body.get("extendedTextMessage") or {}).get("text")
                or ""
            )
        if not raw_sender or not msg_id or not text:
            return []
        try:
            norm_sender = normalize_whatsapp_phone(raw_sender)
        except ValueError:
            return []
        messages.append(
            InboundChatMessage(
                platform="whatsapp",
                instance_id=instance_id,
                update_id=f"evo:{msg_id}",
                sender_id=norm_sender,
                chat_id=remote_jid or norm_sender,
                is_group=is_group,
                text=text,
                auto_search_on_add=config.auto_search_on_add,
                include_instance_name=config.include_instance_name,
            )
        )
        return messages

    # Generic JSON bridge format
    raw_sender = str(payload.get("sender", "")).strip()
    msg_id = str(payload.get("update_id") or payload.get("message_id") or "").strip()
    text = str(payload.get("text", ""))
    chat_id = str(payload.get("chat_id") or raw_sender).strip()
    is_group = bool(payload.get("is_group", False))
    if not raw_sender or not msg_id or not text:
        return []
    try:
        norm_sender = normalize_whatsapp_phone(raw_sender)
    except ValueError:
        return []
    messages.append(
        InboundChatMessage(
            platform="whatsapp",
            instance_id=instance_id,
            update_id=f"gen:{msg_id}",
            sender_id=norm_sender,
            chat_id=chat_id or norm_sender,
            is_group=is_group,
            text=text,
            auto_search_on_add=config.auto_search_on_add,
            include_instance_name=config.include_instance_name,
        )
    )
    return messages


class ChatOpsManagementService:
    """Admin CRUD for authorized senders, audit log queries, status & webhook handling."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        plugin_service: PluginInstanceService,
        command_service: ChatCommandService,
        transport_provider: Callable[[], httpx.AsyncBaseTransport | None] | None = None,
        listener_active_check: Callable[[str], bool] | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._plugin_service = plugin_service
        self._command_service = command_service
        self._transport_provider = transport_provider
        self._listener_active_check = listener_active_check
        self._tg_plugin = TelegramNotificationPlugin()
        self._wa_plugin = WhatsAppNotificationPlugin()

    # ------------------------------------------------------------------
    # Authorized Sender CRUD
    # ------------------------------------------------------------------

    async def list_senders(
        self,
        session: AsyncSession,
        *,
        instance_id: str | None = None,
        platform: ChatPlatform | None = None,
    ) -> list[AuthorizedChatSenderDTO]:
        stmt = select(ChatAuthorizedSender).order_by(ChatAuthorizedSender.created_at.asc())
        if instance_id:
            stmt = stmt.where(ChatAuthorizedSender.instance_id == instance_id)
        if platform:
            stmt = stmt.where(ChatAuthorizedSender.platform == platform)
        rows = (await session.execute(stmt)).scalars().all()
        return [_sender_row_to_dto(r) for r in rows]

    async def create_sender(
        self, session: AsyncSession, payload: AuthorizedChatSenderCreate
    ) -> AuthorizedChatSenderDTO:
        plugin_row = await session.get(PluginInstance, payload.instance_id)
        if plugin_row is None:
            raise ChatOpsNotFoundError(f"Plugin instance '{payload.instance_id}' not found")
        platform = CHATOPS_PLUGIN_PLATFORMS.get(plugin_row.plugin_id)
        if platform is None:
            raise ChatOpsValidationError(
                f"Plugin '{plugin_row.plugin_id}' is not a ChatOps platform "
                "(expected notifications.telegram, notifications.whatsapp, or notifications.irc)"
            )
        try:
            normalized_user = normalize_external_user_id(platform, payload.external_user_id)
        except ValueError as exc:
            raise ChatOpsValidationError(str(exc)) from exc

        now = utcnow()
        row = ChatAuthorizedSender(
            instance_id=payload.instance_id,
            platform=platform,
            external_user_id=normalized_user,
            allowed_chat_id=payload.allowed_chat_id,
            display_label=payload.display_label.strip(),
            role=payload.role,
            allowed_media_types_json=json.dumps(list(payload.allowed_media_types)),
            enabled=payload.enabled,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise ChatOpsConflictError(
                f"Sender '{normalized_user}' is already authorized for instance "
                f"'{payload.instance_id}'."
            ) from exc
        await session.refresh(row)
        return _sender_row_to_dto(row)

    async def update_sender(
        self,
        session: AsyncSession,
        sender_id: str,
        payload: AuthorizedChatSenderUpdate,
    ) -> AuthorizedChatSenderDTO:
        row = await session.get(ChatAuthorizedSender, sender_id)
        if row is None:
            raise ChatOpsNotFoundError(f"Authorized sender '{sender_id}' not found")
        fields_set = payload.model_fields_set
        if "allowed_chat_id" in fields_set:
            row.allowed_chat_id = payload.allowed_chat_id
        if "display_label" in fields_set and payload.display_label is not None:
            row.display_label = payload.display_label.strip()
        if "role" in fields_set and payload.role is not None:
            row.role = payload.role
        if "allowed_media_types" in fields_set and payload.allowed_media_types is not None:
            row.allowed_media_types_json = json.dumps(list(payload.allowed_media_types))
        if "enabled" in fields_set and payload.enabled is not None:
            row.enabled = payload.enabled
        row.updated_at = utcnow()
        await session.commit()
        await session.refresh(row)
        return _sender_row_to_dto(row)

    async def delete_sender(self, session: AsyncSession, sender_id: str) -> None:
        row = await session.get(ChatAuthorizedSender, sender_id)
        if row is None:
            raise ChatOpsNotFoundError(f"Authorized sender '{sender_id}' not found")
        await session.delete(row)
        await session.commit()

    # ------------------------------------------------------------------
    # Audit Logs & Status
    # ------------------------------------------------------------------

    async def list_audit_logs(
        self,
        session: AsyncSession,
        *,
        instance_id: str | None = None,
        platform: ChatPlatform | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[ChatCommandAuditDTO]:
        stmt = (
            select(ChatCommandAuditLog)
            .order_by(ChatCommandAuditLog.created_at.desc())
            .limit(max(1, min(limit, 200)))
        )
        if instance_id:
            stmt = stmt.where(ChatCommandAuditLog.instance_id == instance_id)
        if platform:
            stmt = stmt.where(ChatCommandAuditLog.platform == platform)
        if status:
            stmt = stmt.where(ChatCommandAuditLog.status == status)
        rows = (await session.execute(stmt)).scalars().all()
        return [_audit_row_to_dto(r) for r in rows]

    async def get_status(self, session: AsyncSession) -> ChatOpsStatusDTO:
        stmt = select(PluginInstance).where(
            PluginInstance.plugin_id.in_(list(CHATOPS_PLUGIN_PLATFORMS.keys()))
        )
        plugin_rows = list((await session.execute(stmt)).scalars().all())

        sender_counts_stmt = select(
            ChatAuthorizedSender.instance_id,
            func.count(ChatAuthorizedSender.sender_id),
        ).group_by(ChatAuthorizedSender.instance_id)
        sender_counts = {
            str(iid): int(cnt) for iid, cnt in (await session.execute(sender_counts_stmt)).all()
        }

        poller_rows = {
            r.instance_id: r
            for r in (await session.execute(select(ChatPollerState))).scalars().all()
        }

        instances: list[ChatOpsInstanceStatusDTO] = []
        for row in plugin_rows:
            platform = CHATOPS_PLUGIN_PLATFORMS[row.plugin_id]
            raw = self._plugin_service.decrypt_settings_for_runtime(row)
            enable_cmds = False
            transport = "disabled"
            webhook_path: str | None = None
            with contextlib.suppress(Exception):
                if platform == "telegram":
                    tg = TelegramConfig.model_validate(raw)
                    enable_cmds = tg.enable_commands
                    transport = tg.command_transport if tg.enable_commands else "notify_only"
                    if tg.enable_commands and tg.command_transport == "webhook":
                        webhook_path = f"/api/v1/chatops/webhooks/telegram/{row.instance_id}"
                elif platform == "whatsapp":
                    wa = WhatsAppConfig.model_validate(raw)
                    enable_cmds = wa.enable_commands
                    transport = (
                        wa.provider_mode
                        if wa.provider_mode == "cloud_api"
                        else f"bridge:{wa.bridge_preset}"
                    )
                    if wa.enable_commands:
                        webhook_path = f"/api/v1/chatops/webhooks/whatsapp/{row.instance_id}"
                else:
                    irc = IrcConfig.model_validate(raw)
                    enable_cmds = irc.enable_commands
                    transport = "irc_tls" if irc.use_tls else "irc_plain"

            pstate = poller_rows.get(row.instance_id)
            active = (
                bool(self._listener_active_check(row.instance_id))
                if self._listener_active_check
                else False
            )
            instances.append(
                ChatOpsInstanceStatusDTO(
                    instance_id=row.instance_id,
                    display_name=row.display_name,
                    platform=platform,
                    enabled=row.enabled,
                    enable_commands=enable_cmds,
                    transport=transport,
                    webhook_path=webhook_path,
                    authorized_sender_count=sender_counts.get(row.instance_id, 0),
                    listener_active=active,
                    last_activity_at=pstate.last_poll_at if pstate else None,
                    last_error=pstate.last_error if pstate else None,
                )
            )

        return ChatOpsStatusDTO(
            process_role=self._config.process_role,
            enabled_media_types=list(self._config.enabled_media_types_tuple),
            instances=instances,
        )

    # ------------------------------------------------------------------
    # Inbound Provider Webhooks (Telegram & WhatsApp)
    # ------------------------------------------------------------------

    async def handle_telegram_webhook(
        self,
        *,
        instance_id: str,
        secret_token_header: str | None,
        update_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if self._config.process_role not in {"all", "web"}:
            raise ChatOpsNotFoundError("Webhook endpoints are disabled on worker-only processes")
        async with self._db.session() as session:
            row = await session.get(PluginInstance, instance_id)
            if row is None or not row.enabled or row.plugin_id != "notifications.telegram":
                raise ChatOpsNotFoundError("Telegram webhook target not found")
            raw = self._plugin_service.decrypt_settings_for_runtime(row)

        tg_cfg = TelegramConfig.model_validate(raw)
        if not tg_cfg.enable_commands or tg_cfg.command_transport != "webhook":
            raise ChatOpsNotFoundError("Telegram webhook mode is not enabled on this target")

        expected = (
            tg_cfg.webhook_secret_token.get_secret_value() if tg_cfg.webhook_secret_token else ""
        )
        if not expected or not secret_token_header or not hmac.compare_digest(
            expected, secret_token_header
        ):
            raise ChatOpsForbiddenError("Invalid Telegram webhook secret token")

        inbound, cb_id, thread_id = extract_telegram_update(
            instance_id=instance_id, config=tg_cfg, update=update_payload
        )
        if inbound is None:
            return {"ok": True, "status": "ignored"}

        reply = await self._command_service.handle_message(inbound)
        transport = self._transport_provider() if self._transport_provider else None
        should_ack_cb = bool(cb_id and (reply.should_reply or reply.callback_toast))
        if should_ack_cb or (reply.should_reply and reply.text):
            async with create_plugin_http_client(self._config, transport=transport) as http_client:
                ctx = PluginContext(
                    instance_id=instance_id,
                    plugin_id="notifications.telegram",
                    http_client=http_client,
                    logger=logger.bind(instance_id=instance_id),
                )
                if should_ack_cb and cb_id:
                    with contextlib.suppress(Exception):
                        await self._tg_plugin.answer_callback_query(
                            tg_cfg,
                            ctx,
                            callback_query_id=cb_id,
                            text=reply.callback_toast or "",
                        )
                if reply.should_reply and reply.text:
                    await self._tg_plugin.send_chat_message(
                        tg_cfg,
                        ctx,
                        chat_id=inbound.chat_id,
                        text=reply.text,
                        buttons=reply.buttons,
                        thread_id=thread_id,
                    )
        return {"ok": True, "status": reply.status}

    async def verify_whatsapp_challenge(
        self,
        *,
        instance_id: str,
        hub_mode: str | None,
        hub_verify_token: str | None,
        hub_challenge: str | None,
    ) -> str:
        if self._config.process_role not in {"all", "web"}:
            raise ChatOpsNotFoundError("Webhook endpoints are disabled on worker-only processes")
        async with self._db.session() as session:
            row = await session.get(PluginInstance, instance_id)
            if row is None or not row.enabled or row.plugin_id != "notifications.whatsapp":
                raise ChatOpsNotFoundError("WhatsApp webhook target not found")
            raw = self._plugin_service.decrypt_settings_for_runtime(row)

        wa_cfg = WhatsAppConfig.model_validate(raw)
        if not wa_cfg.enable_commands or wa_cfg.provider_mode != "cloud_api":
            raise ChatOpsNotFoundError("WhatsApp Cloud API webhook is not enabled on this target")

        expected = (
            wa_cfg.webhook_verify_token.get_secret_value() if wa_cfg.webhook_verify_token else ""
        )
        if (
            hub_mode != "subscribe"
            or not expected
            or not hub_verify_token
            or not hmac.compare_digest(expected, hub_verify_token)
            or not hub_challenge
        ):
            raise ChatOpsForbiddenError("Invalid WhatsApp webhook verification challenge")
        return hub_challenge

    async def handle_whatsapp_webhook(
        self,
        *,
        instance_id: str,
        raw_body: bytes,
        hub_signature_256: str | None,
        bridge_secret_header: str | None,
        bridge_hmac_header: str | None,
    ) -> dict[str, Any]:
        if self._config.process_role not in {"all", "web"}:
            raise ChatOpsNotFoundError("Webhook endpoints are disabled on worker-only processes")
        async with self._db.session() as session:
            row = await session.get(PluginInstance, instance_id)
            if row is None or not row.enabled or row.plugin_id != "notifications.whatsapp":
                raise ChatOpsNotFoundError("WhatsApp webhook target not found")
            raw = self._plugin_service.decrypt_settings_for_runtime(row)

        wa_cfg = WhatsAppConfig.model_validate(raw)
        if not wa_cfg.enable_commands:
            raise ChatOpsNotFoundError("WhatsApp commands are not enabled on this target")

        # Strict cryptographic / secret verification before JSON parsing (FR-010)
        if wa_cfg.provider_mode == "cloud_api":
            app_secret = wa_cfg.app_secret.get_secret_value() if wa_cfg.app_secret else ""
            if not app_secret or not hub_signature_256 or not _verify_hmac_sha256(
                app_secret, raw_body, hub_signature_256
            ):
                raise ChatOpsForbiddenError("Invalid Meta X-Hub-Signature-256 signature")
        else:
            bridge_secret = (
                wa_cfg.bridge_webhook_secret.get_secret_value()
                if wa_cfg.bridge_webhook_secret
                else ""
            )
            secret_ok = bool(
                bridge_secret
                and bridge_secret_header
                and hmac.compare_digest(bridge_secret, bridge_secret_header)
            )
            hmac_ok = bool(
                bridge_secret
                and bridge_hmac_header
                and _verify_hmac_sha256(bridge_secret, raw_body, bridge_hmac_header)
            )
            if not (secret_ok or hmac_ok):
                raise ChatOpsForbiddenError("Invalid WhatsApp bridge webhook secret or signature")

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise ChatOpsValidationError("Malformed JSON webhook body") from exc
        if not isinstance(payload, dict):
            return {"ok": True, "processed": 0}

        inbound_list = extract_whatsapp_messages(
            instance_id=instance_id, config=wa_cfg, payload=payload
        )
        if not inbound_list:
            return {"ok": True, "processed": 0}

        processed = 0
        transport = self._transport_provider() if self._transport_provider else None
        async with create_plugin_http_client(self._config, transport=transport) as http_client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id="notifications.whatsapp",
                http_client=http_client,
                logger=logger.bind(instance_id=instance_id),
            )
            for inbound in inbound_list:
                reply = await self._command_service.handle_message(inbound)
                processed += 1
                if reply.should_reply and reply.text:
                    await self._wa_plugin.send_chat_message(
                        wa_cfg,
                        ctx,
                        recipient=inbound.chat_id,
                        text=reply.text,
                        instance_name=self._config.instance_name,
                    )
        return {"ok": True, "processed": processed}
