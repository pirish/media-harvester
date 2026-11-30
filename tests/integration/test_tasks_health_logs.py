from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import update
from tests.conftest import make_config
from tests.contract.test_task_queue_contract import MockExternalBrokerBackend

from media_harvester.core.app import create_app
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import TaskRun
from media_harvester.core.tasks.contracts import ScheduledTaskDefinition


@pytest.mark.integration
async def test_manual_task_trigger_singleton_conflict_and_lease_recovery(
    app_factory: Any,
) -> None:
    gate = asyncio.Event()
    executed = 0

    app, client = await app_factory(
        enabled_media_types=("movies",),
        instance_id="tasks-test",
        auth_mode="none",
        process_role="web",  # Drive execution deterministically via process_once / manual checks
    )

    async def slow_task() -> None:
        nonlocal executed
        executed += 1
        await gate.wait()

    await app.state.task_runner.register(
        ScheduledTaskDefinition(
            task_key="movies.slow_job",
            display_name="Slow Movie Job",
            handler=slow_task,
            media_type="movies",
            singleton=True,
            max_attempts=2,
        )
    )

    # First manual trigger succeeds (202 Accepted)
    t1 = await client.post("/api/v1/tasks/movies.slow_job/trigger")
    assert t1.status_code == 202
    run_id = t1.json()["run_id"]
    assert t1.json()["status"] == "queued"

    # Second concurrent trigger of singleton returns 409 Conflict
    t2 = await client.post("/api/v1/tasks/movies.slow_job/trigger")
    assert t2.status_code == 409

    # Claim run and simulate an expired worker lease -> reaper marks interrupted & enqueues retry
    claimed = await app.state.task_runner.backend.claim("dead-worker", lease_seconds=10)
    assert claimed is not None and claimed.run_id == run_id

    async with app.state.db.session() as session:
        await session.execute(
            update(TaskRun)
            .where(TaskRun.run_id == run_id)
            .values(lease_expires_at=utcnow() - timedelta(seconds=30))
        )
        await session.commit()

    gate.set()
    finished = await app.state.task_runner.process_once()
    assert finished is not None
    assert finished.attempt == 2
    assert finished.status == "succeeded"
    assert executed == 1

    runs = (await client.get("/api/v1/tasks/runs?task_key=movies.slow_job")).json()
    statuses = {(r["attempt"], r["status"]) for r in runs}
    assert (1, "interrupted") in statuses
    assert (2, "succeeded") in statuses


@pytest.mark.integration
async def test_sse_events_filtered_by_rbac_permissions(app_factory: Any) -> None:
    app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="sse-rbac",
        auth_mode="forms",
        auth_rbac_enabled=True,
        admin_username="admin",
        admin_password="adminpassword123",
    )

    await client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "adminpassword123"},
    )
    await client.post(
        "/api/v1/auth/users",
        json={
            "username": "moviesonly",
            "password": "userpassword123",
            "role": "readonly",
            "allowed_media_types": ["movies"],
        },
    )
    await client.post("/api/v1/auth/logout")
    await client.post(
        "/api/v1/auth/login",
        json={"username": "moviesonly", "password": "userpassword123"},
    )

    async with app.state.db.session() as session:
        principal = await app.state.auth_service.authenticate_local(
            session,
            username="moviesonly",
            password="userpassword123",
        )
    assert principal is not None

    received: list[str] = []

    async def reader() -> None:
        async for chunk in app.state.event_bus.subscribe(
            principal=principal,
            authz=app.state.authz,
            heartbeat_seconds=5.0,
        ):
            if chunk.startswith(":"):
                continue
            received.append(chunk)
            if len(received) >= 1:
                break

    sub_task = asyncio.create_task(reader())
    await asyncio.sleep(0.05)
    # Publish an audiobooks event (MUST be filtered out) then a movies event (MUST arrive)
    await app.state.event_bus.publish(
        "task.succeeded", {"secret_check": "ab"}, media_type="audiobooks"
    )
    await app.state.event_bus.publish("task.succeeded", {"domain": "movies"}, media_type="movies")
    await asyncio.wait_for(sub_task, timeout=2.0)

    assert len(received) == 1
    assert '"media_type": "movies"' in received[0]
    assert "audiobooks" not in received[0]


@pytest.mark.integration
async def test_unwritable_data_dir_health_check_and_redacted_logs(
    tmp_path: Path, app_factory: Any
) -> None:
    app, client = await app_factory(
        enabled_media_types=("movies",),
        instance_id="health-logs",
        auth_mode="none",
        secret_key="ultra-secret-encryption-key",
    )

    # Store a secret setting and create an API key to ensure neither appears in logs
    created_key = (await client.post("/api/v1/auth/api-keys", json={"label": "LogCheck"})).json()
    raw_key = created_key["raw_key"]

    logs_json = (await client.get("/api/v1/system/logs")).json()
    assert isinstance(logs_json, list)
    dl = await client.get("/api/v1/system/logs/download")
    assert dl.status_code == 200
    assert "ultra-secret-encryption-key" not in dl.text
    assert raw_key not in dl.text

    # Point data_dir to a missing directory and run on-demand health check
    missing_dir = tmp_path / "nonexistent-storage-path"
    app.state.config.data_dir = missing_dir
    health_resp = await client.post("/api/v1/system/health")
    assert health_resp.status_code == 200
    items = {i["check_key"]: i for i in health_resp.json()}
    assert items["core.data_dir_writable"]["severity"] == "error"
    assert items["core.data_dir_writable"]["code"] == "DATA_DIR_MISSING"
    assert items["core.data_dir_writable"]["remediation"]

    # Also test read-only directory if not running as root
    if os.geteuid() != 0:
        ro_dir = tmp_path / "readonly-dir"
        ro_dir.mkdir()
        ro_dir.chmod(0o555)
        try:
            app.state.config.data_dir = ro_dir
            ro_health = await client.post("/api/v1/system/health")
            ro_items = {i["check_key"]: i for i in ro_health.json()}
            assert ro_items["core.data_dir_writable"]["severity"] == "error"
            assert ro_items["core.data_dir_writable"]["code"] == "DATA_DIR_UNWRITABLE"
        finally:
            ro_dir.chmod(0o755)


@pytest.mark.integration
async def test_unreachable_external_broker_surfaces_clear_health_error_on_startup(
    tmp_path: Path,
) -> None:
    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        instance_id="broker-down",
        auth_mode="none",
        task_queue_backend="mock-broker",
    )
    broken_broker = MockExternalBrokerBackend(reachable=False)
    app = create_app(cfg, task_queue_backend=broken_broker)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        assert app.state.task_queue_startup_error is not None
        health = (await client.get("/api/v1/system/health")).json()
        by_key = {h["check_key"]: h for h in health}
        assert by_key["core.task_queue_readiness"]["severity"] == "error"
        assert by_key["core.task_queue_readiness"]["code"] == "BROKER_UNREACHABLE"
        status = (await client.get("/api/v1/system/status")).json()
        assert status["health_summary"] == "error"
