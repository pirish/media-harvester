from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from tests.conftest import make_config

from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.core.tasks.contracts import (
    ScheduledTaskDefinition,
    ScheduledTaskDTO,
    SingletonTaskConflictError,
    TaskQueueBackend,
    TaskRunDTO,
    TriggerSource,
)
from media_harvester.core.tasks.database_queue import DatabaseTaskQueue


class MockExternalBrokerBackend:
    """Simulated external broker backend proving TaskQueueBackend protocol portability."""

    backend_name: str = "mock-broker"

    def __init__(self, *, reachable: bool = True) -> None:
        self.reachable = reachable
        self._tasks: dict[str, ScheduledTaskDTO] = {}
        self._runs: dict[str, TaskRunDTO] = {}

    async def startup(self) -> None:
        if not self.reachable:
            raise ConnectionError("Simulated external broker unreachable")

    async def shutdown(self) -> None:
        return None

    async def health_check(self) -> HealthCheckOutcome:
        if not self.reachable:
            return HealthCheckOutcome(
                check_key="core.task_queue_readiness",
                source="mock-broker",
                media_type="core",
                severity="error",
                code="BROKER_UNREACHABLE",
                message="Mock external broker is unreachable.",
                remediation="Start broker service or verify connection URL.",
            )
        return HealthCheckOutcome(
            check_key="core.task_queue_readiness",
            source="mock-broker",
            media_type="core",
            severity="ok",
            code="BROKER_OK",
            message="Mock external broker ready.",
        )

    async def register_task(self, definition: ScheduledTaskDefinition) -> None:
        now = utcnow()
        self._tasks[definition.task_key] = ScheduledTaskDTO(
            task_key=definition.task_key,
            display_name=definition.display_name,
            media_type=definition.media_type,
            interval_seconds=definition.interval_seconds,
            singleton=definition.singleton,
            enabled=definition.enabled,
            max_attempts=definition.max_attempts,
            next_run_at=(
                now + timedelta(seconds=definition.interval_seconds)
                if definition.interval_seconds
                else None
            ),
            last_run_at=None,
        )

    async def list_tasks(self, *, media_types: set[str] | None = None) -> list[ScheduledTaskDTO]:
        items = list(self._tasks.values())
        if media_types is not None:
            items = [i for i in items if i.media_type in media_types]
        return sorted(items, key=lambda x: x.task_key)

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
        task = self._tasks[task_key]
        if task.singleton and any(
            r.task_key == task_key and r.status in {"queued", "running"}
            for r in self._runs.values()
        ):
            raise SingletonTaskConflictError(task_key)
        now = utcnow()
        run = TaskRunDTO(
            run_id=str(uuid4()),
            task_key=task_key,
            media_type=task.media_type,
            trigger_source=trigger_source,
            attempt=attempt,
            max_attempts=max_attempts or task.max_attempts,
            status="queued",
            correlation_id=correlation_id or str(uuid4()),
            created_at=available_at or now,
        )
        self._runs[run.run_id] = run
        return run

    async def schedule_due_tasks(self, now: datetime) -> list[TaskRunDTO]:
        out: list[TaskRunDTO] = []
        for task in self._tasks.values():
            if (
                task.enabled
                and task.interval_seconds
                and task.next_run_at
                and task.next_run_at <= now
            ):
                task.next_run_at = now + timedelta(seconds=task.interval_seconds)
                try:
                    out.append(await self.enqueue(task.task_key, trigger_source="scheduled"))
                except SingletonTaskConflictError:
                    continue
        return out

    async def claim(self, worker_id: str, lease_seconds: int) -> TaskRunDTO | None:
        now = utcnow()
        queued = [r for r in self._runs.values() if r.status == "queued"]
        queued.sort(key=lambda r: r.created_at)
        if not queued:
            return None
        run = queued[0].model_copy(
            update={
                "status": "running",
                "worker_id": worker_id,
                "started_at": now,
                "lease_expires_at": now + timedelta(seconds=lease_seconds),
            }
        )
        self._runs[run.run_id] = run
        return run

    async def heartbeat(self, run_id: str, worker_id: str, lease_seconds: int) -> bool:
        run = self._runs.get(run_id)
        if run is None or run.status != "running" or run.worker_id != worker_id:
            return False
        self._runs[run_id] = run.model_copy(
            update={"lease_expires_at": utcnow() + timedelta(seconds=lease_seconds)}
        )
        return True

    async def ack(self, run_id: str, duration_ms: int) -> TaskRunDTO:
        run = self._runs[run_id].model_copy(
            update={
                "status": "succeeded",
                "finished_at": utcnow(),
                "lease_expires_at": None,
                "duration_ms": duration_ms,
            }
        )
        self._runs[run_id] = run
        return run

    async def nack(self, run_id: str, error_message: str, duration_ms: int) -> TaskRunDTO:
        run = self._runs[run_id].model_copy(
            update={
                "status": "failed",
                "finished_at": utcnow(),
                "lease_expires_at": None,
                "duration_ms": duration_ms,
                "error_message": error_message,
            }
        )
        self._runs[run_id] = run
        return run

    async def cancel(self, run_id: str) -> TaskRunDTO:
        run = self._runs[run_id].model_copy(
            update={"status": "canceled", "finished_at": utcnow(), "lease_expires_at": None}
        )
        self._runs[run_id] = run
        return run

    async def reap_stale_leases(
        self, now: datetime, *, include_worker_id_mismatch: str | None = None
    ) -> list[TaskRunDTO]:
        affected: list[TaskRunDTO] = []
        for run_id, run in list(self._runs.items()):
            if run.status != "running":
                continue
            expired = run.lease_expires_at is not None and run.lease_expires_at <= now
            mismatch = (
                include_worker_id_mismatch is not None
                and run.worker_id is not None
                and run.worker_id != include_worker_id_mismatch
            )
            if not expired and not mismatch:
                continue
            if run.attempt < run.max_attempts:
                interrupted = run.model_copy(
                    update={"status": "interrupted", "finished_at": now, "lease_expires_at": None}
                )
                self._runs[run_id] = interrupted
                affected.append(interrupted)
                retry = await self.enqueue(
                    run.task_key,
                    trigger_source="retry",
                    correlation_id=run.correlation_id,
                    attempt=run.attempt + 1,
                    max_attempts=run.max_attempts,
                )
                affected.append(retry)
            else:
                failed = run.model_copy(
                    update={
                        "status": "failed",
                        "finished_at": now,
                        "lease_expires_at": None,
                        "error_message": "max_attempts exhausted",
                    }
                )
                self._runs[run_id] = failed
                affected.append(failed)
        return affected

    async def get_status(self, run_id: str) -> TaskRunDTO | None:
        return self._runs.get(run_id)

    async def list_runs(
        self,
        *,
        task_key: str | None = None,
        media_types: set[str] | None = None,
        limit: int = 50,
    ) -> list[TaskRunDTO]:
        items = list(self._runs.values())
        if task_key is not None:
            items = [r for r in items if r.task_key == task_key]
        if media_types is not None:
            items = [r for r in items if r.media_type in media_types]
        items.sort(key=lambda r: r.created_at, reverse=True)
        return items[:limit]

    async def prune_old_runs(self, cutoff: datetime) -> int:
        removed = 0
        for run_id, run in list(self._runs.items()):
            if run.created_at < cutoff:
                del self._runs[run_id]
                removed += 1
        return removed


@pytest.fixture(params=["database", "mock-broker"])
async def queue_backend(
    request: pytest.FixtureRequest, tmp_path: Path
) -> AsyncIterator[TaskQueueBackend]:
    if request.param == "database":
        cfg = make_config(tmp_path, instance_id="tq-contract")
        db = DatabaseManager(cfg)
        await check_and_migrate(cfg, db)
        backend: TaskQueueBackend = DatabaseTaskQueue(db)
        await backend.startup()
        try:
            yield backend
        finally:
            await backend.shutdown()
            await db.dispose()
    else:
        backend = MockExternalBrokerBackend(reachable=True)
        await backend.startup()
        yield backend
        await backend.shutdown()


async def _noop() -> None:
    return None


@pytest.mark.contract
async def test_task_queue_contract_enqueue_singleton_claim_heartbeat_ack(
    queue_backend: TaskQueueBackend,
) -> None:
    await queue_backend.register_task(
        ScheduledTaskDefinition(
            task_key="core.sample",
            display_name="Sample Singleton",
            handler=_noop,
            media_type="core",
            singleton=True,
            max_attempts=3,
        )
    )

    run = await queue_backend.enqueue("core.sample")
    assert run.status == "queued"

    # Singleton conflict while queued
    with pytest.raises(SingletonTaskConflictError):
        await queue_backend.enqueue("core.sample")

    claimed = await queue_backend.claim("worker-1", lease_seconds=30)
    assert claimed is not None
    assert claimed.run_id == run.run_id
    assert claimed.status == "running"
    assert claimed.lease_expires_at is not None

    # Heartbeat extends lease for owning worker only
    assert await queue_backend.heartbeat(claimed.run_id, "worker-1", lease_seconds=60) is True
    assert await queue_backend.heartbeat(claimed.run_id, "other-worker", lease_seconds=60) is False

    # Ack completes run and frees singleton lock
    done = await queue_backend.ack(claimed.run_id, duration_ms=12)
    assert done.status == "succeeded"
    assert done.duration_ms == 12

    run2 = await queue_backend.enqueue("core.sample")
    canceled = await queue_backend.cancel(run2.run_id)
    assert canceled.status == "canceled"


@pytest.mark.contract
async def test_task_queue_contract_stale_lease_reap_and_bounded_retry_exhaustion(
    queue_backend: TaskQueueBackend,
) -> None:
    await queue_backend.register_task(
        ScheduledTaskDefinition(
            task_key="core.flaky",
            display_name="Flaky Job",
            handler=_noop,
            media_type="core",
            singleton=True,
            max_attempts=3,
        )
    )

    # Attempt 1 -> lease expires -> interrupted + retry attempt 2 queued
    r1 = await queue_backend.enqueue("core.flaky", max_attempts=3)
    c1 = await queue_backend.claim("worker-a", lease_seconds=10)
    assert c1 is not None and c1.attempt == 1
    reaped1 = await queue_backend.reap_stale_leases(utcnow() + timedelta(seconds=60))
    statuses1 = {(r.attempt, r.status) for r in reaped1}
    assert (1, "interrupted") in statuses1
    assert (2, "queued") in statuses1

    # Attempt 2 -> lease expires -> interrupted + retry attempt 3 queued
    c2 = await queue_backend.claim("worker-b", lease_seconds=10)
    assert c2 is not None and c2.attempt == 2
    reaped2 = await queue_backend.reap_stale_leases(utcnow() + timedelta(seconds=60))
    statuses2 = {(r.attempt, r.status) for r in reaped2}
    assert (2, "interrupted") in statuses2
    assert (3, "queued") in statuses2

    # Attempt 3 (final) -> lease expires -> terminal failed (no attempt 4!)
    c3 = await queue_backend.claim("worker-c", lease_seconds=10)
    assert c3 is not None and c3.attempt == 3
    reaped3 = await queue_backend.reap_stale_leases(utcnow() + timedelta(seconds=60))
    assert len(reaped3) == 1
    assert reaped3[0].attempt == 3
    assert reaped3[0].status == "failed"

    # Nothing left queued after exhaustion
    assert await queue_backend.claim("worker-d", lease_seconds=10) is None
    assert (await queue_backend.get_status(r1.run_id)) is not None


@pytest.mark.contract
async def test_unreachable_external_broker_reports_health_error() -> None:
    broken = MockExternalBrokerBackend(reachable=False)
    with pytest.raises(ConnectionError):
        await broken.startup()
    outcome = await broken.health_check()
    assert outcome.severity == "error"
    assert outcome.code == "BROKER_UNREACHABLE"
