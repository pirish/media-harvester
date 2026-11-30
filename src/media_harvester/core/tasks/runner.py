from __future__ import annotations

import asyncio
import time
from contextlib import suppress
from uuid import uuid4

import structlog

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.events import EventBus
from media_harvester.core.logging import redact_string
from media_harvester.core.tasks.contracts import (
    ScheduledTaskDefinition,
    TaskQueueBackend,
    TaskRunDTO,
)

logger = structlog.get_logger(__name__)


class TaskRunner:
    """Coordinates recurring scheduling, async worker execution, heartbeats, and lease reaping."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        backend: TaskQueueBackend,
        event_bus: EventBus,
    ) -> None:
        self._config = config
        self._backend = backend
        self._event_bus = event_bus
        self._worker_id = f"{config.instance_id}-{uuid4().hex[:8]}"
        self._definitions: dict[str, ScheduledTaskDefinition] = {}
        self._running_tasks: dict[str, asyncio.Task[None]] = {}
        self._loop_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    @property
    def backend(self) -> TaskQueueBackend:
        return self._backend

    @property
    def worker_id(self) -> str:
        return self._worker_id

    @property
    def registered_task_keys(self) -> set[str]:
        return set(self._definitions.keys())

    async def register(self, definition: ScheduledTaskDefinition) -> None:
        self._definitions[definition.task_key] = definition
        await self._backend.register_task(definition)

    async def start(self) -> None:
        await self._backend.startup()
        # Reap orphaned runs on boot (single-process SQLite: any prior worker_id is dead)
        mismatch = self._worker_id if self._config.database_dialect == "sqlite" else None
        reaped = await self._backend.reap_stale_leases(
            utcnow(), include_worker_id_mismatch=mismatch
        )
        for item in reaped:
            await self._publish_run_event("task.updated", item)

        if self._config.process_role in {"all", "worker"}:
            self._stop_event.clear()
            self._loop_task = asyncio.create_task(self._run_loop(), name="harvester-task-runner")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._loop_task is not None:
            self._loop_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._loop_task
            self._loop_task = None
        for task in list(self._running_tasks.values()):
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        self._running_tasks.clear()
        await self._backend.shutdown()

    async def trigger_manual(
        self,
        task_key: str,
        *,
        correlation_id: str | None = None,
    ) -> TaskRunDTO:
        if task_key not in self._definitions:
            raise KeyError(f"Task '{task_key}' is not registered on this instance")
        run = await self._backend.enqueue(
            task_key,
            trigger_source="manual",
            correlation_id=correlation_id,
            max_attempts=self._definitions[task_key].max_attempts,
        )
        await self._publish_run_event("task.queued", run)
        return run

    async def cancel_run(self, run_id: str) -> TaskRunDTO:
        run = await self._backend.cancel(run_id)
        running = self._running_tasks.get(run_id)
        if running is not None:
            running.cancel()
        await self._publish_run_event("task.canceled", run)
        return run

    async def process_once(self) -> TaskRunDTO | None:
        """Execute a single schedule/reap/claim cycle synchronously (for deterministic tests)."""
        now = utcnow()
        reaped = await self._backend.reap_stale_leases(now)
        for item in reaped:
            await self._publish_run_event("task.updated", item)
        due = await self._backend.schedule_due_tasks(now)
        for item in due:
            await self._publish_run_event("task.queued", item)
        claimed = await self._backend.claim(self._worker_id, self._config.task_lease_seconds)
        if claimed is None:
            return None
        return await self._execute_run(claimed)

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                now = utcnow()
                reaped = await self._backend.reap_stale_leases(now)
                for item in reaped:
                    await self._publish_run_event("task.updated", item)

                due = await self._backend.schedule_due_tasks(now)
                for item in due:
                    await self._publish_run_event("task.queued", item)

                claimed = await self._backend.claim(
                    self._worker_id, self._config.task_lease_seconds
                )
                if claimed is not None:
                    exec_task = asyncio.create_task(self._execute_run_wrapper(claimed))
                    self._running_tasks[claimed.run_id] = exec_task
                    continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("task_runner_tick_error", error=redact_string(str(exc)))

            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self._config.task_poll_interval_seconds,
                )
            except TimeoutError:
                continue

    async def _execute_run_wrapper(self, run: TaskRunDTO) -> None:
        try:
            await self._execute_run(run)
        finally:
            self._running_tasks.pop(run.run_id, None)

    async def _heartbeat_loop(self, run_id: str, stop_hb: asyncio.Event) -> None:
        while not stop_hb.is_set():
            try:
                await asyncio.wait_for(stop_hb.wait(), timeout=self._config.task_heartbeat_seconds)
            except TimeoutError:
                await self._backend.heartbeat(
                    run_id, self._worker_id, self._config.task_lease_seconds
                )

    async def _execute_run(self, run: TaskRunDTO) -> TaskRunDTO:
        definition = self._definitions.get(run.task_key)
        started = time.monotonic()
        await self._publish_run_event("task.running", run)

        structlog.contextvars.bind_contextvars(
            task_run_id=run.run_id,
            task_key=run.task_key,
            correlation_id=run.correlation_id,
        )
        stop_hb = asyncio.Event()
        hb_task = asyncio.create_task(self._heartbeat_loop(run.run_id, stop_hb))
        try:
            if definition is None:
                raise KeyError(f"No handler registered for task '{run.task_key}'")
            logger.info("task_started", task_key=run.task_key, attempt=run.attempt)
            await definition.handler()
            elapsed_ms = int((time.monotonic() - started) * 1000)
            finished = await self._backend.ack(run.run_id, elapsed_ms)
            logger.info("task_succeeded", task_key=run.task_key, duration_ms=elapsed_ms)
            await self._publish_run_event("task.succeeded", finished)
            return finished
        except asyncio.CancelledError:
            finished = await self._backend.cancel(run.run_id)
            await self._publish_run_event("task.canceled", finished)
            return finished
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            safe_err = redact_string(str(exc))
            finished = await self._backend.nack(run.run_id, safe_err, elapsed_ms)
            logger.error("task_failed", task_key=run.task_key, error=safe_err)
            await self._publish_run_event("task.failed", finished)
            return finished
        finally:
            stop_hb.set()
            hb_task.cancel()
            with suppress(asyncio.CancelledError):
                await hb_task
            structlog.contextvars.unbind_contextvars("task_run_id", "task_key", "correlation_id")

    async def _publish_run_event(self, event_name: str, run: TaskRunDTO) -> None:
        await self._event_bus.publish(
            event_name,
            run.model_dump(mode="json"),
            media_type=run.media_type,
        )
