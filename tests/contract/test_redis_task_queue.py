"""Contract tests for built-in RedisTaskQueueBackend and RedisTaskQueuePlugin (`T016`, `Q2`)."""

from __future__ import annotations

import asyncio
import os
from collections import deque
from datetime import timedelta
from pathlib import Path
from time import monotonic as _monotonic

import pytest

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.plugins.builtins import BUILTIN_PLUGINS
from media_harvester.core.tasks.contracts import ScheduledTaskDefinition
from media_harvester.core.tasks.redis_queue import RedisTaskQueueBackend, RedisTaskQueuePlugin


class InMemoryAsyncRedis:
    """Deterministic async Redis fake implementing `AsyncRedisClient` for contract & E2E tests."""

    def __init__(self) -> None:
        self.lists: dict[str, deque[str]] = {}
        self.kv: dict[str, tuple[str, float | None]] = {}
        self.online: bool = True

    def _check_online(self) -> None:
        if not self.online:
            raise ConnectionError("Simulated Redis disconnect")

    def _evict_if_expired(self, key: str) -> None:
        entry = self.kv.get(key)
        if entry is not None and entry[1] is not None and _monotonic() >= entry[1]:
            self.kv.pop(key, None)

    async def ping(self) -> bool:
        self._check_online()
        return True

    async def lpush(self, name: str, *values: str) -> int:
        self._check_online()
        dq = self.lists.setdefault(name, deque())
        for v in values:
            dq.appendleft(str(v))
        return len(dq)

    async def rpop(self, name: str) -> str | None:
        self._check_online()
        dq = self.lists.get(name)
        if not dq:
            return None
        return dq.pop()

    async def llen(self, name: str) -> int:
        self._check_online()
        return len(self.lists.get(name, ()))

    async def set(
        self,
        name: str,
        value: str,
        *,
        nx: bool = False,
        ex: int | None = None,
    ) -> bool:
        self._check_online()
        self._evict_if_expired(name)
        if nx and name in self.kv:
            return False
        deadline = (_monotonic() + ex) if ex is not None else None
        self.kv[name] = (str(value), deadline)
        return True

    async def expire(self, name: str, time: int) -> bool:
        self._check_online()
        self._evict_if_expired(name)
        if name not in self.kv:
            return False
        val, _ = self.kv[name]
        self.kv[name] = (val, _monotonic() + time)
        return True

    async def delete(self, *names: str) -> int:
        self._check_online()
        removed = 0
        for name in names:
            if name in self.kv:
                del self.kv[name]
                removed += 1
        return removed

    async def aclose(self) -> None:
        return None


def test_redis_task_queue_plugin_is_registered_builtin() -> None:
    assert RedisTaskQueuePlugin in BUILTIN_PLUGINS
    assert RedisTaskQueuePlugin.metadata.plugin_id == "task_queues.redis"
    assert RedisTaskQueuePlugin.backend_name == "redis"


@pytest.mark.asyncio
async def test_redis_queue_100_jobs_zero_duplicates_across_two_workers(tmp_path: Path) -> None:
    cfg = InstanceConfig(
        instance_id="redis-scale",
        data_dir=tmp_path,
        enabled_media_types="movies",
        auth_mode="none",
        task_queue_backend="redis",
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)
    fake_redis = InMemoryAsyncRedis()
    queue = RedisTaskQueueBackend(config=cfg, db=db, redis_client=fake_redis)
    await queue.startup()

    async def _noop() -> None:
        return None

    await queue.register_task(
        ScheduledTaskDefinition(
            task_key="movies.batch_job",
            display_name="Batch Job",
            handler=_noop,
            media_type="movies",
            singleton=False,
            max_attempts=2,
        )
    )

    enqueued_ids: set[str] = set()
    for _ in range(100):
        run = await queue.enqueue("movies.batch_job", trigger_source="manual")
        enqueued_ids.add(run.run_id)
    assert len(enqueued_ids) == 100

    claimed_by_worker: list[tuple[str, str]] = []

    async def _worker_loop(worker_id: str) -> None:
        while True:
            item = await queue.claim(worker_id, lease_seconds=30)
            if item is None:
                return
            claimed_by_worker.append((worker_id, item.run_id))
            assert await queue.heartbeat(item.run_id, worker_id, lease_seconds=30) is True
            await queue.ack(item.run_id, duration_ms=1)

    await asyncio.gather(_worker_loop("worker-1"), _worker_loop("worker-2"))

    claimed_ids = [rid for _, rid in claimed_by_worker]
    assert len(claimed_ids) == 100
    assert set(claimed_ids) == enqueued_ids  # 0 duplicates, 100% completion

    # Test crash lease reaping & automatic retry re-enqueue (SC-004)
    crash_run = await queue.enqueue("movies.batch_job", trigger_source="manual")
    claimed = await queue.claim("dead-worker", lease_seconds=10)
    assert claimed is not None and claimed.run_id == crash_run.run_id

    reaped = await queue.reap_stale_leases(utcnow() + timedelta(seconds=60))
    statuses = [r.status for r in reaped]
    assert "interrupted" in statuses
    assert "queued" in statuses

    retried = await queue.claim("healthy-worker", lease_seconds=30)
    assert retried is not None
    assert retried.attempt == 2
    await queue.ack(retried.run_id, duration_ms=5)

    # Test health_check transitions to error on Redis disconnect (SC-006)
    assert (await queue.health_check()).severity == "ok"
    fake_redis.online = False
    assert (await queue.health_check()).severity == "error"

    await queue.shutdown()
    await db.dispose()


@pytest.mark.asyncio
async def test_live_redis_queue_if_configured(tmp_path: Path) -> None:
    redis_url = os.environ.get("HARVESTER_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("HARVESTER_TEST_REDIS_URL not configured")
    cfg = InstanceConfig(
        instance_id="live-redis-test",
        data_dir=tmp_path,
        enabled_media_types="movies",
        auth_mode="none",
        task_queue_backend="redis",
        task_queue_redis_url=redis_url,
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)
    queue = RedisTaskQueueBackend(config=cfg, db=db)
    await queue.startup()
    assert (await queue.health_check()).severity == "ok"
    await queue.shutdown()
    await db.dispose()
