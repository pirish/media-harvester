from __future__ import annotations

import asyncio
import shutil
import time
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import update
from tests.conftest import make_config

from media_harvester.core.app import create_app
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import PluginHealthState
from media_harvester.core.plugins.contracts import PluginExecutionPolicy
from media_harvester.core.plugins.guard import PluginCircuitOpenError, PluginExecutionError
from media_harvester.core.plugins.http import PluginRateLimitError


@pytest.mark.integration
async def test_fault_isolation_parallel_overhead_circuit_persistence_and_manual_reset(
    tmp_path: Path,
) -> None:
    shared_dir = tmp_path / "fault-iso"
    plugins_dir = shared_dir / "plugins"
    plugins_dir.mkdir(parents=True)
    shutil.copy("examples/plugins/sample_indexer.py", plugins_dir / "sample_indexer.py")

    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        instance_id="fault-iso",
        data_dir=shared_dir,
        auth_mode="none",
        plugin_circuit_failure_threshold=3,
        plugin_circuit_base_cooldown_seconds=60,
        plugin_circuit_max_cooldown_seconds=300,
    )
    app1 = create_app(cfg)
    async with (
        app1.router.lifespan_context(app1),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app1), base_url="http://testserver"
        ) as client1,
    ):
        bad_id = (
            await client1.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "sample-indexer",
                    "display_name": "Flaky Tracker",
                    "settings": {"base_url": "https://flaky.test", "api_key": "flaky-secret"},
                },
            )
        ).json()["instance_id"]
        good_id = (
            await client1.post(
                "/api/v1/plugins/instances",
                json={
                    "plugin_id": "sample-indexer",
                    "display_name": "Healthy Tracker",
                    "settings": {"base_url": "https://good.test", "api_key": "good-secret"},
                },
            )
        ).json()["instance_id"]

        guard = app1.state.plugin_guard
        fast_policy = PluginExecutionPolicy(
            timeout_seconds=0.05,
            circuit_failure_threshold=3,
            circuit_base_cooldown_seconds=60,
            circuit_max_cooldown_seconds=300,
        )

        async def healthy_op() -> str:
            await asyncio.sleep(0.01)
            return "ok"

        async def hanging_op() -> str:
            await asyncio.sleep(5.0)
            return "never"

        async def crashing_op() -> str:
            raise KeyError("unexpected field with flaky-secret")

        # SC-002: Run healthy op in parallel with hanging op -> healthy unaffected & fast
        t0 = time.monotonic()
        good_task = asyncio.create_task(
            guard.execute(instance_id=good_id, operation=healthy_op, policy=fast_policy)
        )
        bad_task = asyncio.create_task(
            guard.execute(instance_id=bad_id, operation=hanging_op, policy=fast_policy)
        )
        good_res = await good_task
        good_elapsed = time.monotonic() - t0
        assert good_res == "ok"
        assert good_elapsed < 0.04  # Finished before hanging_op's 0.05s timeout

        with pytest.raises(PluginExecutionError) as timeout_exc:
            await bad_task
        assert timeout_exc.value.code == "PLUGIN_TIMEOUT"

        # Two more failures (crashing with secret redaction) open the circuit breaker
        for _ in range(2):
            with pytest.raises(PluginExecutionError) as crash_exc:
                await guard.execute(instance_id=bad_id, operation=crashing_op, policy=fast_policy)
            assert "flaky-secret" not in str(crash_exc.value)

        # Next call blocked immediately by open circuit
        with pytest.raises(PluginCircuitOpenError):
            await guard.execute(instance_id=bad_id, operation=healthy_op, policy=fast_policy)

        # System health surfaces warning for open circuit
        health_list = (await client1.post("/api/v1/system/health")).json()
        by_key = {h["check_key"]: h for h in health_list}
        assert by_key["core.plugins.instances"]["severity"] == "warning"
        assert by_key["core.plugins.instances"]["code"] == "PLUGIN_CIRCUIT_OPEN"

        # Rate-limit on good_id isolates per instance without breaking circuit
        async def rl_op() -> str:
            raise PluginRateLimitError(retry_after_seconds=45.0)

        with pytest.raises(PluginRateLimitError):
            await guard.execute(instance_id=good_id, operation=rl_op, policy=fast_policy)
        with pytest.raises(PluginRateLimitError):
            await guard.execute(instance_id=good_id, operation=healthy_op, policy=fast_policy)

    # Restart server pointing to same data_dir -> open circuit persists across restarts! (Q2)
    app2 = create_app(cfg)
    async with (
        app2.router.lifespan_context(app2),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2), base_url="http://testserver"
        ) as client2,
    ):
        inst_after_restart = (await client2.get(f"/api/v1/plugins/instances/{bad_id}")).json()
        assert inst_after_restart["health"]["circuit_state"] == "open"
        assert inst_after_restart["health"]["consecutive_failures"] == 3

        # Expire cooldown -> half_open probe succeeds -> transitions cleanly back to closed
        async with app2.state.db.session() as session:
            await session.execute(
                update(PluginHealthState)
                .where(PluginHealthState.instance_id == bad_id)
                .values(cooldown_until=utcnow() - timedelta(seconds=5))
            )
            await session.commit()

        async def recovered_op() -> str:
            return "recovered"

        assert (
            await app2.state.plugin_guard.execute(instance_id=bad_id, operation=recovered_op)
            == "recovered"
        )
        recovered = (await client2.get(f"/api/v1/plugins/instances/{bad_id}")).json()
        assert recovered["health"]["circuit_state"] == "closed"
        assert recovered["health"]["consecutive_failures"] == 0

        # Manual reset-circuit clears rate limit on good_id immediately
        reset_resp = await client2.post(f"/api/v1/plugins/instances/{good_id}/reset-circuit")
        assert reset_resp.status_code == 200
        assert reset_resp.json()["circuit_state"] == "closed"
        assert reset_resp.json()["rate_limited_until"] is None


@pytest.mark.integration
async def test_startup_resilience_with_corrupt_incompatible_collision_and_missing_plugins(
    tmp_path: Path,
) -> None:
    """SC-005: Boot cleanly with 0 crashes across all 4 plugin fault conditions."""
    shared_dir = tmp_path / "resilience"
    plugins_dir = shared_dir / "plugins"
    plugins_dir.mkdir(parents=True)

    # Seed an instance for sample-indexer first, then remove it & add 3 faulty files
    shutil.copy("examples/plugins/sample_indexer.py", plugins_dir / "sample_indexer.py")
    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        instance_id="resilience",
        data_dir=shared_dir,
        auth_mode="none",
    )
    app_seed = create_app(cfg)
    async with (
        app_seed.router.lifespan_context(app_seed),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_seed), base_url="http://testserver"
        ) as c_seed,
    ):
        await c_seed.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "sample-indexer",
                "display_name": "Will Be Missing",
                "settings": {"base_url": "https://old.test", "api_key": "k"},
            },
        )

    # Remove sample_indexer (orphans DB instance); add corrupt, incompatible & colliding files
    (plugins_dir / "sample_indexer.py").unlink()
    (plugins_dir / "corrupt.py").write_text("class Broken(:\n", encoding="utf-8")
    (plugins_dir / "incompat.py").write_text(
        """
from typing import ClassVar
from media_harvester.core.plugins import (
    ConnectionTestResult, NotificationPlugin, PluginConfigSchema, PluginContext, PluginMetadata
)
class Cfg(PluginConfigSchema):
    x: str = "a"
class FutureNotify(NotificationPlugin[Cfg]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="future-notify", name="Future", version="2.0.0",
        api_version=2, category="notifications", author="Test"
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = Cfg
    async def test_connection(self, config, ctx): return ConnectionTestResult(ok=True, message="ok")
    async def send(self, config, ctx, event_name, payload): return None
PLUGIN_CLASSES = [FutureNotify]
""",
        encoding="utf-8",
    )
    (plugins_dir / "dup_a.py").write_text(
        """
from typing import ClassVar
from media_harvester.core.plugins import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    NotificationPlugin,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)
class Cfg(PluginConfigSchema):
    x: str = "a"
class DupA(NotificationPlugin[Cfg]):
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="dup-plugin", name="Dup A", version="1.0.0",
        api_version=PLUGIN_API_VERSION, category="notifications", author="Test"
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = Cfg
    async def test_connection(self, config, ctx): return ConnectionTestResult(ok=True, message="ok")
    async def send(self, config, ctx, event_name, payload): return None
PLUGIN_CLASSES = [DupA]
""",
        encoding="utf-8",
    )
    shutil.copy(plugins_dir / "dup_a.py", plugins_dir / "dup_b.py")

    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        assert (await client.get("/api/v1/system/status")).status_code == 200
        catalog = (await client.get("/api/v1/plugins?include_failed=true")).json()
        statuses = {p["load_status"] for p in catalog}
        assert {"available", "error", "incompatible", "collision"} <= statuses

        instances = (await client.get("/api/v1/plugins/instances")).json()
        assert instances[0]["status"] == "missing_plugin"

        health = {h["check_key"]: h for h in (await client.get("/api/v1/system/health")).json()}
        assert health["core.plugins.discovery"]["severity"] == "warning"
        assert health["core.plugins.instances"]["severity"] == "warning"
