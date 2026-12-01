import uuid

from ..agents.ai_client import AIServiceError
from ..agents.ai_provider import ai_status
from ..agents.investigator import investigate
from ..config import AI_ALLOW_NON_SYNTHETIC, GEMINI_ALLOW_NON_SYNTHETIC
from ..services.claim_validator import validate_agent_references
from ..services.evidence_survival_engine import evaluate_claims
from ..services.investigation_service import _ai_evidence, _read_events, _version
from ..services.scenarios import SCENARIOS

gemini_status = ai_status
GeminiServiceError = AIServiceError


EXPECTED_CLAIMS = {
    "benign_normal_activity": set(),
    "suspicious_account_compromise": {
        "suspicious_authentication_activity",
        "possible_account_compromise",
        "sensitive_file_access",
        "possible_unauthorised_data_transfer",
    },
    "legitimate_administration": {"legitimate_administrative_or_vpn_activity"},
}


def _metrics(predicted, expected):
    true_positive = len(predicted & expected)
    false_positive = len(predicted - expected)
    false_negative = len(expected - predicted)
    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else None
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else None
    return {
        "predicted_claim_types": sorted(predicted),
        "expected_synthetic_claim_types": sorted(expected),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": precision,
        "recall": recall,
    }


def evaluate_baseline(scenario_id, device_id=None):
    if scenario_id == "live":
        return {
            "evaluation_id": str(uuid.uuid4()),
            "scenario_id": "live",
            "baseline_status": "not_tested",
            "baseline_reason": "AI-only baseline comparison is synthetic-scenario evaluation only.",
            "baseline_metrics": None,
        }
    events, integrity = _read_events(scenario_id, device_id)
    verified = [event for event in events if event["state"] == "VERIFIED" and not event.get("duplicate_of")]
    version = _version(events)
    engine_claims = evaluate_claims(events)
    expected = EXPECTED_CLAIMS[SCENARIOS[scenario_id]["ground_truth"]]
    engine_predictions = {
        claim["claim_id"] for claim in engine_claims if claim["status"] == "SUPPORTED"
    }
    engine_metrics = _metrics(engine_predictions, expected)
    availability = gemini_status()
    result = {
        "evaluation_id": str(uuid.uuid4()),
        "scenario_id": scenario_id,
        "evidence_version": version,
        "integrity_status": integrity["status"],
        "evaluation_scope": "Synthetic scenarios only; ground truth is kept out of model input.",
        "engine_metrics": engine_metrics,
        "baseline_status": "pending_live_gemini",
        "baseline_metrics": None,
        "unsupported_evidence_references": [],
        "unsupported_claim_types": [],
        "limitations": [
            "Synthetic scenario ground truth is not production validation.",
            "An AI-only baseline does not provide deterministic claim revalidation.",
        ],
    }
    if not availability["available"]:
        result["baseline_reason"] = availability["reason"]
        return result
    if any(not event["synthetic"] for event in events) and not (AI_ALLOW_NON_SYNTHETIC or GEMINI_ALLOW_NON_SYNTHETIC):
        result["baseline_status"] = "blocked_non_synthetic_evidence"
        result["baseline_reason"] = "The configured AI provider was not sent non-synthetic evidence."
        return result
    try:
        baseline = investigate(result["evaluation_id"], _ai_evidence(verified))
    except AIServiceError as exc:
        result["baseline_status"] = "unavailable"
        result["baseline_reason"] = str(exc)
        return result
    output = baseline.output.model_dump(mode="json")
    references = validate_agent_references(output, _ai_evidence(verified))
    predictions = {item["hypothesis_type"] for item in output["hypotheses"]}
    result["unsupported_evidence_references"] = references["invalid_evidence_ids"]
    result["unsupported_claim_types"] = sorted({
        claim_type for claim_type in predictions
        if not any(claim["claim_id"] == claim_type and claim["status"] == "SUPPORTED" for claim in engine_claims)
    })
    result["baseline_metrics"] = _metrics(predictions, expected)
    result["baseline_status"] = "completed" if references["valid"] else "invalid_references"
    result["token_usage"] = baseline.token_usage
    result["comparison_note"] = (
        "The deterministic engine and AI-only baseline received the same verified synthetic evidence; "
        "scores describe this synthetic scenario only."
    )
    return result
