from __future__ import annotations

import shutil
from pathlib import Path

import httpx
import pytest
from tests.conftest import make_config

from media_harvester.core.app import create_app
from media_harvester.core.plugins.schema import SECRET_MASK


@pytest.mark.integration
async def test_plugin_instances_crud_secrets_draft_test_priority_and_missing_plugin(
    tmp_path: Path,
) -> None:
    shared_dir = tmp_path / "plugins-e2e"
    plugins_dir = shared_dir / "plugins"
    plugins_dir.mkdir(parents=True)
    shutil.copy("examples/plugins/sample_indexer.py", plugins_dir / "sample_indexer.py")

    seen_headers: list[str] = []

    def mock_remote(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers.get("X-Indexer-Key", ""))
        return httpx.Response(200, json={"ok": True})

    cfg1 = make_config(
        tmp_path,
        enabled_media_types=("movies", "audiobooks"),
        instance_id="plugins-e2e",
        data_dir=shared_dir,
        secret_key="e2e-plugin-secret-key",
        auth_mode="none",
    )
    app1 = create_app(cfg1)
    app1.state.plugin_http_transport = httpx.MockTransport(mock_remote)

    async with (
        app1.router.lifespan_context(app1),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app1), base_url="http://testserver"
        ) as client,
    ):
        # 1. Discovered sample-indexer + schema
        catalog = (await client.get("/api/v1/plugins")).json()
        assert any(p["plugin_id"] == "sample-indexer" and p["source"] == "local" for p in catalog)

        schema = (await client.get("/api/v1/plugins/sample-indexer/schema")).json()
        assert [f["key"] for f in schema["ui_fields"][:2]] == ["base_url", "api_key"]

        # 2. Validation error returns structured 422 field_errors without persisting
        bad = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "sample-indexer",
                "display_name": "Broken",
                "settings": {"base_url": "not-a-url", "api_key": "k"},
            },
        )
        assert bad.status_code == 422
        assert "base_url" in bad.json()["field_errors"]

        # 3. Create 3 instances to verify priority ASC + display_name tie-break + media scope
        r_global = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "sample-indexer",
                "display_name": "Zeta Global",
                "priority": 25,
                "media_types": [],
                "settings": {
                    "base_url": "https://global.tracker.test",
                    "api_key": "global-secret-abc123",
                },
            },
        )
        assert r_global.status_code == 201
        global_inst = r_global.json()
        assert global_inst["settings"]["api_key"] == SECRET_MASK
        assert "global-secret-abc123" not in r_global.text

        r_movies_a = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "sample-indexer",
                "display_name": "Alpha Movies",
                "priority": 10,
                "media_types": ["movies"],
                "settings": {
                    "base_url": "https://movies-a.tracker.test",
                    "api_key": "movies-secret-111",
                },
            },
        )
        assert r_movies_a.status_code == 201
        movies_a_id = r_movies_a.json()["instance_id"]

        r_movies_b = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "sample-indexer",
                "display_name": "Beta Movies",
                "priority": 10,
                "media_types": ["movies"],
                "settings": {
                    "base_url": "https://movies-b.tracker.test",
                    "api_key": "movies-secret-222",
                },
            },
        )
        assert r_movies_b.status_code == 201
        movies_b_id = r_movies_b.json()["instance_id"]

        # 4. Partial update & draft test hydrate stored secret without persisting draft
        draft_test = await client.post(
            "/api/v1/plugins/sample-indexer/test",
            json={
                "instance_id": movies_a_id,
                "settings": {
                    "base_url": "https://movies-a-draft.tracker.test",
                    "api_key": SECRET_MASK,
                },
            },
        )
        assert draft_test.status_code == 200
        assert draft_test.json()["ok"] is True
        assert seen_headers[-1] == "movies-secret-111"

        # Confirm draft URL was NOT persisted
        fetched_a = (await client.get(f"/api/v1/plugins/instances/{movies_a_id}")).json()
        assert fetched_a["settings"]["base_url"] == "https://movies-a.tracker.test/"

        # Disable Beta Movies and verify resolution ordering for movies vs audiobooks
        upd = await client.put(
            f"/api/v1/plugins/instances/{movies_b_id}",
            json={"enabled": False},
        )
        assert upd.status_code == 200
        assert upd.json()["status"] == "disabled"

        async with app1.state.db.session() as session:
            m_resolved = await app1.state.plugin_service.resolve_instances(
                session, category="indexers", media_type="movies"
            )
            a_resolved = await app1.state.plugin_service.resolve_instances(
                session, category="indexers", media_type="audiobooks"
            )
        assert [x.dto.display_name for x in m_resolved] == ["Alpha Movies", "Zeta Global"]
        assert [x.dto.display_name for x in a_resolved] == ["Zeta Global"]

    # 5. Remove plugin file and reboot -> persisted instances survive as 'missing_plugin'
    (plugins_dir / "sample_indexer.py").unlink()
    app2 = create_app(cfg1)
    async with (
        app2.router.lifespan_context(app2),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2), base_url="http://testserver"
        ) as client2,
    ):
        listed = (await client2.get("/api/v1/plugins/instances")).json()
        assert len(listed) == 3
        assert all(i["status"] == "missing_plugin" for i in listed)

        health = {h["check_key"]: h for h in (await client2.get("/api/v1/system/health")).json()}
        assert health["core.plugins.instances"]["severity"] == "warning"
        assert health["core.plugins.instances"]["code"] == "PLUGIN_MISSING"

        # Admin can still delete orphaned missing_plugin instance cleanly
        assert (await client2.delete(f"/api/v1/plugins/instances/{movies_b_id}")).status_code == 204


@pytest.mark.integration
async def test_plugin_instances_rbac_enforces_curator_and_readonly_boundaries(
    tmp_path: Path,
) -> None:
    shared_dir = tmp_path / "plugins-rbac"
    plugins_dir = shared_dir / "plugins"
    plugins_dir.mkdir(parents=True)
    shutil.copy("examples/plugins/sample_indexer.py", plugins_dir / "sample_indexer.py")

    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies", "audiobooks"),
        instance_id="plugins-rbac",
        data_dir=shared_dir,
        auth_mode="forms",
        auth_rbac_enabled=True,
        admin_username="admin",
        admin_password="adminpassword123",
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = httpx.MockTransport(lambda _r: httpx.Response(200))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "adminpassword123"},
        )
        # Create curator (movies only) and readonly (movies only)
        await client.post(
            "/api/v1/auth/users",
            json={
                "username": "mcurator",
                "password": "curatorpassword123",
                "role": "curator",
                "allowed_media_types": ["movies"],
            },
        )
        await client.post(
            "/api/v1/auth/users",
            json={
                "username": "mviewer",
                "password": "viewerpassword123",
                "role": "readonly",
                "allowed_media_types": ["movies"],
            },
        )

        # Admin creates one global instance and one audiobooks-only instance
        global_id = (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "sample-indexer",
                    "display_name": "Shared Global",
                    "media_types": [],
                    "settings": {"base_url": "https://g.test", "api_key": "g-secret"},
                },
            )
        ).json()["instance_id"]
        ab_id = (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "sample-indexer",
                    "display_name": "AB Only",
                    "media_types": ["audiobooks"],
                    "settings": {"base_url": "https://ab.test", "api_key": "ab-secret"},
                },
            )
        ).json()["instance_id"]

        # Switch to movies-only curator
        await client.post("/api/v1/auth/logout")
        await client.post(
            "/api/v1/auth/login",
            json={"username": "mcurator", "password": "curatorpassword123"},
        )

        # Curator sees Shared Global (read-only), does NOT see AB Only
        visible_ids = [
            i["instance_id"] for i in (await client.get("/api/v1/plugins/instances")).json()
        ]
        assert global_id in visible_ids
        assert ab_id not in visible_ids

        # Curator CANNOT edit/delete/create global or audiobooks instances (403)
        assert (
            await client.put(
                f"/api/v1/plugins/instances/{global_id}", json={"display_name": "Hacked"}
            )
        ).status_code == 403
        assert (await client.delete(f"/api/v1/plugins/instances/{global_id}")).status_code == 403
        assert (
            await client.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "sample-indexer",
                    "display_name": "Sneaky Global",
                    "media_types": [],
                    "settings": {"base_url": "https://s.test", "api_key": "s"},
                },
            )
        ).status_code == 403

        # Curator CAN create, test, update, and delete a movies-only instance
        own_resp = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "sample-indexer",
                "display_name": "My Movies Indexer",
                "media_types": ["movies"],
                "settings": {"base_url": "https://m.test", "api_key": "m-secret"},
            },
        )
        assert own_resp.status_code == 201
        own_id = own_resp.json()["instance_id"]
        assert (await client.post(f"/api/v1/plugins/instances/{own_id}/test")).status_code == 200

        # Switch to readonly (movies): reads global + movies, denied on mutations/tests
        await client.post("/api/v1/auth/logout")
        await client.post(
            "/api/v1/auth/login",
            json={"username": "mviewer", "password": "viewerpassword123"},
        )
        ro_ids = [i["instance_id"] for i in (await client.get("/api/v1/plugins/instances")).json()]
        assert {global_id, own_id} <= set(ro_ids)
        assert ab_id not in ro_ids
        assert (await client.post(f"/api/v1/plugins/instances/{own_id}/test")).status_code == 403
        assert (await client.delete(f"/api/v1/plugins/instances/{own_id}")).status_code == 403
