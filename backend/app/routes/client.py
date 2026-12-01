from fastapi import APIRouter, Depends, HTTPException, Query, Response

from ..services.client_service import (
    ClientDeviceNotFound,
    client_device,
    client_device_status,
    client_device_telemetry,
    client_devices,
    client_overview,
)
from ..services.enrolment_service import list_member_pending_enrolments
from .auth import active_client


router = APIRouter(prefix="/api/client")


def _client_error(call):
    try:
        return call()
    except ClientDeviceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/overview")
def get_client_overview(user=Depends(active_client)):
    return client_overview(user)


@router.get("/devices")
def get_client_devices(user=Depends(active_client)):
    return client_devices(user)


@router.get("/devices/{device_id}")
def get_client_device(device_id: str, user=Depends(active_client)):
    return _client_error(lambda: client_device(user, device_id))


@router.get("/devices/{device_id}/status")
def get_client_device_status(device_id: str, user=Depends(active_client)):
    return _client_error(lambda: client_device_status(user, device_id))


@router.get("/devices/{device_id}/telemetry")
def get_client_device_telemetry(
    device_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    user=Depends(active_client),
):
    return _client_error(
        lambda: client_device_telemetry(user, device_id, page, page_size)
    )


@router.get("/monitoring-policy")
def get_client_monitoring_policy(user=Depends(active_client)):
    overview = client_overview(user)
    return {
        "organisation": overview["organisation"],
        "monitoring_policy": overview["monitoring_policy"],
        "collector": overview["collector"],
        "client_scoped": True,
    }


@router.get("/enrolment-codes")
def get_client_enrolment_codes(response: Response, user=Depends(active_client)):
    response.headers["Cache-Control"] = "no-store"
    return list_member_pending_enrolments(user)


@router.get("/account")
def get_client_account(user=Depends(active_client)):
    return {
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "full_name": user.full_name,
        },
        "organisation": {
            "organisation_id": user.organisation_id,
            "name": user.organisation_name,
        },
        "role": user.role,
    }
