import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import database
from app.investigation_schemas import InvestigatorOutput
from app.services import integrity, investigation_service
from app.services.evidence_recovery import recommend_sources
from app.services.evidence_survival_engine import evaluate_claims
from app.services.scenarios import generate_scenario_events
from app.services.evidence_vault import ingest
from app.main import app
from app.services.claim_validator import validate_agent_references


@pytest.fixture
def phase2_vault(tmp_path, monkeypatch):
    db_path = tmp_path / "phase2.db"
    checkpoint = tmp_path / "phase2-checkpoint.json"
    monkeypatch.setattr(database, "DB_PATH", db_path)
    monkeypatch.setattr(integrity, "CHECKPOINT_PATH", checkpoint)
    database.init_db(db_path)
    events = generate_scenario_events("B", "phase2-device")
    for event in events:
        ingest(event, db_path, checkpoint)
    return db_path, checkpoint, events


def test_scenario_b_claims_and_response_are_deterministic(phase2_vault):
    _, _, events = phase2_vault
    snapshot = [dict(event, state="VERIFIED") for event in events]
    claims = {item["claim_id"]: item for item in evaluate_claims(snapshot)}
    assert claims["suspicious_authentication_activity"]["status"] == "SUPPORTED"
    assert claims["sensitive_file_access"]["status"] == "SUPPORTED"
    assert claims["possible_unauthorised_data_transfer"]["status"] == "SUPPORTED"
    assert claims["possible_account_compromise"]["status"] == "SUPPORTED"
    assert "correlated observation" in claims["possible_account_compromise"]["source_independence_note"]


def test_and_or_requirements_and_missing_evidence_are_respected(phase2_vault):
    _, _, events = phase2_vault
    only_authorised_admin = {
        "event_id": "admin-1",
        "event_type": "authorized_administrative_activity",
        "state": "VERIFIED",
        "source_id": "independent-change-system",
        "source_sequence": 1,
        "timestamp": "2026-11-30T10:00:00Z",
        "device_id": "phase2-device",
        "username": "admin.user",
        "session_id": "admin-session",
        "metadata": {},
    }
    claims = {item["claim_id"]: item for item in evaluate_claims([only_authorised_admin])}
    assert claims["legitimate_administrative_or_vpn_activity"]["status"] == "SUPPORTED"
    assert claims["possible_unauthorised_data_transfer"]["status"] == "INSUFFICIENT"
    assert "unusual_outbound_data_transfer" in claims["possible_unauthorised_data_transfer"]["missing_evidence_types"]


def test_duplicate_and_integrity_failed_evidence_cannot_support_claim(phase2_vault):
    _, _, events = phase2_vault
    login = next(event for event in events if event["event_type"] == "unusual_login")
    failed_login = next(event for event in events if event["event_type"] == "failed_login")
    duplicate = dict(failed_login, event_id="copy-of-failed-login", duplicate_of=failed_login["event_id"])
    corrupted = dict(login, state="INTEGRITY_FAILED")
    evidence = [
        dict(event, state="VERIFIED")
        for event in events
        if event["event_type"] != "unusual_login"
    ] + [duplicate, corrupted]
    claims = {item["claim_id"]: item for item in evaluate_claims(evidence)}
    assert claims["suspicious_authentication_activity"]["status"] == "PARTIALLY_SUPPORTED"


def test_direct_matching_authorisation_refutes_unauthorised_transfer(phase2_vault):
    _, _, events = phase2_vault
    evidence = [dict(event, state="VERIFIED") for event in events]
    transfer = next(event for event in evidence if event["event_type"] == "unusual_outbound_data_transfer")
    transfer["metadata"]["approval_id"] = "approved-change-42"
    approval = dict(
        transfer,
        event_id="approval-record",
        event_type="authorized_administrative_activity",
        source_id="change-management",
        source_sequence=1,
        timestamp=transfer["timestamp"],
        metadata={"approval_id": "approved-change-42"},
    )
    claims = {item["claim_id"]: item for item in evaluate_claims(evidence + [approval])}
    assert claims["possible_unauthorised_data_transfer"]["status"] == "REFUTED"


def test_transfer_cannot_refute_itself_with_approved_metadata(phase2_vault):
    _, _, events = phase2_vault
    evidence = [dict(event, state="VERIFIED") for event in events]
    transfer = next(event for event in evidence if event["event_type"] == "unusual_outbound_data_transfer")
    transfer["metadata"]["authorization_status"] = "approved"
    claims = {item["claim_id"]: item for item in evaluate_claims(evidence)}
    assert claims["possible_unauthorised_data_transfer"]["status"] != "REFUTED"


def test_required_evidence_types_preserve_all_or_alternatives(phase2_vault):
    _, _, events = phase2_vault
    claims = {item["claim_id"]: item for item in evaluate_claims([dict(event, state="VERIFIED") for event in events])}
    required = claims["suspicious_authentication_activity"]["required_evidence_types"]
    assert "failed_login" in required
    assert "unusual_login" in required
    assert "impossible_travel_login" in required
    assert "f" not in required


def test_investigation_api_stress_test_isolated_and_revalidates(phase2_vault):
    db_path, checkpoint, events = phase2_vault
    client = TestClient(app)
    created = client.post(
        "/api/investigations",
        json={"scenario_id": "B", "device_id": "phase2-device", "include_ai": False},
    )
    assert created.status_code == 201
    investigation = created.json()
    assert investigation["ai_status"] == "not_requested"
    assert investigation["response_eligibility"]["eligibility_status"] == "ELIGIBLE_FOR_SIMULATION"
    graph_response = client.get(f"/api/investigations/{investigation['investigation_id']}/graph")
    assert graph_response.status_code == 200
    graph = graph_response.json()["graph"]
    node_ids = {node["id"] for node in graph["nodes"]}
    assert all(edge["source"] in node_ids and edge["target"] in node_ids for edge in graph["edges"])
    assert client.get(f"/api/investigations/{investigation['investigation_id']}/recovery").status_code == 200

    transfer_id = next(event["event_id"] for event in events if event["event_type"] == "unusual_outbound_data_transfer")
    stressed = client.post(
        f"/api/investigations/{investigation['investigation_id']}/stress-test",
        json={"action": "exclude", "evidence_id": transfer_id},
    )
    assert stressed.status_code == 200
    result = stressed.json()
    claims = {item["claim_id"]: item for item in result["after_claims"]}
    assert claims["possible_unauthorised_data_transfer"]["status"] == "PARTIALLY_SUPPORTED"
    assert claims["possible_account_compromise"]["status"] == "PARTIALLY_SUPPORTED"
    assert claims["suspicious_authentication_activity"]["status"] == "SUPPORTED"
    assert "suspicious_authentication_activity" in result["claims_unchanged"]
    assert result["claims_downgraded"]
    assert result["response_eligibility"]["eligibility_status"] == "BLOCKED_INSUFFICIENT_EVIDENCE"

    con = database.connect(db_path)
    count = con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
    con.close()
    assert count == len(events)
    assert integrity.verify(db_path, checkpoint)["status"] == "verified"

    alternative = client.post(
        f"/api/investigations/{investigation['investigation_id']}/stress-test/add-alternative",
        json={"evidence_id": transfer_id},
    )
    assert alternative.status_code == 200
    restored_claim = next(
        item for item in alternative.json()["after_claims"]
        if item["claim_id"] == "possible_unauthorised_data_transfer"
    )
    assert restored_claim["status"] == "SUPPORTED"

    reset = client.post(f"/api/investigations/{investigation['investigation_id']}/stress-test/reset")
    assert reset.status_code == 200
    restored = {item["claim_id"]: item for item in reset.json()["after_claims"]}
    assert restored["possible_unauthorised_data_transfer"]["status"] == "SUPPORTED"
    assert integrity.verify(db_path, checkpoint)["status"] == "verified"


def test_simulated_contradiction_is_labelled_and_does_not_change_vault(phase2_vault):
    db_path, checkpoint, events = phase2_vault
    client = TestClient(app)
    investigation = client.post(
        "/api/investigations",
        json={"scenario_id": "B", "device_id": "phase2-device", "include_ai": False},
    ).json()
    result = client.post(
        f"/api/investigations/{investigation['investigation_id']}/stress-test",
        json={"action": "add_contradiction", "claim_id": "possible_unauthorised_data_transfer"},
    )
    assert result.status_code == 200
    claim = next(item for item in result.json()["after_claims"] if item["claim_id"] == "possible_unauthorised_data_transfer")
    assert claim["status"] == "CONTESTED"
    assert result.json()["stress_state"]["simulated_contradictions"][0]["simulated"] is True
    assert integrity.verify(db_path, checkpoint)["status"] == "verified"


def test_invalid_agent_evidence_references_are_rejected():
    validation = validate_agent_references(
        {"supporting_evidence_ids": ["real-id", "fabricated-id"]},
        ["real-id"],
    )
    assert validation["valid"] is False
    assert validation["invalid_evidence_ids"] == ["fabricated-id"]


def test_agent_timestamps_and_entities_must_match_cited_evidence():
    evidence = [{
        "event_id": "real-id",
        "timestamp": "2026-11-30T10:00:00+00:00",
        "username": "real-user",
        "device_id": "real-device",
        "session_id": "real-session",
        "source_id": "real-source",
    }]
    validation = validate_agent_references({
        "timeline": [{"event_id": "real-id", "timestamp": "2026-11-30T11:00:00+00:00"}],
        "affected_entities": [{
            "entity_type": "user",
            "entity_id": "fabricated-user",
            "evidence_ids": ["real-id"],
        }],
    }, evidence)
    assert validation["valid"] is False
    assert validation["invalid_timeline_entries"] == ["real-id"]
    assert validation["invalid_entities"] == ["fabricated-user"]


def test_investigator_schema_rejects_unknown_hypothesis_type():
    with pytest.raises(ValidationError):
        InvestigatorOutput.model_validate({
            "investigation_id": "investigation-1",
            "summary": "Example",
            "hypotheses": [{
                "hypothesis_id": "h-1",
                "hypothesis_type": "invented_category",
                "title": "Unsupported",
                "description": "Not accepted",
                "preliminary_assessment": "Possible",
            }],
        })


def test_recovery_sources_are_recommendations_not_recovered_data():
    claims = [{
        "claim_id": "possible_unauthorised_data_transfer",
        "status": "INSUFFICIENT",
        "missing_evidence_types": ["unusual_outbound_data_transfer"],
    }]
    result = recommend_sources(claims)
    assert result[0]["source_type"] == "firewall_or_gateway_logs"
    assert result[0]["currently_available"] is False
    assert "not been accessed" in result[0]["independence_note"]


def test_ai_input_projection_omits_ground_truth_and_vault_hash_fields(phase2_vault):
    from app.services.investigation_service import _ai_evidence

    _, _, events = phase2_vault
    projected = _ai_evidence([dict(event, state="VERIFIED") for event in events])
    assert projected
    assert all("scenario_id" not in item and "event_hash" not in item for item in projected)
    assert all("previous_record_hash" not in item and "ground_truth" not in item for item in projected)


def test_non_synthetic_evidence_is_not_sent_to_gemini_by_default(phase2_vault, monkeypatch):
    db_path, checkpoint, _ = phase2_vault
    from app.services import investigation_service

    external = generate_scenario_events("B", "phase2-device")[0]
    external.update(event_id="real-record-for-privacy-test", synthetic=False)
    ingest(external, db_path, checkpoint)
    monkeypatch.setattr(investigation_service, "GEMINI_ALLOW_NON_SYNTHETIC", False)
    monkeypatch.setattr(investigation_service, "gemini_status", lambda: {"available": True, "model": "mock-model"})
    monkeypatch.setattr(
        investigation_service,
        "investigate",
        lambda *_: pytest.fail("Non-synthetic evidence must not be sent to Gemini by default"),
    )
    result = investigation_service.create_investigation("B", "phase2-device", include_ai=True)
    assert result["ai_status"] == "blocked_non_synthetic_evidence"


def test_gemini_failure_keeps_deterministic_investigation_available(phase2_vault, monkeypatch):
    from app.agents.gemini_client import GeminiServiceError
    from app.services import investigation_service

    monkeypatch.setattr(investigation_service, "gemini_status", lambda: {"available": True, "model": "mock-model"})
    monkeypatch.setattr(
        investigation_service,
        "investigate",
        lambda *_: (_ for _ in ()).throw(GeminiServiceError("mock unavailable")),
    )
    result = investigation_service.create_investigation("B", "phase2-device", include_ai=True)
    assert result["ai_status"] == "unavailable"
    assert result["investigator"] is None
    assert next(item for item in result["claims"] if item["claim_id"] == "possible_account_compromise")["status"] == "SUPPORTED"
    assert "mock unavailable" in result["ai_errors"][0]


def test_changed_vault_marks_snapshot_stale_and_revalidation_refreshes_it(phase2_vault):
    db_path, checkpoint, _ = phase2_vault
    investigation = investigation_service.create_investigation("B", "phase2-device", include_ai=False)
    extra_events = generate_scenario_events("B", "phase2-device")
    for event in extra_events:
        ingest(event, db_path, checkpoint)
    stale = investigation_service.get_investigation(investigation["investigation_id"])
    assert stale["stale"] is True
    result = investigation_service.revalidate_investigation(investigation["investigation_id"])
    refreshed = investigation_service.get_investigation(investigation["investigation_id"])
    assert result["stale"] is False
    assert refreshed["stale"] is False
    assert len(refreshed["evidence_snapshot"]["events"]) == 10


def test_ai_status_endpoint_does_not_expose_credentials():
    response = TestClient(app).get("/api/ai/status")
    assert response.status_code == 200
    from app.config import GEMINI_API_KEY, HMAC_SECRET, INGESTION_TOKEN
    content = json.dumps(response.json())
    for secret in (GEMINI_API_KEY, HMAC_SECRET.decode() if HMAC_SECRET else None, INGESTION_TOKEN):
        if secret:
            assert secret not in content


def test_gemini_structured_client_validates_schema_and_reports_tokens(monkeypatch):
    from google import genai
    from app.agents import gemini_client
    from app.investigation_schemas import InvestigatorOutput

    response_json = json.dumps({
        "investigation_id": "investigation-1",
        "summary": "Only supplied evidence was considered.",
        "observations": [],
        "hypotheses": [],
        "affected_entities": [],
        "timeline": [],
        "supporting_evidence_ids": [],
        "contradictory_evidence_ids": [],
        "missing_evidence": [],
        "recommended_investigation_steps": [],
        "limitations": [],
    })
    fake_response = SimpleNamespace(
        output_text=response_json,
        usage=SimpleNamespace(total_input_tokens=12, total_output_tokens=18, total_tokens=30),
    )
    captured = {}
    def create_interaction(**kwargs):
        captured.update(kwargs)
        return fake_response
    fake_interactions = SimpleNamespace(create=create_interaction)
    monkeypatch.setattr(gemini_client, "GEMINI_API_KEY", "test-only-key")
    monkeypatch.setattr(gemini_client, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(genai, "Client", lambda **_: SimpleNamespace(interactions=fake_interactions))
    result = gemini_client.generate_structured("system instruction", {"evidence_records": []}, InvestigatorOutput)
    assert result.output.investigation_id == "investigation-1"
    assert result.token_usage == {"prompt_tokens": 12, "output_tokens": 18, "total_tokens": 30}
    assert captured["response_format"]["additionalProperties"] is False
    assert "maxLength" not in json.dumps(captured["response_format"])
    assert '"default"' not in json.dumps(captured["response_format"])
    assert captured["store"] is False
    assert captured["response_mime_type"] == "application/json"


def test_gemini_client_retries_transient_failures_and_surfaces_final_error(monkeypatch):
    from google import genai
    from app.agents import gemini_client
    from app.investigation_schemas import InvestigatorOutput

    calls = {"count": 0}
    def fail(**_):
        calls["count"] += 1
        raise TimeoutError("mock timeout")
    monkeypatch.setattr(gemini_client, "GEMINI_API_KEY", "test-only-key")
    monkeypatch.setattr(gemini_client, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(gemini_client.time, "sleep", lambda _: None)
    monkeypatch.setattr(genai, "Client", lambda **_: SimpleNamespace(interactions=SimpleNamespace(create=fail)))
    with pytest.raises(gemini_client.GeminiServiceError, match="backend network access"):
        gemini_client.generate_structured("system", {"evidence_records": []}, InvestigatorOutput)
    assert calls["count"] == 3


def test_gemini_client_does_not_retry_daily_rate_limit(monkeypatch):
    from google import genai
    from app.agents import gemini_client
    from app.investigation_schemas import InvestigatorOutput

    calls = {"count": 0}
    class RateLimitedRequest(Exception):
        code = 429

    def reject(**_):
        calls["count"] += 1
        raise RateLimitedRequest("provider details are not surfaced")

    monkeypatch.setattr(gemini_client, "GEMINI_API_KEY", "test-only-key")
    monkeypatch.setattr(gemini_client, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(genai, "Client", lambda **_: SimpleNamespace(interactions=SimpleNamespace(create=reject)))

    with pytest.raises(gemini_client.GeminiServiceError, match="quota or rate limit"):
        gemini_client.generate_structured("system", {"evidence_records": []}, InvestigatorOutput)

    assert calls["count"] == 1


def test_gemini_client_explains_rejected_credentials_without_exposing_provider_payload(monkeypatch):
    from google import genai
    from app.agents import gemini_client
    from app.investigation_schemas import InvestigatorOutput

    class RejectedRequest(Exception):
        code = 403

    def reject(**_):
        raise RejectedRequest("provider payload must not be surfaced")

    monkeypatch.setattr(gemini_client, "GEMINI_API_KEY", "test-only-key")
    monkeypatch.setattr(gemini_client, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(genai, "Client", lambda **_: SimpleNamespace(interactions=SimpleNamespace(create=reject)))

    with pytest.raises(gemini_client.GeminiServiceError, match="HTTP 403") as error:
        gemini_client.generate_structured("system", {"evidence_records": []}, InvestigatorOutput)

    assert "test-only-key" not in str(error.value)
    assert "provider payload" not in str(error.value)


def test_gemini_client_rejects_malformed_structured_output_without_retry(monkeypatch):
    from google import genai
    from app.agents import gemini_client
    from app.investigation_schemas import InvestigatorOutput

    calls = {"count": 0}
    def malformed(**_):
        calls["count"] += 1
        return SimpleNamespace(output_text="{}", usage=None)
    monkeypatch.setattr(gemini_client, "GEMINI_API_KEY", "test-only-key")
    monkeypatch.setattr(gemini_client, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(genai, "Client", lambda **_: SimpleNamespace(interactions=SimpleNamespace(create=malformed)))
    with pytest.raises(gemini_client.GeminiServiceError, match="did not match"):
        gemini_client.generate_structured("system", {"evidence_records": []}, InvestigatorOutput)
    assert calls["count"] == 1


def test_live_sandbox_integrity_failure_only_marks_matching_investigation_record(phase2_vault, monkeypatch):
    db_path, checkpoint, events = phase2_vault
    from app import main
    from app.schemas import DemoTamperRequest
    from app.services.sqlite_backup import backup_database

    sandbox_path = db_path.parent / "sandbox-evidence.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(main, "CHECKPOINT_PATH", checkpoint)
    monkeypatch.setattr(main, "sandbox_db", sandbox_path)
    monkeypatch.setattr(main, "backup_database", lambda destination: backup_database(destination, db_path))
    monkeypatch.setattr(investigation_service, "DB_PATH", db_path)
    monkeypatch.setattr(investigation_service, "CHECKPOINT_PATH", checkpoint)

    investigation = investigation_service.create_investigation("B", "phase2-device", include_ai=False)
    target_id = next(item["event_id"] for item in events if item["event_type"] == "unusual_outbound_data_transfer")
    tamper = main.demo_tamper(DemoTamperRequest(event_id=target_id))
    assert tamper["event_id"] == target_id
    result = investigation_service.stress_test(
        investigation["investigation_id"], "apply_sandbox_integrity",
    )
    assert target_id in result["affected_evidence_ids"]
    transfer_claim = next(
        item for item in result["after_claims"]
        if item["claim_id"] == "possible_unauthorised_data_transfer"
    )
    assert transfer_claim["status"] == "PARTIALLY_SUPPORTED"
    assert integrity.verify(db_path, checkpoint)["status"] == "verified"


def test_targeted_sandbox_tamper_refreshes_stale_copy_without_changing_original(phase2_vault, monkeypatch):
    db_path, checkpoint, events = phase2_vault
    from app import main
    from app.schemas import DemoTamperRequest
    from app.services.sqlite_backup import backup_database

    sandbox_path = db_path.parent / "sandbox-evidence.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(main, "CHECKPOINT_PATH", checkpoint)
    monkeypatch.setattr(main, "sandbox_db", sandbox_path)
    monkeypatch.setattr(main, "backup_database", lambda destination: backup_database(destination, db_path))
    backup_database(sandbox_path, db_path)

    new_event = generate_scenario_events("B", "phase2-device")[0]
    ingest(new_event, db_path, checkpoint)
    result = main.demo_tamper(DemoTamperRequest(event_id=new_event["event_id"]))

    assert result["event_id"] == new_event["event_id"]
    assert result["sandbox_refreshed"] is True
    sandbox_result = integrity.verify(sandbox_path, checkpoint)
    assert any(item.get("event_id") == new_event["event_id"] for item in sandbox_result["violations"])
    original_result = integrity.verify(db_path, checkpoint)
    assert original_result["status"] == "verified"
    assert original_result["record_count"] == len(events) + 1


def test_gemini_only_comparison_is_pending_when_ai_is_unavailable(phase2_vault, monkeypatch):
    from app.services import evaluation_service

    monkeypatch.setattr(
        evaluation_service,
        "gemini_status",
        lambda: {"available": False, "reason": "Gemini credentials are not configured."},
    )
    monkeypatch.setattr(
        evaluation_service,
        "investigate",
        lambda *_: pytest.fail("Unavailable Gemini must not fabricate a baseline result"),
    )
    result = evaluation_service.evaluate_baseline("B", "phase2-device")
    assert result["baseline_status"] == "pending_live_gemini"
    assert result["baseline_metrics"] is None
    assert result["engine_metrics"]["true_positive"] == 4


def test_gemini_only_comparison_uses_verified_synthetic_records(phase2_vault, monkeypatch):
    from app.services import evaluation_service
    from app.agents.gemini_client import StructuredGeneration
    from app.investigation_schemas import InvestigatorOutput

    captured = {}
    expected_events = phase2_vault[2]
    output = InvestigatorOutput(
        investigation_id="set-in-call",
        summary="Synthetic evidence indicates a possible compromise.",
        hypotheses=[{
            "hypothesis_id": "h-compromise",
            "hypothesis_type": "possible_account_compromise",
            "title": "Possible account compromise",
            "description": "Correlated suspicious events require review.",
            "supporting_evidence_ids": [event["event_id"] for event in expected_events],
            "preliminary_assessment": "Possible",
        }],
    )
    monkeypatch.setattr(
        evaluation_service,
        "gemini_status",
        lambda: {"available": True, "model": "mock-model"},
    )
    def fake_investigate(evaluation_id, records):
        captured["evaluation_id"] = evaluation_id
        captured["records"] = records
        return StructuredGeneration(output=output.model_copy(update={"investigation_id": evaluation_id}), token_usage=None)
    monkeypatch.setattr(evaluation_service, "investigate", fake_investigate)
    result = evaluation_service.evaluate_baseline("B", "phase2-device")
    assert result["baseline_status"] == "completed"
    assert result["baseline_metrics"]["true_positive"] == 1
    assert result["unsupported_evidence_references"] == []
    assert captured["records"]
    assert all(record["synthetic"] for record in captured["records"])
    assert all("scenario_id" not in record and "ground_truth" not in record for record in captured["records"])
