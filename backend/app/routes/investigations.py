from fastapi import APIRouter, Depends, HTTPException, status

from ..agents.opencode_client import ai_status as get_ai_status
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
from .auth import active_overseer, require_demo_overseer


router = APIRouter(prefix="/api", dependencies=[Depends(active_overseer)])
demo_router = APIRouter(prefix="/api/demo", dependencies=[Depends(require_demo_overseer)])


def _service_error(call):
    try:
        return call()
    except InvestigationNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvestigationConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _register_routes(target):
    @target.get("/ai/status")
    def ai_status():
        return get_ai_status()

    @target.post("/evaluations/baseline")
    def baseline_evaluation(request: BaselineEvaluationRequest):
        return evaluate_baseline(request.scenario_id, request.device_id)

    @target.post("/investigations", status_code=status.HTTP_201_CREATED)
    def post_investigation(request: InvestigationRequest):
        return _service_error(
            lambda: create_investigation(
                request.scenario_id,
                request.device_id,
                request.include_ai,
                request.start_time.isoformat() if request.start_time else None,
                request.end_time.isoformat() if request.end_time else None,
                request.account_filter,
                request.session_filter,
            )
        )

    @target.get("/investigations")
    def investigations():
        return list_investigations()

    @target.get("/investigations/{investigation_id}")
    def investigation(investigation_id: str):
        return _service_error(lambda: get_investigation(investigation_id))

    @target.get("/investigations/{investigation_id}/graph")
    def investigation_graph(investigation_id: str):
        result = _service_error(lambda: get_investigation(investigation_id))
        return {"investigation_id": investigation_id, "graph": result["graph"]}

    @target.get("/investigations/{investigation_id}/claims")
    def investigation_claims(investigation_id: str):
        result = _service_error(lambda: get_investigation(investigation_id))
        return {"investigation_id": investigation_id, "claims": result["claims"]}

    @target.get("/investigations/{investigation_id}/recovery")
    def investigation_recovery(investigation_id: str):
        result = _service_error(lambda: get_investigation(investigation_id))
        return {"investigation_id": investigation_id, "recommendations": result["recovery"]}

    @target.post("/investigations/{investigation_id}/revalidate")
    def post_revalidate(investigation_id: str, request: RevalidationRequest):
        return _service_error(
            lambda: revalidate_investigation(investigation_id, request.excluded_evidence_ids)
        )

    @target.post("/investigations/{investigation_id}/stress-test")
    def post_stress_test(investigation_id: str, request: StressTestRequest):
        return _service_error(
            lambda: stress_test(
                investigation_id, request.action, request.evidence_id, request.claim_id,
            )
        )

    @target.post("/investigations/{investigation_id}/stress-test/reset")
    def reset_stress_test(investigation_id: str):
        return _service_error(lambda: stress_test(investigation_id, "restore"))

    @target.post("/investigations/{investigation_id}/stress-test/add-alternative")
    def add_alternative(investigation_id: str, request: EvidenceSelectionRequest):
        return _service_error(
            lambda: stress_test(investigation_id, "add_alternative", request.evidence_id)
        )


_register_routes(router)
_register_routes(demo_router)
