SOURCE_CATALOG = [
    {
        "source_type": "identity_provider_authentication_logs",
        "label": "Identity provider sign-in logs",
        "evidence_types": ["failed_login", "unusual_login", "approved_vpn_activity"],
        "exists_in_synthetic_environment": False,
    },
    {
        "source_type": "file_server_audit_logs",
        "label": "File server audit logs",
        "evidence_types": ["sensitive_file_access", "normal_file_access"],
        "exists_in_synthetic_environment": False,
    },
    {
        "source_type": "firewall_or_gateway_logs",
        "label": "Firewall or network gateway logs",
        "evidence_types": ["unusual_outbound_data_transfer"],
        "exists_in_synthetic_environment": False,
    },
    {
        "source_type": "change_or_approval_records",
        "label": "Change management or approval records",
        "evidence_types": ["authorized_administrative_activity", "approved_vpn_activity", "privilege_change", "authorisation_context"],
        "exists_in_synthetic_environment": False,
    },
    {
        "source_type": "centralised_endpoint_logs",
        "label": "Previously collected centralised endpoint logs",
        "evidence_types": ["device_heartbeat", "device_disconnection", "process_start", "process_termination"],
        "exists_in_synthetic_environment": False,
    },
    {
        "source_type": "endpoint_detection_logs",
        "label": "Endpoint detection and response logs",
        "evidence_types": ["process_start", "process_termination", "sensitive_file_access"],
        "exists_in_synthetic_environment": False,
    },
]


def recommend_sources(claims, available_evidence_types=None):
    available_evidence_types = set(available_evidence_types or [])
    missing = {
        claim["claim_id"]: set(claim["missing_evidence_types"])
        for claim in claims
        if claim["status"] in {"INSUFFICIENT", "PARTIALLY_SUPPORTED", "CONTESTED"}
    }
    recommendations = []
    for source in SOURCE_CATALOG:
        resolves = sorted(set(source["evidence_types"]) & {
            item for requirements in missing.values() for item in requirements
        })
        if not resolves:
            continue
        affected_claims = sorted(
            claim_id for claim_id, requirements in missing.items()
            if requirements.intersection(resolves)
        )
        score = len(resolves) * 2 + len(affected_claims)
        recommendations.append({
            **source,
            "could_resolve_requirements": resolves,
            "relevant_claim_ids": affected_claims,
            "rank_score": score,
            "currently_available": False,
            "independence_note": "Suggested external source only; it has not been accessed or recovered.",
        })
    return sorted(recommendations, key=lambda item: (-item["rank_score"], item["source_type"]))
