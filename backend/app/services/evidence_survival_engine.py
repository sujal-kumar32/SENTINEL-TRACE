from datetime import datetime
from itertools import product


EVIDENCE_STATES = {"VERIFIED", "INTEGRITY_FAILED", "MISSING", "UNVERIFIED", "EXCLUDED"}
CLAIM_STATES = {"SUPPORTED", "PARTIALLY_SUPPORTED", "INSUFFICIENT", "CONTESTED", "REFUTED"}

CLAIM_TEMPLATES = {
    "suspicious_authentication_activity": {
        "title": "Suspicious authentication activity",
        "support_sets": [[["failed_login"], ["unusual_login", "impossible_travel_login"]]],
        "partial_types": ["failed_login", "unusual_login", "impossible_travel_login"],
        "relation": "same_context",
        "missing": ["identity_provider_authentication_logs"],
    },
    "possible_account_compromise": {
        "title": "Possible account compromise",
        "support_sets": [[
            ["unusual_login", "impossible_travel_login"],
            ["sensitive_file_access"],
            ["unusual_outbound_data_transfer"],
        ]],
        "partial_types": [
            "unusual_login", "impossible_travel_login", "sensitive_file_access",
            "unusual_outbound_data_transfer",
        ],
        "relation": "same_context",
        "missing": ["identity_provider_authentication_logs", "endpoint_activity_logs"],
    },
    "sensitive_file_access": {
        "title": "Sensitive file access",
        "support_sets": [[["sensitive_file_access"]]],
        "partial_types": ["sensitive_file_access"],
        "missing": ["file_server_audit_logs"],
    },
    "possible_unauthorised_data_transfer": {
        "title": "Possible unauthorised data transfer attempt",
        "support_sets": [[["sensitive_file_access"], ["unusual_outbound_data_transfer"]]],
        "partial_types": ["sensitive_file_access", "unusual_outbound_data_transfer"],
        "relation": "ordered_transfer",
        "requires_denied_authorization": True,
        "missing": ["firewall_or_gateway_logs", "change_or_approval_records"],
    },
    "legitimate_administrative_or_vpn_activity": {
        "title": "Legitimate administrative or VPN activity",
        "support_sets": [
            [["authorized_administrative_activity"]],
            [["approved_vpn_activity"]],
        ],
        "partial_types": ["authorized_administrative_activity", "approved_vpn_activity", "privilege_change"],
        "missing": ["change_or_approval_records"],
    },
    "device_reporting_interruption": {
        "title": "Device reporting interruption",
        "support_sets": [[["device_disconnection"]]],
        "partial_types": ["device_disconnection"],
        "missing": ["centralised_endpoint_logs"],
    },
}


def _when(event):
    try:
        return datetime.fromisoformat(str(event["timestamp"]).replace("Z", "+00:00"))
    except (KeyError, ValueError, TypeError):
        return None


def _same_context(events):
    identities = [
        tuple(event.get(key) for key in ("device_id", "username", "session_id"))
        for event in events
    ]
    return all(all(value is not None for value in identity) for identity in identities) and len(set(identities)) == 1


def _has_independent_fingerprints(events):
    fingerprints = [
        (
            event.get("event_type"),
            event.get("source_id"),
            event.get("source_sequence"),
            event.get("timestamp"),
            event.get("username"),
        )
        for event in events
    ]
    return len(set(fingerprints)) == len(fingerprints)


def _matches_support_set(requirements, events, relation=None, require_denial=False):
    matches = [
        [event for event in events if event.get("event_type") in alternatives]
        for alternatives in requirements
    ]
    if any(not items for items in matches):
        return None
    for selected in product(*matches):
        selected = list(selected)
        if not _has_independent_fingerprints(selected):
            continue
        if relation == "same_context" and not _same_context(selected):
            continue
        if relation == "ordered_transfer":
            access = next((e for e in selected if e.get("event_type") == "sensitive_file_access"), None)
            transfer = next((e for e in selected if e.get("event_type") == "unusual_outbound_data_transfer"), None)
            if not access or not transfer or not _same_context(selected):
                continue
            access_time, transfer_time = _when(access), _when(transfer)
            if not access_time or not transfer_time or transfer_time < access_time:
                continue
            if (transfer_time - access_time).total_seconds() > 7200:
                continue
            if require_denial and transfer.get("metadata", {}).get("authorization_status") not in {"denied", "unauthorized"}:
                continue
        return selected
    return None


def _direct_authorization_contradictions(claim_id, events):
    contradictions = []
    if claim_id != "possible_unauthorised_data_transfer":
        return contradictions
    transfers = [e for e in events if e.get("event_type") == "unusual_outbound_data_transfer"]
    approvals = [
        e for e in events
        if e.get("event_type") in {"authorized_administrative_activity", "approved_vpn_activity"}
        or e.get("metadata", {}).get("authorization_status") == "approved"
    ]
    for transfer in transfers:
        for approval in approvals:
            if approval["event_id"] == transfer["event_id"]:
                continue
            transfer_approval_id = transfer.get("metadata", {}).get("approval_id")
            approval_matches_transfer = (
                approval.get("metadata", {}).get("transfer_event_id") == transfer["event_id"]
                or (
                    transfer_approval_id
                    and approval.get("metadata", {}).get("approval_id") == transfer_approval_id
                )
            )
            if not approval_matches_transfer:
                continue
            if _same_context([transfer, approval]):
                transfer_time, approval_time = _when(transfer), _when(approval)
                if transfer_time and approval_time and abs((transfer_time - approval_time).total_seconds()) <= 7200:
                    contradictions.append(approval["event_id"])
    return contradictions


def evaluate_claims(evidence, excluded_ids=None, simulated_contradictions=None):
    excluded_ids = set(excluded_ids or [])
    simulated_contradictions = simulated_contradictions or []
    eligible = []
    seen_fingerprints = set()
    for event in evidence:
        fingerprint = (
            event.get("event_type"), event.get("source_id"), event.get("source_sequence"),
            event.get("timestamp"), event.get("username"),
        )
        if (
            event.get("state") == "VERIFIED"
            and event.get("event_id") not in excluded_ids
            and not event.get("duplicate_of")
            and fingerprint not in seen_fingerprints
        ):
            eligible.append(event)
            seen_fingerprints.add(fingerprint)
    claims = []
    for claim_id, template in CLAIM_TEMPLATES.items():
        missing_sets = []
        for support_set in template["support_sets"]:
            missing = [
                alternatives[0]
                for alternatives in support_set
                if not any(event.get("event_type") in alternatives for event in eligible)
            ]
            missing_sets.append(missing)
        missing_types = sorted(min(missing_sets, key=len)) if missing_sets else []
        satisfied = []
        for support_set in template["support_sets"]:
            match = _matches_support_set(
                support_set,
                eligible,
                template.get("relation"),
                template.get("requires_denied_authorization", False),
            )
            if match:
                satisfied.extend(match)
        supporting_ids = list(dict.fromkeys(event["event_id"] for event in satisfied))
        direct_contradictory_ids = _direct_authorization_contradictions(claim_id, eligible)
        simulated = [
            item for item in simulated_contradictions
            if item.get("claim_id") == claim_id
        ]
        contradictory_ids = direct_contradictory_ids + [item["evidence_id"] for item in simulated]

        if direct_contradictory_ids:
            status = "REFUTED"
            reason = (
                "A matching authorisation record directly contradicts this claim."
            )
        elif simulated:
            status = "CONTESTED"
            reason = "A simulated challenge introduces contradictory evidence; this is not a real-vault finding."
        elif supporting_ids:
            status = "SUPPORTED"
            reason = "The verified evidence satisfies at least one configured support set."
        elif any(event.get("event_type") in template["partial_types"] for event in eligible):
            status = "PARTIALLY_SUPPORTED"
            reason = "Some relevant verified evidence exists, but one or more required conditions are missing."
        else:
            status = "INSUFFICIENT"
            reason = "The verified snapshot does not contain enough evidence for this claim."
        if not supporting_ids and not missing_types and template.get("relation"):
            missing_types = ["matching_entity_session_and_time_relationship"]
            reason = "Relevant event types exist, but their entity, session or time relationship does not satisfy the rule."
        if status == "SUPPORTED":
            missing_types = []

        if claim_id == "possible_unauthorised_data_transfer" and status not in {"REFUTED", "CONTESTED"}:
            transfer = next((e for e in eligible if e.get("event_type") == "unusual_outbound_data_transfer"), None)
            if transfer and transfer.get("metadata", {}).get("authorization_status") not in {"denied", "unauthorized", "approved"}:
                status = "PARTIALLY_SUPPORTED"
                supporting_ids = [i for i in supporting_ids if i != transfer["event_id"]]
                reason = "A transfer and file access may be correlated, but no explicit authorisation evidence establishes unauthorised intent."
                missing_types = sorted(set(missing_types + ["authorisation_context"]))
            if status in {"PARTIALLY_SUPPORTED", "INSUFFICIENT"}:
                context = any(
                    event.get("event_type") == "unusual_outbound_data_transfer"
                    and event.get("metadata", {}).get("authorization_status") in {"denied", "unauthorized"}
                    for event in eligible
                )
                if not context:
                    missing_types = sorted(set(missing_types + ["authorisation_context"]))

        claims.append({
            "claim_id": claim_id,
            "claim_type": claim_id,
            "title": template["title"],
            "status": status,
            "supporting_evidence_ids": supporting_ids,
            "contradictory_evidence_ids": list(dict.fromkeys(contradictory_ids)),
            "missing_evidence_types": missing_types,
            "required_evidence_types": sorted({
                alternative
                for support_set in template["support_sets"]
                for requirement in support_set
                for alternative in requirement
            }),
            "support_sets": template["support_sets"],
            "recommended_sources": template["missing"],
            "reason": reason,
            "source_independence_note": (
                "Events from one source/session form a correlated observation, not independent corroboration."
                if len({event.get("source_id") for event in satisfied}) <= 1 and satisfied
                else "Source independence must be established separately; source IDs alone are not proof."
            ),
        })
    return claims


def compare_claims(before, after):
    previous = {claim["claim_id"]: claim for claim in before}
    current = {claim["claim_id"]: claim for claim in after}
    changed = []
    for claim_id, result in current.items():
        old = previous.get(claim_id)
        if old and old["status"] != result["status"]:
            changed.append({
                "claim_id": claim_id,
                "before": old["status"],
                "after": result["status"],
                "reason": result["reason"],
            })
    return {
        "changed_claims": changed,
        "unchanged_claim_ids": sorted(
            claim_id for claim_id, result in current.items()
            if claim_id in previous and previous[claim_id]["status"] == result["status"]
        ),
        "downgraded_claims": [
            item for item in changed
            if item["after"] in {"PARTIALLY_SUPPORTED", "INSUFFICIENT", "CONTESTED", "REFUTED"}
        ],
    }
