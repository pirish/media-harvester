from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse

from media_harvester import __version__
from media_harvester.core.api.schemas import (
    BootstrapResponse,
    HealthCheckItemResponse,
    PrincipalSummaryResponse,
    SystemStatusResponse,
)
from media_harvester.core.auth.contracts import AuthorizationService, Principal
from media_harvester.core.auth.dependencies import (
    get_current_principal,
    get_optional_principal,
    require_admin,
)
from media_harvester.core.auth.service import AuthService
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.events import EventBus
from media_harvester.core.health.service import HealthService
from media_harvester.core.logging import get_log_file_path, read_recent_logs, redact_string
from media_harvester.core.modules.registry import MediaModuleRegistry

router = APIRouter(prefix="/system", tags=["system"])


def _principal_summary(
    principal: Principal,
    authz: AuthorizationService,
) -> PrincipalSummaryResponse:
    return PrincipalSummaryResponse(
        authenticated=principal.authenticated,
        user_id=principal.user_id,
        username=principal.username,
        auth_source=principal.auth_source,
        role=principal.role,
        allowed_media_types=list(authz.effective_media_types(principal)),
    )


@router.get("/bootstrap", response_model=BootstrapResponse)
async def get_bootstrap(
    request: Request,
    principal: Principal = Depends(get_optional_principal),
) -> BootstrapResponse:
    config: InstanceConfig = request.app.state.config
    db: DatabaseManager = request.app.state.db
    auth_service: AuthService = request.app.state.auth_service
    authz: AuthorizationService = request.app.state.authz
    registry: MediaModuleRegistry = request.app.state.module_registry

    async with db.session() as session:
        setup_required = await auth_service.is_setup_required(session)

    if principal.authenticated:
        permitted = authz.effective_media_types(principal)
        workspaces = registry.descriptors(allowed_media_types=permitted)
    else:
        workspaces = []

    peer_service = getattr(request.app.state, "peer_health_service", None)
    has_peers = bool(peer_service is not None and peer_service.has_peers)

    return BootstrapResponse(
        instance_id=config.instance_id,
        instance_name=config.instance_name,
        instance_mode=config.instance_mode,
        auth_mode=config.auth_mode,
        rbac_enabled=config.auth_rbac_enabled,
        setup_required=setup_required,
        oidc_enabled=config.auth_mode == "oidc",
        local_admin_fallback_enabled=(
            config.auth_oidc_allow_local_admin_fallback if config.auth_mode == "oidc" else True
        ),
        enabled_media_types=list(config.enabled_media_types_tuple),
        workspaces=workspaces,
        principal=_principal_summary(principal, authz),
        has_peers=has_peers,
    )


@router.get("/status", response_model=SystemStatusResponse)
async def get_system_status(
    request: Request,
    _principal: Principal = Depends(get_current_principal),
) -> SystemStatusResponse:
    config: InstanceConfig = request.app.state.config
    health_service: HealthService = request.app.state.health_service
    started_at: float = request.app.state.started_at
    uptime = max(0.0, time.monotonic() - started_at)

    return SystemStatusResponse(
        instance_id=config.instance_id,
        instance_name=config.instance_name,
        version=__version__,
        instance_mode=config.instance_mode,
        process_role=config.process_role,
        enabled_media_types=list(config.enabled_media_types_tuple),
        database_dialect=config.database_dialect,
        db_schema=config.effective_db_schema,
        task_queue_backend=config.task_queue_backend,
        auth_mode=config.auth_mode,
        rbac_enabled=config.auth_rbac_enabled,
        uptime_seconds=round(uptime, 3),
        health_summary=await health_service.summary(),
    )


@router.get("/health", response_model=list[HealthCheckItemResponse])
async def get_system_health(
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> list[HealthCheckItemResponse]:
    health_service: HealthService = request.app.state.health_service
    authz: AuthorizationService = request.app.state.authz
    allowed: set[str] | None = None
    if not authz.can_access_admin(principal):
        allowed = {"core", *authz.effective_media_types(principal)}
    outcomes = await health_service.list_results(allowed_media_types=allowed)
    return [HealthCheckItemResponse(**item.model_dump()) for item in outcomes]


@router.post("/health", response_model=list[HealthCheckItemResponse])
async def run_system_health(
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> list[HealthCheckItemResponse]:
    health_service: HealthService = request.app.state.health_service
    outcomes = await health_service.run_all()
    return [HealthCheckItemResponse(**item.model_dump()) for item in outcomes]


@router.get("/events")
async def stream_system_events(
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> StreamingResponse:
    event_bus: EventBus = request.app.state.event_bus
    authz: AuthorizationService = request.app.state.authz
    return StreamingResponse(
        event_bus.subscribe(principal=principal, authz=authz),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/logs")
async def get_system_logs(
    request: Request,
    limit: int = Query(default=200, ge=1, le=2000),
    level: str | None = Query(default=None),
    _principal: Principal = Depends(require_admin),
) -> list[dict[str, Any]]:
    config: InstanceConfig = request.app.state.config
    log_path = get_log_file_path(config.data_dir)
    return read_recent_logs(log_path, limit=limit, level=level)


@router.get("/logs/download", response_class=PlainTextResponse)
async def download_system_logs(
    request: Request,
    _principal: Principal = Depends(require_admin),
) -> PlainTextResponse:
    config: InstanceConfig = request.app.state.config
    log_path = get_log_file_path(config.data_dir)
    if not log_path.exists():
        content = ""
    else:
        content = redact_string(log_path.read_text(encoding="utf-8", errors="replace"))
    return PlainTextResponse(
        content=content,
        headers={
            "Content-Disposition": f'attachment; filename="{config.instance_id}-harvester.log"'
        },
    )
