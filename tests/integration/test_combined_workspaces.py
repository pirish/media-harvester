from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from tests.conftest import make_config

from media_harvester.core.app import create_app
from media_harvester.core.crypto import EncryptionKeyError


@pytest.mark.integration
async def test_combined_multi_media_settings_isolation_and_dormant_preservation(
    tmp_path: Path,
) -> None:
    """US3 + Clarification Q5: isolated settings and non-destructive dormant disable/re-enable."""
    shared_dir = tmp_path / "homelab-multi"

    # Boot 1: movies + audiobooks enabled
    cfg1 = make_config(
        tmp_path,
        enabled_media_types=("movies", "audiobooks"),
        instance_id="homelab-multi",
        data_dir=shared_dir,
        auth_mode="none",
        secret_key="homelab-encryption-key",
    )
    app1 = create_app(cfg1)
    async with (
        app1.router.lifespan_context(app1),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app1), base_url="http://testserver"
        ) as client1,
    ):
        boot = (await client1.get("/api/v1/system/bootstrap")).json()
        assert boot["instance_mode"] == "multi"
        assert [w["media_type"] for w in boot["workspaces"]] == ["movies", "audiobooks"]

        # Disabled domains return 404
        for disabled in ("tv", "music", "books"):
            assert (await client1.get(f"/api/v1/{disabled}/status")).status_code == 404

        # Save independent settings for movies and audiobooks (including encrypted secret)
        await client1.put(
            "/api/v1/settings/media:movies",
            json=[
                {"key": "root_folder", "value": "/media/movies"},
                {"key": "tmdb_key", "value": "secret-tmdb-999", "is_secret": True},
            ],
        )
        await client1.put(
            "/api/v1/settings/media:audiobooks",
            json=[{"key": "root_folder", "value": "/media/audiobooks"}],
        )

        # Updating movies does not affect audiobooks
        m_items = {i["key"]: i for i in (await client1.get("/api/v1/settings/media:movies")).json()}
        a_items = {
            i["key"]: i for i in (await client1.get("/api/v1/settings/media:audiobooks")).json()
        }
        assert m_items["root_folder"]["value"] == "/media/movies"
        assert m_items["tmdb_key"]["value"] is None
        assert m_items["tmdb_key"]["has_value"] is True
        assert a_items["root_folder"]["value"] == "/media/audiobooks"

    # Boot 2: Disable movies -> only audiobooks enabled; movies routes & settings 404 (dormant!)
    cfg2 = make_config(
        tmp_path,
        enabled_media_types=("audiobooks",),
        instance_id="homelab-multi",
        data_dir=shared_dir,
        auth_mode="none",
        secret_key="homelab-encryption-key",
    )
    app2 = create_app(cfg2)
    async with (
        app2.router.lifespan_context(app2),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2), base_url="http://testserver"
        ) as client2,
    ):
        assert (await client2.get("/api/v1/movies/status")).status_code == 404
        assert (await client2.get("/api/v1/settings/media:movies")).status_code == 404
        a_items2 = {
            i["key"]: i for i in (await client2.get("/api/v1/settings/media:audiobooks")).json()
        }
        assert a_items2["root_folder"]["value"] == "/media/audiobooks"

    # Boot 3: Re-enable movies -> previously saved settings & secret seamlessly restored!
    cfg3 = make_config(
        tmp_path,
        enabled_media_types=("movies", "audiobooks"),
        instance_id="homelab-multi",
        data_dir=shared_dir,
        auth_mode="none",
        secret_key="homelab-encryption-key",
    )
    app3 = create_app(cfg3)
    async with (
        app3.router.lifespan_context(app3),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app3), base_url="http://testserver"
        ) as client3,
    ):
        m_restored = {
            i["key"]: i for i in (await client3.get("/api/v1/settings/media:movies")).json()
        }
        assert m_restored["root_folder"]["value"] == "/media/movies"
        assert m_restored["tmdb_key"]["has_value"] is True
        async with app3.state.db.session() as session:
            decrypted = await app3.state.settings_service.get_raw_value(
                session, "media:movies", "tmdb_key"
            )
            assert decrypted == "secret-tmdb-999"

    # Boot 4: Starting without HARVESTER_SECRET_KEY when encrypted rows exist fails fast
    cfg_missing_key = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        instance_id="homelab-multi",
        data_dir=shared_dir,
        auth_mode="none",
        secret_key=None,
    )
    app_bad = create_app(cfg_missing_key)
    with pytest.raises(EncryptionKeyError):
        async with app_bad.router.lifespan_context(app_bad):
            pass
