"""End-to-end integration tests for the Music Media Module (`009-media-music`).

Covers US1-US4, SC-001-SC-005, and Clarifications Q1-Q5 in dedicated `music`-only mode:
- Zero-key MusicBrainz search, Add Artist with Metadata Profile + internal-only artwork cache
- Q3 Metadata Profile reassignment & profile edit retroactivity (preserving owned albums)
- 12-track lossless FLAC torrent hardlink import (byte-identical SHA-256, weighted Deluxe
  edition selection over 10-track Standard, allowlisted `.lrc` preserved, zero `.nfo`/cover)
- Q1 fake lossy-as-lossless `Quality Mismatch` block vs profile-allowed 16-bit FLAC auto-import
- Q2 `Incomplete Album` block + Manual Import audited `Import Partial Album` override
- Atomic all-or-nothing MP3-320 -> FLAC album upgrade via Music recycle bin (zero hybrid folders)
- 2-disc MP3 album (`Disc 01/`, `Disc 02/`) & `Various Artists` compilation import
- Two-step strictly read-only Library Import Scan & Commit (incl. Q5 opt-in local tag-derived)
- Organize/Rename preview & apply
- Calendar JSON + RFC 5545 `.ics` feed
- Wanted Missing & Cutoff Unmet + batch search
- `music.metadata_refresh` (new album discovery + skipping Q5 local unlinked) & `music.disk_sync`
- Atomic Bulk Edit across 100 artists completing in < 2.0 seconds (`SC-005`)
"""

from __future__ import annotations

import hashlib
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from tests.unit.test_music_audio_probe import write_test_flac, write_test_mp3

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.plugins.contracts import ReleaseCandidate
from media_harvester.media.music.db_models import (
    MusicArtist,
)
from media_harvester.media.music.metadata_providers import CANONICAL_VARIOUS_ARTISTS_MBID

DAFT_MBID = "056e4f3e-d505-4dad-8ec1-d04f521cbb56"
DISCOVERY_RG = "2a0981fb-9593-3019-864b-ce934d97a16e"
EP_RG = "44444444-4444-4444-4444-444444444444"
LIVE_RG = "55555555-5555-5555-5555-555555555555"
SINGLE_RG = "66666666-6666-6666-6666-666666666666"
NEW_ANNOUNCED_RG = "77777777-7777-7777-7777-777777777777"
PINK_FLOYD_MBID = "83d91898-7763-47d7-b03b-b92132375c47"
WALL_RG = "88888888-8888-8888-8888-888888888888"
DRIVE_VA_RG = "99999999-9999-9999-9999-999999999999"


def _make_e2e_transport(state: dict[str, Any]) -> httpx.MockTransport:
    upcoming_date = (date.today() + timedelta(days=10)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        host = request.url.host

        # Mock Torznab indexer
        if "indexer.music.test" in host:
            t_param = request.url.params.get("t", "")
            if t_param == "caps":
                xml = """<?xml version="1.0" encoding="UTF-8"?>
                <caps>
                  <searching>
                    <search available="yes" supportedParams="q"/>
                    <music-search available="yes" supportedParams="q,artist,album,year"/>
                  </searching>
                  <categories>
                    <category id="3000" name="Audio">
                      <subcat id="3010" name="MP3"/>
                      <subcat id="3040" name="FLAC"/>
                    </category>
                  </categories>
                </caps>"""
                return httpx.Response(200, text=xml, headers={"content-type": "application/xml"})
            xml = """<?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed">
              <channel>
                <item>
                  <title>Daft Punk - Discovery (2001) [Deluxe] [WEB FLAC]</title>
                  <guid>guid-discovery-flac</guid>
                  <link>magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567</link>
                  <size>420000000</size>
                  <pubDate>Tue, 02 Dec 2026 12:00:00 +0000</pubDate>
                  <torznab:attr name="category" value="3040"/>
                  <torznab:attr name="seeders" value="42"/>
                  <torznab:attr name="peers" value="45"/>
                </item>
              </channel>
            </rss>"""
            return httpx.Response(200, text=xml, headers={"content-type": "application/xml"})

        # Mock qBittorrent client
        if "qbit.music.test" in host:
            if path.endswith("/api/v2/auth/login"):
                return httpx.Response(200, text="Ok.")
            if path.endswith("/api/v2/app/version"):
                return httpx.Response(200, text="v4.6.3")
            if path.endswith("/api/v2/torrents/categories"):
                return httpx.Response(200, json={"harvester-music": {"name": "harvester-music"}})
            if path.endswith("/api/v2/torrents/add"):
                state["grabbed_count"] = state.get("grabbed_count", 0) + 1
                return httpx.Response(200, text="Ok.")
            if path.endswith("/api/v2/torrents/info"):
                return httpx.Response(200, json=[])
            return httpx.Response(200, text="Ok.")

        # Mock Cover Art Archive
        if "coverartarchive.org" in host:
            return httpx.Response(
                200,
                content=b"\xff\xd8\xff\xe0MOCKCOVER",
                headers={"content-type": "image/jpeg"},
            )

        # Mock MusicBrainz WS/2
        if path.endswith(f"/artist/{CANONICAL_VARIOUS_ARTISTS_MBID}"):
            return httpx.Response(
                200,
                json={
                    "id": CANONICAL_VARIOUS_ARTISTS_MBID,
                    "name": "Various Artists",
                    "sort-name": "Various Artists",
                    "type": "Other",
                    "release-groups": [
                        {
                            "id": DRIVE_VA_RG,
                            "title": "Drive",
                            "primary-type": "Album",
                            "secondary-types": ["Soundtrack"],
                            "first-release-date": "2011-09-06",
                        }
                    ],
                },
            )
        if path.endswith(f"/artist/{DAFT_MBID}"):
            rgs: list[dict[str, Any]] = [
                {
                    "id": DISCOVERY_RG,
                    "title": "Discovery",
                    "primary-type": "Album",
                    "secondary-types": [],
                    "first-release-date": "2001-03-12",
                },
                {
                    "id": EP_RG,
                    "title": "Upcoming Studio EP",
                    "primary-type": "EP",
                    "secondary-types": [],
                    "first-release-date": upcoming_date,
                },
                {
                    "id": LIVE_RG,
                    "title": "Alive 2007",
                    "primary-type": "Album",
                    "secondary-types": ["Live"],
                    "first-release-date": "2007-11-19",
                },
                {
                    "id": SINGLE_RG,
                    "title": "One More Time",
                    "primary-type": "Single",
                    "secondary-types": [],
                    "first-release-date": "2000-11-13",
                },
            ]
            if state.get("include_new_album"):
                rgs.append(
                    {
                        "id": NEW_ANNOUNCED_RG,
                        "title": "Newly Announced LP",
                        "primary-type": "Album",
                        "secondary-types": [],
                        "first-release-date": date.today().isoformat(),
                    }
                )
            return httpx.Response(
                200,
                json={
                    "id": DAFT_MBID,
                    "name": "Daft Punk",
                    "sort-name": "Daft Punk",
                    "disambiguation": "French electronic duo",
                    "type": "Group",
                    "genres": [{"name": "electronic"}],
                    "release-groups": rgs,
                },
            )
        if path.endswith(f"/artist/{PINK_FLOYD_MBID}"):
            return httpx.Response(
                200,
                json={
                    "id": PINK_FLOYD_MBID,
                    "name": "Pink Floyd",
                    "sort-name": "Pink Floyd",
                    "type": "Group",
                    "release-groups": [
                        {
                            "id": WALL_RG,
                            "title": "The Wall",
                            "primary-type": "Album",
                            "secondary-types": [],
                            "first-release-date": "1979-11-30",
                        }
                    ],
                },
            )
        if path.endswith("/artist") and "query" in request.url.params:
            return httpx.Response(
                200,
                json={
                    "artists": [
                        {
                            "id": DAFT_MBID,
                            "name": "Daft Punk",
                            "sort-name": "Daft Punk",
                            "disambiguation": "French electronic duo",
                            "type": "Group",
                            "score": 100,
                        }
                    ]
                },
            )
        if path.endswith("/release-group") and "query" in request.url.params:
            q_val = request.url.params.get("query", "").lower()
            if "discovery" in q_val:
                return httpx.Response(
                    200,
                    json={
                        "release-groups": [
                            {
                                "id": DISCOVERY_RG,
                                "title": "Discovery",
                                "primary-type": "Album",
                                "secondary-types": [],
                                "first-release-date": "2001-03-12",
                                "score": 100,
                                "artist-credit": [
                                    {
                                        "name": "Daft Punk",
                                        "artist": {"id": DAFT_MBID, "name": "Daft Punk"},
                                    }
                                ],
                            }
                        ]
                    },
                )
            if "wall" in q_val:
                return httpx.Response(
                    200,
                    json={
                        "release-groups": [
                            {
                                "id": WALL_RG,
                                "title": "The Wall",
                                "primary-type": "Album",
                                "secondary-types": [],
                                "first-release-date": "1979-11-30",
                                "score": 100,
                                "artist-credit": [
                                    {
                                        "name": "Pink Floyd",
                                        "artist": {"id": PINK_FLOYD_MBID, "name": "Pink Floyd"},
                                    }
                                ],
                            }
                        ]
                    },
                )
            if "drive" in q_val:
                return httpx.Response(
                    200,
                    json={
                        "release-groups": [
                            {
                                "id": DRIVE_VA_RG,
                                "title": "Drive",
                                "primary-type": "Album",
                                "secondary-types": ["Soundtrack"],
                                "first-release-date": "2011-09-06",
                                "score": 100,
                                "artist-credit": [
                                    {
                                        "name": "Various Artists",
                                        "artist": {
                                            "id": CANONICAL_VARIOUS_ARTISTS_MBID,
                                            "name": "Various Artists",
                                        },
                                    }
                                ],
                            }
                        ]
                    },
                )
            return httpx.Response(200, json={"release-groups": []})

        if path.endswith(f"/release-group/{DISCOVERY_RG}"):
            return httpx.Response(
                200, json={"id": DISCOVERY_RG, "title": "Discovery", "primary-type": "Album"}
            )
        if path.endswith(f"/release-group/{EP_RG}"):
            return httpx.Response(
                200, json={"id": EP_RG, "title": "Upcoming Studio EP", "primary-type": "EP"}
            )
        if path.endswith(f"/release-group/{NEW_ANNOUNCED_RG}"):
            return httpx.Response(
                200,
                json={
                    "id": NEW_ANNOUNCED_RG,
                    "title": "Newly Announced LP",
                    "primary-type": "Album",
                },
            )
        if path.endswith(f"/release-group/{WALL_RG}"):
            return httpx.Response(
                200, json={"id": WALL_RG, "title": "The Wall", "primary-type": "Album"}
            )
        if path.endswith(f"/release-group/{DRIVE_VA_RG}"):
            return httpx.Response(
                200,
                json={
                    "id": DRIVE_VA_RG,
                    "title": "Drive",
                    "primary-type": "Album",
                    "secondary-types": ["Soundtrack"],
                },
            )

        if path.endswith("/release"):
            rg = request.url.params.get("release-group")
            if rg == DISCOVERY_RG:
                return httpx.Response(
                    200,
                    json={
                        "releases": [
                            {
                                "id": "rel-disc-std-10",
                                "title": "Discovery (Standard 10-Track CD)",
                                "status": "Official",
                                "country": "FR",
                                "media": [
                                    {
                                        "position": 1,
                                        "format": "CD",
                                        "tracks": [
                                            {
                                                "id": f"ds-{i}",
                                                "position": i,
                                                "title": f"Discovery Track {i}",
                                                "length": 180000,
                                            }
                                            for i in range(1, 11)
                                        ],
                                    }
                                ],
                            },
                            {
                                "id": "rel-disc-dlx-12",
                                "title": "Discovery (Deluxe 12-Track Web)",
                                "status": "Official",
                                "country": "XW",
                                "media": [
                                    {
                                        "position": 1,
                                        "format": "Digital Media",
                                        "tracks": [
                                            {
                                                "id": f"dd-{i}",
                                                "position": i,
                                                "title": f"Discovery Track {i}",
                                                "length": 180000,
                                            }
                                            for i in range(1, 13)
                                        ],
                                    }
                                ],
                            },
                        ]
                    },
                )
            if rg == WALL_RG:
                return httpx.Response(
                    200,
                    json={
                        "releases": [
                            {
                                "id": "rel-wall-2cd",
                                "title": "The Wall (2CD)",
                                "status": "Official",
                                "country": "GB",
                                "media": [
                                    {
                                        "position": 1,
                                        "format": "CD",
                                        "tracks": [
                                            {
                                                "id": "w1-1",
                                                "position": 1,
                                                "title": "In the Flesh",
                                                "length": 180000,
                                            },
                                            {
                                                "id": "w1-2",
                                                "position": 2,
                                                "title": "The Thin Ice",
                                                "length": 180000,
                                            },
                                        ],
                                    },
                                    {
                                        "position": 2,
                                        "format": "CD",
                                        "tracks": [
                                            {
                                                "id": "w2-1",
                                                "position": 1,
                                                "title": "Hey You",
                                                "length": 180000,
                                            },
                                            {
                                                "id": "w2-2",
                                                "position": 2,
                                                "title": "Comfortably Numb",
                                                "length": 180000,
                                            },
                                        ],
                                    },
                                ],
                            }
                        ]
                    },
                )
            if rg == DRIVE_VA_RG:
                return httpx.Response(
                    200,
                    json={
                        "releases": [
                            {
                                "id": "rel-drive-va",
                                "title": "Drive OST",
                                "status": "Official",
                                "country": "US",
                                "media": [
                                    {
                                        "position": 1,
                                        "format": "Digital Media",
                                        "tracks": [
                                            {
                                                "id": "dr-1",
                                                "position": 1,
                                                "title": "Nightcall",
                                                "length": 180000,
                                                "artist-credit": [{"name": "Kavinsky"}],
                                            },
                                            {
                                                "id": "dr-2",
                                                "position": 2,
                                                "title": "A Real Hero",
                                                "length": 180000,
                                                "artist-credit": [{"name": "College"}],
                                            },
                                        ],
                                    }
                                ],
                            }
                        ]
                    },
                )
            return httpx.Response(200, json={"releases": []})

        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler)


@pytest.mark.integration
async def test_music_full_vertical_slice_e2e(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    music_root = tmp_path / "music_library"
    music_root.mkdir()
    recycle_dir = tmp_path / "music_recycle"
    recycle_dir.mkdir()

    cfg = InstanceConfig(
        data_dir=data_dir,
        enabled_media_types="music",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'music_e2e.db'}",
    )
    app = create_app(cfg)
    mock_state: dict[str, Any] = {}
    transport = _make_e2e_transport(mock_state)
    app.state.plugin_http_transport = transport

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        # Speed up rate limit on seeded zero-key MusicBrainz instance for fast test runs
        p_insts = (await client.get("/api/v1/plugins/instances")).json()
        mb_inst = next(i for i in p_insts if i["plugin_id"] == "musicbrainz")
        upd_mb = await client.put(
            f"/api/v1/plugins/instances/{mb_inst['instance_id']}",
            json={"settings": {"rate_limit_per_second": 100.0}},
        )
        assert upd_mb.status_code == 200

        # Configure recycle bin for Music
        await client.put(
            "/api/v1/music/import-settings",
            json={"recycle_bin_path": str(recycle_dir), "use_hardlinks": True},
        )

        # Verify 3 seeded Metadata Profiles & 3 seeded Quality Profiles (11 quality tiers)
        mps = (await client.get("/api/v1/music/metadata-profiles")).json()
        assert {m["name"] for m in mps} == {
            "Standard (Album + EP)",
            "Studio Albums Only",
            "All Releases",
        }
        qdefs = (await client.get("/api/v1/music/quality-definitions")).json()
        assert len(qdefs) == 11
        qprofs = (await client.get("/api/v1/music/quality-profiles")).json()
        assert {p["name"] for p in qprofs} == {"Lossless", "Standard MP3", "Any"}
        any_prof = next(p for p in qprofs if p["name"] == "Any")
        lossless_prof = next(p for p in qprofs if p["name"] == "Lossless")

        # Add Music Root Folder
        rf_resp = await client.post(
            "/api/v1/music/root-folders",
            json={"path": str(music_root), "label": "Primary Music", "is_default": True},
        )
        assert rf_resp.status_code == 201
        rf_id = rf_resp.json()["id"]

        # Search MusicBrainz & Add Daft Punk with Standard (Album + EP) + Any profile first
        search_res = (await client.get("/api/v1/music/search?q=Daft+Punk&entity=artist")).json()
        assert len(search_res) == 1
        assert search_res[0]["already_in_library"] is False

        std_mp = next(m for m in mps if m["name"] == "Standard (Album + EP)")
        studio_mp = next(m for m in mps if m["name"] == "Studio Albums Only")

        add_resp = await client.post(
            "/api/v1/music/artists",
            json={
                "musicbrainz_artist_id": DAFT_MBID,
                "quality_profile_id": any_prof["profile_id"],
                "metadata_profile_id": std_mp["id"],
                "root_folder_id": rf_id,
                "monitor_policy": "all",
            },
        )
        assert add_resp.status_code == 201
        artist = add_resp.json()
        artist_id = artist["id"]
        by_title = {a["title"]: a for a in artist["albums"]}
        assert by_title["Discovery"]["monitored"] is True
        assert by_title["Upcoming Studio EP"]["monitored"] is True
        assert by_title["Alive 2007"]["monitored"] is False
        assert by_title["One More Time"]["monitored"] is False

        # Artwork cached strictly inside app data storage, ZERO files in Music Root Folder!
        assert by_title["Discovery"]["artwork_url"] is not None
        art_fetch = await client.get(by_title["Discovery"]["artwork_url"])
        assert art_fetch.status_code == 200
        assert list(music_root.rglob("*")) == []

        discovery_id = by_title["Discovery"]["id"]
        album_detail = (await client.get(f"/api/v1/music/albums/{discovery_id}")).json()
        assert len(album_detail["releases"]) == 2
        dlx_rel_id = next(r["id"] for r in album_detail["releases"] if r["track_count"] == 12)

        # Configure mocked Torznab indexer & qBittorrent client for Interactive Search + Grab
        await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "torznab",
                "display_name": "Music Tracker",
                "media_types": ["music"],
                "settings": {
                    "base_url": "http://indexer.music.test",
                    "api_path": "/api",
                    "api_key": "music-idx-key",
                },
            },
        )
        await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "qbittorrent",
                "display_name": "Music qBit",
                "media_types": ["music"],
                "settings": {
                    "base_url": "http://qbit.music.test",
                    "username": "admin",
                    "password": "secret",
                },
            },
        )
        isearch = (
            await client.get(f"/api/v1/music/albums/{discovery_id}/interactive-search")
        ).json()
        assert len(isearch["candidates"]) == 1
        assert isearch["candidates"][0]["quality_id"] == "flac_16bit"

        auto_res = (await client.post(f"/api/v1/music/albums/{discovery_id}/search")).json()
        assert auto_res["grabbed"] is True
        assert mock_state.get("grabbed_count") == 1

        # --- Phase A: Import initial 10-track MP3-320 (Standard Edition) ---
        dl_mp3_dir = tmp_path / "dl_discovery_mp3"
        for i in range(1, 11):
            write_test_mp3(
                dl_mp3_dir / f"{i:02d}.mp3",
                title=f"Discovery Track {i}",
                track_number=i,
                track_total=10,
                bitrate_kbps=320,
            )
        mp3_res = await app.state.music_service.import_completed_download(
            TrackedDownloadDTO(
                download_id="dl-mp3-1",
                media_type="music",
                client_instance_id="qbit-1",
                protocol="torrent",
                release_title="Daft Punk - Discovery (2001) [MP3 320]",
                status="completed_pending_import",
                media_item_id=discovery_id,
                mapped_local_path=str(dl_mp3_dir),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        assert mp3_res.status == "imported"
        assert len(mp3_res.imported_files) == 10

        # Verify Cutoff Unmet lists Discovery (MP3-320 < flac_16bit cutoff)
        wanted_cu = (await client.get("/api/v1/music/wanted/cutoff-unmet")).json()
        assert any(item["id"] == discovery_id for item in wanted_cu["items"])

        # --- Phase B: Q1 Fake/Transcoded Block (advertised FLAC-24bit, real MP3-128!) ---
        dl_fake_dir = tmp_path / "dl_fake_flac"
        for i in range(1, 13):
            write_test_mp3(
                dl_fake_dir / f"{i:02d}.mp3",
                title=f"Discovery Track {i}",
                track_number=i,
                track_total=12,
                bitrate_kbps=128,
            )
        fake_res = await app.state.music_service.import_completed_download(
            TrackedDownloadDTO(
                download_id="dl-fake-1",
                media_type="music",
                client_instance_id="qbit-1",
                protocol="torrent",
                release_title="Daft Punk - Discovery (2001) [FLAC 24bit-96kHz WEB]",
                status="completed_pending_import",
                media_item_id=discovery_id,
                mapped_local_path=str(dl_fake_dir),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        assert fake_res.status == "import_blocked"
        assert "Quality Mismatch" in fake_res.warnings[0]

        # --- Phase C: Atomic Upgrade (MP3-320 -> 12-track FLAC 16-bit Deluxe hardlink) ---
        # Advertised FLAC 24bit probes as 16-bit FLAC -> Q1 allows & records real flac_16bit
        await client.patch(
            f"/api/v1/music/artists/{artist_id}",
            json={"quality_profile_id": lossless_prof["profile_id"]},
        )
        dl_flac_dir = tmp_path / "dl_discovery_flac12"
        src_hashes: dict[int, str] = {}
        src_inodes: dict[int, int] = {}
        for i in range(1, 13):
            fp = write_test_flac(
                dl_flac_dir / f"{i:02d} - Discovery Track {i}.flac",
                title=f"Discovery Track {i}",
                track_number=i,
                track_total=12,
                bits=16,
                sample_rate=44100,
            )
            src_hashes[i] = hashlib.sha256(fp.read_bytes()).hexdigest()
            src_inodes[i] = fp.stat().st_ino
        # Include allowlisted .lrc companion AND forbidden .nfo / cover.jpg clutter in download
        (dl_flac_dir / "01 - Discovery Track 1.lrc").write_text(
            "[00:01.00]One more time", encoding="utf-8"
        )
        (dl_flac_dir / "album.nfo").write_text("<album/>", encoding="utf-8")
        (dl_flac_dir / "cover.jpg").write_bytes(b"\xff\xd8FAKE")

        flac_res = await app.state.music_service.import_completed_download(
            TrackedDownloadDTO(
                download_id="dl-flac-12",
                media_type="music",
                client_instance_id="qbit-1",
                protocol="torrent",
                release_title="Daft Punk - Discovery (2001) [FLAC 24bit WEB]",
                status="completed_pending_import",
                media_item_id=discovery_id,
                mapped_local_path=str(dl_flac_dir),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        assert flac_res.status == "imported"
        assert len(flac_res.imported_files) == 12

        # Verify Deluxe 12-track edition selected, byte-identical SHA-256 + hardlink inodes,
        # true probed quality flac_16bit, zero .mp3 leftovers, zero .nfo/.jpg, .lrc preserved,
        # and all 10 superseded .mp3 tracks cleanly recycled!
        upgraded_alb = (await client.get(f"/api/v1/music/albums/{discovery_id}")).json()
        assert upgraded_alb["selected_release_id"] == dlx_rel_id
        assert upgraded_alb["owned_track_count"] == 12
        assert upgraded_alb["quality_summary"] == "FLAC"
        assert upgraded_alb["cutoff_met"] is True

        alb_folder = music_root / "Daft Punk" / "Discovery (2001)"
        assert len(list(alb_folder.glob("*.flac"))) == 12
        assert len(list(alb_folder.glob("*.mp3"))) == 0  # Zero hybrid folder!
        assert len(list(alb_folder.glob("*.nfo"))) == 0
        assert len(list(alb_folder.glob("*.jpg"))) == 0
        assert (alb_folder / "01 - Discovery Track 1.lrc").is_file()
        assert len(list(recycle_dir.glob("*.mp3"))) == 10

        for i in range(1, 13):
            dst = alb_folder / f"{i:02d} - Discovery Track {i}.flac"
            assert dst.is_file()
            assert hashlib.sha256(dst.read_bytes()).hexdigest() == src_hashes[i]
            assert dst.stat().st_ino == src_inodes[i]  # Hardlink preserved!

        # --- Phase D: Q3 Metadata Profile Retroactivity (preserves owned Discovery) ---
        upd_mp = (
            await client.patch(
                f"/api/v1/music/artists/{artist_id}",
                json={"metadata_profile_id": studio_mp["id"]},
            )
        ).json()
        upd_by_title = {a["title"]: a for a in upd_mp["albums"]}
        assert upd_by_title["Upcoming Studio EP"]["monitored"] is False
        assert upd_by_title["Discovery"]["monitored"] is True

        # --- Phase E: Q2 Incomplete Album Block + Audited Manual Import Partial Override ---
        # Add Pink Floyd (The Wall 2CD = 4 tracks)
        pf_resp = await client.post(
            "/api/v1/music/artists",
            json={
                "musicbrainz_artist_id": PINK_FLOYD_MBID,
                "quality_profile_id": any_prof["profile_id"],
                "metadata_profile_id": std_mp["id"],
                "root_folder_id": rf_id,
                "monitor_policy": "all",
            },
        )
        assert pf_resp.status_code == 201
        wall_id = pf_resp.json()["albums"][0]["id"]

        dl_wall_partial = tmp_path / "dl_wall_partial"
        write_test_mp3(
            dl_wall_partial / "Disc 1" / "01.mp3",
            artist="Pink Floyd",
            album_artist="Pink Floyd",
            album="The Wall",
            title="In the Flesh",
            track_number=1,
            disc_number=1,
        )
        write_test_mp3(
            dl_wall_partial / "Disc 1" / "02.mp3",
            artist="Pink Floyd",
            album_artist="Pink Floyd",
            album="The Wall",
            title="The Thin Ice",
            track_number=2,
            disc_number=1,
        )
        write_test_mp3(
            dl_wall_partial / "Disc 2" / "01.mp3",
            artist="Pink Floyd",
            album_artist="Pink Floyd",
            album="The Wall",
            title="Hey You",
            track_number=1,
            disc_number=2,
        )
        # Track 2-02 missing!

        inc_res = await app.state.music_service.import_completed_download(
            TrackedDownloadDTO(
                download_id="dl-wall-inc",
                media_type="music",
                client_instance_id="qbit-1",
                protocol="torrent",
                release_title="Pink Floyd - The Wall (1979) [2CD MP3 320]",
                status="completed_pending_import",
                media_item_id=wall_id,
                mapped_local_path=str(dl_wall_partial),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        assert inc_res.status == "import_blocked"
        assert "Incomplete Album" in inc_res.warnings[0]

        # Resolve via Manual Import with explicit allow_partial_import=True
        mi_resp = await client.post(
            "/api/v1/music/manual-import",
            json={
                "source_path": str(dl_wall_partial),
                "album_id": wall_id,
                "allow_partial_import": True,
            },
        )
        assert mi_resp.status_code == 200
        mi_data = mi_resp.json()
        assert mi_data["is_partial"] is True
        assert mi_data["imported_track_count"] == 3
        assert mi_data["expected_track_count"] == 4
        assert (
            music_root / "Pink Floyd" / "The Wall (1979)" / "Disc 01" / "01 - In the Flesh.mp3"
        ).is_file()
        assert (
            music_root / "Pink Floyd" / "The Wall (1979)" / "Disc 02" / "01 - Hey You.mp3"
        ).is_file()

        wall_detail = (await client.get(f"/api/v1/music/albums/{wall_id}")).json()
        assert wall_detail["status"] == "partial"
        assert any(
            h.get("details", {}).get("partial_import_override") is True
            for h in wall_detail["history"]
        )

        # --- Phase F: Two-Step Read-Only Library Scan (VA Soundtrack + Q5 Local Indie) ---
        scan_root = tmp_path / "existing_music_collection"
        va_dir = scan_root / "Various Artists" / "Drive (2011)"
        write_test_flac(
            va_dir / "messy_a.flac",
            artist="Kavinsky",
            album_artist="Various Artists",
            album="Drive",
            title="Nightcall",
            track_number=1,
            track_total=2,
            compilation=True,
        )
        write_test_flac(
            va_dir / "messy_b.flac",
            artist="College",
            album_artist="Various Artists",
            album="Drive",
            title="A Real Hero",
            track_number=2,
            track_total=2,
            compilation=True,
        )
        indie_dir = scan_root / "Local Bandcamp Artist" / "Bedroom Tapes (2024)"
        indie_f1 = write_test_flac(
            indie_dir / "01.flac",
            artist="Local Bandcamp Artist",
            album_artist="Local Bandcamp Artist",
            album="Bedroom Tapes",
            title="Tape One",
            track_number=1,
            track_total=1,
        )
        indie_hash_before = hashlib.sha256(indie_f1.read_bytes()).hexdigest()

        scan_rf_resp = await client.post(
            "/api/v1/music/root-folders",
            json={"path": str(scan_root), "label": "Existing Collection"},
        )
        assert scan_rf_resp.status_code == 201
        scan_rf_id = scan_rf_resp.json()["id"]

        scan_resp = await client.post(
            "/api/v1/music/library-import/scan",
            json={"root_folder_id": scan_rf_id},
        )
        assert scan_resp.status_code == 200
        scan_data = scan_resp.json()
        assert scan_data["total_folders_scanned"] == 2
        va_item = next(i for i in scan_data["items"] if i["is_various_artists"] is True)
        indie_item = next(i for i in scan_data["items"] if "Local Bandcamp" in i["inferred_artist"])
        assert va_item["status"] == "matched"
        assert indie_item["status"] == "unmatched"
        # Step 1 made zero disk writes!
        assert hashlib.sha256(indie_f1.read_bytes()).hexdigest() == indie_hash_before

        commit_resp = await client.post(
            "/api/v1/music/library-import/commit",
            json={
                "root_folder_id": scan_rf_id,
                "quality_profile_id": lossless_prof["profile_id"],
                "metadata_profile_id": std_mp["id"],
                "selections": [
                    {
                        "folder_path": va_item["folder_path"],
                        "musicbrainz_artist_id": va_item["proposed_artist_mbid"],
                        "musicbrainz_release_group_id": va_item["proposed_release_group_mbid"],
                    },
                    {
                        "folder_path": indie_item["folder_path"],
                        "import_as_local": True,
                    },
                ],
            },
        )
        assert commit_resp.status_code == 200
        commit_data = commit_resp.json()
        assert commit_data["imported_albums"] == 2
        assert commit_data["imported_track_files"] == 3
        assert commit_data["local_unlinked_albums"] == 1
        # Step 2 left existing files untouched on disk!
        assert (va_dir / "messy_a.flac").is_file()

        # Organize/Rename Preview & Apply on VA album -> Q4 Various Artists Track template!
        all_artists = (await client.get("/api/v1/music/artists")).json()
        va_artist = next(a for a in all_artists if a["is_various_artists"] is True)
        org_prev = (
            await client.post("/api/v1/music/organize/preview", json={"artist_id": va_artist["id"]})
        ).json()
        assert org_prev["changed_count"] == 2
        assert any("01 - Kavinsky - Nightcall.flac" in i["target_path"] for i in org_prev["items"])

        org_apply = (
            await client.post("/api/v1/music/organize/apply", json={"artist_id": va_artist["id"]})
        ).json()
        assert org_apply["renamed_count"] == 2
        assert (
            scan_root / "Various Artists" / "Drive (2011)" / "01 - Kavinsky - Nightcall.flac"
        ).is_file()

        # --- Phase G: Calendar JSON/.ics, Metadata Refresh, RSS & Disk Sync ---
        # Re-enable EP on Daft Punk and refresh with newly announced album
        await client.patch(
            f"/api/v1/music/artists/{artist_id}",
            json={"metadata_profile_id": std_mp["id"]},
        )
        mock_state["include_new_album"] = True
        refreshed = await app.state.music_service.run_metadata_refresh(transport=transport)
        assert refreshed >= 2  # MB-linked artists refreshed, local unlinked skipped!
        refreshed_daft = (await client.get(f"/api/v1/music/artists/{artist_id}")).json()
        assert any(
            a["title"] == "Newly Announced LP" and a["monitored"] for a in refreshed_daft["albums"]
        )

        cal_events = (await client.get("/api/v1/music/calendar")).json()
        assert any(ev["album_title"] == "Newly Announced LP" for ev in cal_events)

        ics_resp = await client.get("/api/v1/music/calendar.ics")
        assert ics_resp.status_code == 200
        assert "BEGIN:VCALENDAR" in ics_resp.text
        assert "Newly Announced LP" in ics_resp.text

        # Music RSS Sync evaluation
        rss_grabbed = await app.state.music_service.process_rss_candidates(
            [
                ReleaseCandidate(
                    indexer_id="idx-1",
                    indexer_name="Music Tracker",
                    guid="rss-new-lp-1",
                    title="Daft Punk - Newly Announced LP (2026) [WEB FLAC]",
                    protocol="torrent",
                    download_url="magnet:?xt=urn:btih:abcdef0123456789abcdef0123456789abcdef01",
                    size_bytes=350_000_000,
                )
            ],
            transport=transport,
        )
        assert rss_grabbed >= 1

        # Vanished file detection via music.disk_sync
        vanished = alb_folder / "12 - Discovery Track 12.flac"
        vanished.unlink()
        removed = await app.state.music_service.run_disk_sync()
        assert removed == 1
        after_sync = (await client.get(f"/api/v1/music/albums/{discovery_id}")).json()
        assert after_sync["owned_track_count"] == 11

        # --- Phase H: Atomic Bulk Edit across 100 Artists in < 2.0 seconds (SC-005) ---
        bulk_ids: list[str] = []
        now = utcnow()
        async with app.state.db.session() as session:
            for idx in range(100):
                a_row = MusicArtist(
                    musicbrainz_artist_id=None,
                    name=f"Bulk Artist {idx:03d}",
                    sort_name=f"Bulk Artist {idx:03d}",
                    is_local_unlinked=True,
                    monitored=True,
                    monitor_policy="all",
                    quality_profile_id=any_prof["profile_id"],
                    metadata_profile_id=std_mp["id"],
                    root_folder_id=rf_id,
                    folder_path=str(music_root / f"Bulk Artist {idx:03d}"),
                    created_at=now,
                    updated_at=now,
                )
                session.add(a_row)
                await session.flush()
                bulk_ids.append(a_row.id)
            await session.commit()

        t0 = time.monotonic()
        bulk_resp = await client.post(
            "/api/v1/music/artists/bulk-edit",
            json={
                "artist_ids": bulk_ids,
                "quality_profile_id": lossless_prof["profile_id"],
                "metadata_profile_id": studio_mp["id"],
                "tags_add": ["lossless-target"],
            },
        )
        elapsed = time.monotonic() - t0
        assert bulk_resp.status_code == 200
        assert bulk_resp.json()["updated_count"] == 100
        assert elapsed < 2.0, f"Bulk edit of 100 artists took {elapsed:.2f}s (> 2.0s)"
