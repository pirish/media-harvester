"""Root `/healthz`, `/readyz`, and opt-in `/metrics` endpoints (`FR-009`, `FR-010`, `Q1`)."""

from __future__ import annotations

import asyncio
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from media_harvester import __version__
from media_harvester.core.auth.contracts import (
    AuthorizationService,
    ForbiddenError,
    UnauthorizedError,
)
from media_harvester.core.auth.dependencies import get_optional_principal
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.logging import redact_string
from media_harvester.core.observability.metrics import MetricsService
from media_harvester.core.tasks.runner import TaskRunner


def build_observability_router() -> APIRouter:
    router = APIRouter(tags=["observability"])

    @router.get("/healthz")
    async def liveness_probe(request: Request) -> JSONResponse:
        config = cast(InstanceConfig, request.app.state.config)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "ok",
                "instance_id": config.instance_id,
                "process_role": config.process_role,
                "version": __version__,
            },
        )

    @router.get("/readyz")
    async def readiness_probe(request: Request) -> JSONResponse:
        config = cast(InstanceConfig, request.app.state.config)
        db = cast(DatabaseManager, request.app.state.db)
        task_runner = cast(TaskRunner, request.app.state.task_runner)

        checks: dict[str, dict[str, Any]] = {}
        all_ok = True

        # 1. Database connectivity
        try:
            await asyncio.wait_for(db.ping(), timeout=1.5)
            checks["database"] = {
                "ok": True,
                "detail": f"Database ({db.dialect}) reachable.",
            }
        except Exception as exc:
            all_ok = False
            checks["database"] = {
                "ok": False,
                "detail": redact_string(f"Database unreachable: {exc}"),
            }

        # 2. Task queue backend readiness (includes Redis PING when backend == "redis")
        try:
            tq_outcome = await asyncio.wait_for(task_runner.backend.health_check(), timeout=1.5)
            tq_ok = tq_outcome.severity == "ok"
            if not tq_ok:
                all_ok = False
            checks["task_queue"] = {
                "ok": tq_ok,
                "detail": redact_string(tq_outcome.message),
            }
        except Exception as exc:
            all_ok = False
            checks["task_queue"] = {
                "ok": False,
                "detail": redact_string(f"Task queue probe failed: {exc}"),
            }

        return JSONResponse(
            status_code=status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "ready" if all_ok else "unavailable",
                "instance_id": config.instance_id,
                "process_role": config.process_role,
                "checks": checks,
            },
        )

    @router.get("/metrics")
    async def prometheus_metrics(request: Request) -> Response:
        config = cast(InstanceConfig, request.app.state.config)
        if not config.metrics_enabled:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Metrics endpoint is disabled on this instance.",
            )

        if not config.metrics_public:
            principal = await get_optional_principal(request)
            if not principal.authenticated:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required to scrape /metrics.",
                )
            authz = cast(AuthorizationService, request.app.state.authz)
            try:
                authz.require_admin(principal)
            except UnauthorizedError as exc:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)
                ) from exc
            except ForbiddenError as exc:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
                ) from exc

        metrics_service = cast(MetricsService, request.app.state.metrics_service)
        await metrics_service.refresh_gauges()
        body, content_type = metrics_service.render_prometheus()
        return Response(content=body, media_type=content_type)

    return router
