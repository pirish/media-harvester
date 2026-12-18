"""Supervised lease-guarded persistent IRC bot service (`013`, `FR-015`, `SC-003`)."""

from __future__ import annotations

import asyncio
import contextlib
import socket
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import uuid4

import structlog
from sqlalchemy import select

from media_harvester.core.chatops.commands import ChatCommandService
from media_harvester.core.chatops.irc_client import IrcClient, IrcMessage, IrcStreamFactory
from media_harvester.core.chatops.models import InboundChatMessage
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import ChatPollerState, PluginInstance
from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.plugins.chatops import IrcConfig
from media_harvester.core.plugins.service import PluginInstanceService

logger = structlog.get_logger(__name__)

_IRC_LEASE_SECONDS = 45


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=utcnow().tzinfo)
    return dt


def build_irc_inbound_message(
    *,
    instance_id: str,
    config: IrcConfig,
    bot_nick: str,
    msg: IrcMessage,
    seq_id: int,
) -> tuple[InboundChatMessage, str] | None:
    """Convert an IRC PRIVMSG into `(InboundChatMessage, reply_target)` or None."""
    if msg.command != "PRIVMSG" or len(msg.params) < 2:
        return None
    sender_nick = msg.nick
    if not sender_nick or sender_nick.lower() == bot_nick.lower():
        return None
    target = msg.params[0]
    text = msg.params[1]
    is_channel = target.startswith(("#", "&"))
    reply_target = target if is_channel else sender_nick
    msg_id = msg.tags.get("msgid") or f"irc:{instance_id}:{seq_id}:{sender_nick}"
    sender_id = (
        f"account:{msg.account}"
        if msg.account
        else (msg.prefix or sender_nick)
    )
    inbound = InboundChatMessage(
        platform="irc",
        instance_id=instance_id,
        update_id=msg_id[:192],
        sender_id=sender_id,
        chat_id=reply_target,
        is_group=is_channel,
        text=text,
        irc_account=msg.account,
        irc_hostmask=msg.prefix,
        irc_nick=sender_nick,
        bot_nick=bot_nick,
        command_prefix=config.command_prefix,
        allow_nick_only_auth=config.allow_nick_only_auth,
        auto_search_on_add=config.auto_search_on_add,
        include_instance_name=config.include_instance_name,
    )
    return inbound, reply_target


class IrcBotService:
    """Manages persistent lease-guarded TLS IRC bot sessions for `notifications.irc` targets."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        plugin_service: PluginInstanceService,
        command_service: ChatCommandService,
        stream_factory_provider: Callable[[], IrcStreamFactory | None] | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._plugin_service = plugin_service
        self._command_service = command_service
        self._stream_factory_provider = stream_factory_provider
        self._worker_id = worker_id or f"{socket.gethostname()}-irc-{uuid4().hex[:8]}"
        self._stop_event = asyncio.Event()
        self._supervisor_task: asyncio.Task[None] | None = None
        self._bot_tasks: dict[str, asyncio.Task[None]] = {}
        self._active_clients: dict[str, IrcClient] = {}
        self._seq_counter: int = 0

    def get_active_client(self, instance_id: str) -> IrcClient | None:
        client = self._active_clients.get(instance_id)
        return client if (client is not None and client.connected) else None

    def is_instance_active(self, instance_id: str) -> bool:
        return self.get_active_client(instance_id) is not None

    async def start(self) -> None:
        if self._config.process_role not in {"all", "worker"}:
            return
        if self._supervisor_task is not None and not self._supervisor_task.done():
            return
        self._stop_event.clear()
        self._supervisor_task = asyncio.create_task(
            self._supervise_loop(), name="irc-chatops-supervisor"
        )

    async def stop(self) -> None:
        self._stop_event.set()
        if self._supervisor_task is not None:
            self._supervisor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._supervisor_task
            self._supervisor_task = None
        for task in list(self._bot_tasks.values()):
            task.cancel()
        for task in list(self._bot_tasks.values()):
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._bot_tasks.clear()
        for client in list(self._active_clients.values()):
            with contextlib.suppress(Exception):
                await client.close()
        self._active_clients.clear()

    async def _acquire_or_renew_lease(self, instance_id: str) -> bool:
        now = utcnow()
        exp = now + timedelta(seconds=_IRC_LEASE_SECONDS)
        async with self._db.session() as session:
            row = await session.get(ChatPollerState, instance_id)
            if row is None:
                session.add(
                    ChatPollerState(
                        instance_id=instance_id,
                        platform="irc",
                        last_update_id=0,
                        lease_owner=self._worker_id,
                        lease_expires_at=exp,
                        last_poll_at=now,
                        updated_at=now,
                    )
                )
                await session.commit()
                return True
            cur_exp = _ensure_utc(row.lease_expires_at)
            if row.lease_owner not in (None, self._worker_id) and cur_exp and cur_exp > now:
                return False
            row.platform = "irc"
            row.lease_owner = self._worker_id
            row.lease_expires_at = exp
            row.last_poll_at = now
            row.updated_at = now
            await session.commit()
            return True

    async def _record_state(self, instance_id: str, *, last_error: str | None = None) -> None:
        now = utcnow()
        async with self._db.session() as session:
            row = await session.get(ChatPollerState, instance_id)
            if row is None:
                return
            row.last_poll_at = now
            row.last_error = redact_string(last_error) if last_error else None
            row.updated_at = now
            await session.commit()

    async def run_instance_session(
        self,
        instance_id: str,
        *,
        max_messages: int | None = None,
    ) -> int:
        """Connect a single lease-guarded IRC session and process messages (directly testable)."""
        async with self._db.session() as session:
            row = await session.get(PluginInstance, instance_id)
            if row is None or not row.enabled or row.plugin_id != "notifications.irc":
                return 0
            raw = self._plugin_service.decrypt_settings_for_runtime(row)

        irc_cfg = IrcConfig.model_validate(raw)
        if not irc_cfg.enable_commands:
            return 0

        if not await self._acquire_or_renew_lease(instance_id):
            return 0

        sf = self._stream_factory_provider() if self._stream_factory_provider else None
        client = IrcClient(irc_cfg.to_connection_config(), stream_factory=sf)
        processed = 0
        try:
            await client.connect()
            self._active_clients[instance_id] = client
            await self._record_state(instance_id, last_error=None)

            while not self._stop_event.is_set() and client.connected:
                try:
                    async with asyncio.timeout(15.0):
                        msg = await client.read_message()
                except TimeoutError:
                    if not await self._acquire_or_renew_lease(instance_id):
                        break
                    continue

                if msg is None:
                    break
                if msg.command == "PING":
                    await client.send_pong(msg.params[0] if msg.params else "")
                    await self._acquire_or_renew_lease(instance_id)
                    continue

                self._seq_counter += 1
                built = build_irc_inbound_message(
                    instance_id=instance_id,
                    config=irc_cfg,
                    bot_nick=client.current_nick,
                    msg=msg,
                    seq_id=self._seq_counter,
                )
                if built is None:
                    continue
                inbound, reply_target = built
                reply = await self._command_service.handle_message(inbound)
                processed += 1
                if reply.should_reply and reply.text:
                    await client.send_text(reply_target, reply.text, use_notice=False)
                await self._acquire_or_renew_lease(instance_id)
                if max_messages is not None and processed >= max_messages:
                    break
        except Exception as exc:
            err = redact_string(str(exc))
            logger.warning("irc_bot_session_error", instance_id=instance_id, error=err)
            await self._record_state(instance_id, last_error=err)
            raise
        finally:
            if self._active_clients.get(instance_id) is client:
                self._active_clients.pop(instance_id, None)
            await client.close()
        return processed

    async def _run_instance_loop(self, instance_id: str) -> None:
        backoff_s = 2.0
        while not self._stop_event.is_set():
            try:
                await self.run_instance_session(instance_id)
                backoff_s = 2.0
            except asyncio.CancelledError:
                raise
            except Exception:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop_event.wait(), timeout=min(backoff_s, 60.0))
                backoff_s = min(backoff_s * 2.0, 60.0)
            else:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop_event.wait(), timeout=3.0)

    async def _supervise_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                async with self._db.session() as session:
                    stmt = select(PluginInstance).where(
                        PluginInstance.plugin_id == "notifications.irc",
                        PluginInstance.enabled.is_(True),
                    )
                    rows = list((await session.execute(stmt)).scalars().all())

                desired_ids: set[str] = set()
                for row in rows:
                    with contextlib.suppress(Exception):
                        cfg = IrcConfig.model_validate(
                            self._plugin_service.decrypt_settings_for_runtime(row)
                        )
                        if cfg.enable_commands:
                            desired_ids.add(row.instance_id)

                for iid in desired_ids:
                    existing = self._bot_tasks.get(iid)
                    if existing is None or existing.done():
                        self._bot_tasks[iid] = asyncio.create_task(
                            self._run_instance_loop(iid), name=f"irc-bot-{iid[:8]}"
                        )

                for iid in list(self._bot_tasks.keys()):
                    if iid not in desired_ids:
                        task = self._bot_tasks.pop(iid)
                        task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await task
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("irc_bot_supervisor_error", error=redact_string(str(exc)))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=5.0)
