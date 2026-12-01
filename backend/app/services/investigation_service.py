import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..agents.ai_client import AIServiceError
from ..agents.ai_provider import ai_status as get_ai_status
from ..agents.investigator import investigate
from ..agents.skeptic import challenge
from ..config import AI_ALLOW_NON_SYNTHETIC, GEMINI_ALLOW_NON_SYNTHETIC, CHECKPOINT_PATH, DB_PATH
from ..database import connect
from ..tenant_context import current_organisation_id, tenant_paths
from .ai_redaction import redact_events_for_ai
from .claim_validator import validate_agent_references, validate_hypotheses_against_claims
from .dependency_graph import build_dependency_graph
from .evidence_recovery import recommend_sources
from .evidence_survival_engine import CLAIM_TEMPLATES, compare_claims, evaluate_claims
from .integrity import verify
from .response_eligibility import response_eligibility
from .auth_service import list_device_registry

# Legacy test and integration aliases; runtime uses the configured provider.
gemini_status = get_ai_status


class InvestigationError(RuntimeError):
    pass


class InvestigationNotFound(InvestigationError):
    pass


class InvestigationConflict(InvestigationError):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode(value):
    return json.loads(value) if value else None


def _integrity_state(event_id, result):
    if result["status"] == "verified":
        return "VERIFIED"
    local_failure_types = {
        "record_modified", "chain_break", "sequence_inconsistency", "source_sequence_gap",
    }
    if any(item.get("event_id") == event_id and item.get("type") in local_failure_types for item in result["violations"]):
        return "INTEGRITY_FAILED"
    return "UNVERIFIED"


def _read_events(
    scenario_id,
    device_id=None,
    start_time=None,
    end_time=None,
    account_filter=None,
    session_filter=None,
):
    con = connect()
    if scenario_id == "live":
        query = "SELECT * FROM evidence WHERE synthetic=0"
        params = []
    else:
        query = "SELECT * FROM evidence WHERE scenario_id=?"
        params = [scenario_id]
    if device_id:
        query += " AND device_id=?"
        params.append(device_id)
    if start_time:
        query += " AND timestamp>=?"
        params.append(start_time)
    if end_time:
        query += " AND timestamp<=?"
        params.append(end_time)
    if account_filter:
        query += " AND username=?"
        params.append(account_filter)
    if session_filter:
        query += " AND session_id=?"
        params.append(session_filter)
    if scenario_id == "live":
        query += " AND synthetic=0"
    rows = con.execute(query + " ORDER BY chain_sequence ASC", params).fetchall()
    con.close()

    integrity = verify()
    events = []
    seen = {}
    for row in rows:
        record = dict(row)
        record["metadata"] = json.loads(record.pop("metadata_json"))
        record["synthetic"] = bool(record["synthetic"])
        record["state"] = _integrity_state(record["event_id"], integrity)
        fingerprint = (
            record["source_id"], record["source_sequence"],
            record["event_type"], record["timestamp"], record["username"],
        )
        duplicate_of = seen.get(fingerprint)
        if duplicate_of:
            record["duplicate_of"] = duplicate_of
            record["state"] = "EXCLUDED"
            record["exclusion_reason"] = "Duplicate event fingerprint within the same source."
        else:
            seen[fingerprint] = record["event_id"]
        events.append(record)
    return events, integrity


def _version(events):
    value = [
        (event["event_id"], event["event_hash"], event["state"], event.get("duplicate_of"))
        for event in events
    ]
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _ai_evidence(events):
    eligible = [
        event for event in events
        if event["state"] == "VERIFIED" and not event.get("duplicate_of")
    ]
    return redact_events_for_ai(eligible)


def _derived(snapshot, stress):
    events = [dict(event) for event in snapshot["events"]]
    sandbox_failed = set(stress.get("sandbox_failed_evidence_ids", []))
    excluded = set(stress.get("excluded_evidence_ids", []))
    for event in events:
        if event["event_id"] in sandbox_failed:
            event["state"] = "INTEGRITY_FAILED"
        elif event["event_id"] in excluded:
            event["state"] = "EXCLUDED"
    claims = evaluate_claims(
        events,
        excluded,
        stress.get("simulated_contradictions", []),
    )
    available_types = {
        event["event_type"] for event in events
        if event["state"] == "VERIFIED" and event["event_id"] not in excluded and not event.get("duplicate_of")
    }
    recovery = recommend_sources(claims, available_types)
    eligibility = response_eligibility(claims)
    graph = build_dependency_graph(events, claims, recovery, eligibility)
    return events, claims, graph, recovery, eligibility


def _load_row(investigation_id):
    con = connect()
    row = con.execute(
        "SELECT * FROM investigations WHERE investigation_id=?",
        (investigation_id,),
    ).fetchone()
    con.close()
    if not row:
        raise InvestigationNotFound("Investigation not found.")
    data = dict(row)
    for key in (
        "snapshot_json", "investigator_json", "skeptic_json", "claims_json",
        "graph_json", "recovery_json", "response_eligibility_json", "stress_state_json",
        "ai_metadata_json",
    ):
        data[key.removesuffix("_json")] = _decode(data.pop(key))
    data["ai_metadata"] = data["ai_metadata"] or {}
    return data


def get_investigation(investigation_id):
    data = _load_row(investigation_id)
    _, claims, graph, recovery, eligibility = _derived(data["snapshot"], data["stress_state"])
    scope = data["snapshot"].get("scope", {})
    current_events, _ = _read_events(
        data["scenario_id"],
        scope.get("device_id") or data["snapshot"].get("device_id"),
        scope.get("start_time"),
        scope.get("end_time"),
        scope.get("account_filter"),
        scope.get("session_filter"),
    )
    current_version = _version(current_events)
    return {
        "investigation_id": data["investigation_id"],
        "scenario_id": data["scenario_id"],
        "created_at": data["created_at"],
        "evidence_version": data["evidence_version"],
        "current_evidence_version": current_version,
        "stale": data["evidence_version"] != current_version,
        "ai_status": data["ai_status"],
        "ai_availability": data["ai_metadata"].get("availability", get_ai_status()),
        "ai_errors": data["ai_metadata"].get("errors", []),
        "ai_validation": data["ai_metadata"].get("validation", {}),
        "ai_token_usage": data["ai_metadata"].get("token_usage", {}),
        "investigator": data["investigator"],
        "skeptic": data["skeptic"],
        "claims": claims,
        "graph": graph,
        "recovery": recovery,
        "response_eligibility": eligibility,
        "evidence_snapshot": data["snapshot"],
        "stress_state": data["stress_state"],
    }


def list_investigations():
    con = connect()
    rows = con.execute(
        "SELECT investigation_id,scenario_id,created_at,evidence_version,ai_status FROM investigations ORDER BY created_at DESC"
    ).fetchall()
    con.close()
    return {"items": [dict(row) for row in rows], "total": len(rows)}


def create_investigation(
    scenario_id,
    device_id=None,
    include_ai=True,
    start_time=None,
    end_time=None,
    account_filter=None,
    session_filter=None,
):
    if scenario_id == "live":
        if not device_id:
            raise InvestigationConflict("A registered device is required for a live investigation.")
        registry = list_device_registry(current_organisation_id(), device_id=device_id)
        if not registry:
            raise InvestigationConflict("The selected device is not registered in this organisation.")
        if start_time and end_time:
            try:
                start_dt = datetime.fromisoformat(start_time.replace("Z", "+00:00")) if isinstance(start_time, str) else start_time
                end_dt = datetime.fromisoformat(end_time.replace("Z", "+00:00")) if isinstance(end_time, str) else end_time
            except (ValueError, TypeError):
                raise InvestigationConflict("Live investigation time filters are invalid.")
            if end_dt < start_dt:
                raise InvestigationConflict("Investigation end time must be after start time.")
    else:
        start_time = end_time = account_filter = session_filter = None
    def iso(value):
        if value is None:
            return None
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return str(value)
    scope = {
        "realm": "live" if scenario_id == "live" else "synthetic_demo",
        "device_id": device_id,
        "start_time": iso(start_time),
        "end_time": iso(end_time),
        "account_filter": account_filter,
        "session_filter": session_filter,
    }
    events, integrity = _read_events(
        scenario_id,
        device_id,
        start_time=iso(start_time),
        end_time=iso(end_time),
        account_filter=account_filter,
        session_filter=session_filter,
    )
    investigation_id = str(uuid.uuid4())
    snapshot = {
        "snapshot_id": str(uuid.uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "device_id": device_id,
        "scope": scope,
        "integrity_status": integrity["status"],
        "integrity_violations": integrity["violations"],
        "events": events,
    }
    version = _version(events)
    stress = {
        "excluded_evidence_ids": [],
        "sandbox_failed_evidence_ids": [],
        "simulated_contradictions": [],
        "sandbox_verification": None,
    }
    initial_claims = evaluate_claims(events)
    investigator_output = None
    skeptic_output = None
    ai_validation = {"investigator": None, "skeptic": None, "validated_hypotheses": []}
    ai_errors = []
    token_usage = {}
    ai_status_value = "not_requested" if not include_ai else "deterministic_only"
    availability = gemini_status()
    if include_ai:
        if availability["available"]:
            non_synthetic = [event for event in events if not event["synthetic"]]
            ai_events = _ai_evidence(events)
            if non_synthetic and not (AI_ALLOW_NON_SYNTHETIC or GEMINI_ALLOW_NON_SYNTHETIC):
                ai_status_value = "blocked_non_synthetic_evidence"
                ai_errors.append("The configured AI provider was not sent non-synthetic evidence; set AI_ALLOW_NON_SYNTHETIC=true only after reviewing privacy requirements.")
            else:
                ai_status_value = f"{availability.get('provider', 'ai')}_running"
                try:
                    proposed_result = investigate(investigation_id, ai_events)
                    proposed = proposed_result.output
                    proposed_json = proposed.model_dump(mode="json")
                    reference_result = validate_agent_references(proposed_json, ai_events)
                    if proposed_json["investigation_id"] != investigation_id:
                        ai_validation["investigator"] = {
                            "valid": False,
                            "invalid_evidence_ids": [],
                            "reason": "Investigator returned a mismatched investigation ID.",
                        }
                        ai_status_value = "rejected_invalid_investigator_response"
                        ai_errors.append("Investigator response did not match the requested investigation.")
                    elif not reference_result["valid"]:
                        ai_validation["investigator"] = reference_result
                        ai_status_value = "rejected_invalid_investigator_references"
                        validation_issues = []
                        if reference_result["invalid_evidence_ids"]:
                            validation_issues.append("unknown evidence IDs")
                        if reference_result["invalid_timeline_entries"]:
                            validation_issues.append("timestamps that do not match cited records")
                        if reference_result["invalid_entities"]:
                            validation_issues.append("entities that do not match cited records")
                        ai_errors.append(
                            "Investigator response failed verified-snapshot validation: "
                            + ", ".join(validation_issues)
                            + "."
                        )
                    else:
                        token_usage["investigator"] = proposed_result.token_usage
                        investigator_output = proposed_json
                        ai_validation["investigator"] = reference_result
                        ai_validation["validated_hypotheses"] = validate_hypotheses_against_claims(
                            proposed_json["hypotheses"], initial_claims, reference_result,
                        )
                        if proposed_json["hypotheses"]:
                            try:
                                skeptic_result = challenge(investigation_id, proposed_json, ai_events)
                                skeptic = skeptic_result.output
                                skeptic_json = skeptic.model_dump(mode="json")
                                skeptic_refs = set(skeptic_json["contradictory_evidence_ids"])
                                invalid = sorted(skeptic_refs - {e["event_id"] for e in ai_events})
                                hypothesis_ids = {item["hypothesis_id"] for item in proposed_json["hypotheses"]}
                                mismatched_hypothesis = skeptic_json["reviewed_hypothesis_id"] not in hypothesis_ids
                                ai_validation["skeptic"] = {
                                    "valid": not invalid and not mismatched_hypothesis,
                                    "invalid_evidence_ids": invalid,
                                    "invalid_reviewed_hypothesis": mismatched_hypothesis,
                                }
                                if invalid:
                                    ai_errors.append("Skeptic response cited evidence IDs outside the verified snapshot.")
                                    ai_status_value = "partial_invalid_skeptic_references"
                                elif mismatched_hypothesis:
                                    ai_errors.append("Skeptic response referred to a hypothesis not proposed by the Investigator.")
                                    ai_status_value = "partial_invalid_skeptic_response"
                                else:
                                    token_usage["skeptic"] = skeptic_result.token_usage
                                    skeptic_output = skeptic_json
                                    ai_status_value = "available"
                            except AIServiceError as exc:
                                ai_status_value = "partial"
                                ai_errors.append(str(exc))
                        else:
                            ai_status_value = "investigator_no_hypotheses"
                            ai_errors.append("The Investigator returned no hypotheses for the Skeptic to review.")
                except AIServiceError as exc:
                    ai_status_value = "unavailable"
                    ai_errors.append(str(exc))
        else:
            ai_errors.append(availability["reason"])
    ai_metadata = {
        "availability": availability,
        "errors": ai_errors,
        "validation": ai_validation,
        "token_usage": token_usage,
    }

    _, claims, graph, recovery, eligibility = _derived(snapshot, stress)
    con = connect()
    con.execute(
        """INSERT INTO investigations(
          investigation_id,scenario_id,created_at,evidence_version,snapshot_json,
          investigator_json,skeptic_json,claims_json,graph_json,recovery_json,
          response_eligibility_json,ai_status,ai_metadata_json,stress_state_json
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            investigation_id, scenario_id, snapshot["created_at"], version,
            _json(snapshot), _json(investigator_output) if investigator_output else None,
            _json(skeptic_output) if skeptic_output else None, _json(claims),
            _json(graph), _json(recovery), _json(eligibility), ai_status_value,
            _json(ai_metadata), _json(stress),
        ),
    )
    con.commit()
    con.close()
    return get_investigation(investigation_id)


def _save_stress(data, stress):
    _, claims, graph, recovery, eligibility = _derived(data["snapshot"], stress)
    con = connect()
    con.execute(
        """UPDATE investigations SET stress_state_json=?,claims_json=?,graph_json=?,
           recovery_json=?,response_eligibility_json=?,snapshot_json=?,evidence_version=?
           WHERE investigation_id=?""",
        (
            _json(stress), _json(claims), _json(graph), _json(recovery),
            _json(eligibility), _json(data["snapshot"]), data["evidence_version"],
            data["investigation_id"],
        ),
    )
    con.commit()
    con.close()
    return claims


def revalidate_investigation(investigation_id, excluded_evidence_ids=None):
    data = _load_row(investigation_id)
    stress = data["stress_state"]
    scope = data["snapshot"].get("scope", {})
    current_events, integrity = _read_events(
        data["scenario_id"],
        scope.get("device_id") or data["snapshot"].get("device_id"),
        scope.get("start_time"),
        scope.get("end_time"),
        scope.get("account_filter"),
        scope.get("session_filter"),
    )
    current_version = _version(current_events)
    if current_version != data["evidence_version"]:
        data["snapshot"]["events"] = current_events
        data["snapshot"]["integrity_status"] = integrity["status"]
        data["snapshot"]["integrity_violations"] = integrity["violations"]
        known_ids = {event["event_id"] for event in current_events}
        stress["excluded_evidence_ids"] = sorted(set(stress["excluded_evidence_ids"]) & known_ids)
        stress["sandbox_failed_evidence_ids"] = sorted(set(stress["sandbox_failed_evidence_ids"]) & known_ids)
        data["evidence_version"] = current_version
        data["snapshot"]["created_at"] = datetime.now(timezone.utc).isoformat()
        data["snapshot"]["snapshot_id"] = str(uuid.uuid4())
    if excluded_evidence_ids is not None:
        known_ids = {event["event_id"] for event in data["snapshot"]["events"]}
        invalid = sorted(set(excluded_evidence_ids) - known_ids)
        if invalid:
            raise InvestigationConflict("Excluded evidence IDs must belong to this investigation snapshot.")
        stress["excluded_evidence_ids"] = sorted(set(excluded_evidence_ids))
    claims = _save_stress(data, stress)
    return {
        "investigation_id": investigation_id,
        "evidence_version": data["evidence_version"],
        "stale": False,
        "claims": claims,
        "change_summary": compare_claims(data["claims"], claims),
        "graph": _derived(data["snapshot"], stress)[2],
        "recovery": _derived(data["snapshot"], stress)[3],
        "response_eligibility": _derived(data["snapshot"], stress)[4],
        "stress_state": stress,
    }


def _sandbox_verification():
    organisation_id = current_organisation_id()
    paths = tenant_paths(organisation_id) if organisation_id else None
    sandbox_path = paths.sandbox_db if paths else DB_PATH.parent / "sandbox-evidence.db"
    if not sandbox_path.exists():
        raise InvestigationConflict("No sandbox database exists. Use the Evidence Integrity sandbox controls first.")
    return verify(sandbox_path, paths.checkpoint if paths else CHECKPOINT_PATH)


def stress_test(investigation_id, action, evidence_id=None, claim_id=None):
    data = _load_row(investigation_id)
    scope = data["snapshot"].get("scope", {})
    current_events, _ = _read_events(
        data["scenario_id"],
        scope.get("device_id") or data["snapshot"].get("device_id"),
        scope.get("start_time"),
        scope.get("end_time"),
        scope.get("account_filter"),
        scope.get("session_filter"),
    )
    if _version(current_events) != data["evidence_version"]:
        raise InvestigationConflict("Evidence changed after this snapshot. Revalidate it before running a stress test.")
    snapshot_events = data["snapshot"]["events"]
    known_ids = {event["event_id"] for event in snapshot_events}
    stress = data["stress_state"]
    before_claims = data["claims"]

    if action == "restore":
        stress = {
            "excluded_evidence_ids": [],
            "sandbox_failed_evidence_ids": [],
            "simulated_contradictions": [],
            "sandbox_verification": None,
        }
    elif action == "exclude":
        if evidence_id not in known_ids:
            raise InvestigationConflict("Choose an evidence record from this investigation.")
        stress["excluded_evidence_ids"] = sorted(set(stress["excluded_evidence_ids"] + [evidence_id]))
    elif action == "add_alternative":
        if evidence_id not in known_ids:
            raise InvestigationConflict("An alternative record must already exist in this investigation snapshot.")
        event = next(item for item in snapshot_events if item["event_id"] == evidence_id)
        if event["state"] != "VERIFIED" or event.get("duplicate_of"):
            raise InvestigationConflict("Only verified, non-duplicate snapshot evidence can be restored as an alternative.")
        stress["excluded_evidence_ids"] = [item for item in stress["excluded_evidence_ids"] if item != evidence_id]
    elif action == "apply_sandbox_integrity":
        result = _sandbox_verification()
        affected = {
            item.get("event_id")
            for item in result["violations"]
            if item.get("event_id") and item.get("type") in {
                "record_modified", "chain_break", "sequence_inconsistency", "source_sequence_gap",
            }
        } & known_ids
        if not affected:
            raise InvestigationConflict("Sandbox verification did not identify a failed record in this investigation snapshot.")
        stress["sandbox_failed_evidence_ids"] = sorted(set(stress["sandbox_failed_evidence_ids"]) | affected)
        stress["sandbox_verification"] = {
            "status": result["status"],
            "record_count": result["record_count"],
            "checkpoint_ok": result["checkpoint_ok"],
            "violations": result["violations"],
        }
    elif action == "add_contradiction":
        available_claims = set(CLAIM_TEMPLATES)
        if claim_id not in available_claims:
            raise InvestigationConflict("Choose a supported claim type for the simulated contradiction.")
        if not any(event["state"] == "VERIFIED" for event in snapshot_events):
            raise InvestigationConflict("A simulated challenge requires at least one verified snapshot record.")
        simulated_id = f"stress-{uuid.uuid4()}"
        stress["simulated_contradictions"] = [
            item for item in stress["simulated_contradictions"]
            if item["claim_id"] != claim_id
        ] + [{
            "evidence_id": simulated_id,
            "claim_id": claim_id,
            "simulated": True,
            "label": "Hypothetical contradictory synthetic challenge; not collected or verified evidence.",
        }]
    else:
        raise InvestigationConflict("Unsupported stress-test action.")

    claims = _save_stress(data, stress)
    _, claims, graph, recovery, eligibility = _derived(data["snapshot"], stress)
    changes = compare_claims(before_claims, claims)
    affected_claim_ids = sorted({
        item["claim_id"] for item in changes["changed_claims"]
    })
    return {
        "investigation_id": investigation_id,
        "action": action,
        "affected_evidence_ids": sorted(
            set(stress["excluded_evidence_ids"])
            | set(stress["sandbox_failed_evidence_ids"])
            | {item["evidence_id"] for item in stress["simulated_contradictions"]}
        ),
        "before_claims": before_claims,
        "after_claims": claims,
        "change_summary": changes,
        "claims_affected": affected_claim_ids,
        "claims_unchanged": changes["unchanged_claim_ids"],
        "claims_downgraded": changes["downgraded_claims"],
        "graph": graph,
        "recovery": recovery,
        "response_eligibility": eligibility,
        "stress_state": stress,
    }
