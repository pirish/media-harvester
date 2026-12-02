"""Contract tests for built-in zero-key MusicBrainzMetadataProviderPlugin (`FR-002`, `SC-003`)."""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest
import structlog

from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.core.plugins.testing import assert_plugin_contract_compliance
from media_harvester.media.music.metadata_providers import (
    CANONICAL_VARIOUS_ARTISTS_MBID,
    MusicBrainzConfig,
    MusicBrainzMetadataProviderPlugin,
)

DAFT_PUNK_MBID = "056e4f3e-d505-4dad-8ec1-d04f521cbb56"
DISCOVERY_RG_MBID = "2a0981fb-9593-3019-864b-ce934d97a16e"
DISCOVERY_REL_STD_MBID = "11111111-1111-1111-1111-111111111111"
DISCOVERY_REL_DLX_MBID = "22222222-2222-2222-2222-222222222222"


def make_musicbrainz_mock_transport(
    recorded_urls: list[str] | None = None,
    recorded_user_agents: list[str] | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if recorded_urls is not None:
            recorded_urls.append(str(request.url))
        if recorded_user_agents is not None:
            recorded_user_agents.append(request.headers.get("User-Agent", ""))

        path = request.url.path
        if path.endswith(f"/artist/{CANONICAL_VARIOUS_ARTISTS_MBID}"):
            return httpx.Response(
                200,
                json={
                    "id": CANONICAL_VARIOUS_ARTISTS_MBID,
                    "name": "Various Artists",
                    "sort-name": "Various Artists",
                    "type": "Other",
                    "release-groups": [],
                },
            )
        if path.endswith("/artist") and "query" in request.url.params:
            return httpx.Response(
                200,
                json={
                    "artists": [
                        {
                            "id": DAFT_PUNK_MBID,
                            "name": "Daft Punk",
                            "sort-name": "Daft Punk",
                            "disambiguation": "French electronic duo",
                            "type": "Group",
                            "score": 100,
                            "genres": [{"name": "electronic"}, {"name": "house"}],
                            "life-span": {"begin": "1993", "ended": True},
                        }
                    ]
                },
            )
        if path.endswith("/release-group") and "query" in request.url.params:
            return httpx.Response(
                200,
                json={
                    "release-groups": [
                        {
                            "id": DISCOVERY_RG_MBID,
                            "title": "Discovery",
                            "primary-type": "Album",
                            "secondary-types": [],
                            "first-release-date": "2001-03-12",
                            "score": 100,
                            "artist-credit": [
                                {
                                    "name": "Daft Punk",
                                    "artist": {"id": DAFT_PUNK_MBID, "name": "Daft Punk"},
                                }
                            ],
                        }
                    ]
                },
            )
        if path.endswith(f"/artist/{DAFT_PUNK_MBID}"):
            return httpx.Response(
                200,
                json={
                    "id": DAFT_PUNK_MBID,
                    "name": "Daft Punk",
                    "sort-name": "Daft Punk",
                    "disambiguation": "French electronic duo",
                    "type": "Group",
                    "life-span": {"begin": "1993", "ended": True},
                    "genres": [{"name": "electronic"}],
                    "release-groups": [
                        {
                            "id": DISCOVERY_RG_MBID,
                            "title": "Discovery",
                            "primary-type": "Album",
                            "secondary-types": [],
                            "first-release-date": "2001-03-12",
                        },
                        {
                            "id": "33333333-3333-3333-3333-333333333333",
                            "title": "Alive 2007",
                            "primary-type": "Album",
                            "secondary-types": ["Live"],
                            "first-release-date": "2007-11-19",
                        },
                    ],
                },
            )
        if path.endswith(f"/release-group/{DISCOVERY_RG_MBID}"):
            return httpx.Response(
                200,
                json={
                    "id": DISCOVERY_RG_MBID,
                    "title": "Discovery",
                    "primary-type": "Album",
                    "secondary-types": [],
                    "first-release-date": "2001-03-12",
                    "artist-credit": [
                        {"name": "Daft Punk", "artist": {"id": DAFT_PUNK_MBID, "name": "Daft Punk"}}
                    ],
                },
            )
        if (
            path.endswith("/release")
            and request.url.params.get("release-group") == DISCOVERY_RG_MBID
        ):
            return httpx.Response(
                200,
                json={
                    "releases": [
                        {
                            "id": DISCOVERY_REL_STD_MBID,
                            "title": "Discovery",
                            "status": "Official",
                            "country": "FR",
                            "date": "2001-03-12",
                            "media": [
                                {
                                    "position": 1,
                                    "format": "CD",
                                    "tracks": [
                                        {
                                            "id": f"trk-s-{i}",
                                            "position": i,
                                            "title": f"Track {i}",
                                            "length": 210000,
                                            "recording": {
                                                "id": f"rec-s-{i}",
                                                "title": f"Track {i}",
                                                "length": 210000,
                                            },
                                        }
                                        for i in range(1, 11)
                                    ],
                                }
                            ],
                        },
                        {
                            "id": DISCOVERY_REL_DLX_MBID,
                            "title": "Discovery (Deluxe Edition)",
                            "status": "Official",
                            "country": "XW",
                            "date": "2001-03-12",
                            "media": [
                                {
                                    "position": 1,
                                    "format": "Digital Media",
                                    "tracks": [
                                        {
                                            "id": f"trk-d-{i}",
                                            "position": i,
                                            "title": f"Track {i}",
                                            "length": 210000,
                                            "recording": {
                                                "id": f"rec-d-{i}",
                                                "title": f"Track {i}",
                                                "length": 210000,
                                            },
                                        }
                                        for i in range(1, 13)
                                    ],
                                }
                            ],
                        },
                    ]
                },
            )
        if path.endswith(f"/release-group/{DISCOVERY_RG_MBID}/front-500"):
            return httpx.Response(
                200, content=b"\xff\xd8\xff\xe0FAKEJPEG", headers={"content-type": "image/jpeg"}
            )
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler)


@pytest.mark.contract
async def test_musicbrainz_plugin_contract_compliance_and_mirror_switch(tmp_path: Path) -> None:
    urls: list[str] = []
    uas: list[str] = []
    transport = make_musicbrainz_mock_transport(urls, uas)

    await assert_plugin_contract_compliance(
        MusicBrainzMetadataProviderPlugin,
        valid_settings={"rate_limit_per_second": 50.0},
        invalid_settings={"base_url": "ftp://invalid.local"},
        tmp_path=tmp_path,
        mock_transport=transport,
    )

    plugin = MusicBrainzMetadataProviderPlugin()
    # Custom self-hosted mirror URL without code changes (SC-003)
    mirror_cfg = MusicBrainzConfig(
        base_url="http://mb-mirror.internal:5000/ws/2",
        cover_art_base_url="http://caa-mirror.internal:5001",
        rate_limit_per_second=50.0,
    )
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = PluginContext(
            instance_id="mb-1",
            plugin_id="musicbrainz",
            http_client=client,
            logger=structlog.get_logger(__name__),
        )
        artists = await plugin.search(mirror_cfg, ctx, "Daft Punk", "music", entity="artist")
        assert len(artists) == 1
        assert artists[0].external_id == DAFT_PUNK_MBID

        albums = await plugin.search(mirror_cfg, ctx, "Discovery", "music", entity="album")
        assert len(albums) == 1
        assert albums[0].external_id == DISCOVERY_RG_MBID

        details = await plugin.get_release_group_details(mirror_cfg, ctx, DISCOVERY_RG_MBID)
        assert details is not None
        assert len(details["releases"]) == 2
        assert details["releases"][1]["track_count"] == 12

        cover = await plugin.fetch_cover_art(mirror_cfg, ctx, DISCOVERY_RG_MBID)
        assert cover is not None
        assert cover[0].startswith(b"\xff\xd8")
        assert cover[1] == ".jpg"

    assert any(u.startswith("http://mb-mirror.internal:5000/ws/2/") for u in urls)
    assert any(u.startswith("http://caa-mirror.internal:5001/") for u in urls)
    assert all("MediaHarvester/" in ua for ua in uas if ua)


@pytest.mark.contract
async def test_musicbrainz_rate_limiter_enforces_spacing() -> None:
    transport = make_musicbrainz_mock_transport()
    plugin = MusicBrainzMetadataProviderPlugin()
    # 5 req/sec -> >= 0.20s spacing between 2 consecutive calls (fast deterministic check)
    cfg = MusicBrainzConfig(
        base_url="https://rate-test.musicbrainz.example/ws/2",
        rate_limit_per_second=5.0,
    )
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = PluginContext(
            instance_id="mb-rl",
            plugin_id="musicbrainz",
            http_client=client,
            logger=structlog.get_logger(__name__),
        )
        t0 = time.monotonic()
        res1 = await plugin.test_connection(cfg, ctx)
        res2 = await plugin.test_connection(cfg, ctx)
        elapsed = time.monotonic() - t0
        assert res1.ok is True
        assert res2.ok is True
        assert elapsed >= 0.18
