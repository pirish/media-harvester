"""Composable isolation, AST decoupling & PostgreSQL multi-branch tests for TV (`T045`)."""

from __future__ import annotations

import ast
import os
from pathlib import Path

import httpx
import pytest
from sqlalchemy import inspect

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig


def test_tv_module_has_zero_cross_domain_imports() -> None:
    """Enforce Principle III: zero imports from `media.movies` or `media.audiobooks`."""
    tv_dir = Path(__file__).resolve().parents[2] / "src" / "media_harvester" / "media" / "tv"
    forbidden = ("media_harvester.media.movies", "media_harvester.media.audiobooks")
    violations: list[str] = []

    for py_file in sorted(tv_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(forbidden):
                        violations.append(f"{py_file.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith(forbidden):
                    violations.append(f"{py_file.name}: from {mod} import ...")

    assert violations == [], f"Cross-domain import violations: {violations}"


@pytest.mark.asyncio
async def test_dedicated_tv_only_and_disabled_tv_zero_footprint(tmp_path: Path) -> None:
    # 1. Dedicated TV-only instance
    tv_cfg = InstanceConfig(
        data_dir=tmp_path / "tv_only_data",
        enabled_media_types="tv",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tv_only.db'}",
    )
    tv_app = create_app(tv_cfg)
    async with (
        tv_app.router.lifespan_context(tv_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=tv_app), base_url="http://test"
        ) as client,
    ):
        boot = (await client.get("/api/v1/system/bootstrap")).json()
        assert boot["enabled_media_types"] == ["tv"]
        assert len(boot["workspaces"]) == 1
        assert boot["workspaces"][0]["media_type"] == "tv"
        assert boot["workspaces"][0]["accent_color"] == "#06b6d4"

        assert (await client.get("/api/v1/movies/library")).status_code == 404
        assert (await client.get("/api/v1/audiobooks/library")).status_code == 404

        qdefs = (await client.get("/api/v1/tv/quality-definitions")).json()
        assert len(qdefs) == 18
        assert all(q["sizing_mode"] == "mb_per_minute" for q in qdefs)

        profiles = (await client.get("/api/v1/tv/quality-profiles")).json()
        names = {p["name"] for p in profiles}
        assert {"HD-1080p", "HD-720p/1080p", "Ultra-HD", "SD", "Any"}.issubset(names)

        avail = (await client.get("/api/v1/plugins")).json()
        plugin_ids = {p["plugin_id"] for p in avail}
        assert "builtin.metadata.tmdb_tv" in plugin_ids
        assert "builtin.metadata.tvdb_v4" in plugin_ids
        assert "builtin.metadata.audnexus" not in plugin_ids

        tasks = (await client.get("/api/v1/tasks")).json()
        task_keys = {t["task_key"] for t in tasks}
        assert {"tv.rss_sync", "tv.metadata_refresh", "tv.disk_sync"}.issubset(task_keys)
        assert not any(k.startswith(("movies.", "audiobooks.")) for k in task_keys)

    # 2. Disabled TV (`movies`-only) has 0% TV footprint
    m_cfg = InstanceConfig(
        data_dir=tmp_path / "movies_only_data",
        enabled_media_types="movies",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'movies_only.db'}",
    )
    m_app = create_app(m_cfg)
    async with (
        m_app.router.lifespan_context(m_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=m_app), base_url="http://test"
        ) as client,
    ):
        assert (await client.get("/api/v1/tv/series")).status_code == 404
        avail = (await client.get("/api/v1/plugins")).json()
        plugin_ids = {p["plugin_id"] for p in avail}
        assert "builtin.metadata.tmdb_tv" not in plugin_ids
        assert "builtin.metadata.tvdb_v4" not in plugin_ids

        tasks = (await client.get("/api/v1/tasks")).json()
        assert not any(t["task_key"].startswith("tv.") for t in tasks)

        # Zero TV tables created in DB
        async with m_app.state.db.engine.connect() as conn:
            tables = await conn.run_sync(lambda sc: set(inspect(sc).get_table_names()))
        assert not any(t.startswith("tv_") for t in tables)


@pytest.mark.asyncio
async def test_combined_tri_media_settings_isolation(tmp_path: Path) -> None:
    cfg = InstanceConfig(
        data_dir=tmp_path / "tri_data",
        enabled_media_types="movies,audiobooks,tv",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tri.db'}",
    )
    tv_root = tmp_path / "tv_lib"
    tv_root.mkdir()
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        boot = (await client.get("/api/v1/system/bootstrap")).json()
        assert set(boot["enabled_media_types"]) == {"movies", "audiobooks", "tv"}

        # Snapshot Movies & Audiobooks settings before mutating TV settings
        movies_roots_before = (await client.get("/api/v1/movies/root-folders")).json()
        ab_prefs_before = (await client.get("/api/v1/audiobooks/preferences")).json()

        # Mutate TV Root Folders & TV Preferences
        rf_resp = await client.post(
            "/api/v1/tv/root-folders", json={"path": str(tv_root), "label": "Main TV"}
        )
        assert rf_resp.status_code == 201
        pref_resp = await client.put(
            "/api/v1/tv/preferences",
            json={
                "multi_episode_style": "scene",
                "season_pack_min_eligibility_percent": 60,
                "anime_indexer_categories": ["5070", "5080"],
            },
        )
        assert pref_resp.status_code == 200
        assert pref_resp.json()["multi_episode_style"] == "scene"

        # Movies & Audiobooks settings are 100% untouched
        assert (await client.get("/api/v1/movies/root-folders")).json() == movies_roots_before
        assert (await client.get("/api/v1/audiobooks/preferences")).json() == ab_prefs_before


@pytest.mark.postgres
@pytest.mark.asyncio
async def test_tv_postgres_multi_branch_migrations(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not set")
    cfg = InstanceConfig(
        data_dir=tmp_path / "pg_tv",
        enabled_media_types="movies,audiobooks,tv",
        auth_mode="none",
        database_url=pg_url,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        async with app.state.db.engine.connect() as conn:
            tables = await conn.run_sync(lambda sc: set(inspect(sc).get_table_names()))
        assert {
            "tv_root_folders",
            "tv_series",
            "tv_seasons",
            "tv_episodes",
            "tv_episode_files",
            "tv_scene_mappings",
            "tv_metadata_cache",
            "tv_preferences",
        }.issubset(tables)
