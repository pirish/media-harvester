"""End-to-end integration test for Feature 006 Movies vertical slice (SC-002, SC-003, RBAC)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from tests.conftest import make_config

from media_harvester.core.app import create_app
from media_harvester.media.movies.schemas import VideoMediaInfo


def _path_exists(path: str | Path) -> bool:
    return Path(path).exists()

TORZNAB_CAPS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<caps>
  <searching>
    <search available="yes" supportedParams="q"/>
    <movie-search available="yes" supportedParams="q,imdbid,tmdbid"/>
  </searching>
  <categories><category id="2000" name="Movies"/></categories>
</caps>"""

TORZNAB_SEARCH_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed">
  <channel>
    <item>
      <title>The.Matrix.1999.1080p.WEB-DL.x264-GRP</title>
      <guid>guid-matrix-webdl-1080</guid>
      <link>magnet:?xt=urn:btih:1111111111111111111111111111111111111111&amp;dn=The.Matrix.1999.1080p.WEB-DL.x264-GRP</link>
      <size>4294967296</size>
      <pubDate>Mon, 01 Jun 2026 10:00:00 +0000</pubDate>
      <torznab:attr name="seeders" value="42"/>
      <torznab:attr name="peers" value="50"/>
      <torznab:attr name="infohash" value="1111111111111111111111111111111111111111"/>
    </item>
    <item>
      <title>The.Matrix.1999.720p.WEB-DL.x264-FALLBACK</title>
      <guid>guid-matrix-webdl-720</guid>
      <link>magnet:?xt=urn:btih:2222222222222222222222222222222222222222&amp;dn=The.Matrix.1999.720p.WEB-DL.x264-FALLBACK</link>
      <size>2147483648</size>
      <pubDate>Mon, 01 Jun 2026 09:00:00 +0000</pubDate>
      <torznab:attr name="seeders" value="25"/>
      <torznab:attr name="peers" value="30"/>
      <torznab:attr name="infohash" value="2222222222222222222222222222222222222222"/>
    </item>
  </channel>
</rss>"""

NEWZNAB_UPGRADE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/">
  <channel>
    <item>
      <title>The.Matrix.1999.1080p.BluRay.x264-UPGRADE</title>
      <guid>guid-matrix-bluray-1080</guid>
      <link>http://nzb.local/get/matrix-bluray.nzb</link>
      <size>9663676416</size>
      <pubDate>Mon, 01 Jun 2026 12:00:00 +0000</pubDate>
      <newznab:attr name="grabs" value="120"/>
    </item>
  </channel>
</rss>"""

MINIMAL_NZB = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<nzb xmlns="http://www.newzbin.com/DTD/2003/nzb">'
    b'<file poster="test@example.com" date="1700000000" '
    b'subject="The.Matrix.1999.1080p.BluRay.x264-UPGRADE.mkv">'
    b"<groups><group>alt.binaries.movies</group></groups>"
    b'<segments><segment bytes="8192" number="1">seg1@example.com</segment></segments>'
    b"</file></nzb>"
)


@pytest.mark.integration
async def test_movies_full_vertical_slice_torrent_usenet_upgrade_and_fallback(
    tmp_path: Path,
) -> None:
    """SC-002: Add -> Auto Search -> qBittorrent Hardlink + Sub + MediaInfo -> SABnzbd Upgrade."""
    movies_root = tmp_path / "library" / "movies"
    movies_root.mkdir(parents=True)
    recycle_bin = tmp_path / "recycle"
    recycle_bin.mkdir()

    # Stage completed Torrent download with companion .en.srt + sample clip
    torrent_dl = tmp_path / "dl_torrent" / "The.Matrix.1999.1080p.WEB-DL.x264-GRP"
    torrent_dl.mkdir(parents=True)
    torrent_vid = torrent_dl / "The.Matrix.1999.1080p.WEB-DL.x264-GRP.mkv"
    torrent_vid.write_bytes(b"M" * 4096)
    torrent_sub = torrent_dl / "The.Matrix.1999.1080p.WEB-DL.x264-GRP.en.srt"
    torrent_sub.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nWelcome to the real world.\n", encoding="utf-8"
    )
    (torrent_dl / "The.Matrix.1999-sample.mkv").write_bytes(b"S" * 512)

    # Stage completed Usenet upgrade download
    usenet_dl = tmp_path / "dl_usenet" / "The.Matrix.1999.1080p.BluRay.x264-UPGRADE"
    usenet_dl.mkdir(parents=True)
    usenet_vid = usenet_dl / "The.Matrix.1999.1080p.BluRay.x264-UPGRADE.mkv"
    usenet_vid.write_bytes(b"B" * 8192)

    state: dict[str, Any] = {
        "qbt_items": [],
        "sab_history": [],
        "nzb_enabled": False,
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host or ""
        path = request.url.path
        if "themoviedb.org" in host or "tmdb.org" in host:
            if path.endswith("/configuration"):
                return httpx.Response(200, json={"images": {}})
            if path.endswith("/search/movie"):
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "id": 603,
                                "title": "The Matrix",
                                "original_title": "The Matrix",
                                "release_date": "1999-03-30",
                                "overview": "Welcome to the Matrix.",
                                "poster_path": "/matrix.jpg",
                            }
                        ]
                    },
                )
            if path.endswith("/movie/603"):
                return httpx.Response(
                    200,
                    json={
                        "id": 603,
                        "imdb_id": "tt0133093",
                        "title": "The Matrix",
                        "original_title": "The Matrix",
                        "release_date": "1999-03-30",
                        "runtime": 136,
                        "status": "Released",
                        "overview": "Welcome to the Matrix.",
                        "genres": [{"name": "Sci-Fi"}],
                        "poster_path": "/matrix.jpg",
                        "release_dates": {
                            "results": [
                                {
                                    "iso_3166_1": "US",
                                    "release_dates": [
                                        {
                                            "certification": "R",
                                            "type": 3,
                                            "release_date": "1999-03-31T00:00:00Z",
                                        },
                                        {
                                            "certification": "R",
                                            "type": 5,
                                            "release_date": "1999-09-21T00:00:00Z",
                                        },
                                    ],
                                }
                            ]
                        },
                    },
                )
            if path.endswith("/movie/999001"):
                return httpx.Response(
                    200,
                    json={
                        "id": 999001,
                        "title": "Future Cinema Only",
                        "original_title": "Future Cinema Only",
                        "release_date": "2099-05-01",
                        "runtime": 120,
                        "status": "Planned",
                        "release_dates": {
                            "results": [
                                {
                                    "iso_3166_1": "US",
                                    "release_dates": [
                                        {
                                            "certification": "PG-13",
                                            "type": 3,
                                            "release_date": "2099-05-01T00:00:00Z",
                                        },
                                    ],
                                }
                            ]
                        },
                    },
                )
            if path.endswith("/matrix.jpg"):
                return httpx.Response(200, content=b"\xff\xd8\xff\xe0MOCKJPEG")
            return httpx.Response(404)

        if "torznab.local" in host:
            if request.url.params.get("t") == "caps":
                return httpx.Response(200, text=TORZNAB_CAPS_XML)
            return httpx.Response(200, text=TORZNAB_SEARCH_XML)

        if "nzb.local" in host:
            if path.endswith(".nzb"):
                return httpx.Response(200, content=MINIMAL_NZB)
            if request.url.params.get("t") == "caps":
                return httpx.Response(200, text=TORZNAB_CAPS_XML)
            if state["nzb_enabled"]:
                return httpx.Response(200, text=NEWZNAB_UPGRADE_XML)
            return httpx.Response(200, text='<rss version="2.0"><channel></channel></rss>')

        if "qbt.local" in host:
            if path.endswith("/auth/login"):
                return httpx.Response(200, text="Ok.")
            if path.endswith("/torrents/add"):
                return httpx.Response(200, text="Ok.")
            if path.endswith("/torrents/info"):
                return httpx.Response(200, json=state["qbt_items"])
            if path.endswith("/torrents/categories"):
                return httpx.Response(200, json={"harvester-movies": {}})
            return httpx.Response(200, text="Ok.")

        if "sab.local" in host:
            mode = request.url.params.get("mode")
            if mode == "version":
                return httpx.Response(200, json={"version": "4.3.0"})
            if mode == "addfile" or mode == "addurl":
                return httpx.Response(200, json={"status": True, "nzo_ids": ["SABnzbd_nzo_up1"]})
            if mode == "queue":
                return httpx.Response(200, json={"queue": {"slots": []}})
            if mode == "history":
                return httpx.Response(200, json={"history": {"slots": state["sab_history"]}})
            return httpx.Response(200, json={"status": True})

        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        auth_mode="none",
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = transport

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        # Inject deterministic read-only video prober for synthetic video files
        app.state.movies_service.prober._probe_fn = lambda _p: VideoMediaInfo(
            probe_status="ok",
            resolution="1080p",
            width=1920,
            height=1080,
            video_codec="x264",
            video_dynamic_range="SDR",
            audio_codec="DTS-HD MA",
            audio_channels="5.1",
            audio_languages=["eng"],
            runtime_seconds=8160.0,
            container="matroska",
        )

        # 1. Configure TMDB plugin, Root Folder, Recycle Bin, Torznab/Newznab & qBittorrent/SABnzbd
        tmdb_inst = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "core.metadata.tmdb",
                "display_name": "TMDB",
                "enabled": True,
                "media_types": ["movies"],
                "settings": {"api_key": "tmdb-secret-key"},
            },
        )
        assert tmdb_inst.status_code == 201

        rf = await client.post(
            "/api/v1/movies/root-folders",
            json={"path": str(movies_root), "label": "Primary Movies", "is_default": True},
        )
        assert rf.status_code == 201
        root_folder_id = rf.json()["root_folder_id"]

        imp_upd = await client.put(
            "/api/v1/movies/import-settings",
            json={
                "root_folder": str(movies_root),
                "use_hardlinks": True,
                "min_free_space_mb": 1,
                "recycle_bin_path": str(recycle_bin),
                "recycle_bin_cleanup_days": 0,
                "allowed_extensions": [".mkv", ".mp4"],
                "ignore_samples": True,
            },
        )
        assert imp_upd.status_code == 200

        for payload in (
            {
                "plugin_id": "torznab",
                "display_name": "Torznab Movies",
                "enabled": True,
                "media_types": ["movies"],
                "settings": {
                    "base_url": "http://torznab.local",
                    "api_key": "tz-key",
                    "categories_movies": ["2000"],
                },
            },
            {
                "plugin_id": "newznab",
                "display_name": "Newznab Movies",
                "enabled": True,
                "media_types": ["movies"],
                "settings": {
                    "base_url": "http://nzb.local",
                    "api_key": "nz-key",
                    "categories_movies": ["2000"],
                },
            },
            {
                "plugin_id": "qbittorrent",
                "display_name": "qBittorrent",
                "enabled": True,
                "media_types": ["movies"],
                "settings": {
                    "base_url": "http://qbt.local:8080",
                    "username": "admin",
                    "password": "secret",
                },
            },
            {
                "plugin_id": "sabnzbd",
                "display_name": "SABnzbd",
                "enabled": True,
                "media_types": ["movies"],
                "settings": {
                    "base_url": "http://sab.local:8085",
                    "api_key": "sab-key",
                },
            },
        ):
            r = await client.post("/api/v1/plugins/instances", json=payload)
            assert r.status_code == 201, r.text

        # 2. Lookup & Add Movie + Verify cached cover art & zero files written to library root
        lookup = await client.get("/api/v1/movies/lookup?q=The+Matrix")
        assert lookup.status_code == 200
        assert lookup.json()[0]["tmdb_id"] == 603
        assert lookup.json()[0]["in_library"] is False

        added = await client.post(
            "/api/v1/movies/library",
            json={
                "tmdb_id": 603,
                "root_folder_id": root_folder_id,
                "minimum_availability": "released",
                "monitored": True,
            },
        )
        assert added.status_code == 201, added.text
        movie_id = added.json()["movie_id"]
        assert added.json()["status"] == "missing"
        assert added.json()["poster_url"] == "/api/v1/movies/media-cover/movies/603/poster"
        # Zero files written into library root folder upon add (Principle II)
        assert list(movies_root.rglob("*")) == []
        cover_r = await client.get("/api/v1/movies/media-cover/movies/603/poster")
        assert cover_r.status_code == 200
        assert cover_r.content.startswith(b"\xff\xd8")

        # 3. Verify unreleased future movie is skipped by availability gate
        future_add = await client.post(
            "/api/v1/movies/library",
            json={
                "tmdb_id": 999001,
                "root_folder_id": root_folder_id,
                "minimum_availability": "released",
            },
        )
        assert future_add.status_code == 201
        skip_search = await client.post(
            f"/api/v1/movies/library/{future_add.json()['movie_id']}/search/auto"
        )
        assert skip_search.status_code == 200
        assert skip_search.json()["status"] == "skipped_unavailable"

        # 4. Interactive Search returns Decision-Engine-evaluated candidates
        inter = await client.post(f"/api/v1/movies/library/{movie_id}/search/interactive")
        assert inter.status_code == 200
        assert inter.json()["total_results"] == 2
        assert inter.json()["results"][0]["decision"]["approved"] is True

        # 5. Automatic Search grabs best Torrent (1080p WEB-DL) to qBittorrent
        auto_r = await client.post(f"/api/v1/movies/library/{movie_id}/search/auto")
        assert auto_r.status_code == 200
        assert auto_r.json()["status"] == "grabbed"
        assert "1080p.WEB-DL" in auto_r.json()["grabbed_title"]

        # 6. Simulate qBittorrent completion -> Queue Sync -> Hardlink Import + Subtitle + MediaInfo
        state["qbt_items"] = [
            {
                "hash": "1111111111111111111111111111111111111111",
                "name": "The.Matrix.1999.1080p.WEB-DL.x264-GRP",
                "state": "uploading",
                "progress": 1.0,
                "category": "harvester-movies",
                "content_path": str(torrent_dl),
                "size": 4096,
            }
        ]
        await app.state.download_service.sync_queue("movies", force=True, transport=transport)

        detail1 = (await client.get(f"/api/v1/movies/library/{movie_id}")).json()
        assert detail1["status"] == "downloaded"
        assert detail1["has_file"] is True
        mf1 = detail1["movie_file"]
        assert mf1 is not None
        assert mf1["quality_id"] == "webdl_1080p"
        assert mf1["media_info"]["video_codec"] == "x264"
        assert mf1["media_info"]["audio_codec"] == "DTS-HD MA"
        assert len(mf1["subtitle_paths"]) == 1 and mf1["subtitle_paths"][0].endswith(".en.srt")

        # Hardlink parity (same inode) & zero .nfo/sidecar files in movies_root (Principle II & VI)
        imported_path = Path(mf1["absolute_path"])
        assert _path_exists(imported_path)
        assert os.stat(imported_path).st_ino == os.stat(torrent_vid).st_ino
        assert not list(movies_root.rglob("*.nfo"))
        assert not list(movies_root.rglob("*.jpg"))

        # 7. Upgrade via SABnzbd (Bluray-1080p > WEBDL-1080p) -> Atomic Move + Recycle Bin
        state["nzb_enabled"] = True
        app.state.indexer_service.search_cache.clear()
        upgrade_r = await client.post(f"/api/v1/movies/library/{movie_id}/search/auto")
        assert upgrade_r.status_code == 200
        assert upgrade_r.json()["status"] == "grabbed"
        assert "BluRay" in upgrade_r.json()["grabbed_title"]

        state["sab_history"] = [
            {
                "nzo_id": "SABnzbd_nzo_up1",
                "name": "The.Matrix.1999.1080p.BluRay.x264-UPGRADE",
                "status": "Completed",
                "category": "harvester-movies",
                "storage": str(usenet_dl),
                "bytes": 8192,
            }
        ]
        await app.state.download_service.sync_queue("movies", force=True, transport=transport)

        detail2 = (await client.get(f"/api/v1/movies/library/{movie_id}")).json()
        assert detail2["status"] == "upgraded"
        assert detail2["movie_file"]["quality_id"] == "bluray_1080p"
        assert list(recycle_bin.rglob("*.mkv"))  # Old file preserved in recycle bin
        assert not usenet_vid.exists()  # Usenet atomic move removed source

        # Verify immutable history has grabbed, imported, and upgraded events
        hist = (await client.get("/api/v1/movies/history")).json()
        ev_types = {e["event_type"] for e in hist}
        assert {"grabbed", "imported", "upgraded"}.issubset(ev_types)


@pytest.mark.integration
async def test_movies_rbac_admin_curator_readonly(tmp_path: Path) -> None:
    """Verify RBAC boundaries: readonly, curator, and admin-only root folders & preferences."""
    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        auth_mode="forms",
        auth_rbac_enabled=True,
        admin_username="admin",
        admin_password="admin-password-123",
    )
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as admin_c,
    ):
        login_r = await admin_c.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "admin-password-123"},
        )
        assert login_r.status_code == 200

        cur_u = await admin_c.post(
            "/api/v1/auth/users",
            json={
                "username": "movie_curator",
                "password": "curator-password-123",
                "role": "curator",
                "allowed_media_types": ["movies"],
            },
        )
        assert cur_u.status_code == 201
        ro_u = await admin_c.post(
            "/api/v1/auth/users",
            json={
                "username": "movie_viewer",
                "password": "viewer-password-123",
                "role": "readonly",
                "allowed_media_types": ["movies"],
            },
        )
        assert ro_u.status_code == 201

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cur_c:
            await cur_c.post(
                "/api/v1/auth/login",
                json={"username": "movie_curator", "password": "curator-password-123"},
            )
            assert (await cur_c.get("/api/v1/movies/root-folders")).status_code == 200
            # Admin-only root folder creation & preferences update MUST return 403 for curator
            assert (
                await cur_c.post("/api/v1/movies/root-folders", json={"path": str(tmp_path / "rf")})
            ).status_code == 403
            assert (
                await cur_c.put(
                    "/api/v1/movies/settings/preferences", json={"release_delay_days": 60}
                )
            ).status_code == 403

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ro_c:
            await ro_c.post(
                "/api/v1/auth/login",
                json={"username": "movie_viewer", "password": "viewer-password-123"},
            )
            assert (await ro_c.get("/api/v1/movies/library")).status_code == 200
            assert (await ro_c.get("/api/v1/movies/calendar")).status_code == 200
            assert (
                await ro_c.post("/api/v1/movies/library", json={"tmdb_id": 603})
            ).status_code == 403


@pytest.mark.postgres
@pytest.mark.integration
async def test_movies_postgres_branch_migration(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not set")
    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        database_url=pg_url,
        db_schema="mh_test_movies_006",
        auth_mode="none",
    )
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/api/v1/movies/library")).status_code == 200
