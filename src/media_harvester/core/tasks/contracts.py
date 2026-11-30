from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel

from media_harvester.core.health.contracts import HealthCheckOutcome

TriggerSource = Literal["scheduled", "manual", "retry"]
TaskRunStatus = Literal["queued", "running", "succeeded", "interrupted", "failed", "canceled"]
TaskHandler = Callable[[], Awaitable[None]]


class SingletonTaskConflictError(RuntimeError):
    """Raised when attempting to enqueue a singleton task that is already queued or running."""

    def __init__(self, task_key: str) -> None:
        super().__init__(f"Singleton task '{task_key}' is already queued or running")
        self.task_key = task_key


@dataclass(frozen=True)
class ScheduledTaskDefinition:
    task_key: str
    display_name: str
    handler: TaskHandler
    media_type: str = "core"
    interval_seconds: int | None = None
    singleton: bool = True
    enabled: bool = True
    max_attempts: int = 3


class ScheduledTaskDTO(BaseModel):
    task_key: str
    display_name: str
    media_type: str
    interval_seconds: int | None
    singleton: bool
    enabled: bool
    max_attempts: int
    next_run_at: datetime | None
    last_run_at: datetime | None


class TaskRunDTO(BaseModel):
    run_id: str
    task_key: str
    media_type: str
    trigger_source: TriggerSource
    attempt: int
    max_attempts: int
    status: TaskRunStatus
    worker_id: str | None = None
    lease_expires_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    correlation_id: str
    error_message: str | None = None
    created_at: datetime


@runtime_checkable
class TaskQueueBackend(Protocol):
    backend_name: str

    async def startup(self) -> None: ...
    async def shutdown(self) -> None: ...
    async def health_check(self) -> HealthCheckOutcome: ...

    async def register_task(self, definition: ScheduledTaskDefinition) -> None: ...

    async def list_tasks(
        self, *, media_types: set[str] | None = None
    ) -> list[ScheduledTaskDTO]: ...

    async def enqueue(
        self,
        task_key: str,
        *,
        trigger_source: TriggerSource = "manual",
        correlation_id: str | None = None,
        attempt: int = 1,
        max_attempts: int | None = None,
        available_at: datetime | None = None,
    ) -> TaskRunDTO: ...

    async def schedule_due_tasks(self, now: datetime) -> list[TaskRunDTO]: ...
    async def claim(self, worker_id: str, lease_seconds: int) -> TaskRunDTO | None: ...
    async def heartbeat(self, run_id: str, worker_id: str, lease_seconds: int) -> bool: ...
    async def ack(self, run_id: str, duration_ms: int) -> TaskRunDTO: ...
    async def nack(self, run_id: str, error_message: str, duration_ms: int) -> TaskRunDTO: ...
    async def cancel(self, run_id: str) -> TaskRunDTO: ...
    async def reap_stale_leases(
        self, now: datetime, *, include_worker_id_mismatch: str | None = None
    ) -> list[TaskRunDTO]: ...
    async def get_status(self, run_id: str) -> TaskRunDTO | None: ...

    async def list_runs(
        self,
        *,
        task_key: str | None = None,
        media_types: set[str] | None = None,
        limit: int = 50,
    ) -> list[TaskRunDTO]: ...

    async def prune_old_runs(self, cutoff: datetime) -> int: ...
