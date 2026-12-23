"""End-to-End Async ASGI Integration Tests for Media-Cron Integration (`014`)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import PluginInstance, TrackedDownload
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.notifications.plugins.media_cron import sign_media_cron_webhook


@pytest.mark.asyncio
async def test_media_cron_delegated_lifecycle_push_deconfliction_and_fencing_e2e(
    tmp_path: Path,
) -> None:
    """SC-001/002/003/004/005/007: Standalone, delegated import, push wake-up, deconfliction."""
    push_calls: list[tuple[dict[str, str], bytes]] = []
    webhook_secret = "E2E-PUSH-SECRET-99"
    fail_push = False

    def _mock_http(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "media-cron.local" in url:
            if fail_push:
                return httpx.Response(503, text="worker offline")
            push_calls.append((dict(request.headers), bytes(request.content)))
            return httpx.Response(202, json={"ok": True, "accepted": True})
        if "themoviedb.org" in url and "/movie/693134" in url:
            return httpx.Response(
                200,
                json={
                    "id": 693134,
                    "imdb_id": "tt15239678",
                    "title": "Dune: Part Two",
                    "original_title": "Dune: Part Two",
                    "release_date": "2024-03-01",
                    "runtime": 166,
                    "overview": "Paul Atreides unites with Chani and the Fremen.",
                    "status": "Released",
                    "genres": [{"name": "Science Fiction"}],
                    "alternative_titles": {"titles": []},
                    "release_dates": {"results": []},
                },
            )
        return httpx.Response(200, json={"ok": True})

    cfg = InstanceConfig(
        instance_id="mc-e2e-1",
        instance_name="Homelab Harvester",
        data_dir=tmp_path,
        enabled_media_types="movies,books",
        auth_mode="none",
        process_role="web",
        metrics_enabled=True,
        metrics_public=True,
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = httpx.MockTransport(_mock_http)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # 1. Verify protocol negotiation 426 Upgrade Required on incompatible version
        r_426 = await client.get(
            "/api/v1/integrations/media-cron/handshake",
            headers={"X-Integration-Protocol": "99"},
        )
        assert r_426.status_code == 426
        assert r_426.headers["x-integration-protocol"] == "1"

        # 2. Standalone mode health check has zero Media-Cron warnings (`SC-001`)
        health_before = (await client.get("/api/v1/system/health")).json()
        mc_health = next(
            h for h in health_before if h["check_key"] == "media_cron.worker_health"
        )
        assert mc_health["severity"] == "ok"

        # Verify split process_role="web" registered reaper as disabled (`U2`)
        tasks_list = (await client.get("/api/v1/tasks")).json()
        reaper_task = next(
            t for t in tasks_list if t["task_key"] == "core.media_cron_lease_reaper"
        )
        assert reaper_task["enabled"] is False

        # 3. Configure Movies root folder + enable Media-Cron delegation for Movies ONLY
        movies_root = tmp_path / "lib_movies"
        movies_root.mkdir()
        recycle_dir = tmp_path / "recycle_movies"
        recycle_dir.mkdir()
        r_imp = await client.put(
            "/api/v1/movies/import-settings",
            json={
                "root_folder": str(movies_root),
                "recycle_bin_path": str(recycle_dir),
                "execution_mode": "media_cron",
                "media_cron_options": {
                    "validate_integrity": True,
                    "purge_junk": True,
                    "purge_samples": True,
                    "relocate_seed_enabled": True,
                    "relocate_seed_target_path": "/downloads/seeding/movies",
                    "relocate_seed_completion_tag": "imported",
                    "auto_add_untracked_adhoc": False,
                    "max_attempts": 3,
                    "lease_seconds": 900,
                },
            },
        )
        assert r_imp.status_code == 200
        assert r_imp.json()["execution_mode"] == "media_cron"

        # Configure optional Media-Cron push webhook target
        r_push = await client.post(
            "/api/v1/notifications/targets",
            json={
                "plugin_id": "notifications.media_cron",
                "display_name": "Media-Cron Wakeup",
                "triggers": ["on_delegated_job_ready"],
                "debounce_seconds": 0.0,
                "settings": {
                    "transport": "webhook",
                    "webhook_url": "http://media-cron.local:8990/hooks/harvester",
                    "webhook_secret": webhook_secret,
                },
            },
        )
        assert r_push.status_code == 201
        assert webhook_secret not in r_push.text

        # local_cli is rejected when HARVESTER_ALLOW_CUSTOM_SCRIPTS=false
        r_cli_denied = await client.post(
            "/api/v1/notifications/targets",
            json={
                "plugin_id": "notifications.media_cron",
                "display_name": "Blocked CLI",
                "triggers": ["on_delegated_job_ready"],
                "settings": {
                    "transport": "local_cli",
                    "local_cli_binary": "/usr/local/bin/media-cron",
                },
            },
        )
        assert r_cli_denied.status_code == 403

        # 4. Worker handshake & heartbeat
        r_hs = await client.get(
            "/api/v1/integrations/media-cron/handshake",
            headers={"X-Integration-Protocol": "1"},
        )
        assert r_hs.status_code == 200
        assert r_hs.json()["delegated_media_types"] == ["movies"]
        assert "tv" not in r_hs.json()["enabled_media_types"]

        r_hb = await client.post(
            "/api/v1/integrations/media-cron/workers/heartbeat",
            json={
                "worker_id": "mc-worker-1",
                "hostname": "nas-01",
                "version": "0.5.0",
                "mode": "listener",
                "supported_media_types": ["movies", "books"],
                "capabilities": ["native_transfer", "container_integrity", "torrent_relocate"],
            },
            headers={"X-Integration-Protocol": "1"},
        )
        assert r_hb.status_code == 200

        # 5. Seed a completed torrent download (with subtitle companion) & existing old file
        dl_dir = tmp_path / "downloads" / "Dune.Part.Two.2024"
        dl_dir.mkdir(parents=True)
        src_mkv = dl_dir / "Dune.Part.Two.2024.2160p.mkv"
        src_mkv.write_bytes(b"fake-mkv-payload")
        sub_dir = dl_dir / "Subs"
        sub_dir.mkdir()
        (sub_dir / "en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n", encoding="utf-8")

        from media_harvester.core.db.models import TrackedLibraryFile

        async with app.state.db.session() as session:
            session.add(
                TrackedLibraryFile(
                    file_id="old-dune-1080p",
                    media_type="movies",
                    media_item_id="mov-dune-2",
                    title="Dune: Part Two",
                    year=2024,
                    relative_path="Dune Part Two (2024)/old.mkv",
                    absolute_path=str(movies_root / "Dune Part Two (2024)" / "old.mkv"),
                    quality_id="bluray-1080p",
                    release_title="Dune.Part.Two.2024.1080p.mkv",
                    size_bytes=10,
                    transfer_mode="hardlink",
                    imported_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            session.add(
                PluginInstance(
                    instance_id="qbit-main",
                    plugin_id="qbittorrent",
                    category="download_clients",
                    display_name="qBittorrent Main",
                    enabled=True,
                    settings_json="{}",
                )
            )
            await session.flush()
            session.add(
                TrackedDownload(
                    download_id="dl-dune-2",
                    media_type="movies",
                    media_item_id="mov-dune-2",
                    client_instance_id="qbit-main",
                    client_name="qbittorrent",
                    external_download_id="9f86d081884c7d65",
                    info_hash="9f86d081884c7d65",
                    protocol="torrent",
                    release_title="Dune.Part.Two.2024.2160p.WEBDL.mkv",
                    category="harvester-movies",
                    status="completed_pending_import",
                    mapped_local_path=str(dl_dir),
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            await session.commit()

        tracked = TrackedDownloadDTO(
            download_id="dl-dune-2",
            media_type="movies",
            media_item_id="mov-dune-2",
            client_instance_id="qbit-main",
            client_name="qbittorrent",
            external_download_id="9f86d081884c7d65",
            info_hash="9f86d081884c7d65",
            protocol="torrent",
            release_title="Dune.Part.Two.2024.2160p.WEBDL.mkv",
            category="harvester-movies",
            status="completed_pending_import",
            mapped_local_path=str(dl_dir),
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        imp_res = await app.state.import_service.handle_completed_download(tracked)
        assert imp_res.status == "delegated"
        await app.state.notification_service.flush_pending()

        # Verify signed wake-up push was emitted (`SC-003`)
        assert len(push_calls) == 1
        p_headers, p_body = push_calls[0]
        assert p_headers["x-harvester-event"] == "media_cron.job_available"
        assert p_headers["x-harvester-signature"] == sign_media_cron_webhook(
            webhook_secret, p_headers["x-harvester-timestamp"], p_body
        )

        # 6. Managed-downloads deconfliction snapshot (`SC-005`) & disabled domain 404 (`SC-007`)
        r_snap = await client.get(
            "/api/v1/integrations/media-cron/managed-downloads?media_types=movies"
        )
        assert r_snap.status_code == 200
        assert any(
            d["external_download_id"] == "9f86d081884c7d65"
            for d in r_snap.json()["active_downloads"]
        )
        r_disabled = await client.get(
            "/api/v1/integrations/media-cron/managed-downloads?media_types=tv"
        )
        assert r_disabled.status_code == 404

        # 7. Concurrent worker claims: exactly one worker claims the job (`SC-004`)
        c1, c2 = await asyncio.gather(
            client.post(
                "/api/v1/integrations/media-cron/jobs/claim",
                json={"worker_id": "mc-worker-1", "media_types": ["movies"]},
            ),
            client.post(
                "/api/v1/integrations/media-cron/jobs/claim",
                json={"worker_id": "mc-worker-2", "media_types": ["movies"]},
            ),
        )
        assert c1.status_code == 200 and c2.status_code == 200
        total_claimed = c1.json()["jobs"] + c2.json()["jobs"]
        assert len(total_claimed) == 1
        job = total_claimed[0]
        assert job["processing_directives"]["relocate_seed"]["enabled"] is True
        assert job["processing_directives"]["suppress_media_server_notify"] is True
        assert any(
            m["media_role"] == "subtitle" for m in job["destination"]["file_mappings"]
        )

        # Claiming transitions linked TrackedDownload to importing (`T039`)
        async with app.state.db.session() as session:
            dl_after_claim = await session.get(TrackedDownload, "dl-dune-2")
            assert dl_after_claim is not None and dl_after_claim.status == "importing"

        # 8. Job heartbeat extends lease & updates queue progress; completion validates read-only
        r_jhb = await client.post(
            f"/api/v1/integrations/media-cron/jobs/{job['job_id']}/heartbeat",
            json={
                "worker_id": "mc-worker-1",
                "lease_token": job["lease_token"],
                "current_phase": "transferring",
                "progress_percent": 75.0,
            },
        )
        assert r_jhb.status_code == 200
        async with app.state.db.session() as session:
            dl_after_hb = await session.get(TrackedDownload, "dl-dune-2")
            assert dl_after_hb is not None and dl_after_hb.progress_percent == 75.0

        # Destination outside root folder -> 422
        r_bad_path = await client.post(
            f"/api/v1/integrations/media-cron/jobs/{job['job_id']}/complete",
            json={
                "worker_id": "mc-worker-1",
                "lease_token": job["lease_token"],
                "idempotency_key": "cmp-bad-1",
                "imported_files": [
                    {
                        "source_path": str(src_mkv),
                        "destination_path": "/etc/passwd",
                    }
                ],
            },
        )
        assert r_bad_path.status_code == 422

        # Place valid file inside movies_root and complete
        dest_mkv = movies_root / "Dune Part Two (2024)" / "Dune Part Two (2024).mkv"
        dest_mkv.parent.mkdir(parents=True)
        dest_mkv.write_bytes(b"fake-mkv-payload")

        complete_payload = {
            "worker_id": "mc-worker-1",
            "lease_token": job["lease_token"],
            "idempotency_key": "cmp-dune-1",
            "imported_files": [
                {
                    "source_path": str(src_mkv),
                    "destination_path": str(dest_mkv),
                    "size_bytes": 16,
                    "transfer_strategy_used": "native",
                }
            ],
            "recycled_files": [
                {
                    "existing_file_id": "old-dune-1080p",
                    "original_path": str(movies_root / "Dune Part Two (2024)" / "old.mkv"),
                    "recycle_bin_path": str(recycle_dir / "old.mkv"),
                }
            ],
            "torrent_relocation": {
                "relocated": True,
                "new_location": "/downloads/seeding/movies",
                "tag_applied": "imported",
                "paused": False,
            },
        }
        r_cmp = await client.post(
            f"/api/v1/integrations/media-cron/jobs/{job['job_id']}/complete",
            json=complete_payload,
        )
        assert r_cmp.status_code == 200
        assert r_cmp.json()["idempotent_replay"] is False
        assert len(r_cmp.json()["imported_file_ids"]) == 1

        # Recycled file removed & active seeding torrent kept imported (`T038`/`T040`)
        async with app.state.db.session() as session:
            assert await session.get(TrackedLibraryFile, "old-dune-1080p") is None
            dl_done = await session.get(TrackedDownload, "dl-dune-2")
            assert dl_done is not None and dl_done.status == "imported"

        # Exact replay returns idempotent_replay=True with zero duplicate files
        r_cmp_replay = await client.post(
            f"/api/v1/integrations/media-cron/jobs/{job['job_id']}/complete",
            json=complete_payload,
        )
        assert r_cmp_replay.status_code == 200
        assert r_cmp_replay.json()["idempotent_replay"] is True
        assert r_cmp_replay.json()["imported_file_ids"] == r_cmp.json()["imported_file_ids"]

        # 9. Unreachable push trigger does NOT lose durable jobs (`SC-003`)
        fail_push = True
        async with app.state.db.session() as session:
            session.add(
                TrackedDownload(
                    download_id="dl-pull-only",
                    media_type="movies",
                    client_instance_id="qbit-main",
                    client_name="qbittorrent",
                    external_download_id="hash-pull-only",
                    protocol="torrent",
                    release_title="Arrival.2016.1080p.mkv",
                    category="harvester-movies",
                    status="completed_pending_import",
                    mapped_local_path=str(src_mkv),
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            await session.commit()
        tracked2 = TrackedDownloadDTO(
            download_id="dl-pull-only",
            media_type="movies",
            client_instance_id="qbit-main",
            client_name="qbittorrent",
            external_download_id="hash-pull-only",
            protocol="torrent",
            release_title="Arrival.2016.1080p.mkv",
            category="harvester-movies",
            status="completed_pending_import",
            mapped_local_path=str(src_mkv),
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        await app.state.import_service.handle_completed_download(tracked2)
        c_pull = await client.post(
            "/api/v1/integrations/media-cron/jobs/claim",
            json={"worker_id": "mc-worker-1", "media_types": ["movies"]},
        )
        assert len(c_pull.json()["jobs"]) == 1

        # 10. Download removed while job is leased -> cancels job & rejects late callback (`C1`)
        pull_job = c_pull.json()["jobs"][0]
        await app.state.media_cron_service.cancel_jobs_for_download(
            "dl-pull-only", reason="User deleted download"
        )
        r_late = await client.post(
            f"/api/v1/integrations/media-cron/jobs/{pull_job['job_id']}/complete",
            json={
                "worker_id": "mc-worker-1",
                "lease_token": pull_job["lease_token"],
                "idempotency_key": "cmp-late-1",
                "imported_files": [
                    {"source_path": str(src_mkv), "destination_path": str(dest_mkv)}
                ],
            },
        )
        assert r_late.status_code == 409

        # 11. Late callback superseded by a newer library upgrade returns 409 (`T038`)
        from datetime import timedelta

        async with app.state.db.session() as session:
            session.add(
                TrackedDownload(
                    download_id="dl-superseded",
                    media_type="movies",
                    media_item_id="mov-superseded",
                    client_instance_id="qbit-main",
                    client_name="qbittorrent",
                    external_download_id="hash-sup",
                    protocol="torrent",
                    release_title="Arrival.2016.720p.mkv",
                    category="harvester-movies",
                    status="completed_pending_import",
                    mapped_local_path=str(src_mkv),
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            await session.commit()
        tracked_sup = TrackedDownloadDTO(
            download_id="dl-superseded",
            media_type="movies",
            media_item_id="mov-superseded",
            client_instance_id="qbit-main",
            client_name="qbittorrent",
            external_download_id="hash-sup",
            protocol="torrent",
            release_title="Arrival.2016.720p.mkv",
            category="harvester-movies",
            status="completed_pending_import",
            mapped_local_path=str(src_mkv),
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        await app.state.import_service.handle_completed_download(tracked_sup)
        c_sup = await client.post(
            "/api/v1/integrations/media-cron/jobs/claim",
            json={"worker_id": "mc-worker-1", "media_types": ["movies"]},
        )
        sup_job = c_sup.json()["jobs"][0]
        # Simulate newer library upgrade imported after sup_job was created
        async with app.state.db.session() as session:
            session.add(
                TrackedLibraryFile(
                    file_id="newer-upgrade-2160p",
                    media_type="movies",
                    media_item_id="mov-superseded",
                    title="Arrival",
                    relative_path="Arrival/Arrival.2160p.mkv",
                    absolute_path=str(movies_root / "Arrival" / "Arrival.2160p.mkv"),
                    quality_id="webdl-2160p",
                    release_title="Arrival.2016.2160p.mkv",
                    size_bytes=16,
                    transfer_mode="hardlink",
                    source_download_id="dl-newer-upgrade",
                    imported_at=utcnow() + timedelta(seconds=5),
                    updated_at=utcnow() + timedelta(seconds=5),
                )
            )
            await session.commit()
        r_sup_late = await client.post(
            f"/api/v1/integrations/media-cron/jobs/{sup_job['job_id']}/complete",
            json={
                "worker_id": "mc-worker-1",
                "lease_token": sup_job["lease_token"],
                "idempotency_key": "cmp-sup-late",
                "imported_files": [
                    {"source_path": str(src_mkv), "destination_path": str(dest_mkv)}
                ],
            },
        )
        assert r_sup_late.status_code == 409

        # Metrics endpoint includes new Media-Cron counters
        m_resp = await client.get("/metrics")
        assert m_resp.status_code == 200
        assert "media_harvester_media_cron_jobs_total" in m_resp.text


@pytest.mark.asyncio
async def test_adhoc_intake_review_triage_admin_rbac_and_shared_sync_e2e(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """US4/US5/US6: Ad-hoc default manual vs opt-in auto-add (unmonitored), reviews, RBAC."""
    monkeypatch.setenv("MC_SYNC_SECRET", "SYNC-MC-PUSH-SECRET")
    manifest = tmp_path / "shared-infra.yaml"
    manifest.write_text(
        """
version: 1
on_missing: disable
notifications:
  - sync_id: fleet-mc-push
    plugin_id: notifications.media_cron
    display_name: "Fleet Media-Cron Push"
    triggers: ["on_delegated_job_ready"]
    settings:
      transport: "webhook"
      webhook_url: "http://media-cron.local:8990/hooks/harvester"
      webhook_secret: "${MC_SYNC_SECRET}"
""",
        encoding="utf-8",
    )

    def _mock_tmdb(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "themoviedb.org" in url and "/movie/872585" in url:
            return httpx.Response(
                200,
                json={
                    "id": 872585,
                    "imdb_id": "tt15398776",
                    "title": "Oppenheimer",
                    "original_title": "Oppenheimer",
                    "release_date": "2023-07-21",
                    "runtime": 180,
                    "overview": "J. Robert Oppenheimer story.",
                    "status": "Released",
                    "genres": [{"name": "Drama"}],
                    "alternative_titles": {"titles": []},
                    "release_dates": {"results": []},
                },
            )
        return httpx.Response(200, json={"ok": True})

    cfg = InstanceConfig(
        instance_id="mc-adhoc-e2e",
        instance_name="AdHoc Box",
        data_dir=tmp_path / "data",
        enabled_media_types="movies",
        auth_mode="forms",
        auth_rbac_enabled=True,
        shared_config_source=str(manifest),
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = httpx.MockTransport(_mock_tmdb)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # Create admin, curator (movies), and readonly API keys
        async with app.state.db.session() as session:
            _, admin_key = await app.state.auth_service.create_api_key(
                session, label="admin-key", role="admin"
            )
            _, curator_key = await app.state.auth_service.create_api_key(
                session, label="mc-worker-key", role="curator", allowed_media_types=["movies"]
            )
            _, readonly_key = await app.state.auth_service.create_api_key(
                session, label="ro-key", role="readonly", allowed_media_types=["movies"]
            )

        admin_h = {"X-Api-Key": admin_key, "X-Integration-Protocol": "1"}
        worker_h = {"X-Api-Key": curator_key, "X-Integration-Protocol": "1"}
        ro_h = {"X-Api-Key": readonly_key, "X-Integration-Protocol": "1"}

        # Shared Config Sync reconciled notifications.media_cron with secret masked
        targets = (await client.get("/api/v1/notifications/targets", headers=admin_h)).json()
        assert any(t["plugin_id"] == "notifications.media_cron" for t in targets)
        assert "SYNC-MC-PUSH-SECRET" not in json.dumps(targets)

        # RBAC: readonly denied on worker routes; curator denied on admin routes & push triggers
        assert (
            await client.get("/api/v1/integrations/media-cron/handshake", headers=ro_h)
        ).status_code == 403
        assert (
            await client.get("/api/v1/integrations/media-cron/status", headers=worker_h)
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/notifications/targets",
                headers=worker_h,
                json={
                    "plugin_id": "notifications.media_cron",
                    "display_name": "Curator Blocked Push",
                    "triggers": ["on_delegated_job_ready"],
                    "settings": {
                        "transport": "webhook",
                        "webhook_url": "http://media-cron.local:8990/hooks/harvester",
                        "webhook_secret": "curator-secret",
                    },
                },
            )
        ).status_code == 403
        assert (
            await client.get("/api/v1/integrations/media-cron/handshake", headers=worker_h)
        ).status_code == 200

        # Configure TMDB + Movies root folder
        await client.post(
            "/api/v1/plugins/instances",
            headers=admin_h,
            json={
                "plugin_id": "core.metadata.tmdb",
                "display_name": "TMDB",
                "settings": {"api_key": "tmdb-test-key"},
            },
        )
        movies_root = tmp_path / "movies_lib"
        movies_root.mkdir()
        await client.post(
            "/api/v1/movies/root-folders",
            headers=admin_h,
            json={"path": str(movies_root), "label": "Movies", "is_default": True},
        )
        await client.put(
            "/api/v1/movies/import-settings",
            headers=admin_h,
            json={"root_folder": str(movies_root)},
        )

        # 1. Default auto_add_untracked_adhoc=False -> untracked item held for Manual Import
        staged_file = tmp_path / "staging" / "Oppenheimer (2023).mkv"
        staged_file.parent.mkdir()
        staged_file.write_bytes(b"movie-bytes")
        r_untracked = await client.post(
            "/api/v1/integrations/media-cron/adhoc-intake",
            headers=worker_h,
            json={
                "worker_id": "mc-nas-1",
                "idempotency_key": "adhoc-opp-manual",
                "media_type": "movies",
                "disposition": "staged_for_import",
                "files": [{"path": str(staged_file), "size_bytes": 11}],
                "detected_metadata": {
                    "title": "Oppenheimer",
                    "year": 2023,
                    "external_ids": {"tmdb_id": "872585"},
                },
            },
        )
        assert r_untracked.status_code == 200
        assert r_untracked.json()["status"] == "manual_import_required"
        assert r_untracked.json()["auto_created"] is False

        # 2. Opt in auto_add_untracked_adhoc=True -> already_organized auto-creates UNMONITORED
        await client.put(
            "/api/v1/movies/import-settings",
            headers=admin_h,
            json={
                "root_folder": str(movies_root),
                "media_cron_options": {"auto_add_untracked_adhoc": True},
            },
        )
        org_file = movies_root / "Oppenheimer (2023)" / "Oppenheimer (2023).mkv"
        org_file.parent.mkdir(parents=True)
        org_file.write_bytes(b"movie-bytes")
        r_auto = await client.post(
            "/api/v1/integrations/media-cron/adhoc-intake",
            headers=worker_h,
            json={
                "worker_id": "mc-nas-1",
                "idempotency_key": "adhoc-opp-auto",
                "media_type": "movies",
                "disposition": "already_organized",
                "files": [{"path": str(org_file), "size_bytes": 11}],
                "detected_metadata": {
                    "title": "Oppenheimer",
                    "year": 2023,
                    "external_ids": {"tmdb_id": "872585"},
                },
            },
        )
        assert r_auto.status_code == 200
        assert r_auto.json()["status"] == "imported"
        assert r_auto.json()["auto_created"] is True

        # Verify auto-created movie is UNMONITORED by default (Session 2026-12-23)
        lib = (await client.get("/api/v1/movies/library", headers=admin_h)).json()
        assert len(lib) == 1
        assert lib[0]["title"] == "Oppenheimer"
        assert lib[0]["monitored"] is False

        # Idempotent replay
        r_auto_replay = await client.post(
            "/api/v1/integrations/media-cron/adhoc-intake",
            headers=worker_h,
            json={
                "worker_id": "mc-nas-1",
                "idempotency_key": "adhoc-opp-auto",
                "media_type": "movies",
                "disposition": "already_organized",
                "files": [{"path": str(org_file), "size_bytes": 11}],
                "detected_metadata": {"title": "Oppenheimer"},
            },
        )
        assert r_auto_replay.status_code == 200
        assert r_auto_replay.json()["idempotent_replay"] is True

        # Disabled domain returns 404
        r_dis = await client.post(
            "/api/v1/integrations/media-cron/adhoc-intake",
            headers=worker_h,
            json={
                "worker_id": "mc-nas-1",
                "idempotency_key": "adhoc-disabled-books",
                "media_type": "books",
                "disposition": "staged_for_import",
                "files": [{"path": str(staged_file)}],
            },
        )
        assert r_dis.status_code == 404

        # 3. External review escalation, status sync & admin dismiss (`SC-006`, `U1`)
        r_rev = await client.post(
            "/api/v1/integrations/media-cron/review-events",
            headers=worker_h,
            json={
                "worker_id": "mc-nas-1",
                "review_item_id": "rev_bad_1",
                "event_type": "corrupt_container",
                "media_type_guess": "movies",
                "source_path": "/downloads/bad.mkv",
                "review_path": "/review/bad.mkv",
                "reason": "Corrupt header",
            },
        )
        assert r_rev.status_code == 201
        assert r_rev.json()["notification_dispatched"] is True

        r_status = await client.get("/api/v1/integrations/media-cron/status", headers=admin_h)
        assert r_status.status_code == 200
        assert r_status.json()["open_review_count"] >= 1

        # Admin dismiss by external review_item_id works (`U1`)
        r_dis_rev = await client.post(
            "/api/v1/integrations/media-cron/review-items/rev_bad_1/dismiss",
            headers=admin_h,
        )
        assert r_dis_rev.status_code == 200
        assert r_dis_rev.json()["status"] == "dismissed"


@pytest.mark.asyncio
async def test_postgres_0009_media_cron_migration_if_configured(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not configured")
    app = create_app(
        InstanceConfig(
            instance_id="pg-mc-014",
            data_dir=tmp_path,
            database_url=pg_url,
            db_schema="mh_mc_014_test",
            enabled_media_types="movies",
            auth_mode="none",
        )
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        resp = await client.get("/api/v1/integrations/media-cron/status")
        assert resp.status_code == 200
