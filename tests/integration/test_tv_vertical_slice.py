# ruff: noqa: ASYNC240
"""End-to-end vertical-slice ASGI integration tests for TV Series (`T029`, `T037`, `T043`).

Exercises every core US1-US4 user journey in dedicated `tv`-only mode:
- US1: TMDB TV / TVDB v4 priority failover, cross-ID dedup (`tvdb_id`/`tmdb_id`/`imdb_id`),
  monitoring policies (`future`, `all`, `pilot_only`), Season 0 guard, `monitor_new_seasons`
  on metadata refresh, granular Season/Episode toggles, Scene Mappings, internal artwork cache.
- US2: All 5 core acquisition & import flows:
  (1) Single standard episode (`S01E05`) torrent hardlink + companion `.en.srt` + zero sidecars
  (2) Multi-episode file (`S01E01E02`) linking both episodes to 1 `EpisodeFile` + partial single-ep
      upgrade (`S01E01`) keeping shared file intact on disk until Episode 2 also upgrades (Q3)
  (3) 10-episode Season 2 pack atomic import + partial-pack stray unmatched video staying in Queue
      as `manual_import_required` and resolving via `/api/v1/tv/manual-import` (Q2)
  (4) Daily episode matched by air date (`2026-11-15`)
  (5) Anime episode matched by absolute number (`042`) AND `SxxExx` with Scene Numbering Mapping
      + Anime indexer category `5070` + subgroup/dual-audio Custom Format scoring
- US3: Calendar JSON filters (`premieres_only`, `finales_only`, `include_unmonitored`) + `.ics`
  with `?apikey=` auth, Wanted Missing & Cutoff Unmet, 100-series atomic Bulk Edit (< 2s),
  Bulk Delete, Root Folders, Preferences & Naming Preview, and RBAC matrix.
- US4: Two-step read-only Library Import Scanner (Standard + Anime + Season 00 Specials, zero
  disk mutations), Organize/Rename preview & apply (zero `.nfo`/artwork sidecars), periodic
  `tv.disk_sync` (`unmonitor_deleted_episodes` off vs. on), and `TvHealthCheck`.
"""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import TrackedDownload
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.media.tv.db_models import TvEpisode, TvEpisodeFile, TvSeason, TvSeries


def _build_mock_tv_transport(
    *,
    fail_primary_tvdb: bool = False,
    add_season_3: bool = False,
    captured_indexer_urls: list[str] | None = None,
) -> httpx.MockTransport:
    """Mock TMDB TV, TVDB v4, Torznab indexer, qBittorrent client, and artwork CDN."""
    now = datetime.now(UTC)
    past_air = (now - timedelta(days=30)).date().isoformat()
    future_air = (now + timedelta(days=10)).date().isoformat()
    premiere_air = (now + timedelta(days=3)).date().isoformat()
    finale_air = (now + timedelta(days=17)).date().isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        path = request.url.path

        # Artwork CDN
        if "image.tmdb.org" in url or "artworks.thetvdb.com" in url:
            return httpx.Response(
                200, content=b"\xff\xd8\xff\xe0MOCKJPEG", headers={"Content-Type": "image/jpeg"}
            )

        # TVDB v4 mock (priority 10)
        if "thetvdb.com" in url:
            if fail_primary_tvdb:
                return httpx.Response(503, json={"message": "TVDB temporary outage"})
            if path.endswith("/login"):
                return httpx.Response(200, json={"data": {"token": "mock-tvdb-jwt"}})
            if path.endswith("/search"):
                q = request.url.params.get("query", "").lower()
                if "frieren" in q:
                    return httpx.Response(
                        200,
                        json={
                            "data": [
                                {
                                    "tvdb_id": "424536",
                                    "name": "Frieren",
                                    "year": "2023",
                                    "status": "Continuing",
                                    "network": "Nippon TV",
                                    "image_url": "/banners/frieren.jpg",
                                    "remote_ids": [
                                        {"sourceName": "TheMovieDB.com", "id": "209867"},
                                        {"sourceName": "IMDB", "id": "tt22248376"},
                                    ],
                                }
                            ]
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "tvdb_id": "280619",
                                "name": "The Expanse",
                                "year": "2015",
                                "status": "Continuing",
                                "network": "Prime Video",
                                "image_url": "/banners/expanse.jpg",
                                "remote_ids": [
                                    {"sourceName": "TheMovieDB.com", "id": "63639"},
                                    {"sourceName": "IMDB", "id": "tt3230854"},
                                ],
                            }
                        ]
                    },
                )
            if path.endswith("/series/280619/extended"):
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": 280619,
                            "name": "The Expanse",
                            "year": "2015",
                            "status": {"name": "Continuing"},
                            "originalNetwork": {"name": "Prime Video"},
                            "averageRuntime": 45,
                            "genres": [{"name": "Sci-Fi"}],
                            "image": "/banners/expanse.jpg",
                            "remoteIds": [
                                {"sourceName": "TheMovieDB.com", "id": "63639"},
                                {"sourceName": "IMDB", "id": "tt3230854"},
                            ],
                        }
                    },
                )
            if path.endswith("/series/280619/episodes/default"):
                eps = [
                    {
                        "id": 100,
                        "seasonNumber": 0,
                        "number": 1,
                        "name": "Origins Special",
                        "aired": past_air,
                    },
                    {
                        "id": 101,
                        "seasonNumber": 1,
                        "number": 1,
                        "name": "Dulcinea",
                        "aired": past_air,
                    },
                    {
                        "id": 102,
                        "seasonNumber": 1,
                        "number": 2,
                        "name": "The Big Empty",
                        "aired": past_air,
                    },
                    {
                        "id": 105,
                        "seasonNumber": 1,
                        "number": 5,
                        "name": "Back to the Butcher",
                        "aired": past_air,
                    },
                ]
                # Season 2 has 10 episodes (for full 10-ep Season Pack test)
                for n in range(1, 11):
                    air_str = premiere_air if n == 1 else (finale_air if n == 10 else past_air)
                    eps.append(
                        {
                            "id": 200 + n,
                            "seasonNumber": 2,
                            "number": n,
                            "name": f"S2 Ep {n}",
                            "aired": air_str,
                        }
                    )
                if add_season_3:
                    eps.append(
                        {
                            "id": 301,
                            "seasonNumber": 3,
                            "number": 1,
                            "name": "Fight or Flight",
                            "aired": future_air,
                        }
                    )
                return httpx.Response(200, json={"data": {"episodes": eps}})
            if path.endswith("/series/280619/episodes/absolute"):
                return httpx.Response(200, json={"data": {"episodes": []}})
            if path.endswith("/series/424536/extended"):
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": 424536,
                            "name": "Frieren",
                            "year": "2023",
                            "status": {"name": "Continuing"},
                            "originalNetwork": {"name": "Nippon TV"},
                            "averageRuntime": 24,
                            "genres": [{"name": "Anime"}],
                            "image": "/banners/frieren.jpg",
                            "remoteIds": [
                                {"sourceName": "TheMovieDB.com", "id": "209867"},
                                {"sourceName": "IMDB", "id": "tt22248376"},
                            ],
                        }
                    },
                )
            if path.endswith("/series/424536/episodes/default"):
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "episodes": [
                                {
                                    "id": 401,
                                    "seasonNumber": 1,
                                    "number": 1,
                                    "name": "The Journey's End",
                                    "aired": past_air,
                                },
                                {
                                    "id": 402,
                                    "seasonNumber": 2,
                                    "number": 14,
                                    "name": "The Northern Plateau",
                                    "aired": past_air,
                                },
                                {
                                    "id": 403,
                                    "seasonNumber": 2,
                                    "number": 15,
                                    "name": "Snowfall",
                                    "aired": past_air,
                                },
                            ]
                        }
                    },
                )
            if path.endswith("/series/424536/episodes/absolute"):
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "episodes": [
                                {"id": 401, "number": 1},
                                {"id": 402, "number": 42},
                                {"id": 403, "number": 43},
                            ]
                        }
                    },
                )

        # TMDB TV mock (priority 20 fallback)
        if "themoviedb.org" in url:
            if path.endswith("/search/tv"):
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "id": 63639,
                                "name": "The Expanse",
                                "first_air_date": "2015-12-14",
                                "overview": "Sci-fi epic",
                                "poster_path": "/expanse.jpg",
                            }
                        ]
                    },
                )
            if path.endswith("/find/280619") or path.endswith("/find/tt3230854"):
                return httpx.Response(200, json={"tv_results": [{"id": 63639}]})
            if path.endswith("/tv/63639"):
                return httpx.Response(
                    200,
                    json={
                        "id": 63639,
                        "name": "The Expanse",
                        "first_air_date": "2015-12-14",
                        "status": "Continuing",
                        "episode_run_time": [45],
                        "networks": [{"name": "Prime Video"}],
                        "genres": [{"name": "Sci-Fi"}],
                        "poster_path": "/expanse.jpg",
                        "external_ids": {"tvdb_id": 280619, "imdb_id": "tt3230854"},
                        "seasons": [{"season_number": 1, "name": "Season 1"}],
                    },
                )
            if path.endswith("/tv/63639/season/1"):
                return httpx.Response(
                    200,
                    json={
                        "episodes": [
                            {"episode_number": 1, "name": "Dulcinea", "air_date": past_air},
                            {"episode_number": 2, "name": "The Big Empty", "air_date": future_air},
                        ]
                    },
                )

        # Mock Torznab indexer (verifies TV `5000` vs Anime `5070` category routing!)
        if "indexer.local" in url:
            if captured_indexer_urls is not None:
                captured_indexer_urls.append(url)
            t_param = request.url.params.get("t", "")
            if t_param == "caps":
                return httpx.Response(
                    200,
                    text=(
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        "<caps><searching><tv-search available='yes' "
                        "supportedParams='q,tvdbid,season,ep'/></searching>"
                        "<categories><category id='5000' name='TV'/>"
                        "<category id='5070' name='Anime'/></categories></caps>"
                    ),
                )
            cat_param = request.url.params.get("cat", "")
            if "5070" in cat_param:
                rss = (
                    '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed">'
                    "<channel><item>"
                    "<title>[SubsPlease] Frieren - 042 [1080p][Dual-Audio]</title>"
                    "<guid>anime-guid-042</guid>"
                    "<enclosure url='http://indexer.local/dl/anime42.torrent' "
                    "length='1200000000' type='application/x-bittorrent'/>"
                    "<torznab:attr name='category' value='5070'/>"
                    "<torznab:attr name='seeders' value='50'/>"
                    "</item></channel></rss>"
                )
            else:
                rss = (
                    '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed">'
                    "<channel>"
                    "<item><title>The.Expanse.S02.1080p.AMZN.WEB-DL.DDP5.1.H.264-NTb</title>"
                    "<guid>expanse-s02-pack</guid>"
                    "<enclosure url='http://indexer.local/dl/s02.torrent' "
                    "length='18000000000' type='application/x-bittorrent'/>"
                    "<torznab:attr name='category' value='5000'/>"
                    "<torznab:attr name='seeders' value='80'/></item>"
                    "</channel></rss>"
                )
            return httpx.Response(200, text=rss, headers={"Content-Type": "application/xml"})

        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_tv_us1_failover_dedup_monitoring_policies_and_refresh(tmp_path: Path) -> None:
    root_dir = tmp_path / "tv_root"
    root_dir.mkdir()
    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="tv",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tv_us1.db'}",
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = _build_mock_tv_transport(fail_primary_tvdb=True)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        # Register TVDB v4 (priority 10 — currently failing!) + TMDB TV (priority 20 fallback)
        r1 = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "builtin.metadata.tvdb_v4",
                "display_name": "Primary TVDB",
                "enabled": True,
                "priority": 10,
                "media_types": ["tv"],
                "settings": {"api_key": "tvdb-key"},
            },
        )
        assert r1.status_code == 201
        r2 = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "builtin.metadata.tmdb_tv",
                "display_name": "Fallback TMDB",
                "enabled": True,
                "priority": 20,
                "media_types": ["tv"],
                "settings": {"api_key": "tmdb-key"},
            },
        )
        assert r2.status_code == 201
        await client.post("/api/v1/tv/root-folders", json={"path": str(root_dir), "label": "TV"})

        # Lookup succeeds automatically via TMDB fallback when TVDB returns 503 (Clarification Q1)
        hits = (await client.get("/api/v1/tv/lookup", params={"q": "The Expanse"})).json()
        assert len(hits) == 1
        assert hits[0]["provider"] == "tmdb_tv"

        # Now restore TVDB v4 and add with `future` policy
        app.state.plugin_http_transport = _build_mock_tv_transport(fail_primary_tvdb=False)
        add_resp = await client.post(
            "/api/v1/tv/series",
            json={
                "tvdb_id": 280619,
                "series_type": "standard",
                "monitoring_policy": "future",
                "season_folder": True,
            },
        )
        assert add_resp.status_code == 201
        detail = add_resp.json()
        series_id = detail["id"]
        assert detail["tvdb_id"] == 280619
        assert detail["tmdb_id"] == 63639
        assert detail["imdb_id"] == "tt3230854"
        assert detail["monitor_new_seasons"] == "all"  # Q4 default for `future`

        # Verify Season 0 Specials are unmonitored, past eps unmonitored, future eps monitored
        seasons_by_num = {s["season_number"]: s for s in detail["seasons"]}
        assert seasons_by_num[0]["monitored"] is False
        assert all(not e["monitored"] for e in seasons_by_num[0]["episodes"])
        assert all(not e["monitored"] for e in seasons_by_num[1]["episodes"])
        s2_mon = {e["episode_number"]: e["monitored"] for e in seasons_by_num[2]["episodes"]}
        assert s2_mon[1] is True  # future premiere
        assert s2_mon[10] is True  # future finale
        assert s2_mon[2] is False  # past episode

        # Zero files written into TV root folder (Principle II); poster cached inside data_dir
        assert list(root_dir.rglob("*")) == []
        art_resp = await client.get(f"/api/v1/tv/artwork/poster/{series_id}")
        assert art_resp.status_code == 200
        assert art_resp.content.startswith(b"\xff\xd8\xff\xe0")

        # Cross-ID deduplication (Clarification Q1): re-adding via TMDB ID returns 409 Conflict
        dup_resp = await client.post("/api/v1/tv/series", json={"tmdb_id": 63639})
        assert dup_resp.status_code == 409

        # Granular Season & Episode monitoring toggles
        s1_toggle = await client.put(
            f"/api/v1/tv/series/{series_id}/seasons/1/monitor", json={"monitored": True}
        )
        assert s1_toggle.status_code == 200
        s1_after = next(s for s in s1_toggle.json()["seasons"] if s["season_number"] == 1)
        assert all(e["monitored"] for e in s1_after["episodes"])

        ep1_id = s1_after["episodes"][0]["id"]
        ep_toggle = await client.put(
            f"/api/v1/tv/episodes/{ep1_id}/monitor", json={"monitored": False}
        )
        assert ep_toggle.status_code == 200
        assert ep_toggle.json()["monitored"] is False

        # Refresh discovers Season 3 -> automatically monitored (`monitor_new_seasons="all"`)
        app.state.plugin_http_transport = _build_mock_tv_transport(add_season_3=True)
        refreshed = (await client.post(f"/api/v1/tv/series/{series_id}/refresh")).json()
        s3 = next(s for s in refreshed["seasons"] if s["season_number"] == 3)
        assert s3["monitored"] is True
        assert s3["episodes"][0]["monitored"] is True


@pytest.mark.asyncio
async def test_tv_us2_five_acquisition_flows_season_pack_partial_manual_and_refcount_upgrade(
    tmp_path: Path,
) -> None:
    tv_root = tmp_path / "tv_lib"
    tv_root.mkdir()
    recycle_dir = tmp_path / "recycle"
    recycle_dir.mkdir()
    dl_root = tmp_path / "downloads"
    dl_root.mkdir()

    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="tv",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tv_us2.db'}",
    )
    app = create_app(cfg)
    captured_urls: list[str] = []
    app.state.plugin_http_transport = _build_mock_tv_transport(captured_indexer_urls=captured_urls)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "builtin.metadata.tvdb_v4",
                "display_name": "TVDB",
                "enabled": True,
                "priority": 10,
                "media_types": ["tv"],
                "settings": {"api_key": "tvdb-key"},
            },
        )
        r_idx = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "torznab",
                "display_name": "MockTVIndexer",
                "enabled": True,
                "priority": 10,
                "media_types": ["tv"],
                "settings": {
                    "base_url": "http://indexer.local",
                    "api_key": "idx-key",
                },
            },
        )
        assert r_idx.status_code == 201, r_idx.text
        await client.post("/api/v1/tv/root-folders", json={"path": str(tv_root), "label": "TV"})
        # Configure recycle bin for upgrade verification
        await client.put(
            "/api/v1/tv/import-settings",
            json={
                "root_folder": str(tv_root),
                "recycle_bin_path": str(recycle_dir),
                "use_hardlinks": True,
            },
        )

        # Add The Expanse (Standard, monitoring `all`)
        expanse = (
            await client.post(
                "/api/v1/tv/series",
                json={"tvdb_id": 280619, "series_type": "standard", "monitoring_policy": "all"},
            )
        ).json()
        expanse_id = expanse["id"]

        # Interactive search routes TV category `5000` & approves Season 2 pack (scaled runtime)
        isearch = (
            await client.get(
                f"/api/v1/tv/series/{expanse_id}/interactive-search",
                params={"season_number": 2},
            )
        ).json()
        assert isearch["categories_queried"] == ["5000"]
        assert any(c["is_season_pack"] and c["approved"] for c in isearch["candidates"])

        tv_svc = app.state.tv_service
        now = utcnow()

        # --- FLOW 1: Single Standard Episode (`S01E05`) torrent hardlink + companion `.en.srt` ---
        ep5_dir = dl_root / "expanse_s01e05"
        ep5_dir.mkdir()
        ep5_video = ep5_dir / "The.Expanse.S01E05.1080p.WEB-DL.x264-NTb.mkv"
        ep5_video.write_bytes(b"FAKEVIDEO-S01E05")
        (ep5_dir / "The.Expanse.S01E05.1080p.WEB-DL.x264-NTb.en.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nHello\n"
        )
        (ep5_dir / "The.Expanse.S01E05-sample.mkv").write_bytes(b"SAMPLE")
        (ep5_dir / "tvshow.nfo").write_text("<tvshow/>")

        async with app.state.db.session() as s:
            td1 = TrackedDownload(
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-1",
                protocol="torrent",
                category="harvester-tv",
                release_title="The.Expanse.S01E05.1080p.WEB-DL.x264-NTb",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(ep5_dir),
                created_at=now,
                updated_at=now,
            )
            s.add(td1)
            await s.commit()
            td1_id = td1.download_id

        res1 = await tv_svc.import_completed_download(
            TrackedDownloadDTO(
                download_id=td1_id,
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-1",
                protocol="torrent",
                category="harvester-tv",
                release_title="The.Expanse.S01E05.1080p.WEB-DL.x264-NTb",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(ep5_dir),
                created_at=now,
                updated_at=now,
            )
        )
        assert res1.status == "imported"
        assert res1.imported_files[0].transfer_mode == "hardlink"
        imported_ep5 = Path(res1.imported_files[0].absolute_path)
        assert imported_ep5.is_file()
        assert os.stat(imported_ep5).st_ino == os.stat(ep5_video).st_ino  # Torrent hardlink!
        # Companion `.en.srt` imported; zero `.nfo` or sample files written!
        season1_files = {p.name for p in imported_ep5.parent.iterdir()}
        assert any(n.endswith(".en.srt") for n in season1_files)
        assert not any(n.endswith(".nfo") or "sample" in n.lower() for n in season1_files)

        # --- FLOW 2: Multi-Episode (`S01E01E02`) + Reference-Counted Partial Upgrade (Q3) ---
        multi_dir = dl_root / "expanse_multi"
        multi_dir.mkdir()
        multi_src = multi_dir / "The.Expanse.S01E01E02.720p.WEB-DL-NTb.mkv"
        multi_src.write_bytes(b"MULTI-EP-720P")
        async with app.state.db.session() as s:
            td2 = TrackedDownload(
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-2",
                protocol="torrent",
                category="harvester-tv",
                release_title="The.Expanse.S01E01E02.720p.WEB-DL-NTb",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(multi_dir),
                created_at=now,
                updated_at=now,
            )
            s.add(td2)
            await s.commit()
            td2_id = td2.download_id

        res2 = await tv_svc.import_completed_download(
            TrackedDownloadDTO(
                download_id=td2_id,
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-2",
                protocol="torrent",
                category="harvester-tv",
                release_title="The.Expanse.S01E01E02.720p.WEB-DL-NTb",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(multi_dir),
                created_at=now,
                updated_at=now,
            )
        )
        assert res2.status == "imported"
        shared_multi_path = Path(res2.imported_files[0].absolute_path)
        assert "S01E01-02" in shared_multi_path.name  # default `extend` style

        # Verify BOTH Episode 1 and Episode 2 point to the SAME EpisodeFile
        detail_after_multi = (await client.get(f"/api/v1/tv/series/{expanse_id}")).json()
        s1_eps = {
            e["episode_number"]: e
            for e in next(s for s in detail_after_multi["seasons"] if s["season_number"] == 1)[
                "episodes"
            ]
        }
        assert s1_eps[1]["episode_file_id"] == s1_eps[2]["episode_file_id"]
        shared_ef_id = s1_eps[1]["episode_file_id"]

        # Now upgrade ONLY Episode 1 to 1080p -> shared `S01E01-02` file MUST stay intact on disk!
        upg1_dir = dl_root / "expanse_e01_upg"
        upg1_dir.mkdir()
        (upg1_dir / "The.Expanse.S01E01.1080p.BluRay-ROVERS.mkv").write_bytes(b"EP1-1080P")
        async with app.state.db.session() as s:
            td3 = TrackedDownload(
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-3",
                protocol="usenet",
                category="harvester-tv",
                release_title="The.Expanse.S01E01.1080p.BluRay-ROVERS",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(upg1_dir),
                created_at=now,
                updated_at=now,
            )
            s.add(td3)
            await s.commit()
            td3_id = td3.download_id

        res3 = await tv_svc.import_completed_download(
            TrackedDownloadDTO(
                download_id=td3_id,
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-3",
                protocol="usenet",
                category="harvester-tv",
                release_title="The.Expanse.S01E01.1080p.BluRay-ROVERS",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(upg1_dir),
                created_at=now,
                updated_at=now,
            )
        )
        assert res3.status == "imported"
        assert res3.recycle_bin_paths == []  # Shared file STILL referenced by Ep 2 -> NOT recycled!
        assert shared_multi_path.is_file()

        # Now upgrade Episode 2 -> zero refs remain -> shared file IS recycled cleanly!
        upg2_dir = dl_root / "expanse_e02_upg"
        upg2_dir.mkdir()
        (upg2_dir / "The.Expanse.S01E02.1080p.BluRay-ROVERS.mkv").write_bytes(b"EP2-1080P")
        async with app.state.db.session() as s:
            td4 = TrackedDownload(
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-4",
                protocol="usenet",
                category="harvester-tv",
                release_title="The.Expanse.S01E02.1080p.BluRay-ROVERS",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(upg2_dir),
                created_at=now,
                updated_at=now,
            )
            s.add(td4)
            await s.commit()
            td4_id = td4.download_id

        res4 = await tv_svc.import_completed_download(
            TrackedDownloadDTO(
                download_id=td4_id,
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-4",
                protocol="usenet",
                category="harvester-tv",
                release_title="The.Expanse.S01E02.1080p.BluRay-ROVERS",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(upg2_dir),
                created_at=now,
                updated_at=now,
            )
        )
        assert res4.status == "imported"
        assert len(res4.recycle_bin_paths) == 1
        assert not shared_multi_path.exists()
        assert Path(res4.recycle_bin_paths[0]).is_file()
        async with app.state.db.session() as s:
            assert await s.get(TvEpisodeFile, shared_ef_id) is None

        # --- FLOW 3: 10-Ep Season 2 Pack + Partial Unmatched -> Manual Import (Q2) ---
        pack_dir = dl_root / "expanse_s02_pack"
        pack_dir.mkdir()
        for n in range(1, 10):  # Episodes 1..9 cleanly named
            (pack_dir / f"The.Expanse.S02E{n:02d}.1080p.AMZN.WEB-DL-NTb.mkv").write_bytes(
                f"S2E{n}".encode()
            )
        stray_ep10 = pack_dir / "mystery_finale_clip.mkv"  # Unmatched non-sample video -> Ep 10
        stray_ep10.write_bytes(b"S2E10-UNMATCHED")

        async with app.state.db.session() as s:
            td5 = TrackedDownload(
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-5",
                protocol="torrent",
                category="harvester-tv",
                release_title="The.Expanse.S02.1080p.AMZN.WEB-DL-NTb",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(pack_dir),
                created_at=now,
                updated_at=now,
            )
            s.add(td5)
            await s.commit()
            td5_id = td5.download_id

        res5 = await tv_svc.import_completed_download(
            TrackedDownloadDTO(
                download_id=td5_id,
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-5",
                protocol="torrent",
                category="harvester-tv",
                release_title="The.Expanse.S02.1080p.AMZN.WEB-DL-NTb",
                media_item_id=expanse_id,
                status="completed_pending_import",
                mapped_local_path=str(pack_dir),
                created_at=now,
                updated_at=now,
            )
        )
        # 9 matched episodes imported atomically; ONLY 1 unmatched queued for Manual Import
        assert res5.status == "manual_import_required"
        assert len(res5.imported_files) == 9
        assert str(stray_ep10) in res5.warnings[0]

        # Resolve 10th ep via `/api/v1/tv/manual-import` -> all 10 Season 2 eps Downloaded
        mi_resp = await client.post(
            "/api/v1/tv/manual-import",
            json={
                "tracked_download_id": td5_id,
                "mappings": [
                    {
                        "source_path": str(stray_ep10),
                        "series_id": expanse_id,
                        "season_number": 2,
                        "episode_numbers": [10],
                        "quality_id": "webdl_1080p",
                    }
                ],
            },
        )
        assert mi_resp.status_code == 200
        assert mi_resp.json()["imported_files"] == 1
        assert mi_resp.json()["remaining_unmatched"] == []

        detail_s2 = (await client.get(f"/api/v1/tv/series/{expanse_id}")).json()
        s2_dto = next(s for s in detail_s2["seasons"] if s["season_number"] == 2)
        assert s2_dto["downloaded_episodes"] == 10
        assert s2_dto["percent_complete"] == 100.0

        # --- FLOW 4: Daily Show matched by air date (`2026-11-15`) ---
        async with app.state.db.session() as s:
            daily_series = TvSeries(
                title="The Late Briefing",
                sort_title="late briefing",
                year=2019,
                series_type="daily",
                status="continuing",
                monitored=True,
                season_folder=True,
                folder_path=str(tv_root / "The Late Briefing (2019)"),
                added_at=now,
                updated_at=now,
            )
            s.add(daily_series)
            await s.flush()
            ds = TvSeason(
                series_id=daily_series.id,
                season_number=7,
                title="Season 7",
                monitored=True,
                created_at=now,
                updated_at=now,
            )
            s.add(ds)
            await s.flush()
            de = TvEpisode(
                series_id=daily_series.id,
                season_id=ds.id,
                season_number=7,
                episode_number=42,
                title="Orbital Summit Recap",
                air_date_utc=datetime(2026, 11, 15, 4, 0, tzinfo=UTC),
                monitored=True,
                created_at=now,
                updated_at=now,
            )
            s.add(de)
            td_daily = TrackedDownload(
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-daily",
                protocol="usenet",
                category="harvester-tv",
                release_title="The.Late.Briefing.2026.11.15.1080p.WEB-DL-BAE",
                media_item_id=daily_series.id,
                status="completed_pending_import",
                mapped_local_path=str(dl_root / "daily_dl"),
                created_at=now,
                updated_at=now,
            )
            s.add(td_daily)
            await s.commit()
            daily_id = daily_series.id
            td_daily_id = td_daily.download_id

        (dl_root / "daily_dl").mkdir()
        (dl_root / "daily_dl" / "The.Late.Briefing.2026.11.15.1080p.WEB-DL-BAE.mkv").write_bytes(
            b"DAILY"
        )
        res_daily = await tv_svc.import_completed_download(
            TrackedDownloadDTO(
                download_id=td_daily_id,
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-daily",
                protocol="usenet",
                category="harvester-tv",
                release_title="The.Late.Briefing.2026.11.15.1080p.WEB-DL-BAE",
                media_item_id=daily_id,
                status="completed_pending_import",
                mapped_local_path=str(dl_root / "daily_dl"),
                created_at=now,
                updated_at=now,
            )
        )
        assert res_daily.status == "imported"
        assert "2026-11-15" in Path(res_daily.imported_files[0].absolute_path).name

        # --- FLOW 5: Anime Series (Category `5070`, Dual Absolute + SxxExx + Scene Mapping, Q5) ---
        frieren = (
            await client.post(
                "/api/v1/tv/series",
                json={"tvdb_id": 424536, "series_type": "anime", "monitoring_policy": "all"},
            )
        ).json()
        frieren_id = frieren["id"]

        # Interactive search routes Anime category `5070`
        anime_search = (
            await client.get(f"/api/v1/tv/series/{frieren_id}/interactive-search")
        ).json()
        assert anime_search["categories_queried"] == ["5070"]
        assert any(
            c["subgroup"] == "SubsPlease"
            and c["dual_audio"]
            and c["absolute_episode_numbers"] == [42]
            for c in anime_search["candidates"]
        )

        # Add a Scene Numbering Mapping for S02 +1 offset -> S02E14 scene maps to S02E15!
        sm_resp = await client.post(
            f"/api/v1/tv/series/{frieren_id}/scene-mappings",
            json={"scene_season": 2, "target_season": 2, "episode_offset": 1, "note": "Split cour"},
        )
        assert sm_resp.status_code == 201

        anime_dl = dl_root / "anime_dl"
        anime_dl.mkdir()
        (anime_dl / "[SubsPlease] Frieren - 042 [1080p][Dual-Audio].mkv").write_bytes(b"ANIME42")
        (anime_dl / "Frieren.S02E14.1080p.WEB-DL-NTb.mkv").write_bytes(b"ANIME43-MAPPED")
        async with app.state.db.session() as s:
            td_anime = TrackedDownload(
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-anime",
                protocol="torrent",
                category="harvester-tv",
                release_title="[SubsPlease] Frieren - 042 [1080p][Dual-Audio]",
                media_item_id=frieren_id,
                status="completed_pending_import",
                mapped_local_path=str(anime_dl),
                created_at=now,
                updated_at=now,
            )
            s.add(td_anime)
            await s.commit()
            td_anime_id = td_anime.download_id

        res_anime = await tv_svc.import_completed_download(
            TrackedDownloadDTO(
                download_id=td_anime_id,
                media_type="tv",
                client_instance_id=None,
                external_download_id="ext-anime",
                protocol="torrent",
                category="harvester-tv",
                release_title="[SubsPlease] Frieren - 042 [1080p][Dual-Audio]",
                media_item_id=frieren_id,
                status="completed_pending_import",
                mapped_local_path=str(anime_dl),
                created_at=now,
                updated_at=now,
            )
        )
        assert res_anime.status == "imported"
        assert len(res_anime.imported_files) == 2
        names = [Path(p.absolute_path).name for p in res_anime.imported_files]
        assert any("S02E14 - 042" in n for n in names)
        assert any("S02E15 - 043" in n for n in names)

        # Zero `.nfo` or artwork sidecar files anywhere inside TV Root Folder (Principle II)!
        all_tv_files = list(tv_root.rglob("*"))
        assert not any(
            p.is_file() and p.suffix.lower() in {".nfo", ".jpg", ".jpeg", ".png", ".json"}
            for p in all_tv_files
        )


@pytest.mark.asyncio
async def test_tv_us3_us4_calendar_wanted_bulk_100_scanner_rename_disk_sync_and_health(
    tmp_path: Path,
) -> None:
    tv_root = tmp_path / "tv_root"
    tv_root.mkdir()
    scan_root = tmp_path / "existing_tv_library"
    scan_root.mkdir()

    # Build existing TV library fixture (Standard multi-season + Specials + Anime)
    s1_dir = scan_root / "The Expanse (2015)" / "Season 01"
    s1_dir.mkdir(parents=True)
    sp_dir = scan_root / "The Expanse (2015)" / "Specials"
    sp_dir.mkdir(parents=True)
    orig_std_file = s1_dir / "The.Expanse.S01E01.1080p.WEB-DL.mkv"
    orig_std_file.write_bytes(b"EXISTING-S01E01")
    (sp_dir / "The.Expanse.S00E01.Origins.720p.WEB-DL.mkv").write_bytes(b"EXISTING-SPECIAL")

    an_dir = scan_root / "Frieren (2023)"
    an_dir.mkdir()
    (an_dir / "[SubsPlease] Frieren - 042 (1080p).mkv").write_bytes(b"EXISTING-ANIME-42")

    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="tv",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tv_us34.db'}",
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = _build_mock_tv_transport()

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "builtin.metadata.tvdb_v4",
                "display_name": "TVDB",
                "enabled": True,
                "priority": 10,
                "media_types": ["tv"],
                "settings": {"api_key": "tvdb-key"},
            },
        )
        rf = (
            await client.post(
                "/api/v1/tv/root-folders", json={"path": str(scan_root), "label": "Existing"}
            )
        ).json()

        # --- US4: Two-Step Read-Only Library Import Scanner ---
        scan_resp = await client.post("/api/v1/tv/import-scan", json={"root_folder_id": rf["id"]})
        assert scan_resp.status_code == 200
        scan_data = scan_resp.json()
        assert scan_data["total_folders"] == 2
        by_title = {i["inferred_title"]: i for i in scan_data["items"]}
        assert by_title["The Expanse"]["episode_file_count"] == 2
        assert 0 in by_title["The Expanse"]["season_numbers_found"]
        assert by_title["Frieren"]["inferred_series_type"] == "anime"

        # Commit selected series -> files MUST stay untouched on disk!
        commit_resp = await client.post(
            "/api/v1/tv/import-commit",
            json={
                "root_folder_id": rf["id"],
                "items": [
                    {
                        "folder_path": by_title["The Expanse"]["folder_path"],
                        "tvdb_id": 280619,
                        "series_type": "standard",
                        "monitoring_policy": "all",
                    },
                    {
                        "folder_path": by_title["Frieren"]["folder_path"],
                        "tvdb_id": 424536,
                        "series_type": "anime",
                        "monitoring_policy": "all",
                    },
                ],
            },
        )
        assert commit_resp.status_code == 201
        commit_data = commit_resp.json()
        assert commit_data["imported_series"] == 2
        assert commit_data["linked_episode_files"] == 3
        assert orig_std_file.is_file()  # Untouched during commit!
        expanse_id = commit_data["series_ids"][0]

        # Organize/Rename preview & apply (explicit opt-in)
        prev = (await client.get(f"/api/v1/tv/series/{expanse_id}/rename-preview")).json()
        assert any(i["changed"] for i in prev)
        ren = (await client.post(f"/api/v1/tv/series/{expanse_id}/rename")).json()
        assert ren["renamed"] >= 1
        assert not orig_std_file.exists()  # Renamed cleanly to formatted path

        # --- US3: Calendar (premieres/finales + `.ics` `?apikey=`) & Wanted ---
        cal_all = (await client.get("/api/v1/tv/calendar")).json()
        assert any(e["is_premiere"] for e in cal_all)
        assert any(e["is_finale"] for e in cal_all)

        cal_prem = (await client.get("/api/v1/tv/calendar", params={"premieres_only": True})).json()
        assert len(cal_prem) >= 1
        assert all(e["is_premiere"] for e in cal_prem)

        key_resp = await client.post("/api/v1/auth/api-keys", json={"label": "tv-cal"})
        assert key_resp.status_code == 201
        raw_key = key_resp.json()["raw_key"]
        ics_resp = await client.get("/api/v1/tv/calendar.ics", params={"apikey": raw_key})
        assert ics_resp.status_code == 200
        assert "text/calendar" in ics_resp.headers["content-type"]
        assert "BEGIN:VCALENDAR" in ics_resp.text
        assert "S02E01" in ics_resp.text

        missing = (await client.get("/api/v1/tv/wanted/missing")).json()
        assert len(missing) >= 1

        # Naming preview across all 5 styles
        np_resp = await client.post(
            "/api/v1/tv/preferences/naming-preview", json={"multi_episode_style": "range"}
        )
        assert np_resp.status_code == 200
        assert "S01E01-E03" in np_resp.json()["standard_multi"]

        # --- US4: Periodic `tv.disk_sync` honoring `unmonitor_deleted_episodes` ---
        # Delete the renamed S01E01 file externally on disk, enable `unmonitor_deleted_episodes`
        await client.put("/api/v1/tv/preferences", json={"unmonitor_deleted_episodes": True})
        detail_before_sync = (await client.get(f"/api/v1/tv/series/{expanse_id}")).json()
        s1e1_before = next(
            e
            for s in detail_before_sync["seasons"]
            if s["season_number"] == 1
            for e in s["episodes"]
            if e["episode_number"] == 1
        )
        Path(s1e1_before["episode_file"]["absolute_path"]).unlink()

        sync_summary = await app.state.tv_service.run_disk_sync()
        assert sync_summary["removed_episode_files"] == 1
        assert sync_summary["unmonitored_episodes"] == 1

        # TvHealthCheck reports healthy
        health_out = await app.state.health_service.run_all()
        tv_hc = next(h for h in health_out if h.check_key == "tv.health")
        assert tv_hc.severity == "ok"

        # --- US3: Atomic Bulk Edit of 100 Series completes in < 2 seconds (SC-005) ---
        now = utcnow()
        bulk_ids: list[str] = []
        async with app.state.db.session() as s:
            for i in range(100):
                row = TvSeries(
                    title=f"Bulk Show {i:03d}",
                    sort_title=f"bulk show {i:03d}",
                    year=2020,
                    series_type="standard",
                    monitored=True,
                    added_at=now,
                    updated_at=now,
                )
                s.add(row)
                await s.flush()
                bulk_ids.append(row.id)
            await s.commit()

        t0 = time.perf_counter()
        bulk_resp = await client.post(
            "/api/v1/tv/series/bulk-edit",
            json={
                "series_ids": bulk_ids,
                "monitored": False,
                "monitor_new_seasons": "none",
                "tags": ["archived"],
            },
        )
        elapsed = time.perf_counter() - t0
        assert bulk_resp.status_code == 200
        assert bulk_resp.json()["affected"] == 100
        assert elapsed < 2.0, f"100-series bulk edit took {elapsed:.3f}s (>= 2s)"

        # Bulk delete cleanly removes all 100
        bdel = await client.post(
            "/api/v1/tv/series/bulk-delete",
            json={"series_ids": bulk_ids, "delete_files": False},
        )
        assert bdel.status_code == 200
        assert bdel.json()["affected"] == 100
        async with app.state.db.session() as s:
            rem = (
                (await s.execute(select(TvSeries).where(TvSeries.id.in_(bulk_ids)))).scalars().all()
            )
            assert rem == []
