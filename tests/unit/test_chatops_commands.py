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

    # Non-command chatter and bare numbers return None (FR-003)
    for ignored_text in ("just chatting in the channel", "1"):
        assert (
            parse_chat_command(
                InboundChatMessage(
                    platform="irc",
                    instance_id="i2",
                    update_id="3",
                    sender_id="account:alice",
                    chat_id="#media",
                    is_group=True,
                    text=ignored_text,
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


@pytest.mark.asyncio
async def test_unlisted_sender_silent_drop_everywhere_and_scoped_retry(tmp_path: Path) -> None:
    """FR-006 (silent drop in DMs & callbacks) and FR-007 (scoped /retry preview & actions)."""
    cfg = InstanceConfig(
        instance_id="unit-retry-silent",
        instance_name="Ops Box",
        data_dir=tmp_path,
        enabled_media_types="movies",
        auth_mode="none",
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)

    async with db.session() as session:
        session.add(
            PluginInstance(
                instance_id="tg-inst",
                plugin_id="notifications.telegram",
                category="notifications",
                display_name="TG Bot",
                enabled=True,
                settings_json="{}",
            )
        )
        await session.flush()
        session.add(
            ChatAuthorizedSender(
                instance_id="tg-inst",
                platform="telegram",
                external_user_id="1001",
                display_label="Admin",
                role="admin",
                allowed_media_types_json="[]",
                enabled=True,
            )
        )
        await session.commit()

    class _RetryDownloadService:
        def __init__(self) -> None:
            self.removed: list[tuple[MediaType, str, bool, bool]] = []
            self.synced: list[MediaType] = []

        async def list_queue(self, _session: Any, media_type: MediaType) -> list[Any]:
            if media_type != "movies":
                return []
            return [
                type(
                    "QItem",
                    (),
                    {
                        "download_id": "dl-fail-11112222",
                        "media_type": "movies",
                        "release_title": "Dune.2021.BAD",
                        "status": "failed",
                    },
                )(),
                type(
                    "QItem",
                    (),
                    {
                        "download_id": "dl-imp-33334444",
                        "media_type": "movies",
                        "release_title": "Arrival.2016.1080p",
                        "status": "completed_pending_import",
                    },
                )(),
            ]

        async def remove_queue_item(
            self,
            media_type: MediaType,
            download_id: str,
            *,
            blocklist: bool = False,
            search_for_replacement: bool = False,
            **_kwargs: Any,
        ) -> bool:
            self.removed.append((media_type, download_id, blocklist, search_for_replacement))
            return True

        async def sync_queue(self, media_type: MediaType, **_kwargs: Any) -> Any:
            self.synced.append(media_type)
            return None

    class _RetryNotificationService:
        def __init__(self) -> None:
            self.retried_ids: list[str] = []

        async def list_deliveries(
            self, _session: Any, *, status: str | None = None, **_kwargs: Any
        ) -> list[Any]:
            if status != "failed":
                return []
            return [
                type(
                    "Deliv",
                    (),
                    {
                        "delivery_id": "ntf-9999aaaa",
                        "trigger": "on_import",
                        "target_name": "TG Bot",
                        "error_message": "HTTP 503",
                    },
                )()
            ]

        async def retry_delivery(
            self, _session: Any, delivery_id: str, **_kwargs: Any
        ) -> Any:
            self.retried_ids.append(delivery_id)
            return None

        async def process_due_retries(self) -> int:
            return 0

    dl_stub = _RetryDownloadService()
    ntf_stub = _RetryNotificationService()
    svc = ChatCommandService(
        config=cfg,
        db=db,
        event_bus=EventBus(),
        health_service=_StubHealthService(),  # type: ignore[arg-type]
        download_service=dl_stub,  # type: ignore[arg-type]
        notification_service=ntf_stub,  # type: ignore[arg-type]
        task_runner=_StubTaskRunner(),  # type: ignore[arg-type]
        shared_sync_service=_StubSyncService(),  # type: ignore[arg-type]
        domain_adapters={"movies": _StubAdapter("movies")},
    )

    # Unlisted sender in 1-on-1 DM AND callback query -> completely silent (zero reply / toast)
    r_dm = await svc.handle_message(
        InboundChatMessage(
            platform="telegram",
            instance_id="tg-inst",
            update_id="dm-unlisted-1",
            sender_id="999999",
            chat_id="999999",
            is_group=False,
            text="/status",
        )
    )
    assert r_dm.status == "denied"
    assert r_dm.should_reply is False
    assert r_dm.text == ""
    assert r_dm.callback_toast is None

    r_cb = await svc.handle_message(
        InboundChatMessage(
            platform="telegram",
            instance_id="tg-inst",
            update_id="cb-unlisted-1",
            sender_id="999999",
            chat_id="999999",
            is_group=False,
            callback_data="mh:add:abc:1",
        )
    )
    assert r_cb.status == "denied"
    assert r_cb.should_reply is False
    assert r_cb.callback_toast is None

    # Bare /retry -> non-mutating preview listing short IDs
    r_preview = await svc.handle_message(
        InboundChatMessage(
            platform="telegram",
            instance_id="tg-inst",
            update_id="retry-1",
            sender_id="1001",
            chat_id="1001",
            text="/retry",
        )
    )
    assert r_preview.status == "succeeded"
    assert "dl-fail-" in r_preview.text
    assert "ntf-9999" in r_preview.text
    assert dl_stub.removed == []
    assert dl_stub.synced == []
    assert ntf_stub.retried_ids == []

    # /retry queue <short_id> -> blocklists & queues replacement search
    r_q1 = await svc.handle_message(
        InboundChatMessage(
            platform="telegram",
            instance_id="tg-inst",
            update_id="retry-2",
            sender_id="1001",
            chat_id="1001",
            text="/retry queue dl-fail-",
        )
    )
    assert r_q1.status == "succeeded"
    assert dl_stub.removed == [("movies", "dl-fail-11112222", True, True)]

    # /retry queue <import_id> -> syncs import
    r_q2 = await svc.handle_message(
        InboundChatMessage(
            platform="telegram",
            instance_id="tg-inst",
            update_id="retry-3",
            sender_id="1001",
            chat_id="1001",
            text="/retry queue dl-imp-",
        )
    )
    assert r_q2.status == "succeeded"
    assert dl_stub.synced == ["movies"]

    # /retry notifications <short_id> -> calls retry_delivery
    r_n1 = await svc.handle_message(
        InboundChatMessage(
            platform="telegram",
            instance_id="tg-inst",
            update_id="retry-4",
            sender_id="1001",
            chat_id="1001",
            text="/retry notifications ntf-9999",
        )
    )
    assert r_n1.status == "succeeded"
    assert ntf_stub.retried_ids == ["ntf-9999aaaa"]

    await db.dispose()


@pytest.mark.asyncio
async def test_music_and_books_domain_natural_granularity_adapters() -> None:
    """FR-007 & Constitution IV: Music album-vs-artist & Books single-book granularity."""
    from media_harvester.core.chatops.adapters import _BooksChatAdapter, _MusicChatAdapter

    # 1. Music adapter: searches both albums & artists; adding album monitors/searches ONLY album
    class _StubMusicService:
        def __init__(self) -> None:
            self.add_requests: list[Any] = []
            self.searched_albums: list[str] = []
            self.searched_artists: list[str] = []

        async def list_root_folders(self) -> list[Any]:
            return [type("Root", (), {"id": "rf-music", "is_default": True})()]

        async def search_metadata(
            self, _query: str, *, entity: str = "artist", **_kwargs: Any
        ) -> list[Any]:
            if entity == "album":
                return [
                    type(
                        "AlbRes",
                        (),
                        {
                            "musicbrainz_id": "rg-111",
                            "title": "Random Access Memories",
                            "release_year": 2013,
                            "artist_name": "Daft Punk",
                            "artist_mbid": "art-222",
                            "already_in_library": False,
                            "existing_artist_id": None,
                            "existing_album_id": None,
                        },
                    )()
                ]
            return [
                type(
                    "ArtRes",
                    (),
                    {
                        "musicbrainz_id": "art-222",
                        "title": "Daft Punk",
                        "release_year": None,
                        "disambiguation": "French duo",
                        "artist_type": "Group",
                        "already_in_library": False,
                        "existing_artist_id": None,
                    },
                )()
            ]

        async def add_artist(self, req: Any, **_kwargs: Any) -> Any:
            self.add_requests.append(req)
            return type(
                "ArtistDetail",
                (),
                {
                    "id": "artist-db-1",
                    "name": "Daft Punk",
                    "albums": [
                        type(
                            "Alb",
                            (),
                            {
                                "id": "album-db-1",
                                "musicbrainz_release_group_id": "rg-111",
                                "title": "Random Access Memories",
                                "monitored": True,
                            },
                        )()
                    ],
                },
            )()

        async def auto_search_album(self, album_id: str, **_kwargs: Any) -> Any:
            self.searched_albums.append(album_id)
            return None

        async def search_artist_missing(self, artist_id: str, **_kwargs: Any) -> Any:
            self.searched_artists.append(artist_id)
            return None

    m_svc = _StubMusicService()
    m_adapter = _MusicChatAdapter(m_svc)
    cands = await m_adapter.search_metadata("Daft Punk", limit=3)
    assert len(cands) == 2
    album_cand = next(c for c in cands if (c.provider_payload or {}).get("entity") == "album")
    artist_cand = next(c for c in cands if (c.provider_payload or {}).get("entity") == "artist")

    out_alb = await m_adapter.add_candidate(album_cand, auto_search=True)
    assert out_alb.search_triggered is True
    assert m_svc.add_requests[0].monitor_policy == "none"
    assert m_svc.add_requests[0].target_release_group_mbid == "rg-111"
    assert m_svc.searched_albums == ["album-db-1"]
    assert m_svc.searched_artists == []

    out_art = await m_adapter.add_candidate(artist_cand, auto_search=True)
    assert out_art.search_triggered is True
    assert m_svc.add_requests[1].monitor_policy == "all"
    assert m_svc.searched_artists == ["artist-db-1"]

    # 2. Books adapter: monitors ONLY specific_book and calls search_book (never search_author)
    class _StubBooksService:
        def __init__(self) -> None:
            self.add_reqs: list[Any] = []
            self.searched_books: list[str] = []

        async def list_root_folders(self) -> list[Any]:
            return [type("Root", (), {"id": "rf-books", "is_default": True})()]

        async def add_author_or_book(self, req: Any, **_kwargs: Any) -> Any:
            self.add_reqs.append(req)
            return type(
                "AuthorDetail",
                (),
                {
                    "id": "auth-1",
                    "name": "Frank Herbert",
                    "books": [
                        type(
                            "Book",
                            (),
                            {
                                "id": "book-dune-1",
                                "title": "Dune",
                                "monitored": True,
                                "external_ids": {"openlibrary": "/works/OL1W"},
                            },
                        )(),
                        type(
                            "Book",
                            (),
                            {
                                "id": "book-other-2",
                                "title": "Dune Messiah",
                                "monitored": False,
                                "external_ids": {"openlibrary": "/works/OL2W"},
                            },
                        )(),
                    ],
                },
            )()

        async def search_book(self, book_id: str, **_kwargs: Any) -> Any:
            self.searched_books.append(book_id)
            return None

        async def search_author(self, _author_id: str, **_kwargs: Any) -> Any:
            raise AssertionError("Books /add must search ONLY the selected book, not full author")

    b_svc = _StubBooksService()
    b_adapter = _BooksChatAdapter(b_svc)
    book_out = await b_adapter.add_candidate(
        ChatSearchCandidate(
            media_type="books",
            external_id="/works/OL1W",
            title="Dune",
            provider_payload={
                "provider": "openlibrary",
                "book_external_id": "/works/OL1W",
                "author_name": "Frank Herbert",
                "book_title": "Dune",
            },
        ),
        auto_search=True,
    )
    assert book_out.search_triggered is True
    assert b_svc.add_reqs[0].monitor_policy == "specific_book"
    assert b_svc.searched_books == ["book-dune-1"]
