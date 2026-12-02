"""OpenAPI 3.1 contract parity & disabled-mode 404 tests for Audiobooks (`007`, T051)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import yaml

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig

CONTRACT_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "specs"
    / "007-media-audiobooks"
    / "contracts"
    / "openapi-audiobooks.yaml"
)


@pytest.mark.contract
@pytest.mark.asyncio
async def test_audiobooks_openapi_contract_parity(tmp_path: Path) -> None:
    spec = yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8"))
    expected_paths: dict[str, dict[str, object]] = spec["paths"]

    cfg = InstanceConfig(
        data_dir=tmp_path / "ab_only",
        enabled_media_types="audiobooks",
        auth_mode="none",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/openapi.json")
            assert resp.status_code == 200
            generated = resp.json()

    gen_paths = generated["paths"]
    for path, methods in expected_paths.items():
        assert path in gen_paths, f"Missing OpenAPI path: {path}"
        for method in methods:
            if method.lower() in ("get", "post", "put", "delete", "patch"):
                assert method.lower() in gen_paths[path], (
                    f"Missing HTTP method {method.upper()} on {path}"
                )

    # Disabled movies routes MUST NOT appear in OpenAPI
    assert not any(p.startswith("/api/v1/movies/") for p in gen_paths)


@pytest.mark.contract
@pytest.mark.asyncio
async def test_audiobooks_disabled_mode_returns_404_and_hides_plugin(tmp_path: Path) -> None:
    cfg = InstanceConfig(
        data_dir=tmp_path / "movies_only",
        enabled_media_types="movies",
        auth_mode="none",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/api/v1/audiobooks/library")).status_code == 404
            assert (await client.get("/api/v1/audiobooks/authors")).status_code == 404
            assert (await client.get("/api/v1/audiobooks/series")).status_code == 404
            assert (await client.get("/api/v1/audiobooks/calendar.ics")).status_code == 404

            # Built-in Audnexus plugin MUST NOT be exposed when audiobooks is disabled
            plugins_payload = (await client.get("/api/v1/plugins/available")).json()
            plugins_list = (
                (plugins_payload.get("plugins") or plugins_payload.get("items") or [])
                if isinstance(plugins_payload, dict)
                else plugins_payload
            )
            plugin_ids = {p["plugin_id"] for p in plugins_list}
            assert "builtin.metadata.audnexus" not in plugin_ids

            # Scheduled tasks MUST contain zero audiobooks tasks
            tasks = (await client.get("/api/v1/tasks")).json()
            assert not any(t["task_key"].startswith("audiobooks.") for t in tasks)
