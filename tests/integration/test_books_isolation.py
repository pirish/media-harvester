"""Isolation, Zero-Footprint, Cross-Domain & Migration Tests for Books (`T044`, `SC-007`)."""

from __future__ import annotations

import ast
import os
from pathlib import Path

import httpx
import pytest
from sqlalchemy import inspect, text

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate

BOOKS_SRC_DIR = Path(__file__).resolve().parents[2] / "src" / "media_harvester" / "media" / "books"


@pytest.mark.unit
def test_books_module_has_zero_cross_domain_imports() -> None:
    """Enforce Principle III: Books MUST NOT import movies, audiobooks, tv, or music."""
    forbidden = (
        "media_harvester.media.movies",
        "media_harvester.media.audiobooks",
        "media_harvester.media.tv",
        "media_harvester.media.music",
    )
    violations: list[str] = []
    for py_file in sorted(BOOKS_SRC_DIR.rglob("*.py")):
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
    assert violations == [], f"Cross-domain imports found in books module: {violations}"


@pytest.mark.integration
async def test_books_zero_footprint_when_disabled(tmp_path: Path) -> None:
    """SC-007: When `books` is NOT enabled, 0% Books footprint exists."""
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
                "/api/v1/books/authors",
                "/api/v1/books/books",
                "/api/v1/books/metadata-profiles",
                "/api/v1/books/root-folders",
                "/api/v1/books/calendar",
                "/api/v1/books/naming",
            ):
                resp = await client.get(endpoint)
                assert resp.status_code == 404, (
                    f"Expected 404 for {endpoint}, got {resp.status_code}"
                )

            bootstrap = (await client.get("/api/v1/system/bootstrap")).json()
            assert "books" not in bootstrap["enabled_media_types"]
            assert all(w["media_type"] != "books" for w in bootstrap["workspaces"])

            plugins = (await client.get("/api/v1/plugins")).json()
            assert all(not p["plugin_id"].startswith("books.") for p in plugins)

            tasks = (await client.get("/api/v1/tasks")).json()
            assert all(not t["task_key"].startswith("books.") for t in tasks)

        async with app.state.db.engine.connect() as conn:
            table_names = await conn.run_sync(lambda sc: inspect(sc).get_table_names())
        assert [t for t in table_names if t.startswith("books_")] == []


@pytest.mark.integration
async def test_books_settings_isolated_from_audiobooks(tmp_path: Path) -> None:
    """SC-007 & Principle IV: Editing Books settings causes 0 mutations in Audiobooks."""
    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="books,audiobooks",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'dual_reading.db'}",
    )
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        ab_profiles_before = (await client.get("/api/v1/audiobooks/quality-profiles")).json()
        ab_naming_before = (await client.get("/api/v1/audiobooks/naming")).json()

        # Mutate Books profiles & naming
        books_profiles = (await client.get("/api/v1/books/quality-profiles")).json()
        assert len(books_profiles) >= 4
        names = {p["name"] for p in books_profiles}
        assert {
            "eBook Preferred",
            "Kindle Preferred",
            "Comics/Graphic Novels",
            "Any eBook",
        } <= names

        await client.put(
            "/api/v1/books/naming",
            json={
                "flat_folder_mode": True,
                "multi_format_policy": "import_all_allowed_formats",
            },
        )
        await client.post(
            "/api/v1/books/metadata-profiles",
            json={"name": "French Only", "allowed_languages": ["fr"]},
        )

        # Verify Audiobooks untouched
        assert (
            await client.get("/api/v1/audiobooks/quality-profiles")
        ).json() == ab_profiles_before
        assert (await client.get("/api/v1/audiobooks/naming")).json() == ab_naming_before


@pytest.mark.integration
@pytest.mark.postgres
async def test_books_postgres_migration(tmp_path: Path) -> None:
    """Verify isolated `books_0001_initial` migration succeeds on PostgreSQL 16+."""
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not configured")
    schema = f"books_mig_{os.getpid()}"
    cfg = InstanceConfig(
        data_dir=tmp_path / "pg_data",
        enabled_media_types="books",
        database_url=pg_url,
        db_schema=schema,
    )
    db = DatabaseManager(cfg)
    try:
        async with db.engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        await check_and_migrate(
            cfg,
            db,
            extra_version_locations=[BOOKS_SRC_DIR / "migrations"],
        )
        async with db.engine.connect() as conn:
            tables = await conn.run_sync(lambda sc: inspect(sc).get_table_names(schema=schema))
        assert "books_authors" in tables
        assert "books_files" in tables
    finally:
        async with db.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await db.dispose()
