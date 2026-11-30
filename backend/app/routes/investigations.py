from fastapi import APIRouter, HTTPException, status

from ..agents.gemini_client import gemini_status
from ..investigation_schemas import (
    BaselineEvaluationRequest,
    EvidenceSelectionRequest,
    InvestigationRequest,
    RevalidationRequest,
    StressTestRequest,
)
from ..services.evaluation_service import evaluate_baseline
from ..services.investigation_service import (
    InvestigationConflict,
    InvestigationNotFound,
    create_investigation,
    get_investigation,
    list_investigations,
    revalidate_investigation,
    stress_test,
)


router = APIRouter(prefix="/api")


def _service_error(call):
    try:
        return call()
    except InvestigationNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvestigationConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/ai/status")
def ai_status():
    return gemini_status()


@router.post("/evaluations/baseline")
def baseline_evaluation(request: BaselineEvaluationRequest):
    return evaluate_baseline(request.scenario_id, request.device_id)


@router.post("/investigations", status_code=status.HTTP_201_CREATED)
def post_investigation(request: InvestigationRequest):
    return create_investigation(request.scenario_id, request.device_id, request.include_ai)


@router.get("/investigations")
def investigations():
    return list_investigations()


@router.get("/investigations/{investigation_id}")
def investigation(investigation_id: str):
    return _service_error(lambda: get_investigation(investigation_id))


@router.get("/investigations/{investigation_id}/graph")
def investigation_graph(investigation_id: str):
    result = _service_error(lambda: get_investigation(investigation_id))
    return {"investigation_id": investigation_id, "graph": result["graph"]}


@router.get("/investigations/{investigation_id}/claims")
def investigation_claims(investigation_id: str):
    result = _service_error(lambda: get_investigation(investigation_id))
    return {"investigation_id": investigation_id, "claims": result["claims"]}


@router.get("/investigations/{investigation_id}/recovery")
def investigation_recovery(investigation_id: str):
    result = _service_error(lambda: get_investigation(investigation_id))
    return {"investigation_id": investigation_id, "recommendations": result["recovery"]}


@router.post("/investigations/{investigation_id}/revalidate")
def post_revalidate(investigation_id: str, request: RevalidationRequest):
    return _service_error(
        lambda: revalidate_investigation(investigation_id, request.excluded_evidence_ids)
    )


@router.post("/investigations/{investigation_id}/stress-test")
def post_stress_test(investigation_id: str, request: StressTestRequest):
    return _service_error(
        lambda: stress_test(
            investigation_id, request.action, request.evidence_id, request.claim_id,
        )
    )


@router.post("/investigations/{investigation_id}/stress-test/reset")
def reset_stress_test(investigation_id: str):
    return _service_error(lambda: stress_test(investigation_id, "restore"))


@router.post("/investigations/{investigation_id}/stress-test/add-alternative")
def add_alternative(investigation_id: str, request: EvidenceSelectionRequest):
    return _service_error(
        lambda: stress_test(investigation_id, "add_alternative", request.evidence_id)
    )
