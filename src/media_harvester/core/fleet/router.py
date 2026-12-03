"""REST API router for `/api/v1/fleet/*` peer discovery and shared config sync."""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import get_current_principal, require_admin
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.fleet.models import (
    PeerHealthSnapshotDTO,
    SharedSyncRunDTO,
    SharedSyncStatusDTO,
)
from media_harvester.core.fleet.peers import PeerHealthService
from media_harvester.core.fleet.sync import SharedConfigSyncService


def build_fleet_router() -> APIRouter:
    router = APIRouter(prefix="/fleet", tags=["fleet"])

    @router.get("/peers", response_model=list[PeerHealthSnapshotDTO])
    async def list_fleet_peers(
        request: Request,
        _principal: Principal = Depends(get_current_principal),
    ) -> list[PeerHealthSnapshotDTO]:
        peer_service = cast(PeerHealthService, request.app.state.peer_health_service)
        return peer_service.list_cached_snapshots()

    @router.get("/sync/status", response_model=SharedSyncStatusDTO)
    async def get_shared_sync_status(
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> SharedSyncStatusDTO:
        sync_service = cast(SharedConfigSyncService, request.app.state.shared_sync_service)
        db = cast(DatabaseManager, request.app.state.db)
        async with db.session() as session:
            return await sync_service.get_status(session)

    @router.post("/sync", response_model=SharedSyncRunDTO)
    async def trigger_shared_sync(
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> SharedSyncRunDTO:
        sync_service = cast(SharedConfigSyncService, request.app.state.shared_sync_service)
        if not sync_service.enabled:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Shared declarative config sync is not configured on this instance.",
            )
        return await sync_service.run_sync(trigger="manual")

    @router.get("/sync/history", response_model=list[SharedSyncRunDTO])
    async def list_shared_sync_history(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        _principal: Principal = Depends(require_admin),
    ) -> list[SharedSyncRunDTO]:
        sync_service = cast(SharedConfigSyncService, request.app.state.shared_sync_service)
        db = cast(DatabaseManager, request.app.state.db)
        async with db.session() as session:
            return await sync_service.list_history(session, limit=limit)

    return router
