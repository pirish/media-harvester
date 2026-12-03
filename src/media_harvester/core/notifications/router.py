"""REST API router for `/api/v1/notifications/*` target management, testing, and delivery logs."""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import get_current_principal
from media_harvester.core.config import MediaType
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.notifications.models import (
    DeliveryStatus,
    NotificationCatalogEntryDTO,
    NotificationDeliveryDTO,
    NotificationDraftTestRequest,
    NotificationTargetCreate,
    NotificationTargetDTO,
    NotificationTargetUpdate,
    NotificationTestResponse,
)
from media_harvester.core.notifications.service import (
    NotificationForbiddenError,
    NotificationNotFoundError,
    NotificationService,
    NotificationValidationError,
)
from media_harvester.core.plugins.contracts import NotificationTrigger
from media_harvester.core.plugins.service import ManagedResourceConflictError


def _get_service(request: Request) -> NotificationService:
    return cast(NotificationService, request.app.state.notification_service)


def _get_db(request: Request) -> DatabaseManager:
    return cast(DatabaseManager, request.app.state.db)


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, NotificationValidationError):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"message": str(exc), "field_errors": exc.field_errors},
        )
    if isinstance(exc, ManagedResourceConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "locked_fields": exc.locked_fields},
        )
    if isinstance(exc, NotificationForbiddenError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, NotificationNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    raise exc


def build_notifications_router() -> APIRouter:
    router = APIRouter(prefix="/notifications", tags=["notifications"])

    @router.get("/catalog", response_model=list[NotificationCatalogEntryDTO])
    async def list_notification_catalog(
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> list[NotificationCatalogEntryDTO]:
        return _get_service(request).list_catalog(principal)

    @router.get("/targets", response_model=list[NotificationTargetDTO])
    async def list_notification_targets(
        request: Request,
        media_type: MediaType | None = Query(default=None),
        principal: Principal = Depends(get_current_principal),
    ) -> list[NotificationTargetDTO]:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await service.list_targets(
                    session, principal=principal, media_type=media_type
                )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post(
        "/targets",
        response_model=NotificationTargetDTO,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_notification_target(
        payload: NotificationTargetCreate,
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> NotificationTargetDTO:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await service.create_target(session, payload, principal=principal)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/targets/test-draft", response_model=NotificationTestResponse)
    async def test_draft_notification_target(
        payload: NotificationDraftTestRequest,
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> NotificationTestResponse:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await service.test_draft(session, payload, principal=principal)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.get("/targets/{instance_id}", response_model=NotificationTargetDTO)
    async def get_notification_target(
        instance_id: str,
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> NotificationTargetDTO:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await service.get_target(session, instance_id, principal=principal)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.put("/targets/{instance_id}", response_model=NotificationTargetDTO)
    async def update_notification_target(
        instance_id: str,
        payload: NotificationTargetUpdate,
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> NotificationTargetDTO:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await service.update_target(
                    session, instance_id, payload, principal=principal
                )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.delete("/targets/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_notification_target(
        instance_id: str,
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> Response:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                await service.delete_target(session, instance_id, principal=principal)
        except Exception as exc:
            raise _handle_error(exc) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/targets/{instance_id}/test", response_model=NotificationTestResponse)
    async def test_saved_notification_target(
        instance_id: str,
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> NotificationTestResponse:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await service.test_saved(session, instance_id, principal=principal)
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.get("/deliveries", response_model=list[NotificationDeliveryDTO])
    async def list_notification_deliveries(
        request: Request,
        instance_id: str | None = Query(default=None),
        delivery_status: DeliveryStatus | None = Query(default=None, alias="status"),
        media_type: str | None = Query(default=None),
        trigger: NotificationTrigger | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        principal: Principal = Depends(get_current_principal),
    ) -> list[NotificationDeliveryDTO]:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await service.list_deliveries(
                    session,
                    principal=principal,
                    instance_id=instance_id,
                    status=delivery_status,
                    media_type=media_type,
                    trigger=trigger,
                    limit=limit,
                )
        except Exception as exc:
            raise _handle_error(exc) from exc

    @router.post("/deliveries/{delivery_id}/retry", response_model=NotificationDeliveryDTO)
    async def retry_notification_delivery(
        delivery_id: str,
        request: Request,
        principal: Principal = Depends(get_current_principal),
    ) -> NotificationDeliveryDTO:
        service = _get_service(request)
        db = _get_db(request)
        try:
            async with db.session() as session:
                return await service.retry_delivery(session, delivery_id, principal=principal)
        except Exception as exc:
            raise _handle_error(exc) from exc

    return router
