"""Isolation, RBAC, Zero-Footprint & Migration tests for Music Media Module (`SC-004`)."""

from __future__ import annotations

import ast
import os
from pathlib import Path

import httpx
import pytest
from sqlalchemy import inspect, text

from media_harvester.core.app import create_app
from media_harvester.core.auth.service import AuthService
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate

MUSIC_SRC_DIR = Path(__file__).resolve().parents[2] / "src" / "media_harvester" / "media" / "music"


@pytest.mark.unit
def test_music_module_has_zero_cross_domain_imports() -> None:
    """Enforce Principle III: Music MUST NOT import movies, audiobooks, tv, or books."""
    forbidden = (
        "media_harvester.media.movies",
        "media_harvester.media.audiobooks",
        "media_harvester.media.tv",
        "media_harvester.media.books",
    )
    violations: list[str] = []
    for py_file in sorted(MUSIC_SRC_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(forbidden):
                        violations.append(f"{py_file.name}: import {alias.name}")
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith(forbidden)
            ):
                violations.append(f"{py_file.name}: from {node.module} import ...")
    assert violations == [], f"Cross-domain imports found in music module: {violations}"


@pytest.mark.integration
async def test_music_zero_footprint_when_disabled(tmp_path: Path) -> None:
    """When `music` is NOT enabled, 0% Music footprint exists (`SC-004`)."""
    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="movies",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'movies_only.db'}",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            for endpoint in (
                "/api/v1/music/artists",
                "/api/v1/music/metadata-profiles",
                "/api/v1/music/root-folders",
                "/api/v1/music/calendar",
                "/api/v1/music/settings",
            ):
                resp = await client.get(endpoint)
                assert resp.status_code == 404, (
                    f"Expected 404 for {endpoint}, got {resp.status_code}"
                )

            bootstrap = (await client.get("/api/v1/system/bootstrap")).json()
            assert "music" not in bootstrap["enabled_media_types"]
            assert all(w["media_type"] != "music" for w in bootstrap["workspaces"])

            plugins = (await client.get("/api/v1/plugins")).json()
            assert all(p["plugin_id"] != "musicbrainz" for p in plugins)

            tasks = (await client.get("/api/v1/tasks")).json()
            assert all(not t["task_key"].startswith("music.") for t in tasks)

        # Verify ZERO `music_*` tables in SQLite
        async with app.state.db.engine.connect() as conn:
            table_names = await conn.run_sync(lambda sc: inspect(sc).get_table_names())
        assert [t for t in table_names if t.startswith("music_")] == []


@pytest.mark.integration
async def test_music_combined_four_domain_isolation(tmp_path: Path) -> None:
    """Combined `movies,audiobooks,tv,music` maintains 100% isolated settings (`SC-004`)."""
    music_dir = tmp_path / "music_root"
    music_dir.mkdir()
    tv_dir = tmp_path / "tv_root"
    tv_dir.mkdir()

    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="movies,audiobooks,tv,music",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'combined.db'}",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        bootstrap = (await client.get("/api/v1/system/bootstrap")).json()
        assert set(bootstrap["enabled_media_types"]) == {"movies", "audiobooks", "tv", "music"}

        # Capture Movies & TV quality profiles before mutating Music settings
        movies_qps_before = (await client.get("/api/v1/movies/quality-profiles")).json()
        tv_qps_before = (await client.get("/api/v1/tv/quality-profiles")).json()

        # Mutate Music Root Folder, Metadata Profile, Naming Templates & Companion Allowlist
        rf_res = await client.post(
            "/api/v1/music/root-folders",
            json={"path": str(music_dir), "label": "Music Isolated"},
        )
        assert rf_res.status_code == 201
        await client.post(
            "/api/v1/music/metadata-profiles",
            json={
                "name": "Custom Isolated Profile",
                "primary_types": ["Album"],
                "allowed_secondary_types": ["Studio"],
                "excluded_secondary_types": ["Live"],
            },
        )
        await client.patch(
            "/api/v1/music/settings",
            json={
                "artist_folder_format": "{Artist Clean Name}",
                "companion_file_extensions": [".lrc", ".cue"],
            },
        )

        # Confirm Movies, Audiobooks, and TV are 100% unaffected
        assert (await client.get("/api/v1/movies/quality-profiles")).json() == movies_qps_before
        assert (await client.get("/api/v1/tv/quality-profiles")).json() == tv_qps_before
        assert (await client.get("/api/v1/tv/root-folders")).json() == []


@pytest.mark.integration
async def test_music_rbac_role_matrix(tmp_path: Path) -> None:
    """Enforce readonly / music-scoped curator / admin RBAC on `/api/v1/music/*`."""
    music_dir = tmp_path / "rbac_music"
    music_dir.mkdir()
    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="music",
        auth_mode="basic",
        auth_rbac_enabled=True,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'music_rbac.db'}",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        auth_svc: AuthService = app.state.auth_service
        async with app.state.db.session() as session:
            await auth_svc.create_user(
                session, username="admin_u", password="Password123!", role="admin"
            )
            await auth_svc.create_user(
                session,
                username="curator_music",
                password="Password123!",
                role="curator",
                allowed_media_types=["music"],
            )
            await auth_svc.create_user(
                session,
                username="viewer_u",
                password="Password123!",
                role="readonly",
                allowed_media_types=["music"],
            )
            await session.commit()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # Readonly can GET but gets 403 on curator & admin writes
            assert (
                await client.get("/api/v1/music/artists", auth=("viewer_u", "Password123!"))
            ).status_code == 200
            assert (
                await client.post(
                    "/api/v1/music/metadata-profiles",
                    auth=("viewer_u", "Password123!"),
                    json={"name": "Nope"},
                )
            ).status_code == 403

            # Music curator can create Metadata Profiles & edit Naming, not Root Folders/Companions
            assert (
                await client.post(
                    "/api/v1/music/metadata-profiles",
                    auth=("curator_music", "Password123!"),
                    json={"name": "Curator Profile"},
                )
            ).status_code == 201
            assert (
                await client.patch(
                    "/api/v1/music/settings",
                    auth=("curator_music", "Password123!"),
                    json={"artist_folder_format": "{Artist Name}"},
                )
            ).status_code == 200
            assert (
                await client.patch(
                    "/api/v1/music/settings",
                    auth=("curator_music", "Password123!"),
                    json={"companion_file_extensions": [".lrc"]},
                )
            ).status_code == 403
            assert (
                await client.post(
                    "/api/v1/music/root-folders",
                    auth=("curator_music", "Password123!"),
                    json={"path": str(music_dir)},
                )
            ).status_code == 403

            # Admin can manage Root Folders & Companion Allowlist
            assert (
                await client.post(
                    "/api/v1/music/root-folders",
                    auth=("admin_u", "Password123!"),
                    json={"path": str(music_dir)},
                )
            ).status_code == 201
            assert (
                await client.patch(
                    "/api/v1/music/settings",
                    auth=("admin_u", "Password123!"),
                    json={"companion_file_extensions": [".lrc", ".cue", ".log"]},
                )
            ).status_code == 200


@pytest.mark.postgres
@pytest.mark.integration
async def test_music_postgres_migrations_upgrade(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not set")
    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="music",
        database_url=pg_url,
        db_schema="mh_music_test_009",
    )
    db = DatabaseManager(cfg)
    try:
        async with db.engine.begin() as conn:
            await conn.execute(text("CREATE SCHEMA IF NOT EXISTS mh_music_test_009"))
        await check_and_migrate(
            cfg,
            db,
            extra_version_locations=[MUSIC_SRC_DIR / "migrations"],
        )
        async with db.engine.connect() as conn:
            tables = await conn.run_sync(
                lambda sc: inspect(sc).get_table_names(schema="mh_music_test_009")
            )
        assert "music_artists" in tables
        assert "music_albums" in tables
        assert "music_album_releases" in tables
        assert "music_tracks" in tables
        assert "music_track_files" in tables
    finally:
        async with db.engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS mh_music_test_009 CASCADE"))
        await db.dispose()
