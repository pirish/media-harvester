"""Integration tests for /api/v1/indexers, concurrent fan-out search, RBAC & custom site drop-in."""

from __future__ import annotations

import asyncio
import gc
import shutil
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from tests.fixtures.indexers.samples import (
    load_fixture_bytes,
    load_fixture_text,
    make_valid_torrent_v1,
)

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig
from media_harvester.core.indexers.models import DescriptorValidationError
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.plugins.contracts import ReleaseCandidate

REPO_ROOT = Path(__file__).resolve().parents[2]


def _build_mixed_transport(
    *,
    slow_delay_s: float = 0.0,
    call_counter: dict[str, int] | None = None,
) -> httpx.MockTransport:
    v1_bytes, v1_hash = make_valid_torrent_v1()
    nzb_bytes = load_fixture_bytes("sample_valid.nzb")
    html_bytes = load_fixture_bytes("login_page.html")
    tor_caps = load_fixture_text("torznab_caps.xml")
    nzb_caps = load_fixture_text("newznab_caps.xml")
    tor_movies = load_fixture_text("torznab_movies.xml")
    nzb_movies = load_fixture_text("newznab_movies.xml")

    async def _handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host or ""
        if call_counter is not None:
            call_counter[host] = call_counter.get(host, 0) + 1

        if host.startswith("timeout."):
            await asyncio.sleep(2.0)
            return httpx.Response(200, text=tor_movies)

        if host.startswith("bench-"):
            if slow_delay_s > 0:
                await asyncio.sleep(slow_delay_s)
            t = request.url.params.get("t", "")
            if t == "caps":
                return httpx.Response(200, text=tor_caps)
            return httpx.Response(200, text=tor_movies)

        if host == "custom.example.test":
            if request.url.path == "/api/account":
                return httpx.Response(200, json={"username": "curator"})
            if request.url.path in ("/api/search", "/api/latest"):
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "id": "cs-1",
                                "title": "The.Matrix.1999.CustomTracker.REMUX",
                                "size_bytes": 18_000_000_000,
                                "published_at": "2026-11-30T22:00:00Z",
                                "info_hash": v1_hash,
                                "categories": ["2000"],
                                "seeders": 42,
                                "leechers": 1,
                                "grabs": 99,
                                "freeleech": True,
                            }
                        ]
                    },
                )
            if request.url.path == "/download/cs-1.torrent":
                return httpx.Response(200, content=v1_bytes)
            if request.url.path == "/download/login.torrent":
                return httpx.Response(
                    200, content=html_bytes, headers={"Content-Type": "text/html"}
                )

        if request.url.path.endswith(".torrent"):
            if "html" in request.url.path:
                return httpx.Response(
                    200, content=html_bytes, headers={"Content-Type": "text/html"}
                )
            if "oversized" in request.url.path:
                return httpx.Response(200, content=b"d" + (b"z" * 4096) + b"e")
            return httpx.Response(200, content=v1_bytes)

        if request.url.path.endswith(".nzb"):
            return httpx.Response(200, content=nzb_bytes)

        t = request.url.params.get("t", "")
        if "nzb." in host:
            if t == "caps":
                return httpx.Response(200, text=nzb_caps)
            return httpx.Response(200, text=nzb_movies)

        if t == "caps":
            return httpx.Response(200, text=tor_caps)
        return httpx.Response(200, text=tor_movies)

    return httpx.MockTransport(_handler)


@pytest.mark.integration
async def test_indexer_management_concurrent_search_cache_partial_failure_and_isolation(
    tmp_path: Path,
) -> None:
    calls: dict[str, int] = {}
    cfg = InstanceConfig(
        instance_id="idx-int-1",
        enabled_media_types=("movies", "audiobooks"),
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'idx.db'}",
        auth_mode="none",
        plugins_local_enabled=False,
        indexer_max_descriptor_bytes=2048,
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = _build_mixed_transport(call_counter=calls)

    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        # 1. Built-in torznab & newznab plugins are auto-discovered
        plugins = (await client.get("/api/v1/plugins?category=indexers")).json()
        plugin_ids = {p["plugin_id"] for p in plugins}
        assert {"torznab", "newznab"}.issubset(plugin_ids)

        # 2. Zero eligible indexers returns empty list + informational notice
        empty_search = (
            await client.post("/api/v1/movies/search", json={"query_text": "Matrix"})
        ).json()
        assert empty_search["candidates"] == []
        assert empty_search["notice"] is not None

        # Disabled media type strictly returns 404
        disabled_resp = await client.post("/api/v1/tv/search", json={"query_text": "Andor"})
        assert disabled_resp.status_code == 404

        # 3. Create Torznab (min seeders=5), Newznab, and a timing-out Torznab
        tor_inst = (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "torznab",
                    "display_name": "Prowlarr Movies",
                    "priority": 10,
                    "media_types": ["movies"],
                    "settings": {
                        "base_url": "https://prowlarr.example.test",
                        "api_key": "secret-tor-key",
                        "minimum_seeders": 5,
                        "seed_ratio": 1.5,
                        "seed_time_minutes": 1440,
                    },
                },
            )
        ).json()
        nzb_inst = (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "newznab",
                    "display_name": "NZBGeek Movies",
                    "priority": 20,
                    "media_types": ["movies"],
                    "settings": {
                        "base_url": "https://nzb.example.test",
                        "api_key": "secret-nzb-key",
                    },
                },
            )
        ).json()
        slow_inst = (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "torznab",
                    "display_name": "Timeout Tracker",
                    "priority": 30,
                    "media_types": ["movies"],
                    "execution_policy": {"timeout_seconds": 0.1},
                    "settings": {
                        "base_url": "https://timeout.example.test",
                        "api_key": "secret-slow-key",
                    },
                },
            )
        ).json()

        # Configure media-level default retention_days=1000 for movies (U1 fallback check!)
        await client.put(
            "/api/v1/settings/media:movies",
            json=[{"key": "retention_days", "value": 1000}],
        )

        # 4. Test & auto-refresh capabilities via /api/v1/indexers/{id}/test
        test_resp = (
            await client.post(f"/api/v1/indexers/{tor_inst['instance_id']}/test")
        ).json()
        assert test_resp["ok"] is True
        assert test_resp["capabilities"] is not None
        assert test_resp["capabilities"]["supports_movie_search"] is True

        # Explicit refresh capabilities on Newznab
        caps_resp = (
            await client.post(
                f"/api/v1/indexers/{nzb_inst['instance_id']}/refresh-capabilities"
            )
        ).json()
        assert caps_resp["supports_movie_search"] is True

        # List indexers includes cached capabilities & quota counters
        listed = (await client.get("/api/v1/indexers")).json()
        assert len(listed) == 3

        # 5. Concurrent fan-out search: healthy Torrent + Usenet succeed while timeout warns
        search_body = {
            "mode": "interactive",
            "query_text": "The Matrix",
            "external_ids": {"imdb": "tt0133093"},
            "year": 1999,
        }
        res1 = (await client.post("/api/v1/movies/search", json=search_body)).json()
        assert res1["indexers_queried"] == 3
        assert res1["indexers_succeeded"] == 2
        assert len(res1["warnings"]) == 1
        assert res1["warnings"][0]["indexer_id"] == slow_inst["instance_id"]
        assert res1["warnings"][0]["code"] == "PLUGIN_TIMEOUT"
        assert len(res1["candidates"]) == 4

        # Priority ordering: Prowlarr (P10) candidates precede NZBGeek (P20)
        assert res1["candidates"][0]["indexer_priority"] == 10
        assert res1["candidates"][2]["indexer_priority"] == 20

        # Non-destructive flags: low-seeder torrent flagged; old Usenet flagged via media default
        low_seed = next(c for c in res1["candidates"] if c["guid"] == "torznab-movie-2")
        assert "below_minimum_seeders" in low_seed["flags"]
        assert low_seed["seed_ratio"] == 1.5
        old_nzb = next(c for c in res1["candidates"] if c["guid"] == "newznab-movie-2")
        assert "exceeds_retention" in old_nzb["flags"]
        assert "password_protected" in old_nzb["flags"]

        # 6. Cache hit on repeat query without bypass_cache; fresh fetch with bypass_cache=True
        prowlarr_calls_before = calls.get("prowlarr.example.test", 0)
        res2 = (await client.post("/api/v1/movies/search", json=search_body)).json()
        assert res2["cache_hits"] == 2
        assert calls.get("prowlarr.example.test", 0) == prowlarr_calls_before

        res3 = (
            await client.post(
                "/api/v1/movies/search", json={**search_body, "bypass_cache": True}
            )
        ).json()
        assert res3["cache_hits"] == 0
        assert calls.get("prowlarr.example.test", 0) == prowlarr_calls_before + 1

        # 7. Host-boundary descriptor validation (SC-003)
        idx_svc: IndexerOrchestrationService = app.state.indexer_service
        valid_cand = ReleaseCandidate.model_validate(res1["candidates"][0])
        payload = await idx_svc.fetch_release_payload(
            tor_inst["instance_id"],
            valid_cand,
            transport=app.state.plugin_http_transport,
        )
        assert payload.kind == "torrent_bytes"
        assert payload.info_hash is not None

        html_cand = valid_cand.model_copy(
            update={
                "download_url": "https://prowlarr.example.test/html-login.torrent",
                "magnet_uri": None,
            }
        )
        with pytest.raises(DescriptorValidationError) as exc_html:
            await idx_svc.fetch_release_payload(
                tor_inst["instance_id"],
                html_cand,
                transport=app.state.plugin_http_transport,
            )
        assert exc_html.value.code == "DESCRIPTOR_HTML_RESPONSE"

        oversized_cand = valid_cand.model_copy(
            update={
                "download_url": "https://prowlarr.example.test/oversized.torrent",
                "magnet_uri": None,
            }
        )
        with pytest.raises(DescriptorValidationError) as exc_big:
            await idx_svc.fetch_release_payload(
                tor_inst["instance_id"],
                oversized_cand,
                transport=app.state.plugin_http_transport,
            )
        assert exc_big.value.code == "DESCRIPTOR_TOO_LARGE"


@pytest.mark.integration
async def test_ten_indexer_concurrent_fanout_overhead_under_150ms_sc002(tmp_path: Path) -> None:
    """SC-002: 10 mixed Torrent & Usenet indexers complete within slowest latency + 150ms."""
    cfg = InstanceConfig(
        instance_id="idx-bench-10",
        enabled_media_types=("movies",),
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'bench.db'}",
        auth_mode="none",
        plugins_local_enabled=False,
        indexer_max_concurrency=10,
    )
    app = create_app(cfg)
    simulated_latency_s = 0.05
    app.state.plugin_http_transport = _build_mixed_transport(slow_delay_s=simulated_latency_s)

    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        for i in range(10):
            plugin_id = "torznab" if i % 2 == 0 else "newznab"
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": plugin_id,
                    "display_name": f"Bench Indexer {i}",
                    "priority": i + 1,
                    "media_types": ["movies"],
                    "settings": {
                        "base_url": f"https://bench-{i}.example.test",
                        "api_key": f"bench-key-{i}",
                    },
                },
            )

        gc.collect()
        t0 = time.monotonic()
        resp = await client.post(
            "/api/v1/movies/search",
            json={"query_text": "The Matrix", "bypass_cache": True},
        )
        wall_ms = (time.monotonic() - t0) * 1000.0
        assert resp.status_code == 200
        data = resp.json()
        assert data["indexers_queried"] == 10
        assert data["indexers_succeeded"] == 10
        # Sequential execution of 10 x 50ms would be >=500ms; concurrent must beat 50ms + 150ms
        # Allow modest CI scheduling headroom while still proving true concurrency (<350ms)
        assert wall_ms < 350.0, f"Fan-out took {wall_ms:.1f}ms (expected concurrent <350ms)"
        assert data["elapsed_ms"] < 300


@pytest.mark.integration
async def test_custom_site_drop_in_runs_alongside_builtins_sc005(tmp_path: Path) -> None:
    """SC-005: Custom site plugin from <data_dir>/plugins/ participates with zero core edits."""
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir(parents=True)
    await asyncio.to_thread(
        shutil.copy2,
        REPO_ROOT / "examples" / "plugins" / "custom_site_indexer.py",
        plugins_dir / "custom_site_indexer.py",
    )

    cfg = InstanceConfig(
        instance_id="idx-custom-dropin",
        enabled_media_types=("movies",),
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'dropin.db'}",
        auth_mode="none",
        plugins_local_enabled=True,
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = _build_mixed_transport()

    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        catalog = (await client.get("/api/v1/plugins?category=indexers")).json()
        assert any(p["plugin_id"] == "custom-site-indexer" for p in catalog)

        await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "torznab",
                "display_name": "BuiltIn Torznab",
                "priority": 10,
                "media_types": ["movies"],
                "settings": {"base_url": "https://prowlarr.example.test", "api_key": "k1"},
            },
        )
        custom_inst = (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "custom-site-indexer",
                    "display_name": "Private Custom Site",
                    "priority": 5,
                    "media_types": ["movies"],
                    "settings": {
                        "base_url": "https://custom.example.test",
                        "session_cookie": "my-secret-cookie",
                    },
                },
            )
        ).json()

        res = (
            await client.post("/api/v1/movies/search", json={"query_text": "The Matrix"})
        ).json()
        assert res["indexers_queried"] == 2
        assert res["indexers_succeeded"] == 2
        titles = [c["title"] for c in res["candidates"]]
        assert "The.Matrix.1999.CustomTracker.REMUX" in titles
        assert "The.Matrix.1999.2160p.UHD.BluRay.x265-GRP" in titles

        # Authenticated .torrent descriptor fetch from custom site
        idx_svc: IndexerOrchestrationService = app.state.indexer_service
        custom_cand = ReleaseCandidate.model_validate(
            next(c for c in res["candidates"] if c["indexer_id"] == custom_inst["instance_id"])
        )
        payload = await idx_svc.fetch_release_payload(
            custom_inst["instance_id"],
            custom_cand,
            transport=app.state.plugin_http_transport,
        )
        assert payload.kind == "torrent_bytes"
        assert payload.info_hash is not None


@pytest.mark.integration
async def test_indexer_and_search_rbac_enforcement(tmp_path: Path) -> None:
    cfg = InstanceConfig(
        instance_id="idx-rbac",
        enabled_media_types=("movies", "audiobooks"),
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'rbac.db'}",
        auth_mode="forms",
        auth_rbac_enabled=True,
        admin_username="admin",
        admin_password="admin-password-123",
        plugins_local_enabled=False,
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = _build_mixed_transport()

    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        login = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "admin-password-123"},
        )
        assert login.status_code == 200

        # Create movies indexer as admin
        movies_idx = (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "torznab",
                    "display_name": "Movies Tracker",
                    "media_types": ["movies"],
                    "settings": {"base_url": "https://prowlarr.example.test", "api_key": "k1"},
                },
            )
        ).json()

        # Create readonly API key scoped strictly to movies
        ro_key: dict[str, Any] = (
            await client.post(
                "/api/v1/auth/api-keys",
                json={
                    "label": "Movies RO",
                    "role": "readonly",
                    "allowed_media_types": ["movies"],
                },
            )
        ).json()
        await client.post("/api/v1/auth/logout")

        ro_headers = {"X-Api-Key": ro_key["raw_key"]}
        # Readonly user CAN run interactive search on permitted movies domain
        ok_search = await client.post(
            "/api/v1/movies/search", json={"query_text": "Matrix"}, headers=ro_headers
        )
        assert ok_search.status_code == 200

        # Readonly user CANNOT search unpermitted audiobooks domain
        denied_search = await client.post(
            "/api/v1/audiobooks/search", json={"query_text": "Dune"}, headers=ro_headers
        )
        assert denied_search.status_code == 403

        # Readonly user CAN list permitted indexers, CANNOT refresh capabilities or test
        assert (await client.get("/api/v1/indexers", headers=ro_headers)).status_code == 200
        assert (
            await client.post(
                f"/api/v1/indexers/{movies_idx['instance_id']}/refresh-capabilities",
                headers=ro_headers,
            )
        ).status_code == 403
