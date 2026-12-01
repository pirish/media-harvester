"""Integration tests for Download Client Orchestration APIs (T031, T036, SC-002, SC-005)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from media_harvester.core.downloads.qbittorrent import clear_qbittorrent_session_cache
from media_harvester.core.plugins.contracts import ReleaseCandidate, ReleasePayload

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_HASH = "11223344556677889900aabbccddeeff11223344"

AppFactory = Callable[..., Coroutine[Any, Any, tuple[FastAPI, httpx.AsyncClient]]]


def _mock_orchestration_transport() -> tuple[httpx.MockTransport, dict[str, Any]]:
    state: dict[str, Any] = {
        "qbt_primary_fail": False,
        "qbt_primary_adds": 0,
        "qbt_backup_adds": 0,
        "sab_adds": 0,
        "torrents_by_category": {},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host or ""
        path = request.url.path

        if "qbt-primary" in host or "qbt-backup" in host or "qbt-shared" in host:
            if "qbt-primary" in host and state["qbt_primary_fail"]:
                return httpx.Response(500, text="Primary qBittorrent offline")
            if path.endswith("/api/v2/auth/login"):
                return httpx.Response(200, text="Ok.", headers={"Set-Cookie": "SID=ok; Path=/"})
            if path.endswith("/api/v2/app/webapiVersion"):
                return httpx.Response(200, text="2.9.3")
            if path.endswith("/api/v2/torrents/categories"):
                return httpx.Response(
                    200,
                    json={
                        "harvester-movies": {"name": "harvester-movies"},
                        "movies-a": {"name": "movies-a"},
                        "movies-b": {"name": "movies-b"},
                    },
                )
            if path.endswith("/api/v2/torrents/add"):
                if "qbt-primary" in host:
                    state["qbt_primary_adds"] += 1
                elif "qbt-backup" in host:
                    state["qbt_backup_adds"] += 1
                return httpx.Response(200, text="Ok.")
            if path.endswith("/api/v2/torrents/info"):
                cat = request.url.params.get("category")
                hashes = request.url.params.get("hashes")
                if hashes:
                    return httpx.Response(200, json=[])
                if cat:
                    return httpx.Response(200, json=state["torrents_by_category"].get(cat, []))
                all_items: list[dict[str, Any]] = []
                for items in state["torrents_by_category"].values():
                    all_items.extend(items)
                return httpx.Response(200, json=all_items)
            return httpx.Response(200, text="Ok.")

        if "sab" in host:
            mode = request.url.params.get("mode", "")
            if mode == "version":
                return httpx.Response(200, json={"version": "4.2.1"})
            if mode in ("get_cats", "get_config"):
                return httpx.Response(200, json={"categories": ["*", "harvester-movies"]})
            if mode in ("addfile", "addurl"):
                state["sab_adds"] += 1
                return httpx.Response(
                    200, json={"status": True, "nzo_ids": [f"SABnzbd_nzo_{state['sab_adds']}"]}
                )
            if mode == "queue":
                return httpx.Response(200, json={"queue": {"slots": []}})
            if mode == "history":
                return httpx.Response(200, json={"history": {"slots": []}})
            return httpx.Response(200, json={"status": True})

        if "transmission" in host:
            if request.headers.get("X-Transmission-Session-Id") != "tr-sid":
                return httpx.Response(409, headers={"X-Transmission-Session-Id": "tr-sid"})
            body = json.loads(request.content.decode("utf-8"))
            method = body.get("method")
            if method == "session-get":
                return httpx.Response(
                    200, json={"result": "success", "arguments": {"version": "4.0.5"}}
                )
            if method == "torrent-add":
                return httpx.Response(
                    200,
                    json={
                        "result": "success",
                        "arguments": {
                            "torrent-added": {"id": 1, "hashString": SAMPLE_HASH, "name": "DropIn"}
                        },
                    },
                )
            if method == "torrent-get":
                return httpx.Response(
                    200,
                    json={"result": "success", "arguments": {"torrents": []}},
                )
            return httpx.Response(200, json={"result": "success", "arguments": {}})

        return httpx.Response(404, text="unknown host")

    return httpx.MockTransport(handler), state


@pytest.mark.asyncio
async def test_grab_protocol_routing_failover_and_disabled_domain_404(
    app_factory: AppFactory,
) -> None:
    clear_qbittorrent_session_cache()
    app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="orch-api",
        plugins_local_enabled=False,
    )
    transport, state = _mock_orchestration_transport()

    # Built-in download clients appear in plugin catalog
    cat_resp = await client.get("/api/v1/plugins?category=download_clients")
    assert cat_resp.status_code == 200
    ids = {p["plugin_id"] for p in cat_resp.json()}
    assert {"qbittorrent", "sabnzbd"}.issubset(ids)

    # Create primary qBT (priority 10), backup qBT (priority 20), SABnzbd (15)
    r1 = await client.post(
        "/api/v1/plugins/instances",
        json={
            "plugin_id": "qbittorrent",
            "display_name": "Primary qBT",
            "priority": 10,
            "media_types": ["movies"],
            "settings": {
                "base_url": "http://qbt-primary.local:8080",
                "username": "admin",
                "password": "pw1",
            },
        },
    )
    assert r1.status_code == 201
    qbt_primary_id = r1.json()["instance_id"]

    r2 = await client.post(
        "/api/v1/plugins/instances",
        json={
            "plugin_id": "qbittorrent",
            "display_name": "Backup qBT",
            "priority": 20,
            "media_types": ["movies"],
            "settings": {
                "base_url": "http://qbt-backup.local:8080",
                "username": "admin",
                "password": "pw2",
            },
        },
    )
    assert r2.status_code == 201

    r3 = await client.post(
        "/api/v1/plugins/instances",
        json={
            "plugin_id": "sabnzbd",
            "display_name": "Primary SAB",
            "priority": 15,
            "media_types": ["movies"],
            "settings": {
                "base_url": "http://sab.local:8080",
                "api_key": "sab-secret",
            },
        },
    )
    assert r3.status_code == 201

    # List download clients shows opt-in cleanup defaults (remove_completed=False)
    dl_list = await client.get("/api/v1/download-clients?media_type=movies")
    assert dl_list.status_code == 200
    summaries = dl_list.json()
    assert len(summaries) == 3
    assert all(s["remove_completed"] is False for s in summaries)
    assert all(s["remove_failed"] is False for s in summaries)

    # Disabled domain returns 404 on every download endpoint (Principle III)
    for method, url in [
        ("POST", "/api/v1/tv/grab"),
        ("GET", "/api/v1/tv/queue"),
        ("POST", "/api/v1/tv/queue/sync"),
        ("GET", "/api/v1/tv/blocklist"),
        ("GET", "/api/v1/tv/delay-profiles"),
        ("GET", "/api/v1/tv/download-history"),
    ]:
        resp = await client.request(method, url)
        assert resp.status_code == 404, f"Expected 404 for {method} {url}"

    # Protocol routing + priority failover via DownloadOrchestrationService with mock transport
    dl_service = app.state.download_service
    test_res, cats = await dl_service.test_client(qbt_primary_id, transport=transport)
    assert test_res.ok is True
    assert "harvester-movies" in cats

    # 1. Torrent routes to primary qBT
    torrent_cand = ReleaseCandidate(
        indexer_id="idx-1",
        guid="g-torrent-1",
        title="The.Matrix.1999.1080p",
        protocol="torrent",
        magnet_uri=f"magnet:?xt=urn:btih:{SAMPLE_HASH}",
        info_hash=SAMPLE_HASH,
    )
    t_res = await dl_service.grab_release(
        "movies",
        torrent_cand,
        is_interactive=True,
        transport=transport,
    )
    assert t_res.client_name == "Primary qBT"
    assert state["qbt_primary_adds"] == 1

    # 2. Primary qBT fails -> automatic failover to Backup qBT
    state["qbt_primary_fail"] = True
    torrent_cand2 = ReleaseCandidate(
        indexer_id="idx-1",
        guid="g-torrent-2",
        title="Inception.2010.1080p",
        protocol="torrent",
        magnet_uri="magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        info_hash="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    )
    t_failover = await dl_service.grab_release(
        "movies",
        torrent_cand2,
        is_interactive=True,
        transport=transport,
    )
    assert t_failover.client_name == "Backup qBT"
    assert state["qbt_backup_adds"] == 1

    # 3. Usenet candidate routes to SABnzbd
    nzb_bytes = b"<nzb><file subject='Dune'/></nzb>"
    usenet_cand = ReleaseCandidate(
        indexer_id="idx-2",
        guid="g-nzb-1",
        title="Dune.2021.2160p",
        protocol="usenet",
        download_url="http://nzb.example/dune.nzb",
    )
    u_res = await dl_service.grab_release(
        "movies",
        usenet_cand,
        is_interactive=True,
        direct_payload=ReleasePayload(
            kind="nzb_bytes",
            content_bytes=nzb_bytes,
            filename="dune.nzb",
            size_bytes=len(nzb_bytes),
        ),
        transport=transport,
    )
    assert u_res.client_name == "Primary SAB"
    assert state["sab_adds"] == 1


@pytest.mark.asyncio
async def test_shared_download_server_category_isolation_sc002(
    app_factory: AppFactory,
) -> None:
    """Two separate Media Harvester instances sharing one qBittorrent server stay isolated."""
    clear_qbittorrent_session_cache()
    transport, state = _mock_orchestration_transport()
    state["torrents_by_category"] = {
        "movies-a": [
            {
                "hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "name": "InstanceA.Movie",
                "state": "downloading",
                "progress": 0.5,
                "size": 1000,
                "amount_left": 500,
                "eta": 60,
                "category": "movies-a",
                "content_path": "/dl/a/InstanceA.Movie",
                "ratio": 0.0,
            }
        ],
        "movies-b": [
            {
                "hash": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                "name": "InstanceB.Movie",
                "state": "downloading",
                "progress": 0.8,
                "size": 2000,
                "amount_left": 400,
                "eta": 30,
                "category": "movies-b",
                "content_path": "/dl/b/InstanceB.Movie",
                "ratio": 0.0,
            }
        ],
    }

    app_a, client_a = await app_factory(
        enabled_media_types=("movies",),
        instance_id="inst-a",
        plugins_local_enabled=False,
    )
    app_b, client_b = await app_factory(
        enabled_media_types=("movies",),
        instance_id="inst-b",
        plugins_local_enabled=False,
    )

    for client, cat in [(client_a, "movies-a"), (client_b, "movies-b")]:
        r = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "qbittorrent",
                "display_name": f"Shared qBT ({cat})",
                "priority": 10,
                "media_types": ["movies"],
                "settings": {
                    "base_url": "http://qbt-shared.local:8080",
                    "username": "admin",
                    "password": "pw",
                    "category_movies": cat,
                },
            },
        )
        assert r.status_code == 201

    await app_a.state.download_service.sync_queue("movies", transport=transport)
    await app_b.state.download_service.sync_queue("movies", transport=transport)

    async with app_a.state.db.session() as sa, app_b.state.db.session() as sb:
        q_a = await app_a.state.download_service.list_queue(sa, "movies")
        q_b = await app_b.state.download_service.list_queue(sb, "movies")

    assert [item.release_title for item in q_a] == ["InstanceA.Movie"]
    assert [item.release_title for item in q_b] == ["InstanceB.Movie"]


@pytest.mark.asyncio
async def test_remote_path_mapping_rbac_and_custom_dropin_sc005(
    tmp_path: Path,
    app_factory: AppFactory,
) -> None:
    data_dir = tmp_path / "rbac-dropin"
    plugins_dir = data_dir / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        REPO_ROOT / "examples" / "plugins" / "custom_transmission_client.py",
        plugins_dir / "custom_transmission_client.py",
    )

    app, admin_client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="rbac-dropin",
        data_dir=data_dir,
        auth_mode="forms",
        auth_rbac_enabled=True,
        plugins_local_enabled=True,
    )
    transport, _ = _mock_orchestration_transport()

    setup_r = await admin_client.post(
        "/api/v1/auth/setup",
        json={"username": "admin", "password": "AdminPassword123!"},
    )
    assert setup_r.status_code == 201

    user_r = await admin_client.post(
        "/api/v1/auth/users",
        json={
            "username": "curator1",
            "password": "CuratorPassword123!",
            "role": "curator",
            "allowed_media_types": ["movies"],
        },
    )
    assert user_r.status_code == 201

    # Admin creates Remote Path Mapping
    rpm_create = await admin_client.post(
        "/api/v1/remote-path-mappings",
        json={
            "host": "transmission.local",
            "remote_path": "/downloads/",
            "local_path": "/mnt/local-downloads/",
        },
    )
    assert rpm_create.status_code == 201
    mapping_id = rpm_create.json()["mapping_id"]

    # Drop-in custom-transmission-client discovered & configurable via API
    catalog = await admin_client.get("/api/v1/plugins?category=download_clients")
    assert catalog.status_code == 200
    assert "custom-transmission-client" in {p["plugin_id"] for p in catalog.json()}

    inst_r = await admin_client.post(
        "/api/v1/plugins/instances",
        json={
            "plugin_id": "custom-transmission-client",
            "display_name": "Community Transmission",
            "priority": 10,
            "media_types": ["movies"],
            "settings": {
                "base_url": "http://transmission.local:9091",
                "rpc_path": "/transmission/rpc",
                "username": "rpc",
                "password": "secret",
            },
        },
    )
    assert inst_r.status_code == 201

    # Curator can read Remote Path Mappings (200) but CANNOT create or delete (403)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as curator_client:
        login_r = await curator_client.post(
            "/api/v1/auth/login",
            json={"username": "curator1", "password": "CuratorPassword123!"},
        )
        assert login_r.status_code == 200

        list_r = await curator_client.get("/api/v1/remote-path-mappings")
        assert list_r.status_code == 200
        assert len(list_r.json()) == 1

        forbidden_create = await curator_client.post(
            "/api/v1/remote-path-mappings",
            json={"host": "x", "remote_path": "/a", "local_path": "/b"},
        )
        assert forbidden_create.status_code == 403

        forbidden_delete = await curator_client.delete(
            f"/api/v1/remote-path-mappings/{mapping_id}"
        )
        assert forbidden_delete.status_code == 403

    # Grab torrent through drop-in custom-transmission-client with seed limits requested
    grabbed = await app.state.download_service.grab_release(
        "movies",
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-tr-1",
            title="DropIn.Movie.2024",
            protocol="torrent",
            magnet_uri=f"magnet:?xt=urn:btih:{SAMPLE_HASH}",
            info_hash=SAMPLE_HASH,
            seed_ratio=2.0,
            seed_time_minutes=1440,
        ),
        is_interactive=True,
        transport=transport,
    )
    assert grabbed.client_name == "Community Transmission"
    assert grabbed.status == "queued"
