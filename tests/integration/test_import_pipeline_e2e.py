"""End-to-end integration tests for Import Pipeline, Manual Import, Rename & History (T031)."""

from __future__ import annotations

import os
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.downloads.qbittorrent import clear_qbittorrent_session_cache
from media_harvester.core.plugins.contracts import ReleaseCandidate

AppFactory = Callable[..., Coroutine[Any, Any, tuple[FastAPI, httpx.AsyncClient]]]
HASH_TOR = "1234567890abcdef1234567890abcdef12345678"
HASH_UPG = "fedcba0987654321fedcba0987654321fedcba09"
HASH_ARC = "abcdefabcdefabcdefabcdefabcdefabcdefabcd"


def _path_exists(p: Path) -> bool:
    return p.exists()


def _read_file_bytes(p: Path) -> bytes:
    return p.read_bytes()


@pytest.mark.asyncio
async def test_e2e_download_completed_to_hardlink_upgrade_rename_manual_import_and_health(
    tmp_path: Path,
    app_factory: AppFactory,
) -> None:
    clear_qbittorrent_session_cache()
    lib_root = tmp_path / "library"
    recycle_root = tmp_path / "recycle"
    dl_dir = tmp_path / "downloads"
    lib_root.mkdir(parents=True, exist_ok=True)
    recycle_root.mkdir(parents=True, exist_ok=True)
    dl_dir.mkdir(parents=True, exist_ok=True)

    # Create 3 completed download folders: initial WEBDL, upgrade BluRay, and archive-only
    job1_file = dl_dir / "job1" / "The.Matrix.1999.1080p.WEB-DL-GRP.mkv"
    job1_file.parent.mkdir(parents=True, exist_ok=True)
    job1_file.write_bytes(b"initial-webdl-bytes")

    job2_file = dl_dir / "job2" / "The.Matrix.1999.1080p.BluRay-NTb.mkv"
    job2_file.parent.mkdir(parents=True, exist_ok=True)
    job2_file.write_bytes(b"upgraded-bluray-bytes-larger")

    job3_archive = dl_dir / "job3" / "Packed.Movie.2024.rar"
    job3_archive.parent.mkdir(parents=True, exist_ok=True)
    job3_archive.write_bytes(b"rar-archive-bytes")

    qbt_torrents: list[dict[str, Any]] = []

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
            return httpx.Response(200, json=list(qbt_torrents))
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="e2e-import",
        plugins_local_enabled=False,
        import_stability_check_ms=0,
    )

    # 1. Configure Import Settings (root_folder + recycle_bin_path) & qBittorrent client
    set_r = await client.put(
        "/api/v1/movies/import-settings",
        json={
            "root_folder": str(lib_root),
            "recycle_bin_path": str(recycle_root),
            "min_free_space_mb": 1,
            "use_hardlinks": True,
        },
    )
    assert set_r.status_code == 200

    assert (
        await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "qbittorrent",
                "display_name": "qBT E2E",
                "priority": 10,
                "media_types": ["movies"],
                "settings": {
                    "base_url": "http://qbt-e2e.local:8080",
                    "username": "admin",
                    "password": "pw",
                },
            },
        )
    ).status_code == 201

    # 2. Grab initial WEBDL torrent & complete in qBT -> Queue Sync fires auto-import hardlink!
    dl_svc = app.state.download_service
    await dl_svc.grab_release(
        "movies",
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-1",
            title="The.Matrix.1999.1080p.WEB-DL-GRP",
            protocol="torrent",
            magnet_uri=f"magnet:?xt=urn:btih:{HASH_TOR}",
            info_hash=HASH_TOR,
        ),
        media_item_id="movie-matrix",
        is_interactive=True,
        transport=transport,
    )
    qbt_torrents.append(
        {
            "hash": HASH_TOR,
            "name": "The.Matrix.1999.1080p.WEB-DL-GRP",
            "state": "uploading",
            "progress": 1.0,
            "size": 1000,
            "amount_left": 0,
            "eta": 0,
            "category": "harvester-movies",
            "content_path": str(job1_file.parent),
            "ratio": 0.5,
        }
    )
    await dl_svc.sync_queue("movies", transport=transport)

    # Verify imported file exists, shares inode with torrent source, and zero sidecars exist
    hist1 = (await client.get("/api/v1/movies/history?event_type=imported")).json()
    assert len(hist1) == 1
    first_dest = Path(hist1[0]["destination_path"])
    assert _path_exists(first_dest)
    assert os.stat(job1_file).st_ino == os.stat(first_dest).st_ino
    assert [p.name for p in first_dest.parent.iterdir()] == [first_dest.name]

    # 3. Grab BluRay upgrade for same media_item_id -> supersedes old file into recycle bin!
    await dl_svc.grab_release(
        "movies",
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-2",
            title="The.Matrix.1999.1080p.BluRay-NTb",
            protocol="torrent",
            magnet_uri=f"magnet:?xt=urn:btih:{HASH_UPG}",
            info_hash=HASH_UPG,
        ),
        media_item_id="movie-matrix",
        is_interactive=True,
        transport=transport,
    )
    qbt_torrents.append(
        {
            "hash": HASH_UPG,
            "name": "The.Matrix.1999.1080p.BluRay-NTb",
            "state": "uploading",
            "progress": 1.0,
            "size": 2000,
            "amount_left": 0,
            "eta": 0,
            "category": "harvester-movies",
            "content_path": str(job2_file.parent),
            "ratio": 0.5,
        }
    )
    await dl_svc.sync_queue("movies", transport=transport)

    hist_up = (await client.get("/api/v1/movies/history?event_type=upgraded")).json()
    assert len(hist_up) == 1
    assert hist_up[0]["details"]["recycle_bin_path"] is not None
    recycled_file = Path(hist_up[0]["details"]["recycle_bin_path"])
    assert _path_exists(recycled_file)
    assert _read_file_bytes(recycled_file) == b"initial-webdl-bytes"
    assert not _path_exists(first_dest)

    # 4. Library Rename: change file_format -> preview exact diff -> apply -> renamed History
    assert (
        await client.put(
            "/api/v1/movies/naming",
            json={
                "rename_enabled": True,
                "replace_illegal_characters": True,
                "colon_replacement": "space_dash",
                "folder_format": "{Title} ({Year})",
                "file_format": "{Title} - {Quality Title}",
            },
        )
    ).status_code == 200

    rename_prev = (await client.post("/api/v1/movies/library/rename/preview")).json()
    assert len(rename_prev) == 1
    assert rename_prev[0]["will_change"] is True
    expected_target = Path(rename_prev[0]["target_path"])

    rename_exec = (
        await client.post(
            "/api/v1/movies/library/rename",
            json={"file_ids": [rename_prev[0]["file_id"]]},
        )
    ).json()
    assert rename_exec["renamed_count"] == 1
    assert _path_exists(expected_target)

    hist_ren = (await client.get("/api/v1/movies/history?event_type=renamed")).json()
    assert len(hist_ren) == 1

    # 5. Archive-only download -> manual_import_required + ImportPipelineHealthCheck warning!
    await dl_svc.grab_release(
        "movies",
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-3",
            title="Packed.Movie.2024.1080p.BluRay",
            protocol="torrent",
            magnet_uri=f"magnet:?xt=urn:btih:{HASH_ARC}",
            info_hash=HASH_ARC,
        ),
        is_interactive=True,
        transport=transport,
    )
    qbt_torrents.append(
        {
            "hash": HASH_ARC,
            "name": "Packed.Movie.2024.1080p.BluRay",
            "state": "uploading",
            "progress": 1.0,
            "size": 500,
            "amount_left": 0,
            "eta": 0,
            "category": "harvester-movies",
            "content_path": str(job3_archive.parent),
            "ratio": 0.5,
        }
    )
    await dl_svc.sync_queue("movies", transport=transport)

    health = await app.state.health_service.run_all()
    imp_health = next(h for h in health if h.check_key == "core.importing.health")
    assert imp_health.severity == "warning"
    assert imp_health.code == "IMPORT_PIPELINE_BLOCKED"

    # 6. Manual Import scan & execute on a fresh folder with 1 sample + 1 real movie
    manual_dir = tmp_path / "manual_src"
    manual_dir.mkdir(parents=True, exist_ok=True)
    (manual_dir / "Dune.sample.mkv").write_bytes(b"sample-clip")
    real_manual = manual_dir / "Dune.2021.2160p.BluRay.mkv"
    real_manual.write_bytes(b"real-dune-movie-bytes")

    scan_r = await client.post("/api/v1/movies/manual-import/scan", json={"path": str(manual_dir)})
    assert scan_r.status_code == 200
    scanned = scan_r.json()
    by_name = {s["file_name"]: s for s in scanned}
    assert by_name["Dune.sample.mkv"]["classification"] == "sample"
    assert by_name["Dune.2021.2160p.BluRay.mkv"]["classification"] == "media"

    # Verify dry-run Naming Preview matches actual Manual Import destination 100% (SC-003)
    prev_r = await client.post(
        "/api/v1/movies/naming/preview",
        json={
            "title": "Dune: Part One?",
            "year": 2021,
            "quality_title": "Bluray-2160p",
            "extension": ".mkv",
        },
    )
    assert prev_r.status_code == 200
    expected_rel = prev_r.json()["relative_path"]

    exec_r = await client.post(
        "/api/v1/movies/manual-import",
        json={
            "transfer_mode": "hardlink",
            "items": [
                {
                    "source_path": str(real_manual),
                    "title": "Dune: Part One?",
                    "year": 2021,
                    "quality_id": "bluray_2160p",
                }
            ],
        },
    )
    assert exec_r.status_code == 200
    imported = exec_r.json()["imported_files"][0]
    assert imported["relative_path"] == expected_rel
    assert _path_exists(Path(imported["absolute_path"]))


@pytest.mark.asyncio
async def test_optional_postgresql_0005_migration() -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not set")
    cfg = InstanceConfig(
        instance_id="pg-0005-test",
        enabled_media_types=("movies",),
        database_url=pg_url,
        db_schema="harvester_0005_test",
        secret_key="pg-secret",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    db = DatabaseManager(cfg)
    try:
        await check_and_migrate(cfg, db)
    finally:
        await db.dispose()
