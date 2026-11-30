from __future__ import annotations

from datetime import datetime, timedelta
from typing import cast
from uuid import uuid4

from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import ScheduledTask, TaskRun
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.core.logging import redact_string
from media_harvester.core.tasks.contracts import (
    ScheduledTaskDefinition,
    ScheduledTaskDTO,
    SingletonTaskConflictError,
    TaskRunDTO,
    TaskRunStatus,
    TriggerSource,
)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=utcnow().tzinfo)
    return dt


def _task_to_dto(row: ScheduledTask) -> ScheduledTaskDTO:
    return ScheduledTaskDTO(
        task_key=row.task_key,
        display_name=row.display_name,
        media_type=row.media_type,
        interval_seconds=row.interval_seconds,
        singleton=row.singleton,
        enabled=row.enabled,
        max_attempts=row.max_attempts,
        next_run_at=_ensure_utc(row.next_run_at),
        last_run_at=_ensure_utc(row.last_run_at),
    )


def _run_to_dto(row: TaskRun) -> TaskRunDTO:
    return TaskRunDTO(
        run_id=row.run_id,
        task_key=row.task_key,
        media_type=row.media_type,
        trigger_source=cast(TriggerSource, row.trigger_source),
        attempt=row.attempt,
        max_attempts=row.max_attempts,
        status=cast(TaskRunStatus, row.status),
        worker_id=row.worker_id,
        lease_expires_at=_ensure_utc(row.lease_expires_at),
        started_at=_ensure_utc(row.started_at),
        finished_at=_ensure_utc(row.finished_at),
        duration_ms=row.duration_ms,
        correlation_id=row.correlation_id,
        error_message=row.error_message,
        created_at=_ensure_utc(row.created_at) or utcnow(),
    )


class DatabaseTaskQueue:
    """Built-in zero-dependency DB-backed TaskQueueBackend (SQLite WAL + Postgres SKIP LOCKED)."""

    backend_name: str = "database"

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def startup(self) -> None:
        await self._db.ping()

    async def shutdown(self) -> None:
        return None

    async def health_check(self) -> HealthCheckOutcome:
        try:
            await self._db.ping()
        except Exception as exc:
            return HealthCheckOutcome(
                check_key="core.task_queue_readiness",
                source="core.tasks.database",
                media_type="core",
                severity="error",
                code="TASK_QUEUE_UNAVAILABLE",
                message=f"Database task queue backend unavailable: {redact_string(str(exc))}",
                remediation="Verify database connectivity and permissions.",
            )
        return HealthCheckOutcome(
            check_key="core.task_queue_readiness",
            source="core.tasks.database",
            media_type="core",
            severity="ok",
            code="TASK_QUEUE_OK",
            message=f"Database task queue backend ready ({self._db.dialect}).",
            remediation="",
        )

    async def register_task(self, definition: ScheduledTaskDefinition) -> None:
        now = utcnow()
        next_run = (
            now + timedelta(seconds=definition.interval_seconds)
            if definition.interval_seconds is not None and definition.enabled
            else None
        )
        async with self._db.session() as session:
            existing = await session.get(ScheduledTask, definition.task_key)
            if existing is None:
                session.add(
                    ScheduledTask(
                        task_key=definition.task_key,
                        display_name=definition.display_name,
                        media_type=definition.media_type,
                        interval_seconds=definition.interval_seconds,
                        singleton=definition.singleton,
                        enabled=definition.enabled,
                        max_attempts=definition.max_attempts,
                        next_run_at=next_run,
                        updated_at=now,
                    )
                )
            else:
                existing.display_name = definition.display_name
                existing.media_type = definition.media_type
                existing.interval_seconds = definition.interval_seconds
                existing.singleton = definition.singleton
                existing.enabled = definition.enabled
                existing.max_attempts = definition.max_attempts
                if existing.next_run_at is None and next_run is not None:
                    existing.next_run_at = next_run
                existing.updated_at = now
            await session.commit()

    async def list_tasks(self, *, media_types: set[str] | None = None) -> list[ScheduledTaskDTO]:
        async with self._db.session() as session:
            stmt = select(ScheduledTask).order_by(ScheduledTask.task_key.asc())
            if media_types is not None:
                stmt = stmt.where(ScheduledTask.media_type.in_(media_types))
            rows = (await session.execute(stmt)).scalars().all()
            return [_task_to_dto(r) for r in rows]

    async def _enqueue_in_session(
        self,
        session: AsyncSession,
        task: ScheduledTask,
        *,
        trigger_source: TriggerSource,
        correlation_id: str | None,
        attempt: int,
        max_attempts: int | None,
        available_at: datetime | None,
    ) -> TaskRunDTO:
        if task.singleton:
            active_stmt = select(TaskRun.run_id).where(
                TaskRun.task_key == task.task_key,
                TaskRun.status.in_(("queued", "running")),
            )
            active = (await session.execute(active_stmt)).first()
            if active is not None:
                raise SingletonTaskConflictError(task.task_key)

        now = utcnow()
        run = TaskRun(
            run_id=str(uuid4()),
            task_key=task.task_key,
            media_type=task.media_type,
            trigger_source=trigger_source,
            attempt=attempt,
            max_attempts=max_attempts if max_attempts is not None else task.max_attempts,
            status="queued",
            available_at=available_at or now,
            correlation_id=correlation_id or str(uuid4()),
            created_at=now,
        )
        session.add(run)
        await session.flush()
        return _run_to_dto(run)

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
        async with self._db.session() as session:
            task = await session.get(ScheduledTask, task_key)
            if task is None:
                raise KeyError(f"Unknown task_key: {task_key}")
            dto = await self._enqueue_in_session(
                session,
                task,
                trigger_source=trigger_source,
                correlation_id=correlation_id,
                attempt=attempt,
                max_attempts=max_attempts,
                available_at=available_at,
            )
            await session.commit()
            return dto

    async def schedule_due_tasks(self, now: datetime) -> list[TaskRunDTO]:
        enqueued: list[TaskRunDTO] = []
        async with self._db.session() as session:
            stmt = select(ScheduledTask).where(
                ScheduledTask.enabled.is_(True),
                ScheduledTask.interval_seconds.is_not(None),
                ScheduledTask.next_run_at.is_not(None),
                ScheduledTask.next_run_at <= now,
            )
            tasks = (await session.execute(stmt)).scalars().all()
            for task in tasks:
                assert task.interval_seconds is not None
                task.next_run_at = now + timedelta(seconds=task.interval_seconds)
                task.updated_at = now
                try:
                    dto = await self._enqueue_in_session(
                        session,
                        task,
                        trigger_source="scheduled",
                        correlation_id=None,
                        attempt=1,
                        max_attempts=task.max_attempts,
                        available_at=now,
                    )
                    enqueued.append(dto)
                except SingletonTaskConflictError:
                    continue
            await session.commit()
        return enqueued

    async def claim(self, worker_id: str, lease_seconds: int) -> TaskRunDTO | None:
        now = utcnow()
        lease_until = now + timedelta(seconds=lease_seconds)
        async with self._db.session() as session:
            stmt = (
                select(TaskRun)
                .where(TaskRun.status == "queued", TaskRun.available_at <= now)
                .order_by(TaskRun.created_at.asc())
                .limit(1)
            )
            if self._db.dialect == "postgresql":
                stmt = stmt.with_for_update(skip_locked=True)

            run = (await session.execute(stmt)).scalar_one_or_none()
            if run is None:
                return None

            # Optimistic conditional update ensures single winner even on SQLite
            res = cast(
                CursorResult[object],
                await session.execute(
                    update(TaskRun)
                    .where(TaskRun.run_id == run.run_id, TaskRun.status == "queued")
                    .values(
                        status="running",
                        worker_id=worker_id,
                        started_at=now,
                        lease_expires_at=lease_until,
                    )
                ),
            )
            if int(res.rowcount or 0) == 0:
                await session.rollback()
                return None

            await session.commit()
            refreshed = await session.get(TaskRun, run.run_id)
            return _run_to_dto(refreshed) if refreshed is not None else None

    async def heartbeat(self, run_id: str, worker_id: str, lease_seconds: int) -> bool:
        now = utcnow()
        lease_until = now + timedelta(seconds=lease_seconds)
        async with self._db.session() as session:
            res = cast(
                CursorResult[object],
                await session.execute(
                    update(TaskRun)
                    .where(
                        TaskRun.run_id == run_id,
                        TaskRun.worker_id == worker_id,
                        TaskRun.status == "running",
                    )
                    .values(lease_expires_at=lease_until)
                ),
            )
            await session.commit()
            return int(res.rowcount or 0) > 0

    async def ack(self, run_id: str, duration_ms: int) -> TaskRunDTO:
        now = utcnow()
        async with self._db.session() as session:
            run = await session.get(TaskRun, run_id)
            if run is None:
                raise KeyError(f"Unknown run_id: {run_id}")
            if run.status != "canceled":
                run.status = "succeeded"
            run.finished_at = now
            run.lease_expires_at = None
            run.duration_ms = max(0, duration_ms)
            task = await session.get(ScheduledTask, run.task_key)
            if task is not None:
                task.last_run_at = now
            await session.commit()
            return _run_to_dto(run)

    async def nack(self, run_id: str, error_message: str, duration_ms: int) -> TaskRunDTO:
        now = utcnow()
        safe_error = redact_string(error_message)
        async with self._db.session() as session:
            run = await session.get(TaskRun, run_id)
            if run is None:
                raise KeyError(f"Unknown run_id: {run_id}")
            run.status = "failed"
            run.finished_at = now
            run.lease_expires_at = None
            run.duration_ms = max(0, duration_ms)
            run.error_message = safe_error
            task = await session.get(ScheduledTask, run.task_key)
            if task is not None:
                task.last_run_at = now
            await session.commit()
            return _run_to_dto(run)

    async def cancel(self, run_id: str) -> TaskRunDTO:
        now = utcnow()
        async with self._db.session() as session:
            run = await session.get(TaskRun, run_id)
            if run is None:
                raise KeyError(f"Unknown run_id: {run_id}")
            if run.status in {"queued", "running"}:
                run.status = "canceled"
                run.finished_at = now
                run.lease_expires_at = None
            await session.commit()
            return _run_to_dto(run)

    async def reap_stale_leases(
        self,
        now: datetime,
        *,
        include_worker_id_mismatch: str | None = None,
    ) -> list[TaskRunDTO]:
        """Mark expired/orphaned running tasks as interrupted and re-enqueue up to max_attempts."""
        affected: list[TaskRunDTO] = []
        async with self._db.session() as session:
            stmt = select(TaskRun).where(TaskRun.status == "running")
            running_rows = (await session.execute(stmt)).scalars().all()

            for run in running_rows:
                lease_exp = _ensure_utc(run.lease_expires_at)
                is_expired = lease_exp is not None and lease_exp <= now
                is_orphaned_worker = (
                    include_worker_id_mismatch is not None
                    and run.worker_id is not None
                    and run.worker_id != include_worker_id_mismatch
                )
                if not is_expired and not is_orphaned_worker:
                    continue

                run.finished_at = now
                run.lease_expires_at = None

                if run.attempt < run.max_attempts:
                    run.status = "interrupted"
                    run.error_message = (
                        f"Task lease expired or worker interrupted on attempt "
                        f"{run.attempt}/{run.max_attempts}; scheduling retry."
                    )
                    affected.append(_run_to_dto(run))
                    task = await session.get(ScheduledTask, run.task_key)
                    if task is not None:
                        await session.flush()
                        retry_dto = await self._enqueue_in_session(
                            session,
                            task,
                            trigger_source="retry",
                            correlation_id=run.correlation_id,
                            attempt=run.attempt + 1,
                            max_attempts=run.max_attempts,
                            available_at=min(now, utcnow()),
                        )
                        affected.append(retry_dto)
                else:
                    run.status = "failed"
                    run.error_message = (
                        f"Task interrupted after exhausting max_attempts ({run.max_attempts})."
                    )
                    affected.append(_run_to_dto(run))

            await session.commit()
        return affected

    async def get_status(self, run_id: str) -> TaskRunDTO | None:
        async with self._db.session() as session:
            run = await session.get(TaskRun, run_id)
            return _run_to_dto(run) if run is not None else None

    async def list_runs(
        self,
        *,
        task_key: str | None = None,
        media_types: set[str] | None = None,
        limit: int = 50,
    ) -> list[TaskRunDTO]:
        async with self._db.session() as session:
            stmt = select(TaskRun).order_by(TaskRun.created_at.desc()).limit(limit)
            if task_key is not None:
                stmt = stmt.where(TaskRun.task_key == task_key)
            if media_types is not None:
                stmt = stmt.where(TaskRun.media_type.in_(media_types))
            rows = (await session.execute(stmt)).scalars().all()
            return [_run_to_dto(r) for r in rows]

    async def prune_old_runs(self, cutoff: datetime) -> int:
        async with self._db.session() as session:
            res = cast(
                CursorResult[object],
                await session.execute(
                    delete(TaskRun).where(
                        TaskRun.status.in_(("succeeded", "failed", "interrupted", "canceled")),
                        TaskRun.created_at < cutoff,
                    )
                ),
            )
            await session.commit()
            return int(res.rowcount or 0)
