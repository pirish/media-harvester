"""Lease-guarded Telegram Bot API long-polling service (`013`, `FR-005`, `SC-003`)."""

from __future__ import annotations

import asyncio
import contextlib
import socket
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import structlog
from sqlalchemy import select

from media_harvester.core.chatops.commands import ChatCommandService
from media_harvester.core.chatops.models import InboundChatMessage
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import ChatPollerState, PluginInstance
from media_harvester.core.logging import get_secret_registry, redact_string
from media_harvester.core.notifications.plugins.chatops import (
    TelegramConfig,
    TelegramNotificationPlugin,
)
from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.core.plugins.http import create_plugin_http_client
from media_harvester.core.plugins.service import PluginInstanceService

logger = structlog.get_logger(__name__)

_LEASE_SECONDS = 45


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=utcnow().tzinfo)
    return dt


def extract_telegram_update(
    *,
    instance_id: str,
    config: TelegramConfig,
    update: dict[str, Any],
) -> tuple[InboundChatMessage | None, str | None, int | None]:
    """Translate a Telegram Bot API Update dict into `(InboundChatMessage, cb_id, thread_id)`."""
    raw_update_id = update.get("update_id")
    if raw_update_id is None:
        return None, None, None

    cb = update.get("callback_query")
    if isinstance(cb, dict):
        sender = cb.get("from", {})
        message = cb.get("message", {})
        chat = message.get("chat", {}) if isinstance(message, dict) else {}
        sender_id = str(sender.get("id", "")) if isinstance(sender, dict) else ""
        chat_id = str(chat.get("id", "")) if isinstance(chat, dict) else ""
        chat_type = str(chat.get("type", "private")) if isinstance(chat, dict) else "private"
        cb_id = str(cb.get("id", "")) or None
        data = str(cb.get("data", ""))
        thread_id = message.get("message_thread_id") if isinstance(message, dict) else None
        if not sender_id or not chat_id or not data:
            return None, cb_id, thread_id
        return (
            InboundChatMessage(
                platform="telegram",
                instance_id=instance_id,
                update_id=f"tg:{raw_update_id}",
                sender_id=sender_id,
                chat_id=chat_id,
                is_group=chat_type in {"group", "supergroup"},
                callback_data=data,
                auto_search_on_add=config.auto_search_on_add,
                include_instance_name=config.include_instance_name,
            ),
            cb_id,
            int(thread_id) if isinstance(thread_id, int) else None,
        )

    msg = update.get("message")
    if isinstance(msg, dict):
        sender = msg.get("from", {})
        chat = msg.get("chat", {})
        text = str(msg.get("text") or "")
        sender_id = str(sender.get("id", "")) if isinstance(sender, dict) else ""
        chat_id = str(chat.get("id", "")) if isinstance(chat, dict) else ""
        chat_type = str(chat.get("type", "private")) if isinstance(chat, dict) else "private"
        thread_id = msg.get("message_thread_id")
        if not sender_id or not chat_id or not text:
            return None, None, None
        return (
            InboundChatMessage(
                platform="telegram",
                instance_id=instance_id,
                update_id=f"tg:{raw_update_id}",
                sender_id=sender_id,
                chat_id=chat_id,
                is_group=chat_type in {"group", "supergroup"},
                text=text,
                auto_search_on_add=config.auto_search_on_add,
                include_instance_name=config.include_instance_name,
            ),
            None,
            int(thread_id) if isinstance(thread_id, int) else None,
        )

    return None, None, None


class TelegramPollingService:
    """Background Telegram getUpdates long-poller with distributed SQL worker lease."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        plugin_service: PluginInstanceService,
        command_service: ChatCommandService,
        transport_provider: Callable[[], httpx.AsyncBaseTransport | None] | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._plugin_service = plugin_service
        self._command_service = command_service
        self._transport_provider = transport_provider
        self._worker_id = worker_id or f"{socket.gethostname()}-{uuid4().hex[:8]}"
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._active_instances: set[str] = set()
        self._plugin = TelegramNotificationPlugin()

    @property
    def worker_id(self) -> str:
        return self._worker_id

    def is_instance_active(self, instance_id: str) -> bool:
        return instance_id in self._active_instances

    async def start(self) -> None:
        if self._config.process_role not in {"all", "worker"}:
            return
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._supervise_loop(), name="telegram-chatops-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self._active_instances.clear()

    async def _acquire_or_renew_lease(self, instance_id: str) -> int | None:
        """Acquire or renew SQL lease; returns `last_update_id` if acquired, else None."""
        now = utcnow()
        exp = now + timedelta(seconds=_LEASE_SECONDS)
        async with self._db.session() as session:
            row = await session.get(ChatPollerState, instance_id)
            if row is None:
                row = ChatPollerState(
                    instance_id=instance_id,
                    platform="telegram",
                    last_update_id=0,
                    lease_owner=self._worker_id,
                    lease_expires_at=exp,
                    updated_at=now,
                )
                session.add(row)
                await session.commit()
                return 0
            cur_exp = _ensure_utc(row.lease_expires_at)
            if row.lease_owner not in (None, self._worker_id) and cur_exp and cur_exp > now:
                return None
            row.platform = "telegram"
            row.lease_owner = self._worker_id
            row.lease_expires_at = exp
            row.updated_at = now
            await session.commit()
            return int(row.last_update_id)

    async def _update_poll_state(
        self,
        instance_id: str,
        *,
        last_update_id: int | None = None,
        last_error: str | None = None,
    ) -> None:
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(ChatPollerState, instance_id)
            if row is None:
                return
            if last_update_id is not None and last_update_id > row.last_update_id:
                row.last_update_id = last_update_id
            row.last_poll_at = now
            row.last_error = redact_string(last_error) if last_error else None
            row.updated_at = now
            await session.commit()

    async def poll_instance_once(
        self,
        instance_id: str,
        *,
        timeout_override: int | None = None,
    ) -> int:
        """Run a single lease-guarded Telegram getUpdates poll cycle (testable directly)."""
        async with self._db.session() as session:
            row = await session.get(PluginInstance, instance_id)
            if row is None or not row.enabled or row.plugin_id != "notifications.telegram":
                return 0
            raw_settings = self._plugin_service.decrypt_settings_for_runtime(row)

        tg_cfg = TelegramConfig.model_validate(raw_settings)
        if not tg_cfg.enable_commands or tg_cfg.command_transport != "polling":
            return 0

        last_uid = await self._acquire_or_renew_lease(instance_id)
        if last_uid is None:
            self._active_instances.discard(instance_id)
            return 0

        self._active_instances.add(instance_id)
        token = tg_cfg.bot_token.get_secret_value().strip()
        get_secret_registry().register(token)
        poll_timeout = (
            timeout_override
            if timeout_override is not None
            else self._config.chatops_telegram_poll_timeout_seconds
        )
        transport = self._transport_provider() if self._transport_provider else None

        processed = 0
        try:
            async with create_plugin_http_client(
                self._config,
                timeout_seconds=float(poll_timeout + 10),
                transport=transport,
            ) as http_client:
                ctx = PluginContext(
                    instance_id=instance_id,
                    plugin_id="notifications.telegram",
                    http_client=http_client,
                    logger=logger.bind(instance_id=instance_id),
                )
                url = f"{str(tg_cfg.api_base_url).rstrip('/')}/bot{token}/getUpdates"
                params: dict[str, Any] = {
                    "timeout": poll_timeout,
                    "allowed_updates": ["message", "callback_query"],
                }
                if last_uid > 0:
                    params["offset"] = last_uid + 1

                resp = await http_client.post(url, json=params)
                if resp.status_code >= 400:
                    raise RuntimeError(f"Telegram getUpdates HTTP {resp.status_code}")
                data = resp.json()
                updates = data.get("result", []) if isinstance(data, dict) else []
                max_uid = last_uid

                for upd in updates:
                    if not isinstance(upd, dict):
                        continue
                    uid = upd.get("update_id")
                    if isinstance(uid, int) and uid > max_uid:
                        max_uid = uid
                    inbound, cb_id, thread_id = extract_telegram_update(
                        instance_id=instance_id, config=tg_cfg, update=upd
                    )
                    if inbound is None:
                        continue
                    reply = await self._command_service.handle_message(inbound)
                    processed += 1
                    if cb_id and (reply.should_reply or reply.callback_toast):
                        with contextlib.suppress(Exception):
                            await self._plugin.answer_callback_query(
                                tg_cfg,
                                ctx,
                                callback_query_id=cb_id,
                                text=reply.callback_toast or "",
                            )
                    if reply.should_reply and reply.text:
                        await self._plugin.send_chat_message(
                            tg_cfg,
                            ctx,
                            chat_id=inbound.chat_id,
                            text=reply.text,
                            buttons=reply.buttons,
                            thread_id=thread_id,
                        )

                await self._update_poll_state(
                    instance_id, last_update_id=max_uid, last_error=None
                )
        except Exception as exc:
            err = redact_string(str(exc))
            logger.warning("telegram_poller_error", instance_id=instance_id, error=err)
            await self._update_poll_state(instance_id, last_error=err)
            raise
        return processed

    async def _supervise_loop(self) -> None:
        backoff_s = 2.0
        while not self._stop_event.is_set():
            try:
                async with self._db.session() as session:
                    stmt = select(PluginInstance.instance_id).where(
                        PluginInstance.plugin_id == "notifications.telegram",
                        PluginInstance.enabled.is_(True),
                    )
                    ids = list((await session.execute(stmt)).scalars().all())

                polled_any = False
                for iid in ids:
                    if self._stop_event.is_set():
                        break
                    try:
                        await self.poll_instance_once(iid)
                        polled_any = True
                        backoff_s = 2.0
                    except Exception:
                        await asyncio.sleep(min(backoff_s, 60.0))
                        backoff_s = min(backoff_s * 2.0, 60.0)
                if not polled_any:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self._stop_event.wait(), timeout=5.0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("telegram_poller_supervisor_error", error=redact_string(str(exc)))
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop_event.wait(), timeout=min(backoff_s, 60.0))
                backoff_s = min(backoff_s * 2.0, 60.0)
