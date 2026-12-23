"""Shared platform-agnostic ChatOps Command Engine for Telegram, WhatsApp & IRC (`013`)."""

from __future__ import annotations

import asyncio
import fnmatch
import json
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, cast

import httpx
import structlog
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.chatops.adapters import (
    ChatSearchCandidate,
    DomainChatAdapter,
)
from media_harvester.core.chatops.models import (
    ChatCommandReply,
    ChatInlineButton,
    InboundChatMessage,
    mask_sender_ref,
    normalize_external_user_id,
)
from media_harvester.core.config import VALID_MEDIA_TYPE_SET, InstanceConfig, MediaType, Role
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    ChatAuthorizedSender,
    ChatCommandAuditLog,
    ChatPendingInteraction,
    ChatProcessedUpdate,
)
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.events import EventBus
from media_harvester.core.fleet.sync import SharedConfigSyncService
from media_harvester.core.health.service import HealthService
from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.service import NotificationService
from media_harvester.core.tasks.contracts import SingletonTaskConflictError
from media_harvester.core.tasks.runner import TaskRunner

logger = structlog.get_logger(__name__)

_ROLE_RANK: dict[str, int] = {"readonly": 1, "curator": 2, "admin": 3}

_COMMAND_MIN_ROLE: dict[str, Role] = {
    "/help": "readonly",
    "/start": "readonly",
    "/status": "readonly",
    "/health": "readonly",
    "/queue": "readonly",
    "/wanted": "readonly",
    "/calendar": "readonly",
    "/search": "curator",
    "/add": "curator",
    "/cancel": "curator",
    "/rss": "admin",
    "/missing": "admin",
    "/sync": "admin",
    "/retry": "admin",
}

_MAX_REPLY_CHARS = 3800
_RETRYABLE_QUEUE_STATUSES: frozenset[str] = frozenset(
    {"failed", "import_blocked", "manual_import_required", "completed_pending_import"}
)
_CHATOPS_ADMIN_PRINCIPAL = Principal(
    authenticated=True,
    username="chatops-admin",
    auth_source="api_key",
    role="admin",
)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=utcnow().tzinfo)
    return dt


def parse_chat_command(msg: InboundChatMessage) -> tuple[str, list[str]] | None:
    """Parse platform-specific command syntax into canonical `('/cmd', [args...])` or None.

    - Telegram/WhatsApp: `/cmd` (strips `@BotName` suffix on Telegram).
    - IRC: `<command_prefix>cmd` (default `!cmd`), `<bot_nick>: cmd` / `<bot_nick>, cmd`, or `/cmd`.
    - Interactive callback payloads (`mh:add:<id>:<idx>`, `mh:cancel:<id>`).
    """
    if msg.callback_data:
        cb = msg.callback_data.strip()
        if cb.startswith("mh:add:"):
            parts = cb.split(":")
            if len(parts) == 4:
                return "/add", [parts[3], f"--interaction={parts[2]}"]
        if cb.startswith("mh:cancel:"):
            return "/cancel", []
        return None

    raw = msg.text.strip()
    if not raw:
        return None

    body: str | None = None
    if msg.platform == "irc":
        prefix = msg.command_prefix or "!"
        if raw.startswith(prefix) and len(raw) > len(prefix):
            body = raw[len(prefix) :].strip()
        elif raw.startswith("/") and len(raw) > 1:
            body = raw[1:].strip()
        elif msg.bot_nick:
            lower = raw.lower()
            bn = msg.bot_nick.lower()
            for sep in (":", ","):
                lead = f"{bn}{sep}"
                if lower.startswith(lead):
                    body = raw[len(lead) :].strip()
                    if body.startswith(prefix):
                        body = body[len(prefix) :].strip()
                    elif body.startswith("/"):
                        body = body[1:].strip()
                    break
        if not body:
            return None
        tokens = body.split()
        cmd = "/" + tokens[0].lower().lstrip("/")
        return cmd, tokens[1:]

    # Telegram / WhatsApp
    if not raw.startswith("/") or len(raw) == 1:
        return None
    tokens = raw.split()
    head = tokens[0].lower()
    if msg.platform == "telegram" and "@" in head:
        head = head.split("@", 1)[0]
    return head, tokens[1:]


def _truncate_reply(text: str, *, limit: int = _MAX_REPLY_CHARS) -> str:
    if len(text) <= limit:
        return text
    suffix = "\n... (truncated — narrow your query or view Web UI)"
    return text[: max(64, limit - len(suffix))] + suffix


def _match_irc_sender(
    sender_row: ChatAuthorizedSender,
    msg: InboundChatMessage,
) -> bool:
    """Match an IRC allowlist entry (`account:<name>`, `nick!user@host`, or opt-in bare nick)."""
    pattern = sender_row.external_user_id.strip().lower()
    if not pattern:
        return False
    if pattern.startswith("account:"):
        expected_acct = pattern.split(":", 1)[1].strip()
        return bool(msg.irc_account and msg.irc_account.strip().lower() == expected_acct)
    if "!" in pattern or "@" in pattern:
        if not msg.irc_hostmask:
            return False
        return fnmatch.fnmatchcase(msg.irc_hostmask.strip().lower(), pattern)
    # Bare nick matching is allowed ONLY when explicitly opted in for trusted private IRC servers
    if msg.allow_nick_only_auth and msg.irc_nick:
        return msg.irc_nick.strip().lower() == pattern
    return False


class ChatCommandService:
    """Shared ChatOps command parser, RBAC authorizer, deduplicator, and domain dispatcher."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        event_bus: EventBus,
        health_service: HealthService,
        download_service: DownloadOrchestrationService,
        notification_service: NotificationService,
        task_runner: TaskRunner,
        shared_sync_service: SharedConfigSyncService,
        domain_adapters: dict[MediaType, DomainChatAdapter],
        transport_provider: Callable[[], httpx.AsyncBaseTransport | None] | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._event_bus = event_bus
        self._health_service = health_service
        self._download_service = download_service
        self._notification_service = notification_service
        self._task_runner = task_runner
        self._shared_sync_service = shared_sync_service
        self._adapters = domain_adapters
        self._transport_provider = transport_provider
        self._rate_windows: dict[tuple[str, str], deque[float]] = {}

    def _get_transport(self) -> httpx.AsyncBaseTransport | None:
        return self._transport_provider() if self._transport_provider else None

    def _format_header(self, msg: InboundChatMessage, body: str) -> str:
        text = body.strip()
        if msg.include_instance_name and self._config.instance_name:
            prefix = f"[{self._config.instance_name}]"
            if not text.startswith(prefix):
                sep = " " if msg.platform == "irc" and "\n" not in text else "\n"
                text = f"{prefix}{sep}{text}"
        return _truncate_reply(text)

    def _check_rate_limit(self, instance_id: str, sender_key: str) -> bool:
        now = time.monotonic()
        window_s = float(self._config.chatops_rate_limit_window_seconds)
        max_reqs = int(self._config.chatops_rate_limit_requests)
        dq = self._rate_windows.setdefault((instance_id, sender_key), deque())
        while dq and (now - dq[0]) >= window_s:
            dq.popleft()
        if len(dq) >= max_reqs:
            return False
        dq.append(now)
        return True

    async def _record_update_receipt(self, msg: InboundChatMessage) -> bool:
        """Return True if this update_id is new; False if already processed (SC-005)."""
        if not msg.update_id:
            return True
        async with self._db.session() as session:
            session.add(
                ChatProcessedUpdate(
                    instance_id=msg.instance_id,
                    platform=msg.platform,
                    external_update_id=msg.update_id[:192],
                    processed_at=utcnow(),
                )
            )
            try:
                await session.commit()
                return True
            except IntegrityError:
                await session.rollback()
                return False

    async def _resolve_authorized_sender(
        self, msg: InboundChatMessage
    ) -> ChatAuthorizedSender | None:
        async with self._db.session() as session:
            stmt = select(ChatAuthorizedSender).where(
                ChatAuthorizedSender.instance_id == msg.instance_id,
                ChatAuthorizedSender.platform == msg.platform,
                ChatAuthorizedSender.enabled.is_(True),
            )
            rows = list((await session.execute(stmt)).scalars().all())

        if msg.platform == "irc":
            for row in rows:
                if row.allowed_chat_id and row.allowed_chat_id.lower() != msg.chat_id.lower():
                    continue
                if _match_irc_sender(row, msg):
                    return row
            return None

        try:
            normalized = normalize_external_user_id(msg.platform, msg.sender_id)
        except ValueError:
            return None

        for row in rows:
            if row.external_user_id != normalized:
                continue
            if row.allowed_chat_id and row.allowed_chat_id != msg.chat_id:
                continue
            return row
        return None

    async def _write_audit(
        self,
        *,
        msg: InboundChatMessage,
        sender_ref: str,
        role: str | None,
        command: str,
        media_type: str | None,
        status: str,
        summary: str,
        latency_ms: int,
    ) -> None:
        safe_summary = redact_string(summary)[:500]
        async with self._db.session() as session:
            session.add(
                ChatCommandAuditLog(
                    instance_id=msg.instance_id,
                    platform=msg.platform,
                    sender_ref=sender_ref[:128],
                    chat_ref=msg.chat_id[:128],
                    role=role,
                    command=command[:64],
                    media_type=media_type,
                    status=status,
                    summary=safe_summary,
                    latency_ms=max(0, latency_ms),
                    created_at=utcnow(),
                )
            )
            await session.commit()
        await self._event_bus.publish(
            "chatops.command",
            {
                "platform": msg.platform,
                "command": command,
                "status": status,
                "media_type": media_type or "core",
            },
            media_type=media_type or "core",
        )

    def _allowed_domains_for_sender(
        self, sender: ChatAuthorizedSender
    ) -> list[MediaType]:
        enabled = list(self._adapters.keys())
        raw_allowed = json.loads(sender.allowed_media_types_json or "[]")
        if not isinstance(raw_allowed, list) or not raw_allowed:
            return enabled
        allowed_set = {str(x).strip().lower() for x in raw_allowed}
        return [mt for mt in enabled if mt in allowed_set]

    async def handle_message(self, msg: InboundChatMessage) -> ChatCommandReply:
        """Parse, deduplicate, authorize, rate-limit, execute, and audit an inbound chat message."""
        parsed = parse_chat_command(msg)
        if parsed is None:
            # Silently ignore ordinary non-command chatter (especially in group/IRC chats)
            return ChatCommandReply(status="ignored", should_reply=False)

        command, args = parsed
        started = time.monotonic()

        # 1. Deduplicate retried webhooks / polling updates (SC-005)
        is_new = await self._record_update_receipt(msg)
        if not is_new:
            return ChatCommandReply(status="duplicate", should_reply=False, command=command)

        # 2. Per-sender authorization against role-mapped allowlist (FR-006, SC-004)
        sender = await self._resolve_authorized_sender(msg)
        if sender is None:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            masked = mask_sender_ref(
                msg.platform, msg.irc_hostmask or msg.irc_account or msg.sender_id
            )
            await self._write_audit(
                msg=msg,
                sender_ref=masked,
                role=None,
                command=command,
                media_type=None,
                status="denied",
                summary="Unauthorized sender denied.",
                latency_ms=elapsed_ms,
            )
            logger.warning(
                "chatops_command_denied",
                platform=msg.platform,
                instance_id=msg.instance_id,
                command=command,
                is_group=msg.is_group,
            )
            # Silently drop commands and callbacks from unlisted senders everywhere
            # (DMs, group chats, and IRC channels) with zero outbound reply (FR-006).
            return ChatCommandReply(
                status="denied",
                text="",
                should_reply=False,
                callback_toast=None,
                command=command,
            )

        sender_label = sender.display_label or sender.external_user_id

        # 3. Sliding-window per-sender rate limiting (FR-011)
        if not self._check_rate_limit(msg.instance_id, sender.sender_id):
            elapsed_ms = int((time.monotonic() - started) * 1000)
            await self._write_audit(
                msg=msg,
                sender_ref=sender_label,
                role=sender.role,
                command=command,
                media_type=None,
                status="throttled",
                summary="Rate limit exceeded.",
                latency_ms=elapsed_ms,
            )
            return ChatCommandReply(
                status="throttled",
                text=self._format_header(
                    msg, "Rate limit exceeded. Please wait a moment before sending more commands."
                ),
                should_reply=True,
                callback_toast="Rate limit exceeded" if msg.callback_data else None,
                command=command,
            )

        # 4. Command recognition & role check (FR-007)
        min_role = _COMMAND_MIN_ROLE.get(command)
        if min_role is None:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            await self._write_audit(
                msg=msg,
                sender_ref=sender_label,
                role=sender.role,
                command=command,
                media_type=None,
                status="error",
                summary=f"Unknown command: {command}",
                latency_ms=elapsed_ms,
            )
            prefix = msg.command_prefix if msg.platform == "irc" else "/"
            return ChatCommandReply(
                status="error",
                text=self._format_header(
                    msg, f"Unknown command '{command}'. Send {prefix}help for available commands."
                ),
                should_reply=True,
                command=command,
            )

        if _ROLE_RANK.get(sender.role, 0) < _ROLE_RANK[min_role]:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            await self._write_audit(
                msg=msg,
                sender_ref=sender_label,
                role=sender.role,
                command=command,
                media_type=None,
                status="denied",
                summary=f"Insufficient role '{sender.role}' (requires '{min_role}').",
                latency_ms=elapsed_ms,
            )
            return ChatCommandReply(
                status="denied",
                text=self._format_header(
                    msg, f"Permission denied: {command} requires '{min_role}' role."
                ),
                should_reply=True,
                callback_toast="Permission denied" if msg.callback_data else None,
                command=command,
            )

        # 5. Execute command
        allowed_domains = self._allowed_domains_for_sender(sender)
        try:
            reply = await self._dispatch(
                msg=msg,
                sender=sender,
                command=command,
                args=args,
                allowed_domains=allowed_domains,
            )
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            safe_err = redact_string(str(exc))
            await self._write_audit(
                msg=msg,
                sender_ref=sender_label,
                role=sender.role,
                command=command,
                media_type=None,
                status="error",
                summary=safe_err,
                latency_ms=elapsed_ms,
            )
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, f"Command failed: {safe_err}"),
                should_reply=True,
                command=command,
            )

        elapsed_ms = int((time.monotonic() - started) * 1000)
        await self._write_audit(
            msg=msg,
            sender_ref=sender_label,
            role=sender.role,
            command=command,
            media_type=reply.media_type,
            status=reply.status,
            summary=reply.text.splitlines()[0] if reply.text else reply.status,
            latency_ms=elapsed_ms,
        )
        return reply

    async def _dispatch(
        self,
        *,
        msg: InboundChatMessage,
        sender: ChatAuthorizedSender,
        command: str,
        args: list[str],
        allowed_domains: list[MediaType],
    ) -> ChatCommandReply:
        if command in ("/help", "/start"):
            return self._cmd_help(msg, sender.role, allowed_domains)
        if command == "/status":
            return await self._cmd_status(msg, allowed_domains)
        if command == "/health":
            return await self._cmd_health(msg)
        if command == "/queue":
            return await self._cmd_queue(msg, allowed_domains)
        if command == "/wanted":
            return await self._cmd_wanted(msg, args, allowed_domains)
        if command == "/calendar":
            return await self._cmd_calendar(msg, args, allowed_domains)
        if command == "/search":
            return await self._cmd_search(msg, sender, args, allowed_domains)
        if command == "/add":
            return await self._cmd_add(msg, sender, args, allowed_domains)
        if command == "/cancel":
            return await self._cmd_cancel(msg, sender)
        if command == "/rss":
            return await self._cmd_rss(msg)
        if command == "/missing":
            return await self._cmd_missing(msg, args, allowed_domains)
        if command == "/sync":
            return await self._cmd_sync(msg)
        if command == "/retry":
            return await self._cmd_retry(msg, args, allowed_domains)
        return ChatCommandReply(
            status="error",
            text=self._format_header(msg, f"Unsupported command: {command}"),
            command=command,
        )

    def _cmd_help(
        self,
        msg: InboundChatMessage,
        role: str,
        allowed_domains: list[MediaType],
    ) -> ChatCommandReply:
        p = msg.command_prefix if msg.platform == "irc" else "/"
        domains_str = ", ".join(allowed_domains) if allowed_domains else "none"
        lines = [
            f"Available commands (role: {role} | domains: {domains_str}):",
            f"{p}status — Instance summary & counts",
            f"{p}health — System health issues",
            f"{p}queue — Active downloads & manual import alerts",
            f"{p}wanted [domain] — Missing monitored items",
            f"{p}calendar [days] — Upcoming releases (default 7d)",
        ]
        if _ROLE_RANK.get(role, 0) >= _ROLE_RANK["curator"]:
            lines.extend(
                [
                    f"{p}search [domain] <query> — Search enabled domains",
                    f"{p}add <#> [--monitor-only] — Add & monitor result #",
                    f"{p}cancel — Cancel pending search selection",
                ]
            )
        if _ROLE_RANK.get(role, 0) >= _ROLE_RANK["admin"]:
            lines.extend(
                [
                    f"{p}rss — Trigger RSS sync",
                    f"{p}missing [domain] — Trigger missing-items search",
                    f"{p}sync — Run Shared Config Sync",
                    f"{p}retry [queue|notifications <id|all>] — Preview or retry failed items",
                ]
            )
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, "\n".join(lines)),
            command="/help",
        )

    async def _cmd_status(
        self, msg: InboundChatMessage, allowed_domains: list[MediaType]
    ) -> ChatCommandReply:
        counts: list[str] = []
        for mt in allowed_domains:
            adapter = self._adapters.get(mt)
            if adapter is not None:
                c = await adapter.count_library_items()
                counts.append(f"{mt}: {c}")
        queue_total = 0
        async with self._db.session() as session:
            for mt in allowed_domains:
                queue_total += len(await self._download_service.list_queue(session, mt))
        health_results = await self._health_service.run_all()
        issues = [h for h in health_results if h.severity != "ok"]
        health_txt = "healthy" if not issues else f"{len(issues)} issue(s)"
        lines = [
            f"Mode: {self._config.instance_mode} ({self._config.process_role})",
            f"Libraries: {', '.join(counts) if counts else 'none'}",
            f"Active downloads: {queue_total} | Health: {health_txt}",
        ]
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, "\n".join(lines)),
            command="/status",
        )

    async def _cmd_health(self, msg: InboundChatMessage) -> ChatCommandReply:
        results = await self._health_service.run_all()
        issues = [r for r in results if r.severity != "ok"]
        if not issues:
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(msg, "All system health checks are healthy."),
                command="/health",
            )
        lines = [f"Health issues ({len(issues)}):"]
        for item in issues[:10]:
            lines.append(f"- [{item.severity.upper()}] {item.check_key}: {item.message}")
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, "\n".join(lines)),
            command="/health",
        )

    async def _cmd_queue(
        self, msg: InboundChatMessage, allowed_domains: list[MediaType]
    ) -> ChatCommandReply:
        filtered = []
        async with self._db.session() as session:
            for mt in allowed_domains:
                filtered.extend(await self._download_service.list_queue(session, mt))
        if not filtered:
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(msg, "Download queue is empty."),
                command="/queue",
            )
        lines = [f"Active downloads ({len(filtered)}):"]
        for item in filtered[:10]:
            eta = f" ETA {item.eta_seconds // 60}m" if item.eta_seconds else ""
            lines.append(
                f"- [{item.media_type}] {item.release_title} "
                f"({item.progress_percent:.0f}%, {item.status}{eta})"
            )
        if len(filtered) > 10:
            lines.append(f"... +{len(filtered) - 10} more in queue")
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, "\n".join(lines)),
            command="/queue",
        )

    async def _cmd_wanted(
        self,
        msg: InboundChatMessage,
        args: list[str],
        allowed_domains: list[MediaType],
    ) -> ChatCommandReply:
        target_domains, err, requested_mt = self._resolve_target_domains(
            args[0] if args else None, allowed_domains
        )
        if err:
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, err),
                command="/wanted",
                media_type=requested_mt,
            )
        lines: list[str] = []
        total = 0
        for mt in target_domains:
            entries = await self._adapters[mt].list_wanted(limit=5)
            if not entries:
                continue
            total += len(entries)
            lines.append(f"[{mt.upper()}]")
            for entry in entries:
                det = f" ({entry.detail})" if entry.detail else ""
                lines.append(f"- {entry.title}{det}")
        if total == 0:
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(msg, "No missing wanted items found."),
                command="/wanted",
                media_type=requested_mt,
            )
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, "\n".join(lines)),
            command="/wanted",
            media_type=requested_mt,
        )

    async def _cmd_calendar(
        self,
        msg: InboundChatMessage,
        args: list[str],
        allowed_domains: list[MediaType],
    ) -> ChatCommandReply:
        days = 7
        if args:
            try:
                days = max(1, min(30, int(args[0])))
            except ValueError:
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(msg, "Usage: /calendar [days 1-30]"),
                    command="/calendar",
                )
        events = []
        for mt in allowed_domains:
            events.extend(await self._adapters[mt].list_calendar(days=days))
        events.sort(key=lambda e: (e.release_date, e.title))
        if not events:
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(msg, f"No upcoming releases in the next {days} day(s)."),
                command="/calendar",
            )
        lines = [f"Upcoming releases (next {days}d):"]
        for ev in events[:12]:
            det = f" — {ev.detail}" if ev.detail else ""
            lines.append(f"- {ev.release_date.isoformat()} [{ev.media_type}] {ev.title}{det}")
        if len(events) > 12:
            lines.append(f"... +{len(events) - 12} more")
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, "\n".join(lines)),
            command="/calendar",
        )

    def _resolve_target_domains(
        self,
        explicit_domain: str | None,
        allowed_domains: list[MediaType],
    ) -> tuple[list[MediaType], str | None, str | None]:
        if explicit_domain is None:
            return list(allowed_domains), None, None
        candidate = explicit_domain.strip().lower()
        if candidate not in VALID_MEDIA_TYPE_SET:
            return list(allowed_domains), None, None
        if candidate not in self._adapters:
            return (
                [],
                f"Domain '{candidate}' is not enabled on this instance.",
                candidate,
            )
        mt = candidate
        if mt not in allowed_domains:
            return (
                [],
                f"You do not have permission to access the '{candidate}' domain.",
                candidate,
            )
        return [mt], None, candidate

    async def _cmd_search(
        self,
        msg: InboundChatMessage,
        sender: ChatAuthorizedSender,
        args: list[str],
        allowed_domains: list[MediaType],
    ) -> ChatCommandReply:
        if not args:
            p = msg.command_prefix if msg.platform == "irc" else "/"
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, f"Usage: {p}search [domain] <query>"),
                command="/search",
            )

        explicit_domain: str | None = None
        if args[0].lower() in VALID_MEDIA_TYPE_SET:
            explicit_domain = args[0].lower()
            query = " ".join(args[1:]).strip()
        else:
            query = " ".join(args).strip()

        target_domains, err, requested_mt = self._resolve_target_domains(
            explicit_domain, allowed_domains
        )
        if err:
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, err),
                command="/search",
                media_type=requested_mt,
            )
        if not query:
            p = msg.command_prefix if msg.platform == "irc" else "/"
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, f"Usage: {p}search {explicit_domain or ''} <query>"),
                command="/search",
                media_type=requested_mt,
            )

        per_domain_limit = 5 if explicit_domain else 3
        transport = self._get_transport()

        async def _search_one(mt: MediaType) -> tuple[MediaType, list[ChatSearchCandidate]]:
            try:
                res = await self._adapters[mt].search_metadata(
                    query, limit=per_domain_limit, transport=transport
                )
                return mt, res
            except Exception as exc:
                logger.warning("chatops_domain_search_failed", media_type=mt, error=str(exc))
                return mt, []

        grouped = await asyncio.gather(*(_search_one(mt) for mt in target_domains))

        numbered: list[dict[str, Any]] = []
        lines: list[str] = [f"Search results for '{query}':"]
        idx = 0
        for mt, candidates in grouped:
            if not candidates:
                continue
            lines.append(f"[{mt.upper()}]")
            for cand in candidates:
                idx += 1
                yr = f" ({cand.year})" if cand.year else ""
                sub = f" — {cand.subtitle}" if cand.subtitle else ""
                in_lib = " [In Library]" if cand.in_library else ""
                lines.append(f"{idx}. {cand.title}{yr}{sub}{in_lib}")
                numbered.append(
                    {
                        "index": idx,
                        "media_type": cand.media_type,
                        "external_id": cand.external_id,
                        "title": cand.title,
                        "year": cand.year,
                        "subtitle": cand.subtitle,
                        "in_library": cand.in_library,
                        "provider_payload": cand.provider_payload or {},
                    }
                )

        if not numbered:
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(msg, f"No matches found for '{query}'."),
                command="/search",
                media_type=requested_mt,
            )

        # Persist expiring pending selection scoped to (instance, chat, sender)
        now = utcnow()
        expires = now + timedelta(seconds=self._config.chatops_interaction_ttl_seconds)
        async with self._db.session() as session:
            await session.execute(
                delete(ChatPendingInteraction).where(
                    ChatPendingInteraction.instance_id == msg.instance_id,
                    ChatPendingInteraction.chat_id == msg.chat_id,
                    ChatPendingInteraction.external_user_id == sender.external_user_id,
                )
            )
            pending = ChatPendingInteraction(
                instance_id=msg.instance_id,
                platform=msg.platform,
                chat_id=msg.chat_id,
                external_user_id=sender.external_user_id,
                action_kind="search_add",
                payload_json=json.dumps({"query": query, "items": numbered}),
                expires_at=expires,
                created_at=now,
            )
            session.add(pending)
            await session.commit()
            interaction_id = pending.interaction_id

        p = msg.command_prefix if msg.platform == "irc" else "/"
        lines.append(f"Reply with {p}add <number> (or {p}cancel) within 10 min.")

        buttons: list[ChatInlineButton] = []
        if msg.platform == "telegram":
            short_id = interaction_id[:16]
            for item in numbered[:9]:
                buttons.append(
                    ChatInlineButton(
                        label=f"Add #{item['index']}",
                        callback_data=f"mh:add:{short_id}:{item['index']}",
                    )
                )
            buttons.append(
                ChatInlineButton(label="Cancel", callback_data=f"mh:cancel:{short_id}")
            )

        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, "\n".join(lines)),
            buttons=buttons,
            command="/search",
            media_type=requested_mt,
        )

    async def _cmd_add(
        self,
        msg: InboundChatMessage,
        sender: ChatAuthorizedSender,
        args: list[str],
        allowed_domains: list[MediaType],
    ) -> ChatCommandReply:
        if not args:
            p = msg.command_prefix if msg.platform == "irc" else "/"
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, f"Usage: {p}add <number> [--monitor-only]"),
                command="/add",
            )

        monitor_only = False
        interaction_prefix: str | None = None
        index_val: int | None = None
        for tok in args:
            if tok == "--monitor-only":
                monitor_only = True
            elif tok.startswith("--interaction="):
                interaction_prefix = tok.split("=", 1)[1].strip()
            elif index_val is None:
                try:
                    index_val = int(tok.lstrip("#"))
                except ValueError:
                    return ChatCommandReply(
                        status="error",
                        text=self._format_header(msg, f"Invalid selection '{tok}'. Use a number."),
                        command="/add",
                    )

        if index_val is None or index_val < 1:
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, "Please specify a valid result number (e.g., 1)."),
                command="/add",
            )

        now = utcnow()
        async with self._db.session() as session:
            stmt = (
                select(ChatPendingInteraction)
                .where(
                    ChatPendingInteraction.instance_id == msg.instance_id,
                    ChatPendingInteraction.chat_id == msg.chat_id,
                    ChatPendingInteraction.external_user_id == sender.external_user_id,
                )
                .order_by(ChatPendingInteraction.created_at.desc())
            )
            pending = (await session.execute(stmt)).scalars().first()
            if pending is None:
                p = msg.command_prefix if msg.platform == "irc" else "/"
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(
                        msg, f"No active search selection found. Run {p}search <query> first."
                    ),
                    callback_toast="Selection expired" if msg.callback_data else None,
                    command="/add",
                )
            exp = _ensure_utc(pending.expires_at)
            if (exp is not None and now > exp) or (
                interaction_prefix and not pending.interaction_id.startswith(interaction_prefix)
            ):
                await session.delete(pending)
                await session.commit()
                p = msg.command_prefix if msg.platform == "irc" else "/"
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(
                        msg, f"That search selection has expired. Please run {p}search again."
                    ),
                    callback_toast="Selection expired" if msg.callback_data else None,
                    command="/add",
                )

            payload = json.loads(pending.payload_json or "{}")
            items = payload.get("items", []) if isinstance(payload, dict) else []
            chosen = next((i for i in items if i.get("index") == index_val), None)
            if chosen is None:
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(
                        msg,
                        f"Selection #{index_val} is out of range (1-{len(items)}).",
                    ),
                    callback_toast="Invalid selection" if msg.callback_data else None,
                    command="/add",
                )

            mt = cast(MediaType, chosen["media_type"])
            if mt not in self._adapters:
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(
                        msg, f"Domain '{mt}' is not enabled on this instance."
                    ),
                    command="/add",
                    media_type=mt,
                )
            if mt not in allowed_domains:
                return ChatCommandReply(
                    status="denied",
                    text=self._format_header(
                        msg, f"You do not have permission to add items to '{mt}'."
                    ),
                    command="/add",
                    media_type=mt,
                )

            candidate = ChatSearchCandidate(
                media_type=mt,
                external_id=str(chosen["external_id"]),
                title=str(chosen["title"]),
                year=chosen.get("year"),
                subtitle=str(chosen.get("subtitle") or ""),
                in_library=bool(chosen.get("in_library", False)),
                provider_payload=dict(chosen.get("provider_payload") or {}),
            )
            await session.delete(pending)
            await session.commit()

        do_auto_search = msg.auto_search_on_add and not monitor_only
        outcome = await self._adapters[mt].add_candidate(
            candidate,
            auto_search=do_auto_search,
            transport=self._get_transport(),
        )
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, outcome.summary),
            callback_toast=outcome.summary[:120] if msg.callback_data else None,
            command="/add",
            media_type=mt,
        )

    async def _cmd_cancel(
        self, msg: InboundChatMessage, sender: ChatAuthorizedSender
    ) -> ChatCommandReply:
        async with self._db.session() as session:
            await session.execute(
                delete(ChatPendingInteraction).where(
                    ChatPendingInteraction.instance_id == msg.instance_id,
                    ChatPendingInteraction.chat_id == msg.chat_id,
                    ChatPendingInteraction.external_user_id == sender.external_user_id,
                )
            )
            await session.commit()
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, "Pending search selection cancelled."),
            callback_toast="Cancelled" if msg.callback_data else None,
            command="/cancel",
        )

    async def _cmd_rss(self, msg: InboundChatMessage) -> ChatCommandReply:
        try:
            run = await self._task_runner.trigger_manual("core.indexer_rss_sync")
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(msg, f"Triggered RSS sync (run {run.run_id[:8]})."),
                command="/rss",
            )
        except SingletonTaskConflictError:
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(msg, "RSS sync is already queued or running."),
                command="/rss",
            )
        except KeyError:
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, "RSS sync task is not registered on this instance."),
                command="/rss",
            )

    async def _cmd_missing(
        self,
        msg: InboundChatMessage,
        args: list[str],
        allowed_domains: list[MediaType],
    ) -> ChatCommandReply:
        target_domains, err, requested_mt = self._resolve_target_domains(
            args[0] if args else None, allowed_domains
        )
        if err:
            return ChatCommandReply(
                status="error",
                text=self._format_header(msg, err),
                command="/missing",
                media_type=requested_mt,
            )
        transport = self._get_transport()
        summaries: list[str] = []
        for mt in target_domains:
            summaries.append(await self._adapters[mt].trigger_missing_search(transport=transport))
        body = "Missing search complete:\n" + "\n".join(f"- {s}" for s in summaries)
        return ChatCommandReply(
            status="succeeded",
            text=self._format_header(msg, body),
            command="/missing",
            media_type=requested_mt,
        )

    async def _cmd_sync(self, msg: InboundChatMessage) -> ChatCommandReply:
        if not self._shared_sync_service.enabled:
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(
                    msg, "Shared Infrastructure Config Sync is not configured on this instance."
                ),
                command="/sync",
            )
        run = await self._shared_sync_service.run_sync(trigger="manual")
        summary = (
            f"Shared Config Sync {run.status}: "
            f"+{run.created_count} created, ~{run.updated_count} updated, "
            f"={run.unchanged_count} unchanged, -{run.disabled_count} disabled."
        )
        return ChatCommandReply(
            status="succeeded" if run.status != "failed" else "error",
            text=self._format_header(msg, summary),
            command="/sync",
        )

    async def _list_retryable_queue(
        self, allowed_domains: list[MediaType]
    ) -> list[Any]:
        items: list[Any] = []
        async with self._db.session() as session:
            for mt in allowed_domains:
                for entry in await self._download_service.list_queue(session, mt):
                    if getattr(entry, "status", None) in _RETRYABLE_QUEUE_STATUSES:
                        items.append(entry)
        return items

    async def _list_retryable_notifications(self) -> list[Any]:
        list_fn = getattr(self._notification_service, "list_deliveries", None)
        if list_fn is None:
            return []
        deliveries: list[Any] = []
        seen: set[str] = set()
        async with self._db.session() as session:
            for st in ("failed", "retrying"):
                rows = await list_fn(
                    session,
                    principal=_CHATOPS_ADMIN_PRINCIPAL,
                    status=st,
                    limit=20,
                )
                for row in rows:
                    did = str(getattr(row, "delivery_id", ""))
                    if did and did not in seen:
                        seen.add(did)
                        deliveries.append(row)
        return deliveries

    async def _cmd_retry(
        self,
        msg: InboundChatMessage,
        args: list[str],
        allowed_domains: list[MediaType],
    ) -> ChatCommandReply:
        p = msg.command_prefix if msg.platform == "irc" else "/"

        # Bare /retry -> non-mutating preview of retryable failures with short IDs
        if not args:
            q_items = await self._list_retryable_queue(allowed_domains)
            n_items = await self._list_retryable_notifications()
            if not q_items and not n_items:
                return ChatCommandReply(
                    status="succeeded",
                    text=self._format_header(
                        msg, "No retryable failed downloads or failed notifications found."
                    ),
                    command="/retry",
                )
            lines: list[str] = []
            if q_items:
                lines.append(f"Failed/stalled downloads ({len(q_items)}):")
                for item in q_items[:10]:
                    short_id = str(item.download_id)[:8]
                    lines.append(
                        f"- {short_id} [{item.media_type}] {item.release_title} ({item.status})"
                    )
            if n_items:
                lines.append(f"Failed notifications ({len(n_items)}):")
                for notif in n_items[:10]:
                    short_id = str(notif.delivery_id)[:8]
                    err_snippet = (
                        f": {str(notif.error_message)[:60]}"
                        if getattr(notif, "error_message", None)
                        else ""
                    )
                    lines.append(
                        f"- {short_id} [{notif.trigger}] {notif.target_name}{err_snippet}"
                    )
            lines.append(
                f"Run {p}retry queue <id|all> or {p}retry notifications <id|all>."
            )
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(msg, "\n".join(lines)),
                command="/retry",
            )

        scope = args[0].strip().lower()
        if scope in ("queue", "downloads", "download"):
            if len(args) < 2:
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(msg, f"Usage: {p}retry queue <id|all>"),
                    command="/retry",
                )
            target = args[1].strip()
            q_items = await self._list_retryable_queue(allowed_domains)
            if target.lower() == "all":
                matched = q_items
            else:
                tl = target.lower()
                matched = [
                    it
                    for it in q_items
                    if str(it.download_id).lower() == tl
                    or str(it.download_id).lower().startswith(tl)
                ]
                if len(matched) > 1:
                    return ChatCommandReply(
                        status="error",
                        text=self._format_header(
                            msg,
                            f"Ambiguous queue ID prefix '{target}' ({len(matched)} matches). "
                            "Provide a longer ID.",
                        ),
                        command="/retry",
                    )
            if not matched:
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(
                        msg,
                        "No retryable failed queue items found."
                        if target.lower() == "all"
                        else f"No retryable queue item matching '{target}'.",
                    ),
                    command="/retry",
                )
            transport = self._get_transport()
            reimported = 0
            replaced = 0
            synced_domains: set[MediaType] = set()
            for item in matched:
                if item.status == "completed_pending_import":
                    if item.media_type not in synced_domains:
                        await self._download_service.sync_queue(
                            item.media_type, transport=transport
                        )
                        synced_domains.add(item.media_type)
                    reimported += 1
                else:
                    await self._download_service.remove_queue_item(
                        item.media_type,
                        item.download_id,
                        remove_from_client=True,
                        delete_files=False,
                        blocklist=True,
                        search_for_replacement=True,
                        reason="Retried via ChatOps /retry queue",
                        transport=transport,
                    )
                    replaced += 1
            parts: list[str] = []
            if replaced:
                parts.append(
                    f"blocklisted & queued replacement search for {replaced} item(s)"
                )
            if reimported:
                parts.append(f"re-synced import for {reimported} item(s)")
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(
                    msg, f"Queue retry complete: {'; '.join(parts)}."
                ),
                command="/retry",
            )

        if scope in ("notifications", "notification", "notif", "notifs"):
            if len(args) < 2:
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(
                        msg, f"Usage: {p}retry notifications <id|all>"
                    ),
                    command="/retry",
                )
            target = args[1].strip()
            n_items = await self._list_retryable_notifications()
            if target.lower() == "all":
                matched_n = n_items
            else:
                tl = target.lower()
                matched_n = [
                    it
                    for it in n_items
                    if str(it.delivery_id).lower() == tl
                    or str(it.delivery_id).lower().startswith(tl)
                ]
                if len(matched_n) > 1:
                    return ChatCommandReply(
                        status="error",
                        text=self._format_header(
                            msg,
                            f"Ambiguous notification ID prefix '{target}' "
                            f"({len(matched_n)} matches). Provide a longer ID.",
                        ),
                        command="/retry",
                    )
            if not matched_n:
                if target.lower() == "all":
                    due = await self._notification_service.process_due_retries()
                    if due > 0:
                        return ChatCommandReply(
                            status="succeeded",
                            text=self._format_header(
                                msg,
                                f"Notification retry complete: processed {due} due retry(s).",
                            ),
                            command="/retry",
                        )
                return ChatCommandReply(
                    status="error",
                    text=self._format_header(
                        msg,
                        "No failed notification deliveries found."
                        if target.lower() == "all"
                        else f"No failed notification delivery matching '{target}'.",
                    ),
                    command="/retry",
                )
            retried = 0
            retry_fn = getattr(self._notification_service, "retry_delivery", None)
            if retry_fn is not None:
                async with self._db.session() as session:
                    for notif in matched_n:
                        await retry_fn(
                            session,
                            notif.delivery_id,
                            principal=_CHATOPS_ADMIN_PRINCIPAL,
                        )
                        retried += 1
            else:
                retried = await self._notification_service.process_due_retries()
            return ChatCommandReply(
                status="succeeded",
                text=self._format_header(
                    msg,
                    f"Notification retry complete: re-queued {retried} delivery(ies).",
                ),
                command="/retry",
            )

        return ChatCommandReply(
            status="error",
            text=self._format_header(
                msg,
                f"Usage: {p}retry | {p}retry queue <id|all> | "
                f"{p}retry notifications <id|all>",
            ),
            command="/retry",
        )

    async def prune_expired_state(self) -> int:
        """Prune expired pending selections, 7-day update receipts, and aged audit logs."""
        now = utcnow()
        receipt_cutoff = now - timedelta(days=7)
        audit_cutoff = now - timedelta(days=self._config.chatops_audit_retention_days)
        removed = 0
        async with self._db.session() as session:
            r1 = await session.execute(
                delete(ChatPendingInteraction).where(ChatPendingInteraction.expires_at < now)
            )
            r2 = await session.execute(
                delete(ChatProcessedUpdate).where(
                    ChatProcessedUpdate.processed_at < receipt_cutoff
                )
            )
            r3 = await session.execute(
                delete(ChatCommandAuditLog).where(ChatCommandAuditLog.created_at < audit_cutoff)
            )
            await session.commit()
            for r in (r1, r2, r3):
                removed += int(getattr(r, "rowcount", 0) or 0)
        return removed
