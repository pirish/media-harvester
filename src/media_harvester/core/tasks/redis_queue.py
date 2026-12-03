"""Built-in Redis TaskQueueBackend & TaskQueueBackendPlugin (`FR-002`, `Q2`, `SC-003`)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, ClassVar, Protocol, cast, runtime_checkable

import redis.asyncio as aioredis
from pydantic import Field, SecretStr
from sqlalchemy import select, update

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import TaskRun
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.core.logging import get_secret_registry, redact_string
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
    TaskQueueBackendPlugin,
)
from media_harvester.core.tasks.contracts import (
    ScheduledTaskDefinition,
    ScheduledTaskDTO,
    TaskQueueBackend,
    TaskRunDTO,
    TriggerSource,
)
from media_harvester.core.tasks.database_queue import DatabaseTaskQueue, _run_to_dto


@runtime_checkable
class AsyncRedisClient(Protocol):
    """Minimal async Redis interface satisfied by `redis.asyncio.Redis` and test fakes."""

    async def ping(self) -> Any: ...
    async def lpush(self, name: str, *values: str) -> Any: ...
    async def rpop(self, name: str) -> Any: ...
    async def llen(self, name: str) -> int: ...
    async def set(
        self,
        name: str,
        value: str,
        *,
        nx: bool = False,
        ex: int | None = None,
    ) -> Any: ...
    async def expire(self, name: str, time: int) -> Any: ...
    async def delete(self, *names: str) -> Any: ...
    async def aclose(self) -> Any: ...


def _decode_str(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def _open_redis_client(url: str, *, socket_timeout: float = 5.0) -> AsyncRedisClient:
    factory: Any = aioredis.from_url
    raw = factory(
        url,
        decode_responses=True,
        socket_connect_timeout=2.0,
        socket_timeout=socket_timeout,
    )
    return cast(AsyncRedisClient, raw)


class RedisTaskQueueBackend:
    """Redis-dispatched TaskQueueBackend with durable DB audit history & atomic Redis leases."""

    backend_name: str = "redis"

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        redis_url: str | None = None,
        redis_client: AsyncRedisClient | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._db_queue = DatabaseTaskQueue(db)
        resolved_url = (
            redis_url
            or (
                config.task_queue_redis_url.get_secret_value().strip()
                if config.task_queue_redis_url is not None
                else ""
            )
            or "redis://localhost:6379/0"
        )
        get_secret_registry().register(resolved_url)
        self._redis_url = resolved_url
        self._injected_client = redis_client
        self._client: AsyncRedisClient | None = redis_client
        schema_part = config.effective_db_schema or "default"
        self._namespace = f"mh:{config.instance_id}:{schema_part}"

    @property
    def ready_key(self) -> str:
        return f"{self._namespace}:ready"

    def lease_key(self, run_id: str) -> str:
        return f"{self._namespace}:lease:{run_id}"

    def _get_client(self) -> AsyncRedisClient:
        if self._client is None:
            self._client = _open_redis_client(self._redis_url, socket_timeout=5.0)
        return self._client

    async def startup(self) -> None:
        await self._db_queue.startup()
        client = self._get_client()
        await client.ping()

    async def shutdown(self) -> None:
        await self._db_queue.shutdown()
        if self._client is not None and self._injected_client is None:
            await self._client.aclose()
            self._client = None

    async def health_check(self) -> HealthCheckOutcome:
        db_outcome = await self._db_queue.health_check()
        if db_outcome.severity != "ok":
            return db_outcome
        try:
            client = self._get_client()
            await client.ping()
        except Exception as exc:
            return HealthCheckOutcome(
                check_key="core.task_queue_readiness",
                source="core.tasks.redis",
                media_type="core",
                severity="error",
                code="REDIS_UNAVAILABLE",
                message=f"Redis task queue backend unavailable: {redact_string(str(exc))}",
                remediation="Verify Redis server reachability and HARVESTER_TASK_QUEUE_REDIS_URL.",
            )
        return HealthCheckOutcome(
            check_key="core.task_queue_readiness",
            source="core.tasks.redis",
            media_type="core",
            severity="ok",
            code="TASK_QUEUE_OK",
            message=f"Redis task queue backend ready ({self._namespace}).",
            remediation="",
        )

    async def register_task(self, definition: ScheduledTaskDefinition) -> None:
        await self._db_queue.register_task(definition)

    async def list_tasks(
        self, *, media_types: set[str] | None = None
    ) -> list[ScheduledTaskDTO]:
        return await self._db_queue.list_tasks(media_types=media_types)

    async def enqueue(
        self,
        task_key: str,
        *,
        trigger_source: TriggerSource = "manual",
        correlation_id: str | None = None,
        attempt: int = 1,
        max_attempts: int | None = None,
        available_at: datetime | None = None,
    ) -> TaskRunDTO:
        run = await self._db_queue.enqueue(
            task_key,
            trigger_source=trigger_source,
            correlation_id=correlation_id,
            attempt=attempt,
            max_attempts=max_attempts,
            available_at=available_at,
        )
        await self._get_client().lpush(self.ready_key, run.run_id)
        return run

    async def schedule_due_tasks(self, now: datetime) -> list[TaskRunDTO]:
        due = await self._db_queue.schedule_due_tasks(now)
        if due:
            client = self._get_client()
            for run in due:
                await client.lpush(self.ready_key, run.run_id)
        return due

    async def claim(self, worker_id: str, lease_seconds: int) -> TaskRunDTO | None:
        client = self._get_client()
        now = utcnow()
        expires = now + timedelta(seconds=lease_seconds)

        for _ in range(32):
            raw_id = await client.rpop(self.ready_key)
            run_id = _decode_str(raw_id)
            if run_id is None:
                return None

            acquired = await client.set(
                self.lease_key(run_id),
                worker_id,
                nx=True,
                ex=max(1, int(lease_seconds)),
            )
            if not acquired:
                continue

            async with self._db.session() as session:
                stmt = (
                    update(TaskRun)
                    .where(
                        TaskRun.run_id == run_id,
                        TaskRun.status == "queued",
                    )
                    .values(
                        status="running",
                        worker_id=worker_id,
                        started_at=now,
                        lease_expires_at=expires,
                    )
                )
                result = await session.execute(stmt)
                if getattr(result, "rowcount", 0) != 1:
                    await session.rollback()
                    await client.delete(self.lease_key(run_id))
                    continue
                await session.commit()
                row = await session.get(TaskRun, run_id)
                if row is None:
                    await client.delete(self.lease_key(run_id))
                    continue
                return _run_to_dto(row)

        return None

    async def heartbeat(self, run_id: str, worker_id: str, lease_seconds: int) -> bool:
        ok = await self._db_queue.heartbeat(run_id, worker_id, lease_seconds)
        if ok:
            await self._get_client().expire(self.lease_key(run_id), max(1, int(lease_seconds)))
        return ok

    async def ack(self, run_id: str, duration_ms: int) -> TaskRunDTO:
        dto = await self._db_queue.ack(run_id, duration_ms)
        await self._get_client().delete(self.lease_key(run_id))
        return dto

    async def nack(self, run_id: str, error_message: str, duration_ms: int) -> TaskRunDTO:
        dto = await self._db_queue.nack(run_id, error_message, duration_ms)
        await self._get_client().delete(self.lease_key(run_id))
        # Check if DatabaseTaskQueue created a queued retry run for the same correlation_id
        await self._push_unlisted_retries(dto.task_key, dto.correlation_id, dto.attempt)
        return dto

    async def _push_unlisted_retries(
        self,
        task_key: str,
        correlation_id: str,
        prev_attempt: int,
    ) -> None:
        async with self._db.session() as session:
            stmt = select(TaskRun.run_id).where(
                TaskRun.task_key == task_key,
                TaskRun.correlation_id == correlation_id,
                TaskRun.attempt > prev_attempt,
                TaskRun.status == "queued",
            )
            retry_ids = list((await session.execute(stmt)).scalars().all())
        if retry_ids:
            client = self._get_client()
            for rid in retry_ids:
                await client.lpush(self.ready_key, rid)

    async def cancel(self, run_id: str) -> TaskRunDTO:
        dto = await self._db_queue.cancel(run_id)
        await self._get_client().delete(self.lease_key(run_id))
        return dto

    async def reap_stale_leases(
        self, now: datetime, *, include_worker_id_mismatch: str | None = None
    ) -> list[TaskRunDTO]:
        reaped = await self._db_queue.reap_stale_leases(
            now, include_worker_id_mismatch=include_worker_id_mismatch
        )
        client = self._get_client()
        for item in reaped:
            await client.delete(self.lease_key(item.run_id))
            if item.status == "queued":
                await client.lpush(self.ready_key, item.run_id)
        return reaped

    async def get_status(self, run_id: str) -> TaskRunDTO | None:
        return await self._db_queue.get_status(run_id)

    async def list_runs(
        self,
        *,
        task_key: str | None = None,
        media_types: set[str] | None = None,
        limit: int = 50,
    ) -> list[TaskRunDTO]:
        return await self._db_queue.list_runs(
            task_key=task_key, media_types=media_types, limit=limit
        )

    async def prune_old_runs(self, cutoff: datetime) -> int:
        return await self._db_queue.prune_old_runs(cutoff)


class RedisTaskQueueConfig(PluginConfigSchema):
    redis_url: SecretStr = Field(
        default=SecretStr("redis://localhost:6379/0"),
        title="Redis Connection URL",
        description="Write-only Redis connection URL (e.g., redis://:pass@redis:6379/0).",
        json_schema_extra={"x-ui": {"order": 1, "secret": True}},
    )


class RedisTaskQueuePlugin(TaskQueueBackendPlugin[RedisTaskQueueConfig]):
    """Built-in Redis TaskQueueBackendPlugin dogfooding the public plugin API (`Q2`)."""

    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="task_queues.redis",
        name="Redis Task Queue",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="task_queues",
        author="Media Harvester",
        description="Horizontal multi-worker task queue backed by Redis lists and atomic leases.",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = RedisTaskQueueConfig
    backend_name: ClassVar[str] = "redis"

    async def test_connection(
        self,
        config: RedisTaskQueueConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        url = config.redis_url.get_secret_value().strip()
        get_secret_registry().register(url)
        client = _open_redis_client(url, socket_timeout=2.0)
        try:
            await client.ping()
        except Exception as exc:
            return ConnectionTestResult(
                ok=False,
                message=f"Redis connection failed: {redact_string(str(exc))}",
            )
        finally:
            await client.aclose()
        return ConnectionTestResult(ok=True, message="Connected to Redis broker.")

    def create_backend(
        self,
        config: RedisTaskQueueConfig,
        app_config: InstanceConfig,
        db: DatabaseManager,
    ) -> TaskQueueBackend:
        url = (
            app_config.task_queue_redis_url.get_secret_value().strip()
            if app_config.task_queue_redis_url is not None
            else config.redis_url.get_secret_value().strip()
        )
        return RedisTaskQueueBackend(config=app_config, db=db, redis_url=url)
