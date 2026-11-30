from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from tests.conftest import make_config

from media_harvester.core.app import create_app


@pytest.mark.integration
async def test_single_media_instance_cold_start_under_3s_and_strict_isolation(
    tmp_path: Path,
) -> None:
    started = time.monotonic()
    cfg = make_config(
        tmp_path,
        enabled_media_types=("audiobooks",),
        instance_id="audiobooks-solo",
        instance_name="Audiobooks Solo",
        auth_mode="none",
    )
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        status_resp = await client.get("/api/v1/system/status")
        elapsed = time.monotonic() - started

        assert status_resp.status_code == 200
        assert elapsed < 3.0, f"Cold start took {elapsed:.2f}s (must be < 3s)"
        assert status_resp.headers["X-Harvester-Instance-Id"] == "audiobooks-solo"
        status_data = status_resp.json()
        assert status_data["enabled_media_types"] == ["audiobooks"]
        assert status_data["instance_mode"] == "single"

        # Bootstrap exposes only audiobooks workspace
        boot = (await client.get("/api/v1/system/bootstrap")).json()
        assert boot["instance_mode"] == "single"
        assert [w["media_type"] for w in boot["workspaces"]] == ["audiobooks"]
        assert boot["workspaces"][0]["accent_color"] == "#8b5cf6"

        # Enabled domain works; disabled domains are never mounted (404)
        assert (await client.get("/api/v1/audiobooks/status")).status_code == 200
        for disabled in ("movies", "tv", "music", "books"):
            assert (await client.get(f"/api/v1/{disabled}/status")).status_code == 404
            assert (await client.get(f"/api/v1/settings/media:{disabled}")).status_code == 404

        # Registered scheduled tasks contain ONLY core + audiobooks
        tasks = (await client.get("/api/v1/tasks")).json()
        task_media = {t["media_type"] for t in tasks}
        assert "audiobooks" in task_media
        assert task_media <= {"core", "audiobooks"}


@pytest.mark.integration
async def test_spa_fallback_never_intercepts_api_404(tmp_path: Path, app_factory: Any) -> None:
    dist_dir = tmp_path / "spa_dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html><body>Media Harvester SPA</body></html>")

    _app, client = await app_factory(
        enabled_media_types=("movies",),
        instance_id="spa-check",
        auth_mode="none",
        frontend_dist_dir=dist_dir,
    )
    spa_resp = await client.get("/movies/library")
    assert spa_resp.status_code == 200
    assert "Media Harvester SPA" in spa_resp.text

    # Disabled API route MUST still return JSON 404, not index.html
    api_404 = await client.get("/api/v1/audiobooks/status")
    assert api_404.status_code == 404
    assert "Media Harvester SPA" not in api_404.text
