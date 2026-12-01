from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from ..auth_schemas import (
    ClientRegistration,
    DeviceCredentialRequest,
    DeviceRegistration,
    DeviceUpdate,
    InvitationRequest,
    LoginRequest,
    OverseerRegistration,
)
from ..config import AUTH_COOKIE_SECURE, AUTH_SESSION_TTL_HOURS
from ..services.auth_service import (
    AuthError,
    AuthenticatedDevice,
    AuthenticatedUser,
    AuthForbidden,
    assign_device_owner,
    authenticate_device_credential,
    SESSION_COOKIE_NAME,
    authenticate,
    create_invitation,
    create_device_credential,
    create_overseer,
    list_device_credentials,
    login,
    logout,
    organisation_members,
    register_client,
    register_device,
    revoke_device_credential,
    rotate_device_credential,
    update_device_display_name,
    validate_csrf,
    validate_origin,
)
from ..services.tenant_store import TenantStoreUnavailable, initialize_organisation_store
from ..services.client_service import overseer_devices
from ..tenant_context import data_realm_scope, organisation_scope


router = APIRouter(prefix="/api")


def _raise_http_error(exc: AuthError):
    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


def current_user(request: Request) -> AuthenticatedUser:
    try:
        user = authenticate(request.cookies.get(SESSION_COOKIE_NAME))
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            validate_origin(request.headers.get("origin"))
            validate_csrf(user, request.headers.get("x-csrf-token"))
        return user
    except AuthError as exc:
        _raise_http_error(exc)


def require_overseer(user: AuthenticatedUser = Depends(current_user)) -> AuthenticatedUser:
    if user.role != "overseer":
        raise HTTPException(status_code=403, detail="Overseer membership is required.")
    return user


def require_client(user: AuthenticatedUser = Depends(current_user)) -> AuthenticatedUser:
    if user.role != "client":
        raise HTTPException(status_code=403, detail="Client membership is required.")
    return user


async def active_organisation(user: AuthenticatedUser = Depends(current_user)):
    try:
        with organisation_scope(user.organisation_id):
            initialize_organisation_store(user.organisation_id)
            yield user
    except TenantStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def active_overseer(user: AuthenticatedUser = Depends(require_overseer)):
    try:
        with organisation_scope(user.organisation_id):
            initialize_organisation_store(user.organisation_id)
            yield user
    except TenantStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def active_client(user: AuthenticatedUser = Depends(require_client)):
    try:
        with organisation_scope(user.organisation_id):
            initialize_organisation_store(user.organisation_id)
            yield user
    except TenantStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def authenticated_device(request: Request):
    try:
        device = authenticate_device_credential(request.headers.get("x-device-credential"))
        with organisation_scope(device.organisation_id):
            initialize_organisation_store(device.organisation_id)
            yield device
    except AuthError as exc:
        _raise_http_error(exc)
    except TenantStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def resource_ownership(resource_type: str, path_parameter: str):
    resources = {
        "event": ("evidence", "event_id", False),
        "device": ("devices", "device_id", False),
        "investigation": ("investigations", "investigation_id", False),
        "report": ("investigation_reports", "report_id", True),
    }
    if resource_type not in resources:
        raise ValueError(f"Unsupported resource type: {resource_type}")
    table, id_column, response_database = resources[resource_type]

    def dependency(request: Request, user: AuthenticatedUser = Depends(active_overseer)):
        from ..database import connect
        from ..services.response_store import connect_response_db

        resource_id = request.path_params.get(path_parameter)
        if not resource_id:
            raise HTTPException(status_code=404, detail="Resource not found.")
        con = connect_response_db() if response_database else connect()
        try:
            row = con.execute(
                f"SELECT 1 FROM {table} WHERE {id_column}=?",
                (resource_id,),
            ).fetchone()
        finally:
            con.close()
        if not row:
            raise HTTPException(status_code=404, detail="Resource not found.")
        return user

    return dependency


async def require_demo_overseer(user: AuthenticatedUser = Depends(require_overseer)):
    from ..config import APP_ENV, DEMO_MODE_ENABLED

    if not DEMO_MODE_ENABLED or APP_ENV == "production":
        raise HTTPException(status_code=404, detail="Demonstration mode is disabled.")
    with organisation_scope(user.organisation_id):
        with data_realm_scope("demo"):
            try:
                initialize_organisation_store(user.organisation_id)
            except TenantStoreUnavailable as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            yield user


def _set_session(response: Response, result):
    response.set_cookie(
        SESSION_COOKIE_NAME,
        result["session_token"],
        max_age=AUTH_SESSION_TTL_HOURS * 60 * 60,
        httponly=True,
        secure=AUTH_COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    identity = result.pop("identity")
    result.pop("session_token")
    return {
        "user": {
            "user_id": identity["user_id"],
            "email": identity["email"],
            "full_name": identity["full_name"],
            "role": identity["role"],
        },
        "organisation": {
            "organisation_id": identity["organisation_id"],
            "name": identity["organisation_name"],
        },
        "csrf_token": result["csrf_token"],
        "expires_at": result["expires_at"],
    }


@router.post("/auth/register-overseer", status_code=status.HTTP_201_CREATED)
def post_register_overseer(data: OverseerRegistration, request: Request, response: Response):
    try:
        validate_origin(request.headers.get("origin"))
        result = create_overseer(data)
        return _set_session(response, result)
    except AuthError as exc:
        _raise_http_error(exc)


@router.post("/auth/register-client", status_code=status.HTTP_201_CREATED)
def post_register_client(data: ClientRegistration, request: Request, response: Response):
    try:
        validate_origin(request.headers.get("origin"))
        result = register_client(data)
        return _set_session(response, result)
    except AuthError as exc:
        _raise_http_error(exc)


@router.post("/auth/login")
def post_login(data: LoginRequest, request: Request, response: Response):
    try:
        validate_origin(request.headers.get("origin"))
        result = login(data.email, data.password, request.client.host if request.client else "unknown")
        return _set_session(response, result)
    except AuthError as exc:
        _raise_http_error(exc)


@router.post("/auth/logout")
def post_logout(response: Response, user: AuthenticatedUser = Depends(current_user)):
    logout(user)
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        httponly=True,
        secure=AUTH_COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"status": "logged_out"}


@router.get("/auth/me")
def get_me(user: AuthenticatedUser = Depends(current_user)):
    return {
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
        },
        "organisation": {
            "organisation_id": user.organisation_id,
            "name": user.organisation_name,
        },
        "csrf_token": user.csrf_token,
    }


@router.get("/organisations/current")
def get_current_organisation(user: AuthenticatedUser = Depends(current_user)):
    return {
        "organisation_id": user.organisation_id,
        "name": user.organisation_name,
        "role": user.role,
    }


@router.get("/organisations/members")
def get_organisation_members(user: AuthenticatedUser = Depends(require_overseer)):
    members = organisation_members(user.organisation_id)
    return {
        "items": members,
        "total": len(members),
    }


@router.post("/organisations/invitations", status_code=status.HTTP_201_CREATED)
def post_organisation_invitation(
    data: InvitationRequest,
    response: Response,
    user: AuthenticatedUser = Depends(require_overseer),
):
    try:
        response.headers["Cache-Control"] = "no-store"
        return create_invitation(data.email, user)
    except AuthError as exc:
        _raise_http_error(exc)


@router.post("/organisations/device-credentials", status_code=status.HTTP_201_CREATED)
def post_device_credential(
    data: DeviceCredentialRequest,
    response: Response,
    user: AuthenticatedUser = Depends(require_overseer),
):
    try:
        response.headers["Cache-Control"] = "no-store"
        return create_device_credential(data.device_id, user)
    except AuthError as exc:
        _raise_http_error(exc)


@router.get("/organisations/devices")
def get_organisation_devices(user: AuthenticatedUser = Depends(active_overseer)):
    return overseer_devices(user.organisation_id, registry_only=True)


@router.post("/organisations/devices", status_code=status.HTTP_201_CREATED)
def post_organisation_device(
    data: DeviceRegistration,
    response: Response,
    user: AuthenticatedUser = Depends(require_overseer),
):
    try:
        response.headers["Cache-Control"] = "no-store"
        return register_device(user, data.device_id, data.display_name, data.owner_user_id)
    except AuthError as exc:
        _raise_http_error(exc)


@router.patch("/organisations/devices/{device_id}")
def patch_organisation_device(
    device_id: str,
    data: DeviceUpdate,
    response: Response,
    user: AuthenticatedUser = Depends(require_overseer),
):
    try:
        response.headers["Cache-Control"] = "no-store"
        if "owner_user_id" in data.model_fields_set:
            return assign_device_owner(user, device_id, data.owner_user_id, data.display_name)
        return update_device_display_name(user, device_id, data.display_name)
    except AuthError as exc:
        _raise_http_error(exc)


@router.get("/organisations/device-credentials")
def get_device_credentials(
    device_id: str | None = None,
    user: AuthenticatedUser = Depends(require_overseer),
):
    try:
        items = list_device_credentials(user, device_id)
        return {"items": items, "total": len(items)}
    except AuthError as exc:
        _raise_http_error(exc)


@router.post("/organisations/device-credentials/{credential_id}/revoke")
def post_revoke_device_credential(
    credential_id: str,
    response: Response,
    user: AuthenticatedUser = Depends(require_overseer),
):
    try:
        response.headers["Cache-Control"] = "no-store"
        return revoke_device_credential(user, credential_id)
    except AuthError as exc:
        _raise_http_error(exc)


@router.post("/organisations/device-credentials/{credential_id}/rotate", status_code=status.HTTP_201_CREATED)
def post_rotate_device_credential(
    credential_id: str,
    response: Response,
    user: AuthenticatedUser = Depends(require_overseer),
):
    try:
        response.headers["Cache-Control"] = "no-store"
        return rotate_device_credential(user, credential_id)
    except AuthError as exc:
        _raise_http_error(exc)
