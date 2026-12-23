from __future__ import annotations

from fastapi import APIRouter

from media_harvester.core.api import auth, downloads, indexers, plugins, settings, system, tasks
from media_harvester.core.chatops.router import build_chatops_router
from media_harvester.core.fleet.router import build_fleet_router
from media_harvester.core.integrations.media_cron.router import (
    router as media_cron_router,
)
from media_harvester.core.notifications.router import build_notifications_router


def build_core_api_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    router.include_router(system.router)
    router.include_router(settings.router)
    router.include_router(tasks.router)
    router.include_router(auth.router)
    router.include_router(plugins.router)
    router.include_router(indexers.router)
    router.include_router(downloads.clients_router)
    router.include_router(downloads.mappings_router)
    router.include_router(build_notifications_router())
    router.include_router(build_fleet_router())
    router.include_router(build_chatops_router())
    router.include_router(media_cron_router)
    return router
