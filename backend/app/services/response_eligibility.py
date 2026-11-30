def response_eligibility(claims):
    by_id = {claim["claim_id"]: claim for claim in claims}
    required = [
        "possible_account_compromise",
        "possible_unauthorised_data_transfer",
    ]
    required_claims = [by_id[claim_id] for claim_id in required]
    verified_ids = sorted({
        event_id
        for claim in required_claims
        for event_id in claim["supporting_evidence_ids"]
    })
    blocking_contradictions = sorted({
        event_id
        for claim in required_claims
        for event_id in claim["contradictory_evidence_ids"]
    })
    missing = sorted({
        requirement
        for claim in required_claims
        if claim["status"] != "SUPPORTED"
        for requirement in claim["missing_evidence_types"]
    })

    if blocking_contradictions:
        status = "BLOCKED_CONTRADICTION"
        explanation = "A relevant contradiction blocks even a simulated containment recommendation."
    elif all(claim["status"] == "SUPPORTED" for claim in required_claims) and verified_ids:
        status = "ELIGIBLE_FOR_SIMULATION"
        explanation = "Required claims satisfy configured rules; this only permits a simulated action, not real remediation."
    else:
        status = "BLOCKED_INSUFFICIENT_EVIDENCE"
        explanation = "Required claims are not all supported by verified evidence."
    return {
        "action_type": "simulate_account_containment",
        "required_claim_ids": required,
        "required_verified_evidence_ids": verified_ids,
        "blocking_contradictions": blocking_contradictions,
        "missing_requirements": missing,
        "eligibility_status": status,
        "explanation": explanation,
        "real_world_action_executed": False,
    }
