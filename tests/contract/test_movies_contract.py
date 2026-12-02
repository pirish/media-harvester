"""Contract tests for TmdbMetadataProviderPlugin, Movies OpenAPI 3.1 parity & Principle III."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from tests.conftest import make_config

from media_harvester.core.app import create_app
from media_harvester.core.plugins.contracts import MetadataProviderPlugin, PluginContext
from media_harvester.media.movies.tmdb import TmdbConfig, TmdbMetadataProviderPlugin

OPENAPI_CONTRACT_PATH = (
    Path(__file__).resolve().parents[2]
    / "specs"
    / "006-media-movies"
    / "contracts"
    / "openapi-movies.yaml"
)


def _tmdb_mock_transport() -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/configuration"):
            if request.url.params.get("api_key") == "bad-key":
                return httpx.Response(401, json={"status_message": "Invalid API key"})
            return httpx.Response(
                200, json={"images": {"secure_base_url": "https://image.tmdb.org/t/p/"}}
            )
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
                            "overview": "A hacker learns the true nature of reality.",
                            "poster_path": "/matrix.jpg",
                            "backdrop_path": "/matrix_bg.jpg",
                            "vote_average": 8.2,
                        }
                    ]
                },
            )
        if "/find/tt0133093" in path:
            return httpx.Response(
                200,
                json={
                    "movie_results": [
                        {
                            "id": 603,
                            "title": "The Matrix",
                            "original_title": "The Matrix",
                            "release_date": "1999-03-30",
                            "overview": "Found via IMDB",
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
                    "overview": "Set in the 22nd century...",
                    "genres": [
                        {"id": 28, "name": "Action"},
                        {"id": 878, "name": "Science Fiction"},
                    ],
                    "vote_average": 8.2,
                    "vote_count": 25000,
                    "poster_path": "/matrix.jpg",
                    "backdrop_path": "/matrix_bg.jpg",
                    "belongs_to_collection": {
                        "id": 2344,
                        "name": "The Matrix Collection",
                        "poster_path": "/col.jpg",
                    },
                    "alternative_titles": {"titles": [{"title": "Matrix"}]},
                    "release_dates": {
                        "results": [
                            {
                                "iso_3166_1": "US",
                                "release_dates": [
                                    {
                                        "certification": "R",
                                        "type": 3,
                                        "release_date": "1999-03-31T00:00:00.000Z",
                                    },
                                    {
                                        "certification": "R",
                                        "type": 5,
                                        "release_date": "1999-09-21T00:00:00.000Z",
                                    },
                                ],
                            }
                        ]
                    },
                },
            )
        if path.endswith("/collection/2344"):
            return httpx.Response(
                200,
                json={
                    "id": 2344,
                    "name": "The Matrix Collection",
                    "overview": "The Matrix film series.",
                    "poster_path": "/col.jpg",
                    "parts": [
                        {"id": 603, "title": "The Matrix", "release_date": "1999-03-30"},
                        {"id": 604, "title": "The Matrix Reloaded", "release_date": "2003-05-15"},
                    ],
                },
            )
        return httpx.Response(404, json={"status_message": "Not found"})

    return httpx.MockTransport(_handler)


@pytest.mark.contract
async def test_tmdb_metadata_provider_plugin_contract() -> None:
    plugin = TmdbMetadataProviderPlugin()
    assert isinstance(plugin, MetadataProviderPlugin)
    assert plugin.metadata.plugin_id == "core.metadata.tmdb"
    assert plugin.metadata.category == "metadata"

    # Config schema requires api_key or read_access_token
    with pytest.raises(ValueError):
        TmdbConfig()

    cfg = TmdbConfig(api_key=SecretStr("test-tmdb-key"))
    async with httpx.AsyncClient(transport=_tmdb_mock_transport()) as client:
        ctx = PluginContext(
            instance_id="tmdb-1",
            plugin_id="core.metadata.tmdb",
            http_client=client,
            logger=None,
        )
        ok_res = await plugin.test_connection(cfg, ctx)
        assert ok_res.ok

        bad_res = await plugin.test_connection(TmdbConfig(api_key=SecretStr("bad-key")), ctx)
        assert not bad_res.ok

        search_res = await plugin.search(cfg, ctx, "The Matrix (1999)", "movies")
        assert len(search_res) == 1
        assert search_res[0].external_id == "603"
        assert search_res[0].year == 1999

        imdb_res = await plugin.search(cfg, ctx, "imdb:tt0133093", "movies")
        assert len(imdb_res) == 1 and imdb_res[0].external_id == "603"

        tmdb_res = await plugin.search(cfg, ctx, "tmdb:603", "movies")
        assert len(tmdb_res) == 1 and tmdb_res[0].title == "The Matrix"

        detail = await plugin.get_by_id(cfg, ctx, "603", "movies")
        assert detail is not None
        assert detail["imdb_id"] == "tt0133093"
        assert detail["certification"] == "R"
        assert detail["runtime_minutes"] == 136
        assert detail["collection"]["tmdb_collection_id"] == 2344

        col = await plugin.get_collection(cfg, ctx, 2344)
        assert col is not None
        assert len(col["parts"]) == 2


@pytest.mark.contract
async def test_movies_openapi_31_parity_and_disabled_movies_zero_footprint(tmp_path: Path) -> None:
    contract = yaml.safe_load(OPENAPI_CONTRACT_PATH.read_text(encoding="utf-8"))
    expected_paths: dict[str, dict[str, object]] = contract["paths"]
    assert len(expected_paths) == 27

    # 1. Movies enabled -> ALL 27 paths & 32 operations present in live OpenAPI 3.1 schema
    cfg_on = make_config(tmp_path, enabled_media_types=("movies",), auth_mode="none")
    app_on = create_app(cfg_on)
    async with (
        app_on.router.lifespan_context(app_on),
        AsyncClient(transport=ASGITransport(app=app_on), base_url="http://test") as client,
    ):
        schema = (await client.get("/api/v1/openapi.json")).json()
        live_paths = schema["paths"]
        for path, ops in expected_paths.items():
            assert path in live_paths, f"Missing Movies OpenAPI path: {path}"
            for method in ops:
                assert method.lower() in live_paths[path], f"Missing {method.upper()} {path}"

        # TMDB built-in plugin IS discovered when movies is enabled
        plugins_r = await client.get("/api/v1/plugins")
        assert plugins_r.status_code == 200
        plugin_ids = {p["plugin_id"] for p in plugins_r.json()}
        assert "core.metadata.tmdb" in plugin_ids

    # 2. Movies DISABLED -> zero /api/v1/movies/* routes, zero Movies tables, zero TMDB plugin (D1)
    cfg_off = make_config(
        tmp_path,
        enabled_media_types=("audiobooks",),
        instance_id="audiobooks-only",
        data_dir=tmp_path / "audiobooks-only",
        auth_mode="none",
    )
    app_off = create_app(cfg_off)
    async with (
        app_off.router.lifespan_context(app_off),
        AsyncClient(transport=ASGITransport(app=app_off), base_url="http://test") as client,
    ):
        schema_off = (await client.get("/api/v1/openapi.json")).json()
        movies_routes = [p for p in schema_off["paths"] if p.startswith("/api/v1/movies")]
        assert movies_routes == []
        assert (await client.get("/api/v1/movies/library")).status_code == 404

        plugins_off = {p["plugin_id"] for p in (await client.get("/api/v1/plugins")).json()}
        assert "core.metadata.tmdb" not in plugins_off

        tasks_off = [t["task_key"] for t in (await client.get("/api/v1/tasks")).json()]
        assert not any(tk.startswith("movies.") for tk in tasks_off)

    # Verify zero Movies tables exist in SQLite DB when Movies is disabled
    db_file = cfg_off.data_dir / "harvester.db"
    conn = sqlite3.connect(db_file)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        conn.close()
    for forbidden in (
        "movies",
        "movie_files",
        "movie_collections",
        "movies_root_folders",
        "movie_import_exclusions",
        "movies_metadata_cache",
    ):
        assert forbidden not in tables, f"Disabled domain created table '{forbidden}'!"
    assert json.dumps(sorted(tables))
