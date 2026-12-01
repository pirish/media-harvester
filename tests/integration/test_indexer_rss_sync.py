"""Integration tests for scheduled per-media RSS Sync, cursor pagination & DB migrations."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.indexers.rss import IndexerRssSyncService
from media_harvester.core.plugins.contracts import ReleaseCandidate


def _make_rss_xml(guids: list[str]) -> str:
    items_xml = "\n".join(
        f"""
        <item>
          <title>Release.{g}</title>
          <guid>{g}</guid>
          <link>https://rss.example.test/dl/{g}.torrent</link>
          <pubDate>Mon, 30 Nov 2026 20:00:00 +0000</pubDate>
          <size>1073741824</size>
          <torznab:attr name="category" value="2000" />
          <torznab:attr name="seeders" value="10" />
        </item>
        """
        for g in guids
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed">'
        f"<channel><title>Feed</title>{items_xml}</channel></rss>"
    )


@pytest.mark.integration
async def test_rss_sync_initial_page_cursor_catchup_zero_duplicates_and_isolation(
    tmp_path: Path,
) -> None:
    """SC-004: 1-page initial sync, cursor stop with 0 duplicates, 0 disabled-media RSS tasks."""
    # Feed state transitions between Cycle 1 and Cycle 2
    cycle = [1]
    feed_by_cycle = {
        # Cycle 1 has 2 pages (size 3 each): initial sync MUST fetch ONLY page 1 (offset=0)
        1: {
            0: ["g-3", "g-2", "g-1"],
            3: ["g-old-1", "g-old-2", "g-old-3"],
        },
        # Cycle 2 adds 4 new items across 2 pages before hitting persisted cursor 'g-3'
        2: {
            0: ["g-7", "g-6", "g-5"],
            3: ["g-4", "g-3", "g-2"],
            6: ["g-1", "g-old-1", "g-old-2"],
        },
        # Cycle 3 has no new items -> stops immediately on g-7 with 0 emissions
        3: {
            0: ["g-7", "g-6", "g-5"],
        },
    }
    offsets_fetched: list[tuple[int, str, int]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        cat = request.url.params.get("cat", "2000")
        offset = int(request.url.params.get("offset", "0"))
        offsets_fetched.append((cycle[0], cat, offset))
        if cat == "3030":
            return httpx.Response(200, text=_make_rss_xml([f"ab-c{cycle[0]}-1"]))
        page_guids = feed_by_cycle[cycle[0]].get(offset, [])
        return httpx.Response(200, text=_make_rss_xml(page_guids))

    cfg = InstanceConfig(
        instance_id="rss-int-1",
        enabled_media_types=("movies", "audiobooks"),
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'rss.db'}",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = httpx.MockTransport(_handler)

    listener_events: list[tuple[MediaType, list[str]]] = []

    async def _listener(mt: MediaType, cands: list[ReleaseCandidate]) -> None:
        listener_events.append((mt, [c.guid for c in cands]))

    rss_service: IndexerRssSyncService = app.state.indexer_rss_service
    rss_service.register_listener(_listener)

    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        # Verify scheduled tasks exist ONLY for enabled media types (Constitution Principle III)
        tasks = (await client.get("/api/v1/tasks")).json()
        task_keys = {t["task_key"] for t in tasks}
        assert "movies.rss_sync" in task_keys
        assert "audiobooks.rss_sync" in task_keys
        assert "tv.rss_sync" not in task_keys
        assert "music.rss_sync" not in task_keys
        assert "books.rss_sync" not in task_keys

        # Create one RSS-enabled global indexer (movies + audiobooks) and one RSS-disabled
        enabled_idx = (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "torznab",
                    "display_name": "RSS Tracker",
                    "media_types": [],
                    "settings": {
                        "base_url": "https://rss.example.test",
                        "api_key": "rss-key-1",
                        "enable_rss": True,
                    },
                },
            )
        ).json()
        await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "torznab",
                "display_name": "Search-Only Tracker",
                "media_types": ["movies"],
                "settings": {
                    "base_url": "https://searchonly.example.test",
                    "api_key": "rss-key-2",
                    "enable_rss": False,
                },
            },
        )

        # Cycle 1 (initial sync): fetches ONLY 1 page (offset 0), emits g-3..g-1, skips disabled
        s1 = await rss_service.sync_media_type(
            "movies", transport=app.state.plugin_http_transport, page_size=3
        )
        assert s1.indexers_polled == 1
        assert s1.indexers_skipped == 1
        assert [c.guid for c in s1.new_candidates] == ["g-3", "g-2", "g-1"]
        assert [off for cyc, cat, off in offsets_fetched if cyc == 1 and cat == "2000"] == [0]

        # Isolated audiobooks cursor on the same shared indexer
        ab1 = await rss_service.sync_media_type(
            "audiobooks", transport=app.state.plugin_http_transport, page_size=3
        )
        assert [c.guid for c in ab1.new_candidates] == ["ab-c1-1"]

        # Cycle 2: paginates page 0 & page 1 (offset 0, 3), stops cleanly at cursor 'g-3'
        cycle[0] = 2
        s2 = await rss_service.sync_media_type(
            "movies", transport=app.state.plugin_http_transport, page_size=3
        )
        assert [c.guid for c in s2.new_candidates] == ["g-7", "g-6", "g-5", "g-4"]
        # Must NOT have fetched offset 6 because cursor g-3 stopped pagination on offset 3
        assert [off for cyc, cat, off in offsets_fetched if cyc == 2 and cat == "2000"] == [
            0,
            3,
        ]

        # Cycle 3: no new items -> 0 duplicates emitted
        cycle[0] = 3
        s3 = await rss_service.sync_media_type(
            "movies", transport=app.state.plugin_http_transport, page_size=3
        )
        assert s3.new_candidates == []

        # Verify Feature 005 listener received exact zero-duplicate batches
        movies_emitted = [g for mt, guids in listener_events if mt == "movies" for g in guids]
        assert movies_emitted == ["g-3", "g-2", "g-1", "g-7", "g-6", "g-5", "g-4"]
        assert len(movies_emitted) == len(set(movies_emitted))

        # Verify persisted sync_states exposed via /api/v1/indexers/{id}
        summary = (await client.get(f"/api/v1/indexers/{enabled_idx['instance_id']}")).json()
        sync_by_mt = {st["media_type"]: st for st in summary["sync_states"]}
        assert sync_by_mt["movies"]["last_seen_guid"] == "g-7"
        assert sync_by_mt["audiobooks"]["last_seen_guid"] == "ab-c1-1"


@pytest.mark.postgres
@pytest.mark.integration
async def test_postgres_0003_indexer_migration(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not set")
    cfg = InstanceConfig(
        instance_id="pg-003",
        enabled_media_types=("movies",),
        data_dir=tmp_path,
        database_url=pg_url,
        db_schema="mh_test_003",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    db = DatabaseManager(cfg)
    try:
        await check_and_migrate(cfg, db)
    finally:
        await db.dispose()
