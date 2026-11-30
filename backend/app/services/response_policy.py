REVOKE_ACTION = "REVOKE_SUSPICIOUS_SESSION"
EXECUTABLE_ACTIONS = {REVOKE_ACTION}
PREVIEW_ACTIONS = {
    REVOKE_ACTION,
    "RESTRICT_ACCOUNT",
    "ISOLATE_VIRTUAL_DEVICE",
    "CONTINUE_MONITORING",
    "REQUEST_ADDITIONAL_EVIDENCE",
}
REQUIRED_CLAIMS = ("possible_account_compromise", "possible_unauthorised_data_transfer")


def evaluate_policy(
    investigation,
    action_type,
    target_entity_id,
    target_session,
    current_integrity,
    *,
    already_executed=False,
):
    result = {
        "decision": None,
        "explanation": "",
        "blocking_conditions": [],
        "claim_ids": list(REQUIRED_CLAIMS),
        "evidence_ids": [],
        "target_entity_id": target_entity_id,
        "human_approval_required": True,
    }

    def blocked(decision, explanation):
        result["decision"] = decision
        result["explanation"] = explanation
        return result

    if action_type not in EXECUTABLE_ACTIONS:
        return blocked("INVALID_ACTION", "Only revoking a suspicious virtual session is enabled for execution.")
    if investigation.get("stale") or investigation.get("evidence_version") != investigation.get("current_evidence_version"):
        result["blocking_conditions"].append("The investigation snapshot is stale.")
        return blocked("BLOCKED_STALE_INVESTIGATION", "Revalidate the investigation before requesting or executing a response.")
    if (
        current_integrity.get("status") != "verified"
        or investigation.get("evidence_snapshot", {}).get("integrity_status") != "verified"
    ):
        result["blocking_conditions"].append("The evidence chain or checkpoint is not verified.")
        return blocked("BLOCKED_INTEGRITY_FAILURE", "A response cannot use evidence whose chain or checkpoint is not verified.")

    claims = {claim["claim_id"]: claim for claim in investigation.get("claims", [])}
    relevant = [claims.get(claim_id) for claim_id in REQUIRED_CLAIMS]
    if any(claim is None for claim in relevant):
        result["blocking_conditions"].append("A required deterministic claim is unavailable.")
        return blocked("BLOCKED_INSUFFICIENT_EVIDENCE", "The required deterministic claims are missing.")
    contradictions = sorted({
        event_id
        for claim in relevant
        for event_id in claim.get("contradictory_evidence_ids", [])
    })
    if contradictions or any(claim["status"] in {"CONTESTED", "REFUTED"} for claim in relevant):
        result["evidence_ids"] = contradictions
        result["blocking_conditions"].append("A relevant claim has contradictory evidence.")
        return blocked("BLOCKED_CONTRADICTION", "A contradiction blocks simulated containment even if other claims remain supported.")
    if any(claim["status"] != "SUPPORTED" for claim in relevant):
        result["blocking_conditions"].extend(sorted({
            requirement
            for claim in relevant
            if claim["status"] != "SUPPORTED"
            for requirement in claim.get("missing_evidence_types", [])
        }))
        return blocked("BLOCKED_INSUFFICIENT_EVIDENCE", "Required claims are not all supported by verified evidence.")

    required_ids = sorted({
        evidence_id
        for claim in relevant
        for evidence_id in claim.get("supporting_evidence_ids", [])
    })
    result["evidence_ids"] = required_ids
    stress = investigation.get("stress_state", {})
    excluded = set(stress.get("excluded_evidence_ids", []))
    integrity_failed = set(stress.get("sandbox_failed_evidence_ids", []))
    events = {
        event["event_id"]: event
        for event in investigation.get("evidence_snapshot", {}).get("events", [])
    }
    supporting_events = [events.get(event_id) for event_id in required_ids]
    if any(event_id in integrity_failed for event_id in required_ids):
        result["blocking_conditions"].append("A required record failed isolated sandbox integrity verification.")
        return blocked("BLOCKED_INTEGRITY_FAILURE", "Required evidence failed an integrity check.")
    if any(event_id in excluded for event_id in required_ids) or any(
        event is None or event.get("state") != "VERIFIED" for event in supporting_events
    ):
        result["blocking_conditions"].append("One or more required records are unavailable or unverified.")
        return blocked("BLOCKED_INSUFFICIENT_EVIDENCE", "Required evidence is excluded, missing or unverified.")

    sessions = {
        event.get("session_id")
        for event in supporting_events
        if event and event.get("session_id")
    }
    users = {event.get("username") for event in supporting_events if event}
    devices = {event.get("device_id") for event in supporting_events if event}
    if len(sessions) != 1 or None in users or len(users) != 1 or None in devices or len(devices) != 1:
        result["blocking_conditions"].append("Supporting records do not identify one matching user, device and session.")
        return blocked("BLOCKED_INSUFFICIENT_EVIDENCE", "The evidence does not identify one exact session consistently.")
    session_id = next(iter(sessions))
    if not target_entity_id or target_entity_id != session_id:
        result["blocking_conditions"].append("The requested target does not match the evidence-backed session.")
        return blocked("INVALID_ACTION", "Choose the exact session identified by the supported evidence.")
    if not target_session or target_session.get("session_id") != session_id:
        result["blocking_conditions"].append("The target session is not registered in the simulated organisation.")
        return blocked("INVALID_ACTION", "Sync verified synthetic evidence into the simulated organisation before responding.")
    if target_session.get("username") != next(iter(users)) or target_session.get("device_id") != next(iter(devices)):
        result["blocking_conditions"].append("The simulated session identity does not match the evidence snapshot.")
        return blocked("BLOCKED_INTEGRITY_FAILURE", "The virtual organisation target does not match the verified snapshot.")
    if already_executed or target_session.get("status") == "REVOKED_SIMULATION":
        return blocked("ACTION_ALREADY_EXECUTED", "This simulated session has already been revoked.")
    if target_session.get("status") != "ACTIVE":
        result["blocking_conditions"].append("The target virtual session is not active.")
        return blocked("BLOCKED_TARGET_NOT_ACTIVE", "Only an active virtual session can be considered for simulated revocation.")

    result["decision"] = "HUMAN_APPROVAL_REQUIRED"
    result["explanation"] = (
        "The deterministic evidence policy permits requesting human approval to revoke this one virtual session. "
        "The supporting records are correlated synthetic evidence, not independent proof."
    )
    return result
