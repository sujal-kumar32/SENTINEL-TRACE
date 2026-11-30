from fastapi import APIRouter, HTTPException, Query

from ..response_schemas import (
    InvestigationReportRequest,
    OrganisationSyncRequest,
    ResponseActionRequest,
    ResponseExecutionRequest,
)
from ..services.response_service import (
    ResponseConflict,
    ResponseNotFound,
    evaluate_response,
    execute_response,
    generate_investigation_report,
    get_investigation_report,
    list_investigation_reports,
    organisation_state,
    preview_response,
    reset_organisation,
    response_audit,
    response_options,
    sync_organisation,
)


router = APIRouter(prefix="/api")


def _handle(call):
    try:
        return call()
    except ResponseNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResponseConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/organisation/state")
def get_organisation_state():
    return organisation_state()


@router.post("/organisation/reset")
def post_organisation_reset():
    return reset_organisation()


@router.post("/organisation/sync")
def post_organisation_sync(request: OrganisationSyncRequest):
    return _handle(lambda: sync_organisation(request.investigation_id, request.evidence_version))


@router.get("/responses/options")
def get_response_options(investigation_id: str = Query(min_length=1, max_length=80)):
    return _handle(lambda: response_options(investigation_id))


@router.post("/responses/preview")
def post_response_preview(request: ResponseActionRequest):
    return _handle(lambda: preview_response(
        request.investigation_id, request.evidence_version,
        request.action_type, request.target_entity_id,
    ))


@router.post("/responses/evaluate")
def post_response_evaluate(request: ResponseActionRequest):
    return _handle(lambda: evaluate_response(
        request.investigation_id, request.evidence_version,
        request.action_type, request.target_entity_id,
    ))


@router.post("/responses/execute")
def post_response_execute(request: ResponseExecutionRequest):
    return _handle(lambda: execute_response(request.response_id, request.human_approved))


@router.get("/responses/audit")
def get_response_audit(investigation_id: str | None = Query(default=None, max_length=80)):
    return response_audit(investigation_id)


@router.get("/reports")
def get_reports():
    return list_investigation_reports()


@router.post("/reports")
def post_report(request: InvestigationReportRequest):
    return _handle(lambda: generate_investigation_report(request.investigation_id))


@router.get("/reports/{report_id}")
def get_report(report_id: str):
    return _handle(lambda: get_investigation_report(report_id))
