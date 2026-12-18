"""REST API & provider-authenticated webhook router for `/api/v1/chatops/*` (`013`)."""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import PlainTextResponse

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import require_admin
from media_harvester.core.chatops.models import (
    AuthorizedChatSenderCreate,
    AuthorizedChatSenderDTO,
    AuthorizedChatSenderUpdate,
    ChatCommandAuditDTO,
    ChatOpsStatusDTO,
    ChatPlatform,
)
from media_harvester.core.chatops.service import (
    ChatOpsConflictError,
    ChatOpsForbiddenError,
    ChatOpsManagementService,
    ChatOpsNotFoundError,
    ChatOpsValidationError,
)
from media_harvester.core.db.engine import DatabaseManager


def _get_service(request: Request) -> ChatOpsManagementService:
    return cast(ChatOpsManagementService, request.app.state.chatops_service)


def _get_db(request: Request) -> DatabaseManager:
    return cast(DatabaseManager, request.app.state.db)


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ChatOpsNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, ChatOpsConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, ChatOpsForbiddenError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, ChatOpsValidationError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
    raise exc


def build_chatops_router() -> APIRouter:
    router = APIRouter(prefix="/chatops", tags=["chatops"])

    # ------------------------------------------------------------------
    # Admin Management Endpoints (Require admin role)
    # ------------------------------------------------------------------

    @router.get("/status", response_model=ChatOpsStatusDTO)
    async def get_chatops_status(
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> ChatOpsStatusDTO:
        service = _get_service(request)
        async with _get_db(request).session() as session:
            return await service.get_status(session)

    @router.get("/senders", response_model=list[AuthorizedChatSenderDTO])
    async def list_chat_senders(
        request: Request,
        instance_id: str | None = Query(default=None),
        platform: ChatPlatform | None = Query(default=None),
        _principal: Principal = Depends(require_admin),
    ) -> list[AuthorizedChatSenderDTO]:
        service = _get_service(request)
        async with _get_db(request).session() as session:
            return await service.list_senders(session, instance_id=instance_id, platform=platform)

    @router.post(
        "/senders",
        response_model=AuthorizedChatSenderDTO,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_chat_sender(
        payload: AuthorizedChatSenderCreate,
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> AuthorizedChatSenderDTO:
        service = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await service.create_sender(session, payload)
        except Exception as exc:
            raise _map_error(exc) from exc

    @router.put("/senders/{sender_id}", response_model=AuthorizedChatSenderDTO)
    async def update_chat_sender(
        sender_id: str,
        payload: AuthorizedChatSenderUpdate,
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> AuthorizedChatSenderDTO:
        service = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                return await service.update_sender(session, sender_id, payload)
        except Exception as exc:
            raise _map_error(exc) from exc

    @router.delete("/senders/{sender_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_chat_sender(
        sender_id: str,
        request: Request,
        _principal: Principal = Depends(require_admin),
    ) -> Response:
        service = _get_service(request)
        try:
            async with _get_db(request).session() as session:
                await service.delete_sender(session, sender_id)
        except Exception as exc:
            raise _map_error(exc) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get("/audit", response_model=list[ChatCommandAuditDTO])
    async def list_chat_audit_logs(
        request: Request,
        instance_id: str | None = Query(default=None),
        platform: ChatPlatform | None = Query(default=None),
        status_filter: str | None = Query(default=None, alias="status"),
        limit: int = Query(default=50, ge=1, le=200),
        _principal: Principal = Depends(require_admin),
    ) -> list[ChatCommandAuditDTO]:
        service = _get_service(request)
        async with _get_db(request).session() as session:
            return await service.list_audit_logs(
                session,
                instance_id=instance_id,
                platform=platform,
                status=status_filter,
                limit=limit,
            )

    # ------------------------------------------------------------------
    # Provider-Authenticated Inbound Webhooks (No User Session Cookie)
    # ------------------------------------------------------------------

    @router.post("/webhooks/telegram/{instance_id}")
    async def telegram_webhook(
        instance_id: str,
        payload: dict[str, Any],
        request: Request,
        secret_token: str | None = Header(default=None, alias="X-Telegram-Bot-Api-Secret-Token"),
    ) -> dict[str, Any]:
        service = _get_service(request)
        try:
            return await service.handle_telegram_webhook(
                instance_id=instance_id,
                secret_token_header=secret_token,
                update_payload=payload,
            )
        except Exception as exc:
            raise _map_error(exc) from exc

    @router.get("/webhooks/whatsapp/{instance_id}", response_class=PlainTextResponse)
    async def whatsapp_webhook_verify(
        instance_id: str,
        request: Request,
        hub_mode: str | None = Query(default=None, alias="hub.mode"),
        hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
        hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
    ) -> PlainTextResponse:
        service = _get_service(request)
        try:
            challenge = await service.verify_whatsapp_challenge(
                instance_id=instance_id,
                hub_mode=hub_mode,
                hub_verify_token=hub_verify_token,
                hub_challenge=hub_challenge,
            )
        except Exception as exc:
            raise _map_error(exc) from exc
        return PlainTextResponse(content=challenge, status_code=status.HTTP_200_OK)

    @router.post("/webhooks/whatsapp/{instance_id}")
    async def whatsapp_webhook_receive(
        instance_id: str,
        request: Request,
        hub_sig: str | None = Header(default=None, alias="X-Hub-Signature-256"),
        bridge_secret: str | None = Header(default=None, alias="X-Harvester-Webhook-Secret"),
        bridge_hmac: str | None = Header(default=None, alias="X-Webhook-Signature"),
    ) -> dict[str, Any]:
        service = _get_service(request)
        raw_body = await request.body()
        try:
            return await service.handle_whatsapp_webhook(
                instance_id=instance_id,
                raw_body=raw_body,
                hub_signature_256=hub_sig,
                bridge_secret_header=bridge_secret,
                bridge_hmac_header=bridge_hmac,
            )
        except Exception as exc:
            raise _map_error(exc) from exc

    return router
