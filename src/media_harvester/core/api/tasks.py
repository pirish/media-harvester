from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from media_harvester.core.api.schemas import ScheduledTaskItemResponse, TaskRunItemResponse
from media_harvester.core.auth.contracts import AuthorizationService, Principal
from media_harvester.core.auth.dependencies import get_current_principal
from media_harvester.core.config import InstanceConfig
from media_harvester.core.tasks.contracts import SingletonTaskConflictError
from media_harvester.core.tasks.runner import TaskRunner

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _permitted_task_media_types(
    config: InstanceConfig,
    principal: Principal,
    authz: AuthorizationService,
) -> set[str]:
    enabled = set(config.enabled_media_types_tuple)
    if authz.can_access_admin(principal):
        return {"core", *enabled}
    return {"core", *authz.effective_media_types(principal)}


@router.get("", response_model=list[ScheduledTaskItemResponse])
async def list_scheduled_tasks(
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> list[ScheduledTaskItemResponse]:
    config: InstanceConfig = request.app.state.config
    runner: TaskRunner = request.app.state.task_runner
    authz: AuthorizationService = request.app.state.authz

    allowed = _permitted_task_media_types(config, principal, authz)
    tasks = await runner.backend.list_tasks(media_types=allowed)
    active_keys = runner.registered_task_keys
    return [ScheduledTaskItemResponse(**t.model_dump()) for t in tasks if t.task_key in active_keys]


@router.post(
    "/{task_key}/trigger",
    response_model=TaskRunItemResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_task(
    task_key: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> TaskRunItemResponse:
    runner: TaskRunner = request.app.state.task_runner
    authz: AuthorizationService = request.app.state.authz

    if task_key not in runner.registered_task_keys:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_key}' not found on this instance",
        )

    tasks = await runner.backend.list_tasks()
    task_meta = next((t for t in tasks if t.task_key == task_key), None)
    if task_meta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    if task_meta.media_type == "core":
        if not authz.can_access_admin(principal):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator privileges required to trigger core tasks",
            )
    elif not authz.can_access_media(principal, task_meta.media_type, write=True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Insufficient permissions to trigger '{task_meta.media_type}' tasks",
        )

    correlation_id = getattr(request.state, "request_id", None)
    try:
        run = await runner.trigger_manual(task_key, correlation_id=correlation_id)
    except SingletonTaskConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return TaskRunItemResponse(**run.model_dump())


@router.get("/runs", response_model=list[TaskRunItemResponse])
async def list_task_runs(
    request: Request,
    task_key: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    principal: Principal = Depends(get_current_principal),
) -> list[TaskRunItemResponse]:
    config: InstanceConfig = request.app.state.config
    runner: TaskRunner = request.app.state.task_runner
    authz: AuthorizationService = request.app.state.authz

    allowed = _permitted_task_media_types(config, principal, authz)
    runs = await runner.backend.list_runs(task_key=task_key, media_types=allowed, limit=limit)
    return [TaskRunItemResponse(**r.model_dump()) for r in runs]


@router.post("/runs/{run_id}/cancel", response_model=TaskRunItemResponse)
async def cancel_task_run(
    run_id: str,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> TaskRunItemResponse:
    runner: TaskRunner = request.app.state.task_runner
    authz: AuthorizationService = request.app.state.authz

    existing = await runner.backend.get_status(run_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task run not found")

    if existing.media_type == "core":
        if not authz.can_access_admin(principal):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator privileges required to cancel core tasks",
            )
    elif not authz.can_access_media(principal, existing.media_type, write=True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to cancel this task run",
        )

    canceled = await runner.cancel_run(run_id)
    return TaskRunItemResponse(**canceled.model_dump())
