"""Unit tests for Delay Profiles & Blocklist multi-key matching (Clarifications Q3 & Q4, T030)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.downloads.blocklist import BlocklistService, normalize_release_title
from media_harvester.core.downloads.delay import DelayProfileService


async def _make_db(tmp_path: Path) -> DatabaseManager:
    data_dir = tmp_path / "unit-dl-db"
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = InstanceConfig(
        instance_id="unit-dl-test",
        enabled_media_types=("movies", "audiobooks"),
        data_dir=data_dir,
        database_url=f"sqlite+aiosqlite:///{data_dir / 'harvester.db'}",
        secret_key="unit-dl-secret",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)
    return db


@pytest.mark.asyncio
async def test_delay_profile_rules_tag_precedence_and_interactive_bypass(tmp_path: Path) -> None:
    db = await _make_db(tmp_path)
    svc = DelayProfileService()
    try:
        async with db.session() as session:
            # Auto-seeds default profile (usenet preferred, 0m delays)
            initial = await svc.list_profiles(session, "movies")
            assert len(initial) == 1
            assert initial[0].name == "Default"
            assert initial[0].preferred_protocol == "usenet"

            # Add tagged higher-priority profile: prefer usenet, hold torrents for 30m
            tagged = await svc.create_profile(
                session,
                "movies",
                name="4K Prefer Usenet",
                preferred_protocol="usenet",
                usenet_delay_minutes=0,
                torrent_delay_minutes=30,
                bypass_if_highest_quality=True,
                bypass_if_above_custom_format_score=100,
                tags=["4k"],
                order_index=10,
                enabled=True,
            )
            assert tagged.tags == ["4k"]

            profiles = await svc.list_profiles(session, "movies")
            now = datetime.now(UTC)

            # 1. Interactive manual grab ALWAYS bypasses Delay Profiles (Q3)
            interactive = svc.evaluate(
                profiles,
                protocol="torrent",
                is_interactive=True,
                tags=["4k"],
                now=now,
            )
            assert interactive.should_delay is False
            assert "interactive" in interactive.reason.lower()

            # 2. Automatic non-preferred torrent grab with matching tag is held for 30 min
            delayed = svc.evaluate(
                profiles,
                protocol="torrent",
                is_interactive=False,
                tags=["4k"],
                now=now,
            )
            assert delayed.should_delay is True
            assert delayed.delay_minutes == 30
            assert delayed.delay_until == now + timedelta(minutes=30)
            assert delayed.matched_profile_id == tagged.profile_id

            # 3. Preferred protocol (usenet, 0m delay) proceeds immediately
            preferred = svc.evaluate(
                profiles,
                protocol="usenet",
                is_interactive=False,
                tags=["4k"],
                now=now,
            )
            assert preferred.should_delay is False

            # 4. Highest quality bypass overrides delay
            q_bypass = svc.evaluate(
                profiles,
                protocol="torrent",
                is_interactive=False,
                tags=["4k"],
                is_highest_quality=True,
                now=now,
            )
            assert q_bypass.should_delay is False
            assert "highest quality" in q_bypass.reason.lower()

            # 5. Custom Format score bypass overrides delay
            cf_bypass = svc.evaluate(
                profiles,
                protocol="torrent",
                is_interactive=False,
                tags=["4k"],
                custom_format_score=120,
                now=now,
            )
            assert cf_bypass.should_delay is False
            assert "custom format" in cf_bypass.reason.lower()

            # 6. Non-matching tags fall back to default untagged profile (0m delay)
            fallback = svc.evaluate(
                profiles,
                protocol="torrent",
                is_interactive=False,
                tags=["anime"],
                now=now,
            )
            assert fallback.should_delay is False
            assert fallback.matched_profile_id == initial[0].profile_id

            assert await svc.delete_profile(session, "movies", tagged.profile_id) is True
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_blocklist_multi_key_matching_and_media_isolation(tmp_path: Path) -> None:
    db = await _make_db(tmp_path)
    svc = BlocklistService()
    try:
        assert normalize_release_title("  The   Matrix  1999 ") == "the matrix 1999"

        async with db.session() as session:
            entry = await svc.add_entry(
                session,
                media_type="movies",
                release_title="The.Matrix.1999.1080p.BluRay-BAD",
                protocol="torrent",
                reason="CRC failure",
                indexer_id="idx-1",
                release_guid="guid-999",
                info_hash="ABCDEF0123456789ABCDEF0123456789ABCDEF01",
                size_bytes=4_500_000_000,
            )
            assert entry.info_hash == "abcdef0123456789abcdef0123456789abcdef01"

            # Match 1: by (indexer_id, release_guid) even with different title/hash
            assert (
                await svc.find_match(
                    session,
                    media_type="movies",
                    protocol="torrent",
                    release_title="Renamed.Release",
                    indexer_id="idx-1",
                    release_guid="guid-999",
                )
                is not None
            )

            # Match 2: by normalized info_hash from a DIFFERENT indexer
            assert (
                await svc.find_match(
                    session,
                    media_type="movies",
                    protocol="torrent",
                    release_title="Different.Title",
                    indexer_id="idx-other",
                    release_guid="guid-other",
                    info_hash="ABCDEF0123456789ABCDEF0123456789ABCDEF01",
                )
                is not None
            )

            # Match 3: by normalized (release_title, protocol, size_bytes) when size known
            assert (
                await svc.find_match(
                    session,
                    media_type="movies",
                    protocol="torrent",
                    release_title="  the.matrix.1999.1080p.bluray-bad ",
                    indexer_id="idx-third",
                    release_guid="guid-third",
                    size_bytes=4_500_000_000,
                )
                is not None
            )

            # Different size should NOT match title+size fallback
            assert (
                await svc.find_match(
                    session,
                    media_type="movies",
                    protocol="torrent",
                    release_title="the.matrix.1999.1080p.bluray-bad",
                    indexer_id="idx-third",
                    release_guid="guid-third",
                    size_bytes=9_999_999_999,
                )
                is None
            )

            # Media isolation: audiobooks does NOT see movies blocklist entry
            assert (
                await svc.find_match(
                    session,
                    media_type="audiobooks",
                    protocol="torrent",
                    release_title="Renamed.Release",
                    indexer_id="idx-1",
                    release_guid="guid-999",
                )
                is None
            )

            # Delete unblocks candidate
            assert await svc.delete_entry(session, "movies", entry.entry_id) is True
            assert (
                await svc.find_match(
                    session,
                    media_type="movies",
                    protocol="torrent",
                    release_title="Renamed.Release",
                    indexer_id="idx-1",
                    release_guid="guid-999",
                )
                is None
            )
    finally:
        await db.dispose()
