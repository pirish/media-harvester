"""Unit tests for IndexerSearchCache, IndexerQuotaService, flagging & deterministic sorting."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.db.models import PluginInstance
from media_harvester.core.indexers.cache import IndexerSearchCache
from media_harvester.core.indexers.models import IndexerQuotaExceededError
from media_harvester.core.indexers.quotas import IndexerQuotaService, next_utc_midnight
from media_harvester.core.indexers.service import normalize_and_sort_candidates
from media_harvester.core.plugins.contracts import ReleaseCandidate, SearchQuery


@pytest.mark.unit
def test_search_cache_ttl_lru_and_invalidation() -> None:
    clock_now = [100.0]
    cache = IndexerSearchCache(ttl_seconds=30.0, max_entries=2, clock=lambda: clock_now[0])

    q1 = SearchQuery(media_type="movies", query_text="Matrix")
    q2 = SearchQuery(media_type="movies", query_text="Dune")
    q3 = SearchQuery(media_type="movies", query_text="Arrival")

    k1 = cache.build_key(
        instance_id="i1", media_type="movies", query=q1, effective_categories=["2000"]
    )
    k2 = cache.build_key(
        instance_id="i1", media_type="movies", query=q2, effective_categories=["2000"]
    )
    k3 = cache.build_key(
        instance_id="i2", media_type="movies", query=q3, effective_categories=["2000"]
    )

    c1 = [ReleaseCandidate(indexer_id="i1", guid="g1", title="Matrix", protocol="torrent")]
    c2 = [ReleaseCandidate(indexer_id="i1", guid="g2", title="Dune", protocol="torrent")]
    c3 = [ReleaseCandidate(indexer_id="i2", guid="g3", title="Arrival", protocol="usenet")]

    cache.set(k1, c1)
    cache.set(k2, c2)
    # Touch k1 so k2 becomes least-recently used
    assert cache.get(k1) is not None
    cache.set(k3, c3)
    assert len(cache) == 2
    assert cache.get(k2) is None
    assert cache.get(k1) is not None
    assert cache.get(k3) is not None

    # Invalidate only i1
    cache.invalidate_instance("i1")
    assert cache.get(k1) is None
    assert cache.get(k3) is not None

    # Expire via TTL
    clock_now[0] += 31.0
    assert cache.get(k3) is None


@pytest.mark.unit
async def test_quota_service_utc_midnight_reset_and_caps(tmp_path: Path) -> None:
    cfg = InstanceConfig(
        instance_id="quota-unit",
        enabled_media_types=("movies",),
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'quota.db'}",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)
    try:
        async with db.session() as session:
            session.add(
                PluginInstance(
                    instance_id="idx-q1",
                    plugin_id="torznab",
                    category="indexers",
                    display_name="Quota Test",
                    enabled=True,
                    priority=25,
                )
            )
            await session.commit()

        quotas = IndexerQuotaService(db)
        day1 = datetime(2026, 12, 1, 23, 50, tzinfo=UTC)
        assert next_utc_midnight(day1) == datetime(2026, 12, 2, 0, 0, tzinfo=UTC)

        # Consume up to max_daily_queries=2
        q_state = await quotas.check_and_consume_query("idx-q1", max_daily_queries=2, now=day1)
        assert q_state.queries_today == 1
        q_state = await quotas.check_and_consume_query("idx-q1", max_daily_queries=2, now=day1)
        assert q_state.queries_today == 2

        # 3rd query raises IndexerQuotaExceededError and pauses until UTC midnight
        with pytest.raises(IndexerQuotaExceededError) as exc:
            await quotas.check_and_consume_query("idx-q1", max_daily_queries=2, now=day1)
        assert exc.value.paused_until == datetime(2026, 12, 2, 0, 0, tzinfo=UTC)

        # Past UTC midnight -> counters reset automatically and queries succeed again
        day2 = day1 + timedelta(minutes=15)
        after_reset = await quotas.check_and_consume_query("idx-q1", max_daily_queries=2, now=day2)
        assert after_reset.queries_today == 1
        assert after_reset.paused_until is None

        # Grab limit enforcement
        await quotas.check_and_consume_grab("idx-q1", max_daily_grabs=1, now=day2)
        with pytest.raises(IndexerQuotaExceededError):
            await quotas.check_and_consume_grab("idx-q1", max_daily_grabs=1, now=day2)
    finally:
        await db.dispose()


@pytest.mark.unit
def test_intra_indexer_dedupe_preserves_cross_indexer_and_sorts_deterministically() -> None:
    t1 = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    shared_hash = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

    raw = [
        ReleaseCandidate(
            indexer_id="idx-b",
            indexer_name="Secondary",
            indexer_priority=20,
            guid="same-guid",
            title="Movie.1080p",
            protocol="torrent",
            info_hash=shared_hash,
            published_at=t2,
        ),
        ReleaseCandidate(
            indexer_id="idx-a",
            indexer_name="Primary",
            indexer_priority=5,
            guid="g-old",
            title="Movie.Old",
            protocol="torrent",
            info_hash=shared_hash,
            published_at=t1,
        ),
        ReleaseCandidate(
            indexer_id="idx-a",
            indexer_name="Primary",
            indexer_priority=5,
            guid="g-new",
            title="Movie.New",
            protocol="torrent",
            published_at=t2,
        ),
        # Duplicate (indexer_id, guid) within idx-a -> dropped
        ReleaseCandidate(
            indexer_id="idx-a",
            indexer_name="Primary",
            indexer_priority=5,
            guid="g-new",
            title="Movie.New.Dup",
            protocol="torrent",
            published_at=t2,
        ),
    ]

    result = normalize_and_sort_candidates(raw, now=t2)
    # 3 items: idx-a duplicate dropped, cross-indexer copy with same info_hash preserved
    assert [(c.indexer_id, c.guid) for c in result] == [
        ("idx-a", "g-new"),
        ("idx-a", "g-old"),
        ("idx-b", "same-guid"),
    ]
