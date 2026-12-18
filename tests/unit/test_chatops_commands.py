"""Unit tests for ChatOps command parsing, RBAC, IRC identity, dedup & rate limiting (`T012`)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from media_harvester.core.chatops.adapters import (
    ChatAddOutcome,
    ChatCalendarEntry,
    ChatSearchCandidate,
    ChatWantedEntry,
    DomainChatAdapter,
)
from media_harvester.core.chatops.commands import ChatCommandService, parse_chat_command
from media_harvester.core.chatops.models import InboundChatMessage, normalize_whatsapp_phone
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.db.models import ChatAuthorizedSender, PluginInstance
from media_harvester.core.events import EventBus


class _StubAdapter:
    def __init__(self, media_type: MediaType) -> None:
        self.media_type: MediaType = media_type
        self.added: list[tuple[str, bool]] = []

    async def count_library_items(self) -> int:
        return 3

    async def search_metadata(
        self,
        query: str,
        *,
        limit: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[ChatSearchCandidate]:
        return [
            ChatSearchCandidate(
                media_type=self.media_type,
                external_id=f"{self.media_type}-1",
                title=f"{query} ({self.media_type})",
                year=2024,
                subtitle="Match 1",
            )
        ][:limit]

    async def add_candidate(
        self,
        candidate: ChatSearchCandidate,
        *,
        auto_search: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ChatAddOutcome:
        self.added.append((candidate.title, auto_search))
        return ChatAddOutcome(
            media_type=self.media_type,
            title=candidate.title,
            already_exists=False,
            search_triggered=auto_search,
            summary=f"Added {candidate.title} (auto_search={auto_search})",
        )

    async def list_wanted(self, *, limit: int = 10) -> list[ChatWantedEntry]:
        return [ChatWantedEntry(media_type=self.media_type, title="Missing Item", detail="missing")]

    async def list_calendar(self, *, days: int = 7) -> list[ChatCalendarEntry]:
        return [
            ChatCalendarEntry(
                media_type=self.media_type, release_date=date.today(), title="Upcoming Item"
            )
        ]

    async def trigger_missing_search(
        self, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> str:
        return f"{self.media_type}: searched 2, grabbed 1"


class _StubHealthService:
    async def run_all(self) -> list[Any]:
        return []


class _StubDownloadService:
    async def list_queue(self, _session: Any, _media_type: MediaType) -> list[Any]:
        return []


class _StubNotificationService:
    async def process_due_retries(self) -> int:
        return 1


class _StubTaskRunner:
    async def trigger_manual(self, task_key: str) -> Any:
        return type("Run", (), {"run_id": f"run-{task_key}"})()


class _StubSyncService:
    enabled = False

    async def run_sync(self, *, trigger: str = "manual") -> Any:
        raise AssertionError("Not enabled")


def test_command_parser_telegram_whatsapp_and_irc_prefixes() -> None:
    # Telegram strips @BotName
    assert parse_chat_command(
        InboundChatMessage(
            platform="telegram",
            instance_id="i1",
            update_id="1",
            sender_id="1",
            chat_id="1",
            text="/Queue@MyHarvesterBot",
        )
    ) == ("/queue", [])

    # IRC supports configurable ! prefix, bot-nick addressing, and raw /
    for text in ("!search movies Dune", "HarvesterBot: search movies Dune", "/search movies Dune"):
        parsed = parse_chat_command(
            InboundChatMessage(
                platform="irc",
                instance_id="i2",
                update_id="2",
                sender_id="account:alice",
                chat_id="#media",
                is_group=True,
                text=text,
                bot_nick="HarvesterBot",
                command_prefix="!",
            )
        )
        assert parsed == ("/search", ["movies", "Dune"])

    # Non-command chatter returns None
    assert (
        parse_chat_command(
            InboundChatMessage(
                platform="irc",
                instance_id="i2",
                update_id="3",
                sender_id="account:alice",
                chat_id="#media",
                is_group=True,
                text="just chatting in the channel",
                bot_nick="HarvesterBot",
            )
        )
        is None
    )

    # WhatsApp E.164 normalization
    assert normalize_whatsapp_phone("15551234567@c.us") == "+15551234567"
    assert normalize_whatsapp_phone("+1 (555) 123-4567") == "+15551234567"


@pytest.mark.asyncio
async def test_chat_command_rbac_irc_auth_group_silence_dedup_and_rate_limit(
    tmp_path: Path,
) -> None:
    cfg = InstanceConfig(
        instance_id="unit-chatops",
        instance_name="Movies+Music Box",
        data_dir=tmp_path,
        enabled_media_types="movies,music",
        auth_mode="none",
        chatops_rate_limit_requests=4,
        chatops_rate_limit_window_seconds=60,
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)

    movies_ad = _StubAdapter("movies")
    music_ad = _StubAdapter("music")
    adapters: dict[MediaType, DomainChatAdapter] = {
        "movies": movies_ad,
        "music": music_ad,
    }

    async with db.session() as session:
        session.add(
            PluginInstance(
                instance_id="irc-inst",
                plugin_id="notifications.irc",
                category="notifications",
                display_name="IRC Bot",
                enabled=True,
                settings_json="{}",
            )
        )
        await session.flush()
        session.add(
            ChatAuthorizedSender(
                instance_id="irc-inst",
                platform="irc",
                external_user_id="account:alice",
                display_label="Alice",
                role="curator",
                allowed_media_types_json='["movies"]',
                enabled=True,
            )
        )
        session.add(
            ChatAuthorizedSender(
                instance_id="irc-inst",
                platform="irc",
                external_user_id="bob!*@home.arpa",
                display_label="Bob",
                role="readonly",
                allowed_media_types_json="[]",
                enabled=True,
            )
        )
        await session.commit()

    svc = ChatCommandService(
        config=cfg,
        db=db,
        event_bus=EventBus(),
        health_service=_StubHealthService(),  # type: ignore[arg-type]
        download_service=_StubDownloadService(),  # type: ignore[arg-type]
        notification_service=_StubNotificationService(),  # type: ignore[arg-type]
        task_runner=_StubTaskRunner(),  # type: ignore[arg-type]
        shared_sync_service=_StubSyncService(),  # type: ignore[arg-type]
        domain_adapters=adapters,
    )

    # 1. Unauthorized sender in IRC channel -> denied & silent (no channel spam)
    r_unauth = await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u1",
            sender_id="mallory",
            chat_id="#media",
            is_group=True,
            text="!status",
            irc_nick="mallory",
            irc_hostmask="mallory!bad@evil.net",
        )
    )
    assert r_unauth.status == "denied"
    assert r_unauth.should_reply is False

    # 2. Bob (hostmask match, readonly) can run !status, denied on !search and !rss
    r_bob_status = await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u2",
            sender_id="bob!b@home.arpa",
            chat_id="#media",
            is_group=True,
            text="!status",
            irc_nick="bob",
            irc_hostmask="bob!b@home.arpa",
        )
    )
    assert r_bob_status.status == "succeeded"
    assert "[Movies+Music Box]" in r_bob_status.text

    r_bob_search = await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u3",
            sender_id="bob!b@home.arpa",
            chat_id="#media",
            is_group=True,
            text="!search Dune",
            irc_nick="bob",
            irc_hostmask="bob!b@home.arpa",
        )
    )
    assert r_bob_search.status == "denied"
    assert "curator" in r_bob_search.text

    # 3. Alice (verified SASL account, curator scoped to movies) -> /search -> /add with auto_search
    r_search = await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u4",
            sender_id="account:alice",
            chat_id="#media",
            is_group=True,
            text="!search Dune",
            irc_account="alice",
            irc_nick="alice",
            auto_search_on_add=True,
        )
    )
    assert r_search.status == "succeeded"
    assert "[MOVIES]" in r_search.text
    assert "[MUSIC]" not in r_search.text  # Scoped strictly to Alice's allowed_media_types

    # Duplicate update_id u4 is deduplicated
    r_dup = await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u4",
            sender_id="account:alice",
            chat_id="#media",
            is_group=True,
            text="!search Dune",
            irc_account="alice",
            irc_nick="alice",
        )
    )
    assert r_dup.status == "duplicate"
    assert r_dup.should_reply is False

    # Alice runs !add 1 --monitor-only -> auto_search=False honored!
    r_add = await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u5",
            sender_id="account:alice",
            chat_id="#media",
            is_group=True,
            text="!add 1 --monitor-only",
            irc_account="alice",
            irc_nick="alice",
            auto_search_on_add=True,
        )
    )
    assert r_add.status == "succeeded"
    assert movies_ad.added == [("Dune (movies)", False)]

    # Disabled domain 'books' is cleanly rejected (FR-008, SC-006)
    r_books = await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u6",
            sender_id="account:alice",
            chat_id="#media",
            is_group=True,
            text="!search books Dune",
            irc_account="alice",
            irc_nick="alice",
        )
    )
    assert r_books.status == "error"
    assert "not enabled" in r_books.text

    # 4. Rate limit kicks in after 4 commands in window (Alice used u4, u5, u6 + u7 -> u8 throttled)
    await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u7",
            sender_id="account:alice",
            chat_id="#media",
            is_group=True,
            text="!help",
            irc_account="alice",
            irc_nick="alice",
        )
    )
    r_throttled = await svc.handle_message(
        InboundChatMessage(
            platform="irc",
            instance_id="irc-inst",
            update_id="u8",
            sender_id="account:alice",
            chat_id="#media",
            is_group=True,
            text="!help",
            irc_account="alice",
            irc_nick="alice",
        )
    )
    assert r_throttled.status == "throttled"
    await db.dispose()
