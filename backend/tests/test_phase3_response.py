import pytest
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import database
from app.routes.responses import router as response_router
from app.routes.auth import active_overseer
from app.services import integrity, investigation_service, response_service, response_store
from app.services.scenarios import generate_scenario_events
from app.services.evidence_vault import ingest


@pytest.fixture
def response_case(tmp_path, monkeypatch):
    db_path = tmp_path / "evidence.db"
    checkpoint = tmp_path / "checkpoint.json"
    monkeypatch.setattr(database, "DB_PATH", db_path)
    monkeypatch.setattr(integrity, "CHECKPOINT_PATH", checkpoint)
    monkeypatch.setattr(response_service, "DB_PATH", db_path)
    monkeypatch.setattr(response_store, "RESPONSE_DB_PATH", tmp_path / "response-simulation.db")
    database.init_db(db_path)

    events = generate_scenario_events("B", "response-test-device")
    for event in events:
        ingest(event, db_path, checkpoint)
    investigation = investigation_service.create_investigation(
        "B", "response-test-device", include_ai=False,
    )
    response_store.sync_synthetic_sessions(events)
    session_id = events[0]["session_id"]
    return db_path, checkpoint, events, investigation, session_id


def test_response_preview_is_read_only_and_policy_requires_human_approval(response_case):
    _, _, _, investigation, session_id = response_case
    before = response_service.organisation_state()
    before_audit = response_service.response_audit()["total"]

    preview = response_service.preview_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )
    assert preview["decision"] == "HUMAN_APPROVAL_REQUIRED"
    assert preview["execution_supported"] is True
    assert preview["organisation_state_changed"] is False
    assert preview["operational_impact"]["affected_sessions"] == [session_id]

    after = response_service.organisation_state()
    assert after == before
    assert response_service.response_audit()["total"] == before_audit

    evaluation = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )
    assert evaluation["decision"] == "HUMAN_APPROVAL_REQUIRED"
    assert evaluation["approval_status"] == "required"


def test_simulated_revocation_changes_only_the_evidence_backed_session(response_case):
    _, _, _, investigation, session_id = response_case
    evaluation = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )

    result = response_service.execute_response(evaluation["response_id"], human_approved=True)

    assert result["decision"] == "APPROVED_FOR_SIMULATION"
    assert result["execution_result"]["executed"] is True
    assert result["resulting_state"]["session"]["status"] == "REVOKED_SIMULATION"
    state = response_service.organisation_state()
    sessions = {entity["session_id"]: entity for entity in state["entities"] if entity["entity_type"] == "session"}
    assert sessions[session_id]["status"] == "REVOKED_SIMULATION"
    assert sessions["session-employee-baseline"]["status"] == "ACTIVE"
    assert sessions["session-administrator-baseline"]["status"] == "ACTIVE"
    audit = response_service.response_audit(investigation["investigation_id"])
    assert audit["total"] == 1
    assert [event["event_type"] for event in audit["items"][0]["events"]] == [
        "PROPOSED", "APPROVED", "EXECUTED",
    ]

    with pytest.raises(response_service.ResponseConflict, match="already been executed"):
        response_service.execute_response(evaluation["response_id"], human_approved=True)


def test_concurrent_execution_is_serialised_and_executes_once(response_case):
    _, _, _, investigation, session_id = response_case
    response_store.init_response_db()
    evaluation = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )
    outcomes = []

    def attempt():
        try:
            outcomes.append(("executed", response_service.execute_response(
                evaluation["response_id"], human_approved=True,
            )))
        except response_service.ResponseConflict as exc:
            outcomes.append(("conflict", str(exc)))

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: attempt(), range(2)))

    assert len([item for item in outcomes if item[0] == "executed"]) == 1
    assert len([item for item in outcomes if item[0] == "conflict"]) == 1
    audit = response_service.response_audit(investigation["investigation_id"])
    assert audit["total"] == 1
    assert [event["event_type"] for event in audit["items"][0]["events"]].count("EXECUTED") == 1


def test_simulated_action_requires_explicit_human_approval(response_case):
    _, _, _, investigation, session_id = response_case
    evaluation = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )

    result = response_service.execute_response(evaluation["response_id"], human_approved=False)

    assert result["approval_status"] == "not_approved"
    assert result["execution_result"]["executed"] is False
    assert response_service.get_entity(f"session:{session_id}")["status"] == "ACTIVE"


def test_missing_and_contradictory_evidence_block_session_revocation(response_case):
    _, _, events, investigation, session_id = response_case
    outbound = next(event["event_id"] for event in events if event["event_type"] == "unusual_outbound_data_transfer")
    investigation_service.stress_test(investigation["investigation_id"], "exclude", evidence_id=outbound)
    refreshed = investigation_service.get_investigation(investigation["investigation_id"])
    blocked = response_service.evaluate_response(
        investigation["investigation_id"], refreshed["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )
    assert blocked["decision"] == "BLOCKED_INSUFFICIENT_EVIDENCE"
    assert blocked["approval_status"] == "blocked"

    investigation_service.stress_test(investigation["investigation_id"], "restore")
    investigation_service.stress_test(
        investigation["investigation_id"], "add_contradiction",
        claim_id="possible_unauthorised_data_transfer",
    )
    refreshed = investigation_service.get_investigation(investigation["investigation_id"])
    contradicted = response_service.evaluate_response(
        investigation["investigation_id"], refreshed["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )
    assert contradicted["decision"] == "BLOCKED_CONTRADICTION"


def test_current_integrity_failure_blocks_a_response(response_case, monkeypatch):
    _, _, _, investigation, session_id = response_case
    monkeypatch.setattr(response_service, "verify", lambda: {"status": "integrity_failed"})

    blocked = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )

    assert blocked["decision"] == "BLOCKED_INTEGRITY_FAILURE"
    assert blocked["approval_status"] == "blocked"


def test_execution_rechecks_integrity_after_evaluation(response_case, monkeypatch):
    _, _, _, investigation, session_id = response_case
    evaluation = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )
    monkeypatch.setattr(response_service, "verify", lambda: {"status": "integrity_failed"})

    result = response_service.execute_response(evaluation["response_id"], human_approved=True)

    assert result["decision"] == "BLOCKED_INTEGRITY_FAILURE"
    assert result["execution_result"]["executed"] is False
    assert response_service.get_entity(f"session:{session_id}")["status"] == "ACTIVE"


def test_inactive_virtual_session_is_not_eligible(response_case):
    _, _, _, investigation, session_id = response_case
    con = response_store.connect_response_db()
    con.execute("UPDATE organisation_entities SET status='CLOSED_SIMULATION' WHERE entity_id=?", (f"session:{session_id}",))
    con.commit()
    con.close()

    result = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )

    assert result["decision"] == "BLOCKED_TARGET_NOT_ACTIVE"


def test_stale_or_wrong_target_response_is_blocked(response_case):
    db_path, checkpoint, _, investigation, session_id = response_case
    stale_event = generate_scenario_events("B", "response-test-device")[0]
    ingest(stale_event, db_path, checkpoint)
    stale = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )
    assert stale["decision"] == "BLOCKED_STALE_INVESTIGATION"

    current = investigation_service.revalidate_investigation(investigation["investigation_id"])
    invalid_target = response_service.evaluate_response(
        investigation["investigation_id"], current["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", "session-employee-baseline",
    )
    assert invalid_target["decision"] == "INVALID_ACTION"


def test_organisation_reset_preserves_evidence_and_response_history(response_case):
    db_path, _, events, investigation, session_id = response_case
    evaluation = response_service.evaluate_response(
        investigation["investigation_id"], investigation["evidence_version"],
        "REVOKE_SUSPICIOUS_SESSION", session_id,
    )
    response_service.execute_response(evaluation["response_id"], human_approved=True)
    before_count = len(events)

    reset = response_service.reset_organisation()

    assert reset["status"] == "reset"
    audit = response_service.response_audit(investigation["investigation_id"])
    assert audit["total"] == 1
    assert "EXECUTED" in [event["event_type"] for event in audit["items"][0]["events"]]
    assert response_service.get_entity(f"session:{session_id}") is None
    import sqlite3
    con = sqlite3.connect(db_path)
    assert con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == before_count
    con.close()


def test_simulation_sync_rejects_non_synthetic_evidence(response_case, monkeypatch):
    _, _, events, investigation, _ = response_case
    investigation["evidence_snapshot"]["events"][0]["synthetic"] = False
    monkeypatch.setattr(investigation_service, "get_investigation", lambda _: investigation)
    with pytest.raises(response_service.ResponseConflict, match="synthetic evidence only"):
        response_service.sync_organisation(
            investigation["investigation_id"], investigation["evidence_version"],
        )


def test_report_captures_snapshot_and_response_audit(response_case):
    _, _, _, investigation, _ = response_case
    report = response_service.generate_investigation_report(investigation["investigation_id"])

    assert report["evidence_summary"]["total"] == len(investigation["evidence_snapshot"]["events"])
    assert report["evidence_integrity"] == "verified"
    assert report["response_audit"] == []
    assert response_service.get_investigation_report(report["report_id"]) == report
    assert response_service.list_investigation_reports()["total"] == 1


def test_report_api_persists_and_retrieves_report(response_case):
    _, _, _, investigation, _ = response_case
    app = FastAPI()
    app.include_router(response_router)
    app.dependency_overrides[active_overseer] = lambda: None
    client = TestClient(app)

    try:
        created = client.post("/api/reports", json={"investigation_id": investigation["investigation_id"]})

        assert created.status_code == 200
        report = created.json()
        assert client.get(f"/api/reports/{report['report_id']}").json() == report
        assert client.get("/api/reports").json()["total"] == 1
    finally:
        app.dependency_overrides.clear()


def test_evaluate_rejects_unknown_response_action(response_case):
    _, _, _, investigation, session_id = response_case
    with pytest.raises(response_service.ResponseConflict, match="allowlist"):
        response_service.evaluate_response(
            investigation["investigation_id"], investigation["evidence_version"],
            "RUN_SYSTEM_COMMAND", session_id,
        )
