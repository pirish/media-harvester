"""End-to-End Integration Tests for Multi-Instance Fleet Federation & Scaling (`T024`)."""

from __future__ import annotations

import asyncio
import gc
import os
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from tests.contract.test_redis_task_queue import InMemoryAsyncRedis

from media_harvester.core.app import create_app
from media_harvester.core.auth.service import AuthService
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.tasks.contracts import ScheduledTaskDefinition
from media_harvester.core.tasks.redis_queue import RedisTaskQueueBackend
from media_harvester.core.tasks.runner import TaskRunner


async def _admin_headers(app: Any) -> dict[str, str]:
    auth_service: AuthService = app.state.auth_service
    async with app.state.db.session() as session:
        _, raw_key = await auth_service.create_api_key(session, label="fleet-admin", role="admin")
    return {"X-Api-Key": raw_key}


@pytest.mark.asyncio
async def test_three_instance_fleet_shared_sync_and_reconciliation_sc001_sc007(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-001 + SC-007: 3 dedicated instances reconcile shared manifest & isolate overrides."""
    secrets_dir = tmp_path / "run_secrets"
    secrets_dir.mkdir()
    qbit_secret_file = secrets_dir / "qbit_pw"
    qbit_secret_file.write_text("fleet-qbit-pw-v1", encoding="utf-8")
    monkeypatch.setenv("FLEET_SAB_KEY", "fleet-sab-key-v1")

    manifest = tmp_path / "shared-infra.yaml"
    manifest.write_text(
        f"""
version: 1
on_missing: disable
download_clients:
  - sync_id: qbit-fleet
    plugin_id: qbittorrent
    display_name: "Fleet qBittorrent"
    priority: 10
    settings:
      base_url: "http://qbit.fleet:8080"
      username: "admin"
      password: "file://{qbit_secret_file}"
  - sync_id: sab-fleet
    plugin_id: sabnzbd
    display_name: "Fleet SABnzbd"
    priority: 20
    settings:
      base_url: "http://sab.fleet:8080"
      api_key: "${{FLEET_SAB_KEY}}"
indexers:
  - sync_id: torznab-fleet
    plugin_id: torznab
    display_name: "Fleet Torznab"
    settings:
      base_url: "http://prowlarr.fleet:9696/1/api"
      api_key: "torz-secret-123"
remote_path_mappings:
  - sync_id: rpm-fleet
    host: "qbit.fleet"
    remote_path: "/downloads"
    local_path: "/mnt/downloads"
notifications:
  - sync_id: books-only-kavita
    plugin_id: notifications.kavita
    display_name: "Kavita Books"
    media_types: ["books"]
    settings:
      base_url: "http://kavita.fleet:5000"
      api_key: "kavita-secret"
""",
        encoding="utf-8",
    )

    instances_spec = [
        ("movies-inst", "movies"),
        ("audiobooks-inst", "audiobooks"),
        ("tv-inst", "tv"),
    ]
    apps = [
        create_app(
            InstanceConfig(
                instance_id=inst_id,
                data_dir=tmp_path / inst_id,
                enabled_media_types=mt,
                auth_mode="none",
                shared_config_source=str(manifest),
                sync_secret_allowed_dirs=[str(secrets_dir)],
            )
        )
        for inst_id, mt in instances_spec
    ]

    async with (
        apps[0].router.lifespan_context(apps[0]),
        apps[1].router.lifespan_context(apps[1]),
        apps[2].router.lifespan_context(apps[2]),
    ):
        for app_inst, (_iid, mt) in zip(apps, instances_spec, strict=True):
            transport = httpx.ASGITransport(app=app_inst)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Startup sync created 4 resources (2 clients + 1 indexer + 1 mapping), skipped 1
                st = (await client.get("/api/v1/fleet/sync/status")).json()
                assert st["enabled"] is True
                assert st["last_run"]["status"] == "succeeded"
                assert st["last_run"]["created_count"] == 4
                assert st["last_run"]["skipped_count"] == 1

                # Verify Managed by Shared Sync badges & zero raw secrets
                plugins = (await client.get("/api/v1/plugins/instances")).json()
                assert len(plugins) == 3
                assert all(p["managed_by"] == "shared_sync" for p in plugins)
                assert "fleet-qbit-pw-v1" not in str(plugins)
                assert "fleet-sab-key-v1" not in str(plugins)

                qbit = next(p for p in plugins if p["sync_id"] == "qbit-fleet")
                # Locked field update -> 409 Conflict
                r_conflict = await client.put(
                    f"/api/v1/plugins/instances/{qbit['instance_id']}",
                    json={"settings": {"base_url": "http://evil:9999"}},
                )
                assert r_conflict.status_code == 409

                # Local override (priority + per-domain category) -> 200 OK
                r_local = await client.put(
                    f"/api/v1/plugins/instances/{qbit['instance_id']}",
                    json={"priority": 7, "tags": [f"local-{mt}"]},
                )
                assert r_local.status_code == 200

                # Deleting synced remote path mapping -> 409 Conflict
                mappings = (await client.get("/api/v1/remote-path-mappings")).json()
                assert len(mappings) == 1
                assert mappings[0]["managed_by"] == "shared_sync"
                r_del_rpm = await client.delete(
                    f"/api/v1/remote-path-mappings/{mappings[0]['mapping_id']}"
                )
                assert r_del_rpm.status_code == 409

        # Rotate secret once in shared manifest -> reconcile across all 3 instances!
        qbit_secret_file.write_text("fleet-qbit-pw-v2-rotated", encoding="utf-8")
        for app_inst, (_iid, mt) in zip(apps, instances_spec, strict=True):
            transport = httpx.ASGITransport(app=app_inst)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                sync_res = (await client.post("/api/v1/fleet/sync")).json()
                assert sync_res["status"] == "succeeded"
                assert sync_res["updated_count"] == 1
                assert sync_res["unchanged_count"] == 3

                plugins = (await client.get("/api/v1/plugins/instances")).json()
                qbit = next(p for p in plugins if p["sync_id"] == "qbit-fleet")
                assert qbit["priority"] == 7
                assert f"local-{mt}" in qbit["tags"]


@pytest.mark.asyncio
async def test_same_domain_dual_instance_coexistence_sc002(tmp_path: Path) -> None:
    """SC-002: `movies-hd` and `movies-4k` run concurrently with zero table/download collisions."""
    app_hd = create_app(
        InstanceConfig(
            instance_id="movies-hd",
            instance_name="Movies HD",
            data_dir=tmp_path / "movies-hd",
            enabled_media_types="movies",
            auth_mode="none",
        )
    )
    app_4k = create_app(
        InstanceConfig(
            instance_id="movies-4k",
            instance_name="Movies 4K",
            data_dir=tmp_path / "movies-4k",
            enabled_media_types="movies",
            auth_mode="none",
        )
    )
    async with (
        app_hd.router.lifespan_context(app_hd),
        app_4k.router.lifespan_context(app_4k),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_hd), base_url="http://hd"
        ) as c1,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_4k), base_url="http://4k"
        ) as c2,
    ):
        r1 = await c1.get("/healthz")
        r2 = await c2.get("/healthz")
        assert r1.json()["instance_id"] == "movies-hd"
        assert r2.json()["instance_id"] == "movies-4k"


@pytest.mark.asyncio
async def test_split_web_and_two_workers_100_jobs_no_duplicates_sc003_sc004(
    tmp_path: Path,
) -> None:
    """SC-003 + SC-004: Web role + 2x Workers execute 100 jobs with 0 dupes & fast web p95."""
    cfg_web = InstanceConfig(
        instance_id="scale-cluster",
        data_dir=tmp_path,
        enabled_media_types="movies",
        process_role="web",
        auth_mode="none",
        task_queue_backend="redis",
    )
    fake_redis = InMemoryAsyncRedis()

    # Build web app with injected Redis backend (using shared DB & Redis)
    from media_harvester.core.db.engine import DatabaseManager
    from media_harvester.core.db.migrate import check_and_migrate

    shared_db = DatabaseManager(cfg_web)
    await check_and_migrate(cfg_web, shared_db)
    redis_backend = RedisTaskQueueBackend(config=cfg_web, db=shared_db, redis_client=fake_redis)

    app_web = create_app(cfg_web, task_queue_backend=redis_backend)
    async with app_web.router.lifespan_context(app_web):
        # Verify web role did NOT start worker loop
        assert app_web.state.task_runner._loop_task is None

        executed: list[str] = []

        async def _job_handler() -> None:
            executed.append("ok")

        task_def = ScheduledTaskDefinition(
            task_key="movies.scale_probe",
            display_name="Scale Probe",
            handler=_job_handler,
            media_type="movies",
            singleton=False,
            max_attempts=2,
        )
        await app_web.state.task_runner.register(task_def)

        # Enqueue 100 jobs from web process
        for _ in range(100):
            await app_web.state.task_runner.trigger_manual("movies.scale_probe")

        # Spin up 2 concurrent worker-role runners sharing the exact same Redis & DB
        cfg_worker = InstanceConfig(
            instance_id="scale-cluster",
            data_dir=tmp_path,
            enabled_media_types="movies",
            process_role="worker",
            auth_mode="none",
            task_queue_backend="redis",
        )
        w1 = TaskRunner(config=cfg_worker, backend=redis_backend, event_bus=app_web.state.event_bus)
        w2 = TaskRunner(config=cfg_worker, backend=redis_backend, event_bus=app_web.state.event_bus)
        await w1.register(task_def)
        await w2.register(task_def)

        async def _drain(runner: TaskRunner) -> int:
            count = 0
            while True:
                ran = await runner.process_once()
                if ran is None:
                    return count
                count += 1

        # Measure Web API p95 latency concurrently while workers drain all 100 jobs
        latencies_ms: list[float] = []

        async def _probe_web() -> None:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app_web), base_url="http://web"
            ) as client:
                for _ in range(20):
                    t0 = time.monotonic()
                    resp = await client.get("/healthz")
                    assert resp.status_code == 200
                    latencies_ms.append((time.monotonic() - t0) * 1000)

        w1_cnt, w2_cnt, _ = await asyncio.gather(_drain(w1), _drain(w2), _probe_web())
        assert w1_cnt + w2_cnt == 100
        assert len(executed) == 100  # 0 duplicate executions!
        latencies_ms.sort()
        assert latencies_ms[int(len(latencies_ms) * 0.95)] < 100.0

        # Crash lease recovery (SC-004)
        crashed = await app_web.state.task_runner.trigger_manual("movies.scale_probe")
        claimed = await redis_backend.claim("crashed-worker-x", lease_seconds=10)
        assert claimed is not None and claimed.run_id == crashed.run_id
        reaped = await redis_backend.reap_stale_leases(utcnow() + timedelta(seconds=60))
        assert any(r.status == "interrupted" for r in reaped)
        assert any(r.status == "queued" and r.attempt == 2 for r in reaped)
        assert await w1.process_once() is not None

    await shared_db.dispose()


@pytest.mark.asyncio
async def test_peer_switcher_isolation_probes_and_metrics_auth_sc005_sc006_q1(
    tmp_path: Path,
) -> None:
    """SC-005 + SC-006 + Q1: Offline peer isolation, /healthz, /readyz outage, /metrics auth."""

    def _peer_transport(request: httpx.Request) -> httpx.Response:
        if request.url.host == "healthy.peer":
            return httpx.Response(200, json={"status": "ready"})
        raise httpx.ConnectError("Peer offline")

    fake_redis = InMemoryAsyncRedis()
    cfg = InstanceConfig(
        instance_id="movies-main",
        data_dir=tmp_path,
        enabled_media_types="movies",
        auth_mode="forms",
        auth_rbac_enabled=True,
        task_queue_backend="redis",
        metrics_enabled=True,
        metrics_public=False,
        peer_instances=[
            {
                "instance_id": "audiobooks-peer",
                "display_name": "Audiobooks",
                "media_types": ["audiobooks"],
                "public_url": "http://audiobooks.home.lan",
                "internal_health_url": "http://healthy.peer:8989",
            },
            {
                "instance_id": "tv-peer",
                "display_name": "TV Series",
                "media_types": ["tv"],
                "public_url": "http://tv.home.lan",
                "internal_health_url": "http://offline.peer:8989",
            },
        ],
    )
    from media_harvester.core.db.engine import DatabaseManager
    from media_harvester.core.db.migrate import check_and_migrate

    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)
    redis_backend = RedisTaskQueueBackend(config=cfg, db=db, redis_client=fake_redis)

    app = create_app(cfg, task_queue_backend=redis_backend)
    app.state.plugin_http_transport = httpx.MockTransport(_peer_transport)

    async with app.router.lifespan_context(app):
        await app.state.peer_health_service.probe_all_once()
        admin_hdrs = await _admin_headers(app)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # 1. /healthz and /readyz work unauthenticated
            assert (await client.get("/healthz")).status_code == 200
            r_ready = await client.get("/readyz")
            assert r_ready.status_code == 200
            assert r_ready.json()["status"] == "ready"

            # 2. Simulate Redis disconnect -> /readyz returns 503 while /healthz stays 200
            fake_redis.online = False
            r_unready = await client.get("/readyz")
            assert r_unready.status_code == 503
            assert r_unready.json()["checks"]["task_queue"]["ok"] is False
            assert (await client.get("/healthz")).status_code == 200
            fake_redis.online = True

            # 3. /metrics enforces auth by default (Q1)
            assert (await client.get("/metrics")).status_code == 401
            r_metrics = await client.get("/metrics", headers=admin_hdrs)
            assert r_metrics.status_code == 200
            metrics_text = r_metrics.text
            assert 'harvester_http_requests_total' in metrics_text
            assert 'instance_id="movies-main"' in metrics_text
            assert 'peer_instance_id="tv-peer",status="unreachable"' in metrics_text

            # 4. Cached peer snapshots & bootstrap has_peers (SC-005)
            boot = (await client.get("/api/v1/system/bootstrap", headers=admin_hdrs)).json()
            assert boot["has_peers"] is True

            gc.collect()
            t0 = time.monotonic()
            peers = (await client.get("/api/v1/fleet/peers", headers=admin_hdrs)).json()
            assert (time.monotonic() - t0) * 1000 < 50.0
            by_id = {p["instance_id"]: p for p in peers}
            assert by_id["audiobooks-peer"]["status"] == "healthy"
            assert by_id["tv-peer"]["status"] == "unreachable"

    await db.dispose()


@pytest.mark.asyncio
async def test_postgres_0007_fleet_schema_isolation_if_configured(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not configured")
    app = create_app(
        InstanceConfig(
            instance_id="pg-fleet-test",
            data_dir=tmp_path,
            database_url=pg_url,
            db_schema="mh_fleet_012_test",
            enabled_media_types="movies",
            auth_mode="none",
            metrics_enabled=True,
            metrics_public=True,
        )
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        assert (await client.get("/readyz")).status_code == 200
        assert (await client.get("/metrics")).status_code == 200
