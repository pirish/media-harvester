from __future__ import annotations

from fastapi import APIRouter

from media_harvester.core.api import auth, settings, system, tasks


def build_core_api_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    router.include_router(system.router)
    router.include_router(settings.router)
    router.include_router(tasks.router)
    router.include_router(auth.router)
    return router
