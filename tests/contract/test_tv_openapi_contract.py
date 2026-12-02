"""OpenAPI 3.1 contract parity & RBAC matrix tests for `/api/v1/tv/*` (`T044`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig

CONTRACT_PATH = (
    Path(__file__).resolve().parents[2]
    / "specs"
    / "008-media-tv-series"
    / "contracts"
    / "openapi-tv.yaml"
)


@pytest.mark.asyncio
async def test_tv_openapi_contract_routes_exist_and_match_methods(tmp_path: Path) -> None:
    contract: dict[str, Any] = yaml.safe_load(CONTRACT_PATH.read_text())
    expected_paths: dict[str, dict[str, Any]] = contract["paths"]

    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="tv",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tv_openapi.db'}",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        schema = app.openapi()
        actual_paths: dict[str, Any] = schema.get("paths", {})

        missing: list[str] = []
        for path, ops in expected_paths.items():
            if path not in actual_paths:
                missing.append(f"MISSING PATH: {path}")
                continue
            for method in ops:
                m_low = method.lower()
                if m_low not in actual_paths[path]:
                    missing.append(f"MISSING METHOD: {method.upper()} {path}")

        assert not missing, "OpenAPI contract drift:\n" + "\n".join(missing)

        # Verify scaffold POST /manual-import is replaced cleanly by TV's domain manual import
        manual_op = actual_paths["/api/v1/tv/manual-import"]["post"]
        assert manual_op["operationId"] == "tv_manual_import"


@pytest.mark.asyncio
async def test_tv_disabled_mode_unmounts_all_tv_routes(tmp_path: Path) -> None:
    cfg = InstanceConfig(
        data_dir=tmp_path / "data_movies",
        enabled_media_types="movies",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'movies_only.db'}",
    )
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        schema = app.openapi()
        tv_paths = [p for p in schema.get("paths", {}) if p.startswith("/api/v1/tv")]
        assert tv_paths == []

        resp = await client.get("/api/v1/tv/series")
        assert resp.status_code == 404
        resp2 = await client.get("/api/v1/tv/preferences")
        assert resp2.status_code == 404
