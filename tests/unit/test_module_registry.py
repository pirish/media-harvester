from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import APIRouter
from tests.conftest import make_config

from media_harvester.core.app import create_app, mount_compat_router
from media_harvester.core.modules.registry import MediaModuleRegistry


@pytest.mark.unit
def test_registry_loads_strictly_enabled_modules() -> None:
    reg = MediaModuleRegistry(("audiobooks",))
    assert reg.enabled_media_types == ("audiobooks",)
    assert reg.is_enabled("audiobooks") is True
    assert reg.is_enabled("movies") is False
    assert reg.is_enabled("tv") is False
    descs = reg.descriptors()
    assert len(descs) == 1
    assert descs[0].media_type == "audiobooks"
    assert descs[0].accent_name == "violet"
    assert descs[0].route_prefix == "/api/v1/audiobooks"
    assert descs[0].settings_scope == "media:audiobooks"


@pytest.mark.unit
def test_registry_filters_descriptors_by_allowed_media_types() -> None:
    reg = MediaModuleRegistry(("movies", "audiobooks", "books"))
    filtered = reg.descriptors(allowed_media_types=("audiobooks",))
    assert [d.media_type for d in filtered] == ["audiobooks"]


@pytest.mark.unit
async def test_mount_compat_router_extension_hook_keeps_api_v1_clean(tmp_path: Path) -> None:
    import httpx

    cfg = make_config(tmp_path, enabled_media_types=("movies",))
    app = create_app(cfg)

    compat = APIRouter()

    @compat.get("/system/status")
    async def compat_status() -> dict[str, str]:
        return {"compat": "arr-v3"}

    mount_compat_router(app, compat, prefix="/api/v3")
    assert "/api/v3/system/status" in app.openapi()["paths"]
    assert "/api/v3" in app.state.compat_router_prefixes

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        resp = await client.get("/api/v3/system/status")
        assert resp.status_code == 200
        assert resp.json() == {"compat": "arr-v3"}

    with pytest.raises(ValueError, match="/api/v1"):
        mount_compat_router(app, compat, prefix="/api/v1/compat")
