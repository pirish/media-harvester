"""Unit tests for PeerHealthService and per-instance MetricsService (`T019`, `Q1`, `Q5`)."""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.events import SystemEvent
from media_harvester.core.fleet.peers import PeerHealthService
from media_harvester.core.logging import get_secret_registry
from media_harvester.core.observability.metrics import MetricsService, normalize_path_template


@pytest.mark.asyncio
async def test_peer_health_service_dedup_and_status_mapping_q5(tmp_path: Path) -> None:
    def _mock_transport(request: httpx.Request) -> httpx.Response:
        host = request.url.host or ""
        if host == "audiobooks.internal":
            return httpx.Response(200, json={"status": "ready"})
        if host == "tv.internal":
            return httpx.Response(503, json={"status": "unavailable"})
        if host == "music.internal":
            raise httpx.ConnectError("Connection refused")
        return httpx.Response(404)

    cfg = InstanceConfig(
        instance_id="movies",
        data_dir=tmp_path,
        enabled_media_types="movies",
        auth_mode="none",
        peer_instances=[
            # Self-entry must be deduplicated cleanly
            {
                "instance_id": "movies",
                "display_name": "Movies (Self)",
                "media_types": ["movies"],
                "public_url": "http://movies.home.lan",
            },
            {
                "instance_id": "audiobooks",
                "display_name": "Audiobooks",
                "media_types": ["audiobooks"],
                "public_url": "http://audiobooks.home.lan",
                "internal_health_url": "http://audiobooks.internal:8989",
            },
            {
                "instance_id": "tv",
                "display_name": "TV Series",
                "media_types": ["tv"],
                "public_url": "http://tv.home.lan",
                "internal_health_url": "http://tv.internal:8989",
            },
            {
                "instance_id": "music",
                "display_name": "Music",
                "media_types": ["music"],
                "public_url": "http://music.home.lan",
                "internal_health_url": "http://music.internal:8989",
            },
        ],
    )
    svc = PeerHealthService(
        config=cfg,
        transport_provider=lambda: httpx.MockTransport(_mock_transport),
    )
    assert svc.has_peers is True
    assert len(svc.list_cached_snapshots()) == 3

    await svc.probe_all_once()

    # Cached read must be strictly non-blocking (< 5 ms)
    started = time.monotonic()
    snaps = {s.instance_id: s for s in svc.list_cached_snapshots()}
    elapsed_ms = (time.monotonic() - started) * 1000
    assert elapsed_ms < 5.0

    assert "movies" not in snaps
    assert snaps["audiobooks"].status == "healthy"
    assert snaps["audiobooks"].accent_color == "#7c3aed"
    assert snaps["tv"].status == "degraded"
    assert snaps["music"].status == "unreachable"


@pytest.mark.asyncio
async def test_metrics_service_isolated_registries_and_redaction(tmp_path: Path) -> None:
    cfg_a = InstanceConfig(
        instance_id="movies-hd",
        data_dir=tmp_path / "a",
        enabled_media_types="movies",
        auth_mode="none",
        metrics_enabled=True,
    )
    cfg_b = InstanceConfig(
        instance_id="movies-4k",
        data_dir=tmp_path / "b",
        enabled_media_types="movies",
        auth_mode="none",
        metrics_enabled=True,
    )
    db_a = DatabaseManager(cfg_a)
    db_b = DatabaseManager(cfg_b)
    await check_and_migrate(cfg_a, db_a)
    await check_and_migrate(cfg_b, db_b)

    # Two independent CollectorRegistry instances must never collide
    m_a = MetricsService(config=cfg_a, db=db_a)
    m_b = MetricsService(config=cfg_b, db=db_b)

    secret_val = "indexer-secret-token-777"
    get_secret_registry().register(secret_val)

    m_a.record_http_request(
        method="GET",
        path="/api/v1/movies/123e4567-e89b-12d3-a456-426614174000",
        status_code=200,
        duration_seconds=0.015,
    )
    m_a.record_indexer_query(
        media_type="movies",
        indexer=f"Tracker-{secret_val}",
        protocol="torrent",
        outcome="ok",
        duration_seconds=0.25,
    )
    await m_a.handle_system_event(
        SystemEvent(
            event="lifecycle.notification",
            media_type="movies",
            payload={"trigger": "on_import", "media_type": "movies"},
        )
    )
    await m_a.refresh_gauges()

    body_a, content_type = m_a.render_prometheus()
    text_a = body_a.decode("utf-8")
    assert "text/plain" in content_type
    assert 'instance_id="movies-hd"' in text_a
    assert 'path_template="/api/v1/movies/{id}"' in text_a
    assert 'event_type="on_import"' in text_a
    assert secret_val not in text_a

    body_b, _ = m_b.render_prometheus()
    assert 'instance_id="movies-hd"' not in body_b.decode("utf-8")
    assert normalize_path_template("/api/v1/books/42/files") == "/api/v1/books/{id}/files"

    await db_a.dispose()
    await db_b.dispose()
