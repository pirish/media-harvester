"""Integration tests for Queue Sync lifecycle, Recovery, Seeding-Safe Cleanup & Delay Promotion.

Covers T032, SC-003, SC-004, and Clarification Q1/Q3/Q4.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.db.models import TrackedDownload
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.downloads.qbittorrent import clear_qbittorrent_session_cache
from media_harvester.core.plugins.contracts import ReleaseCandidate, ReleasePayload

HASH_1 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
HASH_2 = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

AppFactory = Callable[..., Coroutine[Any, Any, tuple[FastAPI, httpx.AsyncClient]]]


@pytest.mark.asyncio
async def test_queue_lifecycle_path_mapping_health_and_seeding_safe_removal(
    tmp_path: Path,
    app_factory: AppFactory,
) -> None:
    clear_qbittorrent_session_cache()
    local_dir = tmp_path / "nas-movies" / "The.Matrix.1999"
    local_dir.mkdir(parents=True, exist_ok=True)

    qbt_state: dict[str, Any] = {
        "torrents": [
            {
                "hash": HASH_1,
                "name": "The.Matrix.1999",
                "state": "downloading",
                "progress": 0.45,
                "size": 1_000_000,
                "amount_left": 550_000,
                "eta": 90,
                "category": "harvester-movies",
                "content_path": "/remote-dl/movies/The.Matrix.1999",
                "ratio": 0.0,
            }
        ],
        "deleted_hashes": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/v2/auth/login"):
            return httpx.Response(200, text="Ok.", headers={"Set-Cookie": "SID=s1; Path=/"})
        if path.endswith("/api/v2/app/webapiVersion"):
            return httpx.Response(200, text="2.9.3")
        if path.endswith("/api/v2/torrents/add"):
            return httpx.Response(200, text="Ok.")
        if path.endswith("/api/v2/torrents/info"):
            if request.url.params.get("hashes"):
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=list(qbt_state["torrents"]))
        if path.endswith("/api/v2/torrents/delete"):
            body = request.content.decode("utf-8")
            qbt_state["deleted_hashes"].append(body)
            qbt_state["torrents"] = []
            return httpx.Response(200, text="")
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="lifecycle",
        plugins_local_enabled=False,
    )

    completed_events: list[TrackedDownloadDTO] = []

    async def _on_completed(item: TrackedDownloadDTO) -> None:
        completed_events.append(item)

    dl_svc = app.state.download_service
    dl_svc.register_completion_listener(_on_completed)

    # Verify zero Queue Sync scheduled tasks for disabled domains (Principle III)
    tasks_resp = await client.get("/api/v1/tasks")
    assert tasks_resp.status_code == 200
    task_keys = {t["task_key"] for t in tasks_resp.json()}
    assert "movies.queue_sync" in task_keys
    assert "audiobooks.queue_sync" in task_keys
    assert "tv.queue_sync" not in task_keys
    assert "music.queue_sync" not in task_keys
    assert "books.queue_sync" not in task_keys

    # Register qBittorrent with opt-in remove_completed=True
    r = await client.post(
        "/api/v1/plugins/instances",
        json={
            "plugin_id": "qbittorrent",
            "display_name": "qBT Opt-In",
            "priority": 10,
            "media_types": ["movies"],
            "settings": {
                "base_url": "http://qbt-box.local:8080",
                "username": "admin",
                "password": "pw",
                "remove_completed": True,
            },
        },
    )
    assert r.status_code == 201

    tracked = await dl_svc.grab_release(
        "movies",
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-1",
            title="The.Matrix.1999",
            protocol="torrent",
            magnet_uri=f"magnet:?xt=urn:btih:{HASH_1}",
            info_hash=HASH_1,
        ),
        is_interactive=True,
        transport=transport,
    )
    assert tracked.status == "queued"

    # Sync 1: downloading
    s1 = await dl_svc.sync_queue("movies", transport=transport)
    assert s1.clients_polled == 1

    # Sync 2: client finishes download (still seeding), NO Remote Path Mapping yet ->
    # remote path /remote-dl/movies/The.Matrix.1999 is inaccessible -> import_blocked + SC-004!
    qbt_state["torrents"][0]["state"] = "uploading"
    qbt_state["torrents"][0]["progress"] = 1.0
    qbt_state["torrents"][0]["amount_left"] = 0
    s2 = await dl_svc.sync_queue("movies", transport=transport)
    assert s2.import_blocked == 1

    health_items = await app.state.health_service.run_all()
    path_check = next(h for h in health_items if h.check_key == "core.downloads.paths")
    assert path_check.severity == "warning"
    assert path_check.code == "DOWNLOAD_PATH_UNMAPPED"

    # Add Remote Path Mapping pointing /remote-dl/movies/ -> tmp_path/nas-movies/
    async with app.state.db.session() as session:
        await dl_svc.create_remote_path_mapping(
            session,
            host="qbt-box.local",
            remote_path="/remote-dl/movies/",
            local_path=str(tmp_path / "nas-movies"),
        )

    # Sync 3: path now maps to existing local_dir -> completed_pending_import + listener fired!
    s3 = await dl_svc.sync_queue("movies", transport=transport)
    assert s3.completed_ready == 1
    assert len(completed_events) == 1
    assert completed_events[0].mapped_local_path == str(local_dir)

    health_after = await app.state.health_service.run_all()
    path_check_ok = next(h for h in health_after if h.check_key == "core.downloads.paths")
    assert path_check_ok.severity == "ok"

    # Downstream importer marks importing -> imported
    imp1 = await dl_svc.mark_importing(tracked.download_id)
    assert imp1 is not None and imp1.status == "importing"
    imp2 = await dl_svc.mark_imported(tracked.download_id, transport=transport)
    assert imp2 is not None and imp2.status == "imported"

    # Sync 4: Torrent imported, remove_completed=True, still uploading (seeding_complete=False)
    # -> MUST NOT delete from qBittorrent (Clarification Q1 / Principle VI)!
    await dl_svc.sync_queue("movies", transport=transport)
    assert qbt_state["deleted_hashes"] == []

    # Sync 5: qBittorrent transitions to pausedUP (seeding_complete=True) -> NOW removed!
    qbt_state["torrents"][0]["state"] = "pausedUP"
    await dl_svc.sync_queue("movies", transport=transport)
    assert len(qbt_state["deleted_hashes"]) == 1


@pytest.mark.asyncio
async def test_failed_download_auto_blocklist_fallback_orphan_and_delay_promotion(
    app_factory: AppFactory,
) -> None:
    clear_qbittorrent_session_cache()
    sab_state: dict[str, Any] = {
        "history_slots": [
            {
                "nzo_id": "SABnzbd_nzo_bad",
                "name": "Bad.Release.2024",
                "status": "Failed",
                "bytes": 1_234_567,
                "category": "harvester-movies",
                "storage": "",
                "fail_message": "Unpacking failed, CRC error",
            }
        ],
        "queue_slots": [],
        "deleted_ids": [],
    }

    qbt_orphans: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host or ""
        if "sab" in host:
            mode = request.url.params.get("mode", "")
            if mode == "version":
                return httpx.Response(200, json={"version": "4.2.1"})
            if mode in ("get_cats", "get_config"):
                return httpx.Response(200, json={"categories": ["*", "harvester-movies"]})
            if mode in ("addfile", "addurl"):
                return httpx.Response(
                    200, json={"status": True, "nzo_ids": ["SABnzbd_nzo_bad"]}
                )
            if request.url.params.get("name") == "delete":
                sab_state["deleted_ids"].append(request.url.params.get("value"))
                return httpx.Response(200, json={"status": True})
            if mode == "queue":
                return httpx.Response(200, json={"queue": {"slots": sab_state["queue_slots"]}})
            if mode == "history":
                return httpx.Response(200, json={"history": {"slots": sab_state["history_slots"]}})
        if "qbt" in host:
            path = request.url.path
            if path.endswith("/api/v2/auth/login"):
                return httpx.Response(200, text="Ok.", headers={"Set-Cookie": "SID=s2; Path=/"})
            if path.endswith("/api/v2/app/webapiVersion"):
                return httpx.Response(200, text="2.9.3")
            if path.endswith("/api/v2/torrents/add"):
                return httpx.Response(200, text="Ok.")
            if path.endswith("/api/v2/torrents/info"):
                if request.url.params.get("hashes"):
                    return httpx.Response(200, json=[])
                return httpx.Response(200, json=list(qbt_orphans))
        return httpx.Response(200, json={"status": True})

    transport = httpx.MockTransport(handler)
    app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="recovery",
        plugins_local_enabled=False,
    )

    fallback_calls: list[tuple[MediaType, str]] = []

    async def _fake_fallback(media_type: MediaType, failed_item: TrackedDownloadDTO) -> None:
        fallback_calls.append((media_type, failed_item.release_title))

    dl_svc = app.state.download_service
    dl_svc.register_fallback_search_listener(_fake_fallback)

    await client.post(
        "/api/v1/plugins/instances",
        json={
            "plugin_id": "sabnzbd",
            "display_name": "SAB Recovery",
            "priority": 10,
            "media_types": ["movies"],
            "settings": {"base_url": "http://sab.local:8080", "api_key": "k"},
        },
    )
    await client.post(
        "/api/v1/plugins/instances",
        json={
            "plugin_id": "qbittorrent",
            "display_name": "qBT Delay",
            "priority": 20,
            "media_types": ["movies"],
            "settings": {
                "base_url": "http://qbt.local:8080",
                "username": "admin",
                "password": "pw",
            },
        },
    )
    # Create Delay Profile preferring usenet with 15m torrent delay
    dp_r = await client.post(
        "/api/v1/movies/delay-profiles",
        json={
            "name": "Prefer Usenet",
            "order_index": 10,
            "preferred_protocol": "usenet",
            "usenet_delay_minutes": 0,
            "torrent_delay_minutes": 15,
            "tags": ["prefer-usenet"],
        },
    )
    assert dp_r.status_code == 201

    # 1. Grab NZB -> Sync sees SABnzbd Failed history -> auto-blocklists + triggers fallback
    nzb_bytes = b"<nzb><file subject='Bad'/></nzb>"
    bad_cand = ReleaseCandidate(
        indexer_id="idx-nzb",
        guid="bad-guid-1",
        title="Bad.Release.2024",
        protocol="usenet",
        size_bytes=1_234_567,
    )
    await dl_svc.grab_release(
        "movies",
        bad_cand,
        media_item_id="movie-42",
        is_interactive=True,
        direct_payload=ReleasePayload(
            kind="nzb_bytes",
            content_bytes=nzb_bytes,
            filename="bad.nzb",
            size_bytes=len(nzb_bytes),
        ),
        transport=transport,
    )
    sync_res = await dl_svc.sync_queue("movies", transport=transport)
    assert sync_res.failed_handled == 1
    assert fallback_calls == [("movies", "Bad.Release.2024")]

    async with app.state.db.session() as session:
        bl = await dl_svc.blocklist_service.list_entries(session, "movies")
        assert len(bl) == 1
        assert bl[0].release_guid == "bad-guid-1"
        assert "CRC error" in bl[0].reason

    # 2. Automatic torrent grab with tag is held in pending_delay
    delayed = await dl_svc.grab_release(
        "movies",
        ReleaseCandidate(
            indexer_id="idx-tor",
            guid="tor-delayed-1",
            title="Delayed.Torrent.2024",
            protocol="torrent",
            magnet_uri=f"magnet:?xt=urn:btih:{HASH_2}",
            info_hash=HASH_2,
        ),
        media_item_id="movie-99",
        is_interactive=False,
        tags=["prefer-usenet"],
        transport=transport,
    )
    assert delayed.status == "pending_delay"
    assert delayed.delay_until is not None

    # Fast-forward delay_until into the past -> next Queue Sync promotes it to queued
    async with app.state.db.session() as session:
        row = await session.get(TrackedDownload, delayed.download_id)
        assert row is not None
        row.delay_until = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()

    promo_res = await dl_svc.sync_queue("movies", transport=transport)
    assert promo_res.promoted_from_delay == 1

    # 3. Orphan detection: manually-added torrent under harvester-movies category surfaces as orphan
    qbt_orphans.append(
        {
            "hash": "cccccccccccccccccccccccccccccccccccccccc",
            "name": "Manually.Added.Movie.2024",
            "state": "downloading",
            "progress": 0.25,
            "size": 2_000_000,
            "amount_left": 1_500_000,
            "eta": 300,
            "category": "harvester-movies",
            "content_path": "/dl/Manually.Added.Movie.2024",
            "ratio": 0.0,
        }
    )
    orphan_res = await dl_svc.sync_queue("movies", transport=transport)
    assert orphan_res.orphans_detected == 1
    async with app.state.db.session() as session:
        q_items = await dl_svc.list_queue(session, "movies")
        orphan_item = next(q for q in q_items if q.release_title == "Manually.Added.Movie.2024")
        assert orphan_item.is_orphan is True

    # Manual remove with blocklist=True + search_for_replacement=True
    removed = await dl_svc.remove_queue_item(
        "movies",
        delayed.download_id,
        blocklist=True,
        search_for_replacement=True,
        delete_files=False,
        transport=transport,
    )
    assert removed is True
    assert any(title == "Delayed.Torrent.2024" for _, title in fallback_calls)


@pytest.mark.asyncio
async def test_optional_postgresql_0004_migration() -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not set")
    cfg = InstanceConfig(
        instance_id="pg-0004-test",
        enabled_media_types=("movies",),
        database_url=pg_url,
        db_schema="harvester_0004_test",
        secret_key="pg-secret",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    db = DatabaseManager(cfg)
    try:
        await check_and_migrate(cfg, db)
    finally:
        await db.dispose()
