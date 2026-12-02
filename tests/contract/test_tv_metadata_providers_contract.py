"""Mocked-HTTP contract tests for TMDB TV and TheTVDB v4 Metadata Provider Plugins (`T009`)."""

from __future__ import annotations

import json

import httpx
import pytest
import structlog
from pydantic import SecretStr

from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.media.tv.metadata_providers import (
    TmdbTvConfig,
    TmdbTvMetadataProviderPlugin,
    TvdbV4Config,
    TvdbV4MetadataProviderPlugin,
)


def _ctx(handler: httpx.MockTransport, instance_id: str = "inst-1") -> PluginContext:
    return PluginContext(
        instance_id=instance_id,
        plugin_id="test",
        media_type="tv",
        http_client=httpx.AsyncClient(transport=handler),
        logger=structlog.get_logger("test"),
        timeout_seconds=10.0,
    )


@pytest.mark.asyncio
async def test_tmdb_tv_search_get_by_id_and_secret_masking() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("/configuration"):
            assert request.headers.get("Authorization") == "Bearer secret-tmdb-token"
            return httpx.Response(200, json={"images": {}})
        if request.url.path.endswith("/search/tv"):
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
        if request.url.path.endswith("/tv/63639"):
            return httpx.Response(
                200,
                json={
                    "id": 63639,
                    "name": "The Expanse",
                    "original_name": "The Expanse",
                    "first_air_date": "2015-12-14",
                    "status": "Ended",
                    "episode_run_time": [45],
                    "networks": [{"name": "Prime Video"}],
                    "genres": [{"name": "Sci-Fi"}],
                    "overview": "Sci-fi epic",
                    "poster_path": "/expanse.jpg",
                    "backdrop_path": "/expanse-bg.jpg",
                    "external_ids": {"tvdb_id": 280619, "imdb_id": "tt3230854"},
                    "seasons": [
                        {"season_number": 0, "name": "Specials"},
                        {"season_number": 1, "name": "Season 1"},
                    ],
                },
            )
        if request.url.path.endswith("/tv/63639/season/0"):
            return httpx.Response(
                200,
                json={
                    "episodes": [
                        {"episode_number": 1, "name": "Recap Special", "air_date": "2015-12-01"}
                    ]
                },
            )
        if request.url.path.endswith("/tv/63639/season/1"):
            return httpx.Response(
                200,
                json={
                    "episodes": [
                        {
                            "episode_number": 1,
                            "name": "Dulcinea",
                            "air_date": "2015-12-14",
                            "runtime": 47,
                        },
                        {
                            "episode_number": 2,
                            "name": "The Big Empty",
                            "air_date": "2015-12-15",
                            "runtime": 44,
                        },
                    ]
                },
            )
        return httpx.Response(404)

    plugin = TmdbTvMetadataProviderPlugin()
    cfg = TmdbTvConfig(read_access_token=SecretStr("secret-tmdb-token"))
    assert "secret-tmdb-token" not in repr(cfg)

    ctx = _ctx(httpx.MockTransport(handler))
    try:
        conn = await plugin.test_connection(cfg, ctx)
        assert conn.ok is True

        results = await plugin.search(cfg, ctx, query="The Expanse", media_type="tv")
        assert len(results) == 1
        assert results[0].title == "The Expanse"
        assert results[0].year == 2015

        detail = await plugin.get_by_id(cfg, ctx, external_id="63639", media_type="tv")
        assert detail is not None
        assert detail["tvdb_id"] == 280619
        assert detail["tmdb_id"] == 63639
        assert detail["imdb_id"] == "tt3230854"
        assert detail["status"] == "ended"
        assert detail["network"] == "Prime Video"
        assert len(detail["seasons"]) == 2
        s0 = detail["seasons"][0]
        s1 = detail["seasons"][1]
        assert s0["season_number"] == 0
        assert s0["episodes"][0]["absolute_episode_number"] is None
        assert s1["episodes"][0]["absolute_episode_number"] == 1
        assert s1["episodes"][1]["absolute_episode_number"] == 2
    finally:
        await ctx.http_client.aclose()


@pytest.mark.asyncio
async def test_tvdb_v4_jwt_caching_search_and_absolute_episode_merging() -> None:
    TvdbV4MetadataProviderPlugin._jwt_cache.clear()
    login_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_count
        if request.url.path.endswith("/login"):
            login_count += 1
            body = json.loads(request.content.decode())
            assert body["apikey"] == "tvdb-secret-key"
            return httpx.Response(200, json={"data": {"token": "jwt-token-xyz"}})
        assert request.headers.get("Authorization") == "Bearer jwt-token-xyz"
        if request.url.path.endswith("/search"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "tvdb_id": "424536",
                            "name": "Frieren: Beyond Journey's End",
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
        if request.url.path.endswith("/series/424536/extended"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": 424536,
                        "name": "Frieren: Beyond Journey's End",
                        "year": "2023",
                        "status": {"name": "Continuing"},
                        "originalNetwork": {"name": "Nippon TV"},
                        "averageRuntime": 24,
                        "genres": [{"name": "Anime"}, {"name": "Fantasy"}],
                        "image": "/banners/frieren.jpg",
                        "remoteIds": [
                            {"sourceName": "TheMovieDB.com", "id": "209867"},
                            {"sourceName": "IMDB", "id": "tt22248376"},
                        ],
                    }
                },
            )
        if request.url.path.endswith("/series/424536/episodes/default"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "episodes": [
                            {
                                "id": 1001,
                                "seasonNumber": 1,
                                "number": 1,
                                "name": "The Journey's End",
                                "aired": "2023-09-29",
                            },
                            {
                                "id": 1002,
                                "seasonNumber": 2,
                                "number": 14,
                                "name": "The Northern Plateau",
                                "aired": "2026-04-10",
                            },
                        ]
                    }
                },
            )
        if request.url.path.endswith("/series/424536/episodes/absolute"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "episodes": [
                            {"id": 1001, "number": 1},
                            {"id": 1002, "number": 42},
                        ]
                    }
                },
            )
        return httpx.Response(404)

    plugin = TvdbV4MetadataProviderPlugin()
    cfg = TvdbV4Config(api_key=SecretStr("tvdb-secret-key"))
    assert "tvdb-secret-key" not in repr(cfg)

    ctx = _ctx(httpx.MockTransport(handler), instance_id="tvdb-cache-test")
    try:
        conn = await plugin.test_connection(cfg, ctx)
        assert conn.ok is True
        results = await plugin.search(cfg, ctx, query="Frieren", media_type="tv")
        assert len(results) == 1
        assert results[0].extra["tmdb_id"] == 209867
        assert results[0].extra["imdb_id"] == "tt22248376"

        detail = await plugin.get_by_id(cfg, ctx, external_id="424536", media_type="tv")
        assert detail is not None
        assert detail["tvdb_id"] == 424536
        assert detail["tmdb_id"] == 209867
        assert detail["imdb_id"] == "tt22248376"
        assert detail["seasons"][1]["episodes"][0]["absolute_episode_number"] == 42
        # JWT login cached across test_connection + search + get_by_id
        assert login_count == 1
    finally:
        await ctx.http_client.aclose()


@pytest.mark.asyncio
async def test_tmdb_tv_retries_once_on_429_rate_limit() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0.05"})
        return httpx.Response(200, json={"results": []})

    plugin = TmdbTvMetadataProviderPlugin()
    cfg = TmdbTvConfig(api_key=SecretStr("tmdb-key"))
    ctx = _ctx(httpx.MockTransport(handler))
    try:
        res = await plugin.search(cfg, ctx, query="RateLimitedShow", media_type="tv")
        assert res == []
        assert attempts == 2
    finally:
        await ctx.http_client.aclose()
