import json
import uuid
from datetime import datetime, timezone

from ..config import DB_PATH
from ..services.integrity import verify
from ..tenant_context import current_organisation_id
from . import investigation_service
from .response_policy import (
    EXECUTABLE_ACTIONS,
    PREVIEW_ACTIONS,
    REVOKE_ACTION,
    evaluate_policy,
)
from .response_store import (
    connect_response_db,
    get_entity,
    init_response_db,
    list_entities,
    reset_organisation as reset_org_state,
    sync_synthetic_sessions,
)


class ResponseNotFound(RuntimeError):
    pass


class ResponseConflict(RuntimeError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _decode_json(value, fallback):
    return json.loads(value) if value else fallback


def _serialize_audit(row):
    result = dict(row)
    for field, fallback in (
        ("claim_ids_json", []),
        ("evidence_ids_json", []),
        ("blocking_conditions_json", []),
        ("execution_result_json", {}),
        ("previous_state_json", None),
        ("resulting_state_json", None),
    ):
        value = result.pop(field, None)
        result[field.removesuffix("_json")] = _decode_json(value, fallback)
    return result


def organisation_state():
    return list_entities()


def reset_organisation():
    result = {
        "status": "reset",
        "message": "The simulated organisation returned to its sample state; the evidence vault and response audit history were not changed.",
        **reset_org_state(),
    }
    response_id = str(uuid.uuid4())
    con = connect_response_db()
    con.execute(
        """INSERT INTO response_audit(
             response_id,action_type,claim_ids_json,evidence_ids_json,decision,
             blocking_conditions_json,approval_status,created_at,
             execution_result_json,explanation
           ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            response_id, "RESET_SIMULATED_ORGANISATION", "[]", "[]", "SIMULATION_RESET",
            "[]", "not_required", _now(), json.dumps({"executed": True}),
            "The virtual organisation was reset; evidence and prior audit history were preserved.",
        ),
    )
    _record_event(con, response_id, "SIMULATION_RESET", "SIMULATION_RESET", {
        "organisation_state_changed": True,
        "evidence_vault_changed": False,
    })
    con.commit()
    con.close()
    return result


def sync_organisation(investigation_id, evidence_version):
    investigation = investigation_service.get_investigation(investigation_id)
    if investigation["stale"] or investigation["evidence_version"] != evidence_version:
        raise ResponseConflict("Revalidate the investigation before syncing its evidence into the simulated organisation.")
    if verify()["status"] != "verified" or investigation["evidence_snapshot"]["integrity_status"] != "verified":
        raise ResponseConflict("Only integrity-verified evidence can be synced into the simulated organisation.")
    events = investigation["evidence_snapshot"]["events"]
    if any(not event.get("synthetic", False) for event in events if event["state"] == "VERIFIED"):
        raise ResponseConflict("The simulated organisation accepts verified synthetic evidence only.")
    session_count = sync_synthetic_sessions(events)
    return {
        "status": "synced",
        "synthetic_sessions_added_or_refreshed": session_count,
        "organisation": organisation_state(),
    }


def _load_investigation_for_request(investigation_id, evidence_version):
    investigation = investigation_service.get_investigation(investigation_id)
    if evidence_version != investigation["evidence_version"]:
        investigation["stale"] = True
    return investigation


def _already_executed(investigation_id, action_type, target_entity_id):
    init_response_db()
    con = connect_response_db()
    row = con.execute(
        """SELECT 1 FROM response_audit
           WHERE investigation_id=? AND action_type=? AND target_entity_id=?
             AND executed_at IS NOT NULL LIMIT 1""",
        (investigation_id, action_type, target_entity_id),
    ).fetchone()
    con.close()
    return row is not None


def _evaluate(investigation, action_type, target_entity_id):
    target_session = get_entity(f"session:{target_entity_id}") if target_entity_id else None
    return evaluate_policy(
        investigation,
        action_type,
        target_entity_id,
        target_session,
        verify(),
        already_executed=_already_executed(
            investigation["investigation_id"], action_type, target_entity_id,
        ),
    )


def _record_event(con, response_id, event_type, decision, detail):
    con.execute(
        """INSERT INTO response_audit_events(
             response_id,event_type,decision,created_at,detail_json
           ) VALUES(?,?,?,?,?)""",
        (response_id, event_type, decision, _now(), json.dumps(detail, ensure_ascii=False)),
    )


def _build_preview(investigation, action_type, target_entity_id):
    org = organisation_state()
    entities = org["entities"]
    target = next(
        (
            item for item in entities
            if item["entity_id"] == target_entity_id
            or (item["entity_type"] == "session" and item.get("session_id") == target_entity_id)
        ),
        None,
    ) if target_entity_id else None
    policy = _evaluate(investigation, action_type, target_entity_id)
    impacts = {
        "affected_sessions": [],
        "affected_devices": [],
        "resulting_states": [],
        "reversible_in_simulation": False,
    }
    if action_type == REVOKE_ACTION and target and target["entity_type"] == "session":
        impacts["affected_sessions"] = [target["session_id"]]
        impacts["affected_devices"] = [target["device_id"]] if target["device_id"] else []
        impacts["resulting_states"] = [{"entity_id": target["entity_id"], "from": target["status"], "to": "REVOKED_SIMULATION"}]
        impacts["reversible_in_simulation"] = True
    elif action_type in {"RESTRICT_ACCOUNT", "ISOLATE_VIRTUAL_DEVICE"} and target:
        expected_type = "account" if action_type == "RESTRICT_ACCOUNT" else "device"
        if target["entity_type"] == expected_type:
            affected = [
                entity for entity in entities
                if entity["entity_type"] == "session" and entity["status"] == "ACTIVE"
                and (
                    entity.get("username") == target.get("username")
                    if action_type == "RESTRICT_ACCOUNT"
                    else entity.get("device_id") == target.get("device_id")
                )
            ]
            impacts["affected_sessions"] = [entity["session_id"] for entity in affected]
            impacts["affected_devices"] = sorted({
                entity["device_id"] for entity in affected if entity.get("device_id")
            })
            impacts["resulting_states"] = [
                {"entity_id": target["entity_id"], "from": target["status"],
                 "to": "RESTRICTED_SIMULATION" if action_type == "RESTRICT_ACCOUNT" else "ISOLATED_SIMULATION"}
            ]
            impacts["reversible_in_simulation"] = True
        else:
            policy.update(decision="INVALID_ACTION", explanation="The selected target does not match this preview action.")
    elif action_type == "CONTINUE_MONITORING":
        policy.update(decision="NO_CONTAINMENT_ACTION", explanation="Monitoring leaves simulated organisation state unchanged.")
    elif action_type == "REQUEST_ADDITIONAL_EVIDENCE":
        policy.update(decision="NO_CONTAINMENT_ACTION", explanation="Requesting evidence does not change virtual organisation state.")
    elif action_type in {"RESTRICT_ACCOUNT", "ISOLATE_VIRTUAL_DEVICE"} and not target:
        policy.update(decision="INVALID_ACTION", explanation="Choose a target entity shown in the simulated organisation.")

    return {
        "investigation_id": investigation["investigation_id"],
        "evidence_version": investigation["evidence_version"],
        "action_type": action_type,
        "target_entity": target,
        "decision": policy["decision"] if action_type in EXECUTABLE_ACTIONS or policy["decision"] == "INVALID_ACTION" else "PREVIEW_ONLY",
        "policy_decision": policy["decision"],
        "explanation": policy["explanation"],
        "blocking_conditions": policy["blocking_conditions"],
        "claim_ids": policy["claim_ids"],
        "evidence_ids": policy["evidence_ids"],
        "execution_supported": action_type in EXECUTABLE_ACTIONS,
        "operational_impact": impacts,
        "organisation_state_changed": False,
        "simulation_only": True,
    }


def response_options(investigation_id):
    investigation = investigation_service.get_investigation(investigation_id)
    entities = organisation_state()["entities"]
    return {
        "investigation_id": investigation_id,
        "evidence_version": investigation["evidence_version"],
        "actions": [
            {"action_type": REVOKE_ACTION, "label": "Revoke suspicious session", "execution_supported": True},
            {"action_type": "RESTRICT_ACCOUNT", "label": "Restrict virtual account", "execution_supported": False},
            {"action_type": "ISOLATE_VIRTUAL_DEVICE", "label": "Isolate virtual device", "execution_supported": False},
            {"action_type": "CONTINUE_MONITORING", "label": "Continue monitoring", "execution_supported": False},
            {"action_type": "REQUEST_ADDITIONAL_EVIDENCE", "label": "Request additional evidence", "execution_supported": False},
        ],
        "targets": [
            {
                "entity_id": entity["session_id"] if entity["entity_type"] == "session" else entity["entity_id"],
                "label": entity["label"],
                "entity_type": entity["entity_type"],
                "status": entity["status"],
                "username": entity.get("username"),
                "device_id": entity.get("device_id"),
            }
            for entity in entities
            if entity["entity_type"] in {"session", "account", "device"}
        ],
        "simulation_only": True,
    }


def preview_response(investigation_id, evidence_version, action_type, target_entity_id=None):
    if action_type not in PREVIEW_ACTIONS:
        return {
            "investigation_id": investigation_id,
            "action_type": action_type,
            "decision": "INVALID_ACTION",
            "policy_decision": "INVALID_ACTION",
            "explanation": "This action is not in the simulated response allowlist.",
            "blocking_conditions": ["Action is not allowlisted."],
            "operational_impact": {"affected_sessions": [], "affected_devices": [], "resulting_states": [], "reversible_in_simulation": False},
            "organisation_state_changed": False,
            "simulation_only": True,
        }
    investigation = _load_investigation_for_request(investigation_id, evidence_version)
    return _build_preview(investigation, action_type, target_entity_id)


def evaluate_response(investigation_id, evidence_version, action_type, target_entity_id=None):
    if action_type not in PREVIEW_ACTIONS:
        raise ResponseConflict("Choose a response action from the simulated response allowlist.")
    investigation = _load_investigation_for_request(investigation_id, evidence_version)
    policy = _evaluate(investigation, action_type, target_entity_id)
    response_id = str(uuid.uuid4())
    con = connect_response_db()
    con.execute(
        """INSERT INTO response_audit(
             response_id,investigation_id,evidence_version,action_type,target_entity_id,
             claim_ids_json,evidence_ids_json,decision,blocking_conditions_json,
             approval_status,created_at,execution_result_json,explanation
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            response_id, investigation_id, investigation["evidence_version"], action_type,
            target_entity_id, json.dumps(policy["claim_ids"]), json.dumps(policy["evidence_ids"]),
            policy["decision"], json.dumps(policy["blocking_conditions"]),
            "required" if policy["decision"] == "HUMAN_APPROVAL_REQUIRED" else "blocked",
            _now(), json.dumps({"executed": False}), policy["explanation"],
        ),
    )
    _record_event(con, response_id, "PROPOSED", policy["decision"], {
        "action_type": action_type,
        "target_entity_id": target_entity_id,
        "claim_ids": policy["claim_ids"],
        "evidence_ids": policy["evidence_ids"],
        "blocking_conditions": policy["blocking_conditions"],
        "explanation": policy["explanation"],
    })
    con.commit()
    row = con.execute("SELECT * FROM response_audit WHERE response_id=?", (response_id,)).fetchone()
    con.close()
    return _serialize_audit(row)


def execute_response(response_id, human_approved):
    init_response_db()
    audit_con = connect_response_db()
    try:
        audit_con.execute("BEGIN IMMEDIATE")
        audit = audit_con.execute(
            "SELECT * FROM response_audit WHERE response_id=?", (response_id,),
        ).fetchone()
        if not audit:
            raise ResponseNotFound("Response evaluation not found.")
        audit = dict(audit)
        if audit["executed_at"]:
            _record_event(audit_con, response_id, "BLOCKED", "ACTION_ALREADY_EXECUTED", {
                "detail": "Repeated execution was rejected; the virtual session was not changed again.",
            })
            audit_con.commit()
            raise ResponseConflict("This simulated action has already been executed.")

        investigation = _load_investigation_for_request(
            audit["investigation_id"], audit["evidence_version"],
        )
        policy = _evaluate(investigation, audit["action_type"], audit["target_entity_id"])
        if policy["decision"] != "HUMAN_APPROVAL_REQUIRED":
            audit_con.execute(
                """UPDATE response_audit SET decision=?,blocking_conditions_json=?,
                     approval_status='blocked_by_policy',execution_result_json=?,explanation=?
                   WHERE response_id=?""",
                (
                    policy["decision"], json.dumps(policy["blocking_conditions"]),
                    json.dumps({"executed": False}), policy["explanation"], response_id,
                ),
            )
            _record_event(audit_con, response_id, "BLOCKED", policy["decision"], {
                "blocking_conditions": policy["blocking_conditions"],
                "explanation": policy["explanation"],
            })
            audit_con.commit()
            updated = audit_con.execute(
                "SELECT * FROM response_audit WHERE response_id=?", (response_id,),
            ).fetchone()
            return _serialize_audit(updated)

        if not human_approved:
            audit_con.execute(
                """UPDATE response_audit SET approval_status='not_approved',
                     execution_result_json=?,explanation=?
                   WHERE response_id=?""",
                (json.dumps({"executed": False}), "Human approval was not supplied; no simulated action was taken.", response_id),
            )
            _record_event(audit_con, response_id, "APPROVAL_NOT_GRANTED", "HUMAN_APPROVAL_REQUIRED", {
                "human_approved": False,
                "organisation_state_changed": False,
            })
            audit_con.commit()
            updated = audit_con.execute(
                "SELECT * FROM response_audit WHERE response_id=?", (response_id,),
            ).fetchone()
            return _serialize_audit(updated)

        target = get_entity(f"session:{audit['target_entity_id']}")
        if not target or target["status"] != "ACTIVE":
            raise ResponseConflict("The target session changed after evaluation; request a fresh policy decision.")
        previous_state = {"session": target, "related_connections": []}
        connections = audit_con.execute(
            "SELECT * FROM organisation_entities WHERE entity_type='connection' AND session_id=?",
            (target["session_id"],),
        ).fetchall()
        previous_state["related_connections"] = [
            {**dict(row), "metadata": json.loads(row["metadata_json"])} for row in connections
        ]
        now = _now()
        audit_con.execute(
            "UPDATE organisation_entities SET status='REVOKED_SIMULATION',updated_at=? WHERE entity_id=? AND status='ACTIVE'",
            (now, target["entity_id"]),
        )
        audit_con.execute(
            "UPDATE organisation_entities SET status='CLOSED_SIMULATION',updated_at=? WHERE entity_type='connection' AND session_id=?",
            (now, target["session_id"]),
        )
        resulting_session = audit_con.execute(
            "SELECT * FROM organisation_entities WHERE entity_id=?", (target["entity_id"],),
        ).fetchone()
        if not resulting_session or resulting_session["status"] != "REVOKED_SIMULATION":
            raise ResponseConflict("The simulated session state did not update; no success was recorded.")
        resulting_state = {
            "session": dict(resulting_session),
            "related_connections": [
                dict(row) for row in audit_con.execute(
                    "SELECT * FROM organisation_entities WHERE entity_type='connection' AND session_id=?",
                    (target["session_id"],),
                ).fetchall()
            ],
        }
        audit_con.execute(
            """UPDATE response_audit SET decision='APPROVED_FOR_SIMULATION',
                 approval_status='approved',executed_at=?,previous_state_json=?,
                 resulting_state_json=?,execution_result_json=?,explanation=?
               WHERE response_id=?""",
            (
                now,
                json.dumps(previous_state),
                json.dumps(resulting_state),
                json.dumps({"executed": True, "verified_session_status": resulting_session["status"]}),
                "Human-approved simulated session revocation completed and the virtual state was verified.",
                response_id,
            ),
        )
        _record_event(audit_con, response_id, "APPROVED", "APPROVED_FOR_SIMULATION", {
            "human_approved": True,
            "policy_revalidated": True,
        })
        _record_event(audit_con, response_id, "EXECUTED", "APPROVED_FOR_SIMULATION", {
            "execution_result": {"executed": True, "verified_session_status": resulting_session["status"]},
            "previous_state": previous_state,
            "resulting_state": resulting_state,
        })
        audit_con.commit()
        updated = audit_con.execute(
            "SELECT * FROM response_audit WHERE response_id=?", (response_id,),
        ).fetchone()
        return _serialize_audit(updated)
    except Exception:
        audit_con.rollback()
        raise
    finally:
        audit_con.close()


def response_audit(investigation_id=None):
    init_response_db()
    con = connect_response_db()
    if investigation_id:
        rows = con.execute(
            "SELECT * FROM response_audit WHERE investigation_id=? ORDER BY created_at DESC",
            (investigation_id,),
        ).fetchall()
    else:
        rows = con.execute("SELECT * FROM response_audit ORDER BY created_at DESC").fetchall()
    items = []
    for row in rows:
        item = _serialize_audit(row)
        events = con.execute(
            """SELECT event_type,decision,created_at,detail_json
               FROM response_audit_events WHERE response_id=? ORDER BY audit_event_id""",
            (item["response_id"],),
        ).fetchall()
        item["events"] = [
            {**dict(event), "detail": json.loads(event["detail_json"])}
            for event in events
        ]
        items.append(item)
    con.close()
    return {"items": items, "total": len(items)}


def generate_investigation_report(investigation_id):
    investigation = investigation_service.get_investigation(investigation_id)
    events = investigation["evidence_snapshot"]["events"]
    report_id = str(uuid.uuid4())
    provenance = "live" if investigation["scenario_id"] == "live" else "synthetic"
    report = {
        "report_id": report_id,
        "investigation_id": investigation_id,
        "organisation": current_organisation_id(),
        "device": investigation["evidence_snapshot"].get("device_id"),
        "investigation_scope": investigation["evidence_snapshot"].get("scope", {
            "realm": "synthetic_demo" if investigation["scenario_id"] != "live" else "live",
            "device_id": investigation["evidence_snapshot"].get("device_id"),
        }),
        "provenance": provenance,
        "generated_at": _now(),
        "scenario_id": investigation["scenario_id"],
        "evidence_version": investigation["evidence_version"],
        "stale": investigation["stale"],
        "evidence_integrity": investigation["evidence_snapshot"]["integrity_status"],
        "evidence_summary": {
            "total": len(events),
            "verified": sum(event["state"] == "VERIFIED" for event in events),
            "excluded": sum(event["state"] == "EXCLUDED" for event in events),
            "integrity_failed": sum(event["state"] == "INTEGRITY_FAILED" for event in events),
            "event_ids": [event["event_id"] for event in events],
        },
        "deterministic_claims": investigation["claims"],
        "recovery_recommendations": investigation["recovery"],
        "response_eligibility": investigation["response_eligibility"],
        "response_audit": response_audit(investigation_id)["items"],
        "ai_status": investigation["ai_status"],
        "limitations": [
            (
                "Live reports are scoped to the selected authorised device and time window; they do not establish real-world attribution."
                if provenance == "live"
                else "This report summarizes a synthetic investigation snapshot and does not establish real-world attribution."
            ),
            "AI-generated material, if present, is advisory; deterministic claims and integrity checks are reported separately.",
            "Response actions are simulation-only and do not change operating-system, network or external account state.",
        ],
    }
    con = connect_response_db()
    con.execute(
        """INSERT INTO investigation_reports(report_id,investigation_id,created_at,report_json)
           VALUES(?,?,?,?)""",
        (report_id, investigation_id, report["generated_at"], json.dumps(report)),
    )
    con.commit()
    con.close()
    return report


def list_investigation_reports():
    init_response_db()
    con = connect_response_db()
    rows = con.execute(
        """SELECT report_id,investigation_id,created_at
           FROM investigation_reports ORDER BY created_at DESC"""
    ).fetchall()
    con.close()
    return {"items": [dict(row) for row in rows], "total": len(rows)}


def get_investigation_report(report_id):
    init_response_db()
    con = connect_response_db()
    row = con.execute(
        "SELECT report_json FROM investigation_reports WHERE report_id=?",
        (report_id,),
    ).fetchone()
    con.close()
    if not row:
        raise ResponseNotFound("Investigation report not found.")
    return json.loads(row["report_json"])
