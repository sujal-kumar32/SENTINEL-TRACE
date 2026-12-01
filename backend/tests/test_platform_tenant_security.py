import hashlib
import json
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.services import platform_store
import app.tenant_context as tenant_context


@pytest.fixture
def tenant_harness(tmp_path, monkeypatch):
    platform_path = tmp_path / "platform.db"
    monkeypatch.setattr(platform_store, "PLATFORM_DB_PATH", platform_path)
    monkeypatch.setattr(tenant_context, "TENANT_DATA_ROOT", tmp_path / "tenants")
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    app.dependency_overrides.clear()
    platform_store.init_platform_db(platform_path)
    yield platform_path
    app.dependency_overrides.clear()


def new_client():
    return TestClient(app)


def create_overseer(client, email, organisation_name):
    response = client.post(
        "/api/auth/register-overseer",
        json={
            "full_name": "Test Overseer",
            "email": email,
            "password": "a-long-test-password-123",
            "confirm_password": "a-long-test-password-123",
            "organisation_name": organisation_name,
            "organisation_type": "business",
        },
    )
    assert response.status_code == 201, response.text
    client.headers.update({"X-CSRF-Token": response.json()["csrf_token"]})
    return response.json()


def create_client_member(owner, email):
    invitation = owner.post(
        "/api/organisations/invitations",
        json={"email": email},
    )
    assert invitation.status_code == 201, invitation.text
    client = new_client()
    response = client.post(
        "/api/auth/register-client",
        json={
            "full_name": "Test Client",
            "email": email,
            "password": "another-long-test-password",
            "confirm_password": "another-long-test-password",
            "invitation_token": invitation.json()["invitation_token"],
        },
    )
    assert response.status_code == 201, response.text
    client.headers.update({"X-CSRF-Token": response.json()["csrf_token"]})
    return client


def event_payload(device_id, synthetic=False):
    return {
        "event_id": str(uuid.uuid4()),
        "scenario_id": "A",
        "device_id": device_id,
        "source_id": f"sensor-{uuid.uuid4()}",
        "source_type": "windows_endpoint",
        "source_sequence": 1,
        "timestamp": "2026-11-30T10:00:00Z",
        "event_type": "successful_login",
        "severity": "low",
        "username": "sample-user",
        "session_id": "sample-session",
        "source_ip": "192.0.2.10",
        "description": "Test event",
        "metadata": {"test": True},
        "synthetic": synthetic,
    }


def test_unauthenticated_cyber_endpoints_and_ingestion_are_rejected(tenant_harness):
    client = new_client()
    requests = [
        ("GET", "/api/events"),
        ("GET", "/api/devices"),
        ("GET", "/api/investigations"),
        ("GET", "/api/reports"),
        ("GET", "/api/organisation/state"),
        ("GET", "/api/scenarios"),
        ("POST", "/api/integrity/verify"),
        ("POST", "/api/simulation/start"),
        ("POST", "/api/simulation/reset"),
        ("POST", "/api/demo/tamper"),
        ("POST", "/api/sandbox/tamper"),
        ("POST", "/api/sandbox/verify"),
        ("POST", "/api/responses/execute"),
        ("POST", "/api/reports"),
    ]
    for method, path in requests:
        response = client.request(method, path, json={})
        assert response.status_code == 401, (method, path, response.status_code, response.text)

    event = client.post("/api/events", json=event_payload("device-unauthenticated"))
    assert event.status_code == 401
    assert client.get("/api/health").json().keys() == {"status", "timestamp"}


def test_client_cannot_issue_credentials_or_reset_demo_or_response_state(tenant_harness):
    owner = new_client()
    create_overseer(owner, "owner@example.com", "Owner Org")
    member = create_client_member(owner, "member@example.com")

    assert member.post(
        "/api/organisations/invitations",
        json={"email": "other@example.com"},
    ).status_code == 403
    assert member.post(
        "/api/organisations/device-credentials",
        json={"device_id": "client-device"},
    ).status_code == 403
    assert member.post("/api/organisation/reset").status_code == 403
    assert member.post("/api/simulation/start", json={"scenario_id": "A"}).status_code == 403
    assert member.post("/api/simulation/reset").status_code == 403
    assert member.post(
        "/api/responses/execute",
        json={"response_id": "not-owned", "human_approved": True},
    ).status_code == 403
    assert member.get("/api/demo/events").status_code == 403
    assert member.post("/api/sandbox/tamper").status_code == 403
    assert member.post("/api/integrity/verify").status_code == 403


def test_demo_api_is_disabled_in_production(tenant_harness, monkeypatch):
    owner = new_client()
    create_overseer(owner, "owner@example.com", "Owner Org")
    monkeypatch.setattr(config, "APP_ENV", "production")
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)

    assert owner.get("/api/demo/events").status_code == 404
    assert owner.post("/api/simulation/start", json={"scenario_id": "A"}).status_code == 404


def test_device_credentials_are_org_bound_hashed_and_session_secrets_stay_private(tenant_harness):
    owner_a = new_client()
    owner_b = new_client()
    create_overseer(owner_a, "owner-a@example.com", "Org A")
    create_overseer(owner_b, "owner-b@example.com", "Org B")

    issued = owner_a.post(
        "/api/organisations/device-credentials",
        json={"device_id": "device-a"},
    )
    assert issued.status_code == 201
    credential = issued.json()["device_credential"]
    assert issued.headers["cache-control"] == "no-store"
    assert "session_token" not in issued.json()
    assert credential not in owner_a.get("/api/auth/me").text

    con = sqlite3.connect(tenant_harness)
    stored_hash = con.execute(
        "SELECT token_hash FROM device_credentials WHERE device_id='device-a'"
    ).fetchone()[0]
    con.close()
    assert stored_hash == hashlib.sha256(credential.encode()).hexdigest()
    assert stored_hash != credential

    accepted = owner_a.post(
        "/api/events",
        json=event_payload("device-a"),
        headers={"X-Device-Credential": credential},
    )
    assert accepted.status_code == 201, accepted.text
    assert owner_a.get("/api/events").json()["total"] == 1
    assert owner_b.get("/api/events").json()["total"] == 0

    mismatched_device = owner_a.post(
        "/api/events",
        json=event_payload("device-b"),
        headers={"X-Device-Credential": credential},
    )
    assert mismatched_device.status_code == 403
    invalid_credentials = owner_b.post(
        "/api/events",
        json=event_payload("device-a"),
        headers={"X-Device-Credential": "invalid-device-credential"},
    )
    assert invalid_credentials.status_code == 401
    synthetic = owner_a.post(
        "/api/events",
        json=event_payload("device-a", synthetic=True),
        headers={"X-Device-Credential": credential},
    )
    assert synthetic.status_code == 403


def test_devices_evidence_investigations_and_reports_are_tenant_scoped(tenant_harness):
    owner_a = new_client()
    owner_b = new_client()
    create_overseer(owner_a, "owner-a@example.com", "Org A")
    create_overseer(owner_b, "owner-b@example.com", "Org B")
    device = owner_a.post(
        "/api/organisations/device-credentials",
        json={"device_id": "device-a"},
    ).json()["device_credential"]
    ingested = owner_a.post(
        "/api/events",
        json=event_payload("device-a"),
        headers={"X-Device-Credential": device},
    ).json()

    assert owner_a.get("/api/devices").json()["total"] == 1
    assert owner_b.get("/api/devices").json()["total"] == 0
    assert owner_a.get(f"/api/events/{ingested['event_id']}").status_code == 200
    assert owner_b.get(f"/api/events/{ingested['event_id']}").status_code == 404
    assert owner_b.get("/api/devices/device-a").status_code == 404

    investigation = owner_a.post(
        "/api/investigations",
        json={"scenario_id": "A", "device_id": "device-a", "include_ai": False},
    )
    assert investigation.status_code == 201, investigation.text
    investigation_id = investigation.json()["investigation_id"]
    assert owner_b.get(f"/api/investigations/{investigation_id}").status_code == 404
    assert owner_b.post(
        "/api/reports",
        json={"investigation_id": investigation_id},
    ).status_code == 404

    report = owner_a.post(
        "/api/reports",
        json={"investigation_id": investigation_id},
    )
    assert report.status_code == 200, report.text
    assert owner_a.get(f"/api/reports/{report.json()['report_id']}").status_code == 200
    assert owner_b.get(f"/api/reports/{report.json()['report_id']}").status_code == 404

    assert owner_a.get("/api/integrity/status").json()["status"] == "verified"
    assert owner_b.get("/api/integrity/status").json()["status"] == "verified"


def test_organisation_checkpoints_verify_independently(tenant_harness):
    owner_a = new_client()
    owner_b = new_client()
    identity_a = create_overseer(owner_a, "owner-a@example.com", "Org A")
    identity_b = create_overseer(owner_b, "owner-b@example.com", "Org B")

    for owner, device_id in ((owner_a, "device-a"), (owner_b, "device-b")):
        credential = owner.post(
            "/api/organisations/device-credentials",
            json={"device_id": device_id},
        ).json()["device_credential"]
        ingested = owner.post(
            "/api/events",
            json=event_payload(device_id),
            headers={"X-Device-Credential": credential},
        )
        assert ingested.status_code == 201, ingested.text

    from app.tenant_context import tenant_paths

    checkpoint_a = json.loads(
        tenant_paths(identity_a["organisation"]["organisation_id"], "live").checkpoint.read_text()
    )
    checkpoint_b = json.loads(
        tenant_paths(identity_b["organisation"]["organisation_id"], "live").checkpoint.read_text()
    )
    assert checkpoint_a["hmac"] != checkpoint_b["hmac"]
    assert owner_a.get("/api/integrity/status").json()["status"] == "verified"
    assert owner_b.get("/api/integrity/status").json()["status"] == "verified"


def test_demo_sandbox_and_reset_are_isolated_and_never_delete_evidence(tenant_harness):
    owner_a = new_client()
    owner_b = new_client()
    create_overseer(owner_a, "owner-a@example.com", "Org A")
    create_overseer(owner_b, "owner-b@example.com", "Org B")

    started = owner_a.post(
        "/api/simulation/start",
        json={"scenario_id": "B", "device_id": "demo-device-a"},
    )
    assert started.status_code == 200, started.text
    initial_count = owner_a.get("/api/demo/events").json()["total"]
    assert initial_count == 5
    assert owner_a.get("/api/events").json()["total"] == 0
    assert owner_b.get("/api/demo/events").json()["total"] == 0

    sandbox_tamper = owner_a.post("/api/demo/tamper")
    assert sandbox_tamper.status_code == 200
    assert owner_a.post("/api/demo/verify").json()["status"] == "integrity_failed"
    assert owner_a.post("/api/simulation/reset").json()["evidence_preserved"] is True
    assert owner_a.get("/api/demo/events").json()["total"] == initial_count
    assert owner_b.post("/api/demo/verify").json()["status"] == "unverified"
    assert owner_b.get("/api/demo/events").json()["total"] == 0


def test_live_sandbox_and_response_ids_are_tenant_scoped(tenant_harness):
    owner_a = new_client()
    owner_b = new_client()
    create_overseer(owner_a, "owner-a@example.com", "Org A")
    create_overseer(owner_b, "owner-b@example.com", "Org B")
    credential = owner_a.post(
        "/api/organisations/device-credentials",
        json={"device_id": "live-device-a"},
    ).json()["device_credential"]
    ingested = owner_a.post(
        "/api/events",
        json=event_payload("live-device-a"),
        headers={"X-Device-Credential": credential},
    )
    assert ingested.status_code == 201, ingested.text

    tampered = owner_a.post("/api/sandbox/tamper")
    assert tampered.status_code == 200
    assert owner_a.post("/api/sandbox/verify").json()["status"] == "integrity_failed"
    assert owner_b.post("/api/sandbox/verify").json()["status"] == "unverified"
    assert owner_a.get("/api/integrity/status").json()["status"] == "verified"

    reset = owner_a.post("/api/organisation/reset")
    assert reset.status_code == 200
    response_id = owner_a.get("/api/responses/audit").json()["items"][0]["response_id"]
    before_b = owner_b.get("/api/organisation/state").json()
    assert owner_b.get("/api/responses/audit").json()["total"] == 0
    guessed_response = owner_b.post(
        "/api/responses/execute",
        json={"response_id": response_id, "human_approved": True},
    )
    assert guessed_response.status_code == 404
    assert owner_b.get("/api/organisation/state").json() == before_b
    assert owner_a.get("/api/events").json()["total"] == 1
    assert owner_b.get("/api/events").json()["total"] == 0


def test_response_state_reset_is_scoped_to_the_active_organisation(tenant_harness):
    owner_a = new_client()
    owner_b = new_client()
    create_overseer(owner_a, "owner-a@example.com", "Org A")
    create_overseer(owner_b, "owner-b@example.com", "Org B")
    before_b = owner_b.get("/api/organisation/state").json()

    reset_a = owner_a.post("/api/organisation/reset")

    assert reset_a.status_code == 200
    assert owner_b.get("/api/organisation/state").json() == before_b
    assert owner_a.get("/api/events").json()["total"] == 0
    assert owner_b.get("/api/events").json()["total"] == 0


def test_live_investigation_is_device_and_time_scoped(tenant_harness):
    owner = new_client()
    create_overseer(owner, "owner-live@example.com", "Live Org")
    registered = owner.post(
        "/api/organisations/devices",
        json={"device_id": "live-device-1", "display_name": "Live Computer"},
    )
    assert registered.status_code == 201, registered.text
    credential = owner.post(
        "/api/organisations/device-credentials",
        json={"device_id": "live-device-1"},
    ).json()["device_credential"]
    payload = event_payload("live-device-1")
    payload.update({
        "timestamp": "2026-12-01T08:00:00Z",
        "event_id": "live-device-1-event",
        "session_id": "live-session-1",
        "username": "live.user",
    })
    assert owner.post(
        "/api/events",
        json=payload,
        headers={"X-Device-Credential": credential},
    ).status_code == 201

    payload2 = dict(payload)
    payload2.update({
        "event_id": "live-device-1-event-outside",
        "timestamp": "2026-12-02T08:00:00Z",
        "source_sequence": 2,
    })
    assert owner.post(
        "/api/events",
        json=payload2,
        headers={"X-Device-Credential": credential},
    ).status_code == 201

    investigation = owner.post(
        "/api/investigations",
        json={
            "scenario_id": "live",
            "device_id": "live-device-1",
            "start_time": "2026-12-01T07:00:00Z",
            "end_time": "2026-12-01T09:00:00Z",
            "session_filter": "live-session-1",
            "include_ai": False,
        },
    )
    assert investigation.status_code == 201, investigation.text
    snapshot = investigation.json()["evidence_snapshot"]
    assert snapshot["scope"]["device_id"] == "live-device-1"
    assert snapshot["scope"]["session_filter"] == "live-session-1"
    assert [event["event_id"] for event in snapshot["events"]] == ["live-device-1-event"]


def test_live_investigation_requires_registered_device(tenant_harness):
    owner = new_client()
    create_overseer(owner, "owner-live-required@example.com", "Live Org")
    result = owner.post(
        "/api/investigations",
        json={"scenario_id": "live", "include_ai": False},
    )
    assert result.status_code == 409


def test_capabilities_download_and_demo_status(tenant_harness):
    anonymous = new_client()
    capabilities = anonymous.get("/api/capabilities")
    assert capabilities.status_code == 200
    assert capabilities.json()["demo_mode"]["available"] is True
    download = anonymous.get("/api/download/collector")
    assert download.status_code == 200
    assert download.headers["content-type"] in {
        "application/zip",
        "application/octet-stream",
        "application/vnd.microsoft.portable-executable",
    }
