"""FastAPI router for `/api/v1/integrations/media-cron/*` (`014`, Protocol v1)."""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.auth.dependencies import get_current_principal, require_admin
from media_harvester.core.config import VALID_MEDIA_TYPE_SET, MediaType
from media_harvester.core.integrations.media_cron.models import (
    INTEGRATION_PROTOCOL_VERSION,
    SUPPORTED_INTEGRATION_PROTOCOLS,
    AdHocIntakeRequest,
    AdHocIntakeResponse,
    DelegatedJobStatus,
    DelegatedJobSummaryDTO,
    ExternalReviewEventRequest,
    ExternalReviewEventResponse,
    ExternalReviewItemDTO,
    ExternalReviewStatus,
    ExternalReviewStatusUpdateRequest,
    HandshakeResponse,
    JobActionResponse,
    JobClaimRequest,
    JobClaimResponse,
    JobCompleteRequest,
    JobCompleteResponse,
    JobFailRequest,
    JobFailResponse,
    JobHeartbeatRequest,
    JobHeartbeatResponse,
    ManagedDownloadsSnapshotResponse,
    MediaCronAdminStatusResponse,
    WorkerHeartbeatRequest,
    WorkerHeartbeatResponse,
)
from media_harvester.core.integrations.media_cron.service import (
    MediaCronConflictError,
    MediaCronForbiddenError,
    MediaCronIntegrationService,
    MediaCronNotFoundError,
    MediaCronValidationError,
)


def _negotiate_protocol(
    response: Response,
    x_integration_protocol: str | None = Header(default=None, alias="X-Integration-Protocol"),
) -> str:
    response.headers["X-Integration-Protocol"] = INTEGRATION_PROTOCOL_VERSION
    if x_integration_protocol is not None:
        cleaned = x_integration_protocol.strip()
        if cleaned and cleaned not in SUPPORTED_INTEGRATION_PROTOCOLS:
            raise HTTPException(
                status_code=status.HTTP_426_UPGRADE_REQUIRED,
                detail={
                    "message": f"Unsupported integration protocol version '{cleaned}'.",
                    "supported_versions": list(SUPPORTED_INTEGRATION_PROTOCOLS),
                },
                headers={"X-Integration-Protocol": INTEGRATION_PROTOCOL_VERSION},
            )
    return INTEGRATION_PROTOCOL_VERSION


def _require_worker_role(principal: Principal = Depends(get_current_principal)) -> Principal:
    """Require `curator` or `admin` role for Media-Cron worker runtime endpoints (`FR-003`)."""
    if principal.role not in ("curator", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Media-Cron worker integration endpoints require 'curator' or 'admin' role.",
        )
    return principal


def _get_service(request: Request) -> MediaCronIntegrationService:
    return cast(MediaCronIntegrationService, request.app.state.media_cron_service)


def _translate_error(exc: Exception) -> HTTPException:
    if isinstance(exc, MediaCronNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, MediaCronForbiddenError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, MediaCronConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, MediaCronValidationError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
    raise exc


router = APIRouter(
    prefix="/integrations/media-cron",
    tags=["integrations-media-cron"],
    dependencies=[Depends(_negotiate_protocol)],
)


# ---------------------------------------------------------------------------
# Worker Runtime Endpoints (curator+ scoped to enabled & permitted domains)
# ---------------------------------------------------------------------------


@router.get("/handshake", response_model=HandshakeResponse)
async def media_cron_handshake(
    request: Request,
    principal: Principal = Depends(_require_worker_role),
) -> HandshakeResponse:
    return await _get_service(request).get_handshake(principal)


@router.post("/workers/heartbeat", response_model=WorkerHeartbeatResponse)
async def media_cron_worker_heartbeat(
    body: WorkerHeartbeatRequest,
    request: Request,
    principal: Principal = Depends(_require_worker_role),
) -> WorkerHeartbeatResponse:
    try:
        return await _get_service(request).register_worker_heartbeat(body, principal)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/managed-downloads", response_model=ManagedDownloadsSnapshotResponse)
async def media_cron_managed_downloads(
    request: Request,
    media_types: str | None = Query(default=None),
    principal: Principal = Depends(_require_worker_role),
) -> ManagedDownloadsSnapshotResponse:
    parsed_mts: list[MediaType] | None = None
    if media_types:
        raw_items = [x.strip().lower() for x in media_types.split(",") if x.strip()]
        for item in raw_items:
            if item not in VALID_MEDIA_TYPE_SET:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Media domain '{item}' is not enabled on this instance.",
                )
        parsed_mts = [cast(MediaType, item) for item in raw_items]
    try:
        return await _get_service(request).get_managed_downloads_snapshot(
            principal, media_types=parsed_mts
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/jobs/claim", response_model=JobClaimResponse)
async def media_cron_claim_jobs(
    body: JobClaimRequest,
    request: Request,
    principal: Principal = Depends(_require_worker_role),
) -> JobClaimResponse:
    try:
        return await _get_service(request).claim_jobs(body, principal)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/jobs/{job_id}/heartbeat", response_model=JobHeartbeatResponse)
async def media_cron_job_heartbeat(
    job_id: str,
    body: JobHeartbeatRequest,
    request: Request,
    principal: Principal = Depends(_require_worker_role),
) -> JobHeartbeatResponse:
    try:
        return await _get_service(request).renew_job_lease(job_id, body, principal)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/jobs/{job_id}/complete", response_model=JobCompleteResponse)
async def media_cron_complete_job(
    job_id: str,
    body: JobCompleteRequest,
    request: Request,
    principal: Principal = Depends(_require_worker_role),
) -> JobCompleteResponse:
    try:
        return await _get_service(request).complete_job(job_id, body, principal)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/jobs/{job_id}/fail", response_model=JobFailResponse)
async def media_cron_fail_job(
    job_id: str,
    body: JobFailRequest,
    request: Request,
    principal: Principal = Depends(_require_worker_role),
) -> JobFailResponse:
    try:
        return await _get_service(request).fail_job(job_id, body, principal)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/adhoc-intake", response_model=AdHocIntakeResponse)
async def media_cron_adhoc_intake(
    body: AdHocIntakeRequest,
    request: Request,
    principal: Principal = Depends(_require_worker_role),
) -> AdHocIntakeResponse:
    try:
        return await _get_service(request).submit_adhoc_intake(body, principal)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/review-events", response_model=ExternalReviewEventResponse)
async def media_cron_submit_review_event(
    body: ExternalReviewEventRequest,
    request: Request,
    response: Response,
    principal: Principal = Depends(_require_worker_role),
) -> ExternalReviewEventResponse:
    try:
        dto, created = await _get_service(request).submit_review_event(body, principal)
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return dto
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post(
    "/review-events/{review_item_id}/status",
    response_model=ExternalReviewItemDTO,
)
async def media_cron_update_review_status(
    review_item_id: str,
    body: ExternalReviewStatusUpdateRequest,
    request: Request,
    principal: Principal = Depends(_require_worker_role),
) -> ExternalReviewItemDTO:
    try:
        return await _get_service(request).update_review_event_status(
            review_item_id, body, principal
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


# ---------------------------------------------------------------------------
# Admin Management Endpoints (`admin` role required)
# ---------------------------------------------------------------------------


@router.get("/status", response_model=MediaCronAdminStatusResponse)
async def media_cron_admin_status(
    request: Request,
    _admin: Principal = Depends(require_admin),
) -> MediaCronAdminStatusResponse:
    return await _get_service(request).get_admin_status()


@router.get("/jobs", response_model=list[DelegatedJobSummaryDTO])
async def media_cron_list_jobs(
    request: Request,
    media_type: MediaType | None = Query(default=None),
    job_status: DelegatedJobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    _admin: Principal = Depends(require_admin),
) -> list[DelegatedJobSummaryDTO]:
    try:
        return await _get_service(request).list_jobs(
            media_type=media_type, status=job_status, limit=limit
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/jobs/{job_id}/retry", response_model=JobActionResponse)
async def media_cron_retry_job(
    job_id: str,
    request: Request,
    _admin: Principal = Depends(require_admin),
) -> JobActionResponse:
    try:
        return await _get_service(request).retry_job(job_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/jobs/{job_id}/fallback-builtin", response_model=JobActionResponse)
async def media_cron_fallback_builtin(
    job_id: str,
    request: Request,
    _admin: Principal = Depends(require_admin),
) -> JobActionResponse:
    try:
        return await _get_service(request).execute_builtin_fallback(job_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/review-items", response_model=list[ExternalReviewItemDTO])
async def media_cron_list_review_items(
    request: Request,
    review_status: ExternalReviewStatus | None = Query(default=None, alias="status"),
    media_type: MediaType | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    _admin: Principal = Depends(require_admin),
) -> list[ExternalReviewItemDTO]:
    return await _get_service(request).list_review_items(
        status=review_status, media_type=media_type, limit=limit
    )


@router.post("/review-items/{item_id}/dismiss", response_model=ExternalReviewItemDTO)
async def media_cron_dismiss_review_item(
    item_id: str,
    request: Request,
    _admin: Principal = Depends(require_admin),
) -> ExternalReviewItemDTO:
    try:
        return await _get_service(request).dismiss_review_item(item_id)
    except Exception as exc:
        raise _translate_error(exc) from exc
