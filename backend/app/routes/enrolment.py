from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status

from ..auth_schemas import (
    CollectorMetadata,
    DeviceEnrolmentRequest,
    EnrolmentCodeRequest,
)
from ..services import enrolment_service
from ..services.auth_service import AuthForbidden, SESSION_COOKIE_NAME
from ..services.ingestion import IngestionRateLimited
from .auth import require_overseer


router = APIRouter(prefix="/api")


@router.post("/devices/enrolment-codes", status_code=status.HTTP_201_CREATED)
def post_enrolment_code(
    data: EnrolmentCodeRequest,
    response: Response,
    user=Depends(require_overseer),
):
    response.headers["Cache-Control"] = "no-store"
    return enrolment_service.create_enrolment_code(user, data)


@router.get("/devices/enrolment-codes")
def get_enrolment_codes(
    response: Response,
    include_history: bool = True,
    user=Depends(require_overseer),
):
    response.headers["Cache-Control"] = "no-store"
    return enrolment_service.list_enrolment_codes(user, include_history)


@router.post("/devices/enrolment-codes/{code_id}/revoke")
def post_revoke_enrolment_code(
    code_id: str,
    response: Response,
    user=Depends(require_overseer),
):
    response.headers["Cache-Control"] = "no-store"
    return enrolment_service.revoke_enrolment_code(user, code_id)


@router.post("/devices/enrol", status_code=status.HTTP_201_CREATED)
def post_enrol_device(data: DeviceEnrolmentRequest, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if SESSION_COOKIE_NAME in request.cookies or request.headers.get("x-device-credential"):
        raise AuthForbidden("Redeem a code from the collector without a user session or device credential.")
    remote_address = request.client.host if request.client else "unknown"
    return enrolment_service.redeem_enrolment_code(data, remote_address)


@router.post("/collector/heartbeat")
def post_collector_heartbeat(
    data: CollectorMetadata,
    response: Response,
    x_device_credential: str | None = Header(default=None),
):
    response.headers["Cache-Control"] = "no-store"
    try:
        return enrolment_service.heartbeat(x_device_credential, data)
    except IngestionRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": "60"}) from exc
