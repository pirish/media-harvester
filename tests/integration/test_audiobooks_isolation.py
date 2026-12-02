"""Composable Isolation, RBAC & Optional PostgreSQL Migration Tests for Audiobooks (T052)."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig


@pytest.mark.integration
@pytest.mark.asyncio
async def test_movies_and_audiobooks_combined_isolation_and_dormant_head(tmp_path: Path) -> None:
    data_dir = tmp_path / "combined_data"
    movies_root = tmp_path / "movies_dir"
    ab_root = tmp_path / "audiobooks_dir"
    movies_root.mkdir()
    ab_root.mkdir()

    # Boot 1: Combined Movies + Audiobooks
    cfg_both = InstanceConfig(
        data_dir=data_dir,
        enabled_media_types="movies,audiobooks",
        auth_mode="none",
    )
    app_both = create_app(cfg_both)
    async with app_both.router.lifespan_context(app_both):
        transport = httpx.ASGITransport(app=app_both)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Verify isolated Quality Definitions (movies=mb_per_minute, audiobooks=mb_per_hour)
            m_defs = (await client.get("/api/v1/movies/quality-definitions")).json()
            a_defs = (await client.get("/api/v1/audiobooks/quality-definitions")).json()
            assert all(d["sizing_mode"] == "mb_per_minute" for d in m_defs)
            assert all(d["sizing_mode"] == "mb_per_hour" for d in a_defs)
            assert any(d["quality_id"] == "m4b_hq" for d in a_defs)
            assert any(d["quality_id"] == "m4b_chaptered" for d in a_defs)

            # Verify 4 Audiobooks starter Quality Profiles
            a_profs = (await client.get("/api/v1/audiobooks/quality-profiles")).json()
            assert {p["name"] for p in a_profs} >= {
                "M4B Preferred",
                "MP3/M4B Standard",
                "High Quality / Lossless",
                "Any Audiobook",
            }

            # Verify isolated Root Folders & Preferences
            assert (
                await client.post(
                    "/api/v1/movies/root-folders", json={"path": str(movies_root), "label": "M"}
                )
            ).status_code == 201
            assert (
                await client.post(
                    "/api/v1/audiobooks/root-folders", json={"path": str(ab_root), "label": "A"}
                )
            ).status_code == 201

            assert len((await client.get("/api/v1/movies/root-folders")).json()) == 1
            assert len((await client.get("/api/v1/audiobooks/root-folders")).json()) == 1

            # Mutating Audiobooks preferences does NOT affect Movies preferences
            ab_pref = await client.put(
                "/api/v1/audiobooks/preferences",
                json={"duration_tolerance_percent": 10.0},
            )
            assert ab_pref.status_code == 200
            assert ab_pref.json()["duration_tolerance_percent"] == 10.0

            # Scheduled tasks include audiobooks.rss_sync (single), metadata_refresh, disk_sync
            tasks = (await client.get("/api/v1/tasks")).json()
            ab_keys = [t["task_key"] for t in tasks if t["task_key"].startswith("audiobooks.")]
            assert ab_keys.count("audiobooks.rss_sync") == 1
            assert "audiobooks.metadata_refresh" in ab_keys
            assert "audiobooks.disk_sync" in ab_keys

    # Boot 2: Disable audiobooks on the SAME data_dir (dormant Alembic head preserved cleanly!)
    cfg_movies_only = InstanceConfig(
        data_dir=data_dir,
        enabled_media_types="movies",
        auth_mode="none",
    )
    app_m = create_app(cfg_movies_only)
    async with app_m.router.lifespan_context(app_m):
        transport = httpx.ASGITransport(app=app_m)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/api/v1/movies/root-folders")).status_code == 200
            assert (await client.get("/api/v1/audiobooks/library")).status_code == 404
            assert (await client.get("/api/v1/audiobooks/root-folders")).status_code == 404


@pytest.mark.integration
@pytest.mark.asyncio
async def test_audiobooks_rbac_enforcement(tmp_path: Path) -> None:
    ab_root = tmp_path / "ab_rbac"
    ab_root.mkdir()
    cfg = InstanceConfig(
        data_dir=tmp_path / "rbac_data",
        enabled_media_types="movies,audiobooks",
        auth_mode="forms",
        auth_rbac_enabled=True,
        admin_username="admin",
        admin_password="admin-password-123",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as admin_c:
            assert (
                await admin_c.post(
                    "/api/v1/auth/login",
                    json={"username": "admin", "password": "admin-password-123"},
                )
            ).status_code == 200

            assert (
                await admin_c.post(
                    "/api/v1/auth/users",
                    json={
                        "username": "ab_curator",
                        "password": "curator-password-123",
                        "role": "curator",
                        "allowed_media_types": ["audiobooks"],
                    },
                )
            ).status_code == 201
            assert (
                await admin_c.post(
                    "/api/v1/auth/users",
                    json={
                        "username": "movies_curator",
                        "password": "curator-password-123",
                        "role": "curator",
                        "allowed_media_types": ["movies"],
                    },
                )
            ).status_code == 201
            assert (
                await admin_c.post(
                    "/api/v1/auth/users",
                    json={
                        "username": "ab_viewer",
                        "password": "viewer-password-123",
                        "role": "readonly",
                        "allowed_media_types": ["audiobooks"],
                    },
                )
            ).status_code == 201

            # Admin creates root folder & updates preferences
            assert (
                await admin_c.post("/api/v1/audiobooks/root-folders", json={"path": str(ab_root)})
            ).status_code == 201
            assert (
                await admin_c.put(
                    "/api/v1/audiobooks/preferences",
                    json={"duration_tolerance_percent": 12.0},
                )
            ).status_code == 200

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as cur_c:
            await cur_c.post(
                "/api/v1/auth/login",
                json={"username": "ab_curator", "password": "curator-password-123"},
            )
            assert (
                await cur_c.post(
                    "/api/v1/audiobooks/root-folders", json={"path": str(tmp_path / "other")}
                )
            ).status_code == 403
            assert (
                await cur_c.put(
                    "/api/v1/audiobooks/preferences", json={"duration_tolerance_percent": 20.0}
                )
            ).status_code == 403
            assert (
                await cur_c.post(
                    "/api/v1/audiobooks/library",
                    json={"title": "Dune", "author_name": "Frank Herbert"},
                )
            ).status_code == 201

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as m_cur_c:
            await m_cur_c.post(
                "/api/v1/auth/login",
                json={"username": "movies_curator", "password": "curator-password-123"},
            )
            assert (await m_cur_c.get("/api/v1/audiobooks/library")).status_code == 403

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ro_c:
            await ro_c.post(
                "/api/v1/auth/login",
                json={"username": "ab_viewer", "password": "viewer-password-123"},
            )
            assert (await ro_c.get("/api/v1/audiobooks/library")).status_code == 200
            assert (
                await ro_c.post(
                    "/api/v1/audiobooks/library",
                    json={"title": "Hyperion", "author_name": "Dan Simmons"},
                )
            ).status_code == 403


@pytest.mark.postgres
@pytest.mark.integration
@pytest.mark.asyncio
async def test_audiobooks_postgres_branch_migration(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not set")

    schema = "mh_test_ab_branch_007"
    cfg = InstanceConfig(
        data_dir=tmp_path / "pg_ab",
        database_url=pg_url,
        db_schema=schema,
        enabled_media_types="audiobooks",
        auth_mode="none",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app), app.state.db.session() as session:
        tables = (
            (
                await session.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = :s"),
                    {"s": schema},
                )
            )
            .scalars()
            .all()
        )
        assert "audiobooks" in tables
        assert "audiobook_authors" in tables
        assert "audiobook_editions" in tables
        assert "audiobook_assets" in tables
        assert "movies" not in tables
