import hashlib
import json
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import app
from app.services import evaluation_service, ingestion, integrity, investigation_service, platform_store
from app.services.ai_redaction import redact_event_for_ai
from app.tenant_context import organisation_scope, tenant_paths
import app.tenant_context as tenant_context


PASSWORD = "a-long-stage-two-password-123"


@pytest.fixture
def stage2(tmp_path, monkeypatch):
    platform_path = tmp_path / "platform.db"
    monkeypatch.setattr(platform_store, "PLATFORM_DB_PATH", platform_path)
    monkeypatch.setattr(tenant_context, "TENANT_DATA_ROOT", tmp_path / "tenants")
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(config, "APP_ENV", "development")
    ingestion.reset_rate_limits()
    app.dependency_overrides.clear()
    platform_store.init_platform_db(platform_path)
    yield SimpleNamespace(platform_path=platform_path, root=tmp_path / "tenants")
    ingestion.reset_rate_limits()
    app.dependency_overrides.clear()


def new_client():
    return TestClient(app)


def register_overseer(client, email, organisation_name):
    response = client.post(
        "/api/auth/register-overseer",
        json={
            "full_name": "Stage Two Overseer",
            "email": email,
            "password": PASSWORD,
            "confirm_password": PASSWORD,
            "organisation_name": organisation_name,
            "organisation_type": "business",
        },
    )
    assert response.status_code == 201, response.text
    client.headers.update({"X-CSRF-Token": response.json()["csrf_token"]})
    return response.json()


def invite_client(owner, email):
    invitation = owner.post("/api/organisations/invitations", json={"email": email})
    assert invitation.status_code == 201, invitation.text
    client = new_client()
    response = client.post(
        "/api/auth/register-client",
        json={
            "full_name": "Stage Two Client",
            "email": email,
            "password": PASSWORD,
            "confirm_password": PASSWORD,
            "invitation_token": invitation.json()["invitation_token"],
        },
    )
    assert response.status_code == 201, response.text
    client.headers.update({"X-CSRF-Token": response.json()["csrf_token"]})
    return client, response.json()


@pytest.fixture
def organisations(stage2):
    owner_a = new_client()
    identity_a = register_overseer(owner_a, "overseer-a@example.com", "Organisation A")
    owner_b = new_client()
    identity_b = register_overseer(owner_b, "overseer-b@example.com", "Organisation B")
    client_a1, client_identity_a1 = invite_client(owner_a, "client-a1@example.com")
    client_a2, client_identity_a2 = invite_client(owner_a, "client-a2@example.com")
    client_b1, client_identity_b1 = invite_client(owner_b, "client-b1@example.com")
    return SimpleNamespace(
        stage2=stage2,
        owner_a=owner_a,
        owner_b=owner_b,
        identity_a=identity_a,
        identity_b=identity_b,
        client_a1=client_a1,
        client_a2=client_a2,
        client_b1=client_b1,
        client_identity_a1=client_identity_a1,
        client_identity_a2=client_identity_a2,
        client_identity_b1=client_identity_b1,
    )


def register_device(owner, device_id, owner_user_id=None, display_name=None):
    payload = {"device_id": device_id}
    if owner_user_id is not None:
        payload["owner_user_id"] = owner_user_id
    if display_name is not None:
        payload["display_name"] = display_name
    return owner.post("/api/organisations/devices", json=payload)


def issue_credential(owner, device_id):
    response = owner.post(
        "/api/organisations/device-credentials", json={"device_id": device_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def event_payload(device_id, **overrides):
    payload = {
        "event_id": str(uuid.uuid4()),
        "scenario_id": "live",
        "device_id": device_id,
        "source_id": f"source-{uuid.uuid4()}",
        "source_type": "windows_endpoint",
        "source_sequence": 1,
        "timestamp": "2026-11-30T10:00:00Z",
        "event_type": "successful_login",
        "severity": "low",
        "username": "sample-user",
        "session_id": "sample-session",
        "source_ip": "192.0.2.10",
        "description": "Stage two test event",
        "metadata": {"category": "test"},
        "synthetic": False,
    }
    payload.update(overrides)
    return payload


def ingest(owner, credential, payload):
    return owner.post(
        "/api/events", json=payload, headers={"X-Device-Credential": credential},
    )


def response_session_id(investigation):
    required_claims = {"possible_account_compromise", "possible_unauthorised_data_transfer"}
    evidence_ids = {
        evidence_id
        for claim in investigation.get("claims", [])
        if claim["claim_id"] in required_claims and claim["status"] == "SUPPORTED"
        for evidence_id in claim.get("supporting_evidence_ids", [])
    }
    sessions = {
        event["session_id"]
        for event in investigation.get("evidence_snapshot", {}).get("events", [])
        if event["event_id"] in evidence_ids
        and event.get("state") == "VERIFIED"
        and event.get("session_id")
    }
    assert len(sessions) == 1, sessions
    return next(iter(sessions))


def platform_rows(stage2, query, params=()):
    con = sqlite3.connect(stage2.platform_path)
    con.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in con.execute(query, params).fetchall()]
    finally:
        con.close()


def audit_actions(stage2, organisation_id):
    return [
        row["action"]
        for row in platform_rows(
            stage2,
            "SELECT action FROM platform_audit_log WHERE organisation_id=? ORDER BY audit_id",
            (organisation_id,),
        )
    ]


def test_client_scope_own_devices_telemetry_and_denied_org_wide_routes(organisations):
    env = organisations
    device_a1 = "client-a1-device"
    device_b1 = "client-b1-device"

    assert register_device(
        env.owner_a, device_a1, env.client_identity_a1["user"]["user_id"], "A1 laptop",
    ).status_code == 201
    assert register_device(
        env.owner_b, device_b1, env.client_identity_b1["user"]["user_id"], "B1 laptop",
    ).status_code == 201

    credential_a1 = issue_credential(env.owner_a, device_a1)["device_credential"]
    credential_b1 = issue_credential(env.owner_b, device_b1)["device_credential"]
    assert ingest(env.owner_a, credential_a1, event_payload(device_a1)).status_code == 201
    assert ingest(
        env.owner_a, credential_a1,
        event_payload(
            device_a1, event_id=str(uuid.uuid4()), source_id="heartbeat-a1",
            source_sequence=1, event_type="device_heartbeat",
            description="Device heartbeat",
        ),
    ).status_code == 201
    assert ingest(env.owner_b, credential_b1, event_payload(device_b1)).status_code == 201

    overview = env.client_a1.get("/api/client/overview")
    assert overview.status_code == 200, overview.text
    body = overview.json()
    assert body["membership"]["role"] == "client"
    assert body["device_summary"] == {"assigned": 1, "online": 1, "not_reporting": 0}
    assert [item["device_id"] for item in body["devices"]] == [device_a1]
    assert body["collector"]["available"] is False
    assert "download" not in json.dumps(body).lower()

    devices = env.client_a1.get("/api/client/devices").json()
    assert devices["total"] == 1
    assert devices["items"][0]["display_name"] == "A1 laptop"
    assert devices["data_realm"] == "live"
    assert "empty_state" not in devices

    telemetry = env.client_a1.get(f"/api/client/devices/{device_a1}/telemetry")
    assert telemetry.status_code == 200, telemetry.text
    item = next(
        row for row in telemetry.json()["items"]
        if row["event_type"] == "successful_login"
    )
    assert item["event_type"] == "successful_login"
    assert "username" not in item
    assert "source_ip" not in item
    assert "metadata" not in item
    assert "session_id" not in item

    assert env.client_a1.get(f"/api/client/devices/{device_a1}/status").status_code == 200
    assert env.client_a1.get(f"/api/client/devices/{device_a1}").status_code == 200
    assert env.client_a1.get("/api/client/devices/unassigned-device").status_code == 404
    assert env.client_a1.get("/api/client/devices/unassigned-device/status").status_code == 404
    assert env.client_a1.get("/api/client/devices/unassigned-device/telemetry").status_code == 404
    assert env.client_a1.get(f"/api/client/devices/{device_b1}").status_code == 404

    empty = env.client_a2.get("/api/client/overview").json()
    assert empty["device_summary"] == {"assigned": 0, "online": 0, "not_reporting": 0}
    assert empty["empty_state"]
    assert empty["devices"] == []

    assert env.client_b1.get("/api/client/devices").json()["items"][0]["device_id"] == device_b1

    assert env.client_a1.get("/api/client/account").json()["role"] == "client"
    policy = env.client_a1.get("/api/client/monitoring-policy").json()
    assert policy["collector"]["available"] is False
    assert policy["client_scoped"] is True

    denied = [
        ("GET", "/api/events", None),
        ("GET", "/api/devices", None),
        ("GET", "/api/dashboard/stats", None),
        ("GET", "/api/integrity/status", None),
        ("GET", "/api/scenarios", None),
        ("GET", "/api/investigations", None),
        ("GET", "/api/reports", None),
        ("GET", "/api/responses/audit", None),
        ("GET", "/api/organisation/state", None),
        ("GET", "/api/ai/status", None),
        ("GET", "/api/organisations/members", None),
        ("GET", "/api/organisations/devices", None),
        ("GET", "/api/organisations/device-credentials", None),
        ("GET", "/api/demo/events", None),
        ("GET", "/api/demo/integrity/status", None),
        ("GET", "/api/demo/ai/status", None),
        ("POST", "/api/integrity/verify", {}),
        ("POST", "/api/demo/integrity/verify", {}),
        ("POST", "/api/demo/integrity/checkpoint/reconcile", {}),
        ("POST", "/api/simulation/start", {"scenario_id": "A"}),
        ("POST", "/api/simulation/reset", {}),
        ("POST", "/api/demo/tamper", {}),
        ("POST", "/api/sandbox/tamper", {}),
        ("POST", "/api/sandbox/verify", {}),
        ("POST", "/api/organisation/reset", {}),
        ("POST", "/api/evaluations/baseline", {"scenario_id": "A"}),
        ("POST", "/api/investigations", {"scenario_id": "A"}),
        ("POST", "/api/reports", {"investigation_id": "not-owned"}),
        ("POST", "/api/responses/execute", {"response_id": "not-owned", "human_approved": True}),
        ("POST", "/api/demo/investigations", {"scenario_id": "A"}),
        ("POST", "/api/demo/reports", {"investigation_id": "not-owned"}),
        ("POST", "/api/organisations/device-credentials", {"device_id": "client-issued"}),
        ("POST", "/api/organisations/invitations", {"email": "other@example.com"}),
    ]
    for method, path, payload in denied:
        response = env.client_a1.request(method, path, json=payload)
        assert response.status_code == 403, (method, path, response.status_code, response.text)

    device_only = new_client()
    device_only.headers.update({"X-Device-Credential": credential_a1})
    assert device_only.get("/api/client/overview").status_code == 401
    assert device_only.get("/api/events").status_code == 401
    assert device_only.get("/api/auth/me").status_code == 401
    assert device_only.post(
        "/api/organisations/devices", json={"device_id": "credential-cannot-register"},
    ).status_code == 401
    assert device_only.post(
        "/api/organisations/device-credentials", json={"device_id": device_a1},
    ).status_code == 401


def test_device_ownership_assignment_reassignment_legacy_and_audit(organisations):
    env = organisations
    device_id = "ownership-device"
    created = register_device(
        env.owner_a, device_id, env.client_identity_a1["user"]["user_id"], "Shared laptop",
    )
    assert created.status_code == 201, created.text
    assert created.json()["owner_user_id"] == env.client_identity_a1["user"]["user_id"]

    assert env.client_a1.get(f"/api/client/devices/{device_id}").status_code == 200
    assert env.client_a2.get(f"/api/client/devices/{device_id}").status_code == 404

    reassigned = env.owner_a.patch(
        f"/api/organisations/devices/{device_id}",
        json={"owner_user_id": env.client_identity_a2["user"]["user_id"]},
    )
    assert reassigned.status_code == 200, reassigned.text
    assert env.client_a1.get(f"/api/client/devices/{device_id}").status_code == 404
    assert env.client_a2.get(f"/api/client/devices/{device_id}").status_code == 200

    unassigned = env.owner_a.patch(
        f"/api/organisations/devices/{device_id}", json={"owner_user_id": None},
    )
    assert unassigned.status_code == 200, unassigned.text
    assert unassigned.json()["owner_user_id"] is None
    assert env.client_a1.get(f"/api/client/devices/{device_id}").status_code == 404
    assert env.client_a2.get(f"/api/client/devices/{device_id}").status_code == 404

    invalid_owner = env.owner_a.patch(
        f"/api/organisations/devices/{device_id}",
        json={"owner_user_id": env.client_identity_b1["user"]["user_id"]},
    )
    assert invalid_owner.status_code == 403

    collision = register_device(env.owner_b, device_id)
    assert collision.status_code == 409

    con = sqlite3.connect(env.stage2.platform_path)
    now = datetime.now(timezone.utc).isoformat()
    con.execute(
        """INSERT INTO device_registry(
             device_id,organisation_id,owner_user_id,display_name,registration_status,
             credential_status,created_at,updated_at
           ) VALUES(?,?,NULL,?,'legacy','unissued',?,?)""",
        (
            "legacy-device", env.identity_a["organisation"]["organisation_id"],
            "Legacy unassigned device", now, now,
        ),
    )
    con.commit()
    con.close()

    registry = env.owner_a.get("/api/organisations/devices").json()
    assert {item["device_id"] for item in registry["items"]} >= {device_id, "legacy-device"}
    legacy = next(item for item in registry["items"] if item["device_id"] == "legacy-device")
    assert legacy["owner_user_id"] is None
    assert legacy["registration_status"] == "legacy"
    assert env.client_a1.get("/api/client/devices").json()["total"] == 0
    assert env.owner_b.get("/api/organisations/devices").json()["total"] == 0

    actions = audit_actions(env.stage2, env.identity_a["organisation"]["organisation_id"])
    assert "DEVICE_REGISTERED" in actions
    assert "DEVICE_OWNER_REASSIGNED" in actions
    assert "DEVICE_OWNER_UNASSIGNED" in actions


def test_credential_lifecycle_revocation_rotation_and_org_boundary(organisations):
    env = organisations
    device_id = "credential-device"
    assert register_device(
        env.owner_a, device_id, env.client_identity_a1["user"]["user_id"],
    ).status_code == 201

    issued = issue_credential(env.owner_a, device_id)
    assert issued["shown_once"] is True
    assert issued["device_credential"]
    assert issued["device_credential"] not in env.owner_a.get("/api/auth/me").text

    con = sqlite3.connect(env.stage2.platform_path)
    stored = con.execute(
        "SELECT token_hash FROM device_credentials WHERE credential_id=?",
        (issued["credential_id"],),
    ).fetchone()[0]
    con.close()
    assert stored == hashlib.sha256(issued["device_credential"].encode()).hexdigest()
    assert stored != issued["device_credential"]

    listing = env.owner_a.get("/api/organisations/device-credentials").json()
    assert listing["total"] == 1
    assert "token_hash" not in listing["items"][0]
    assert "device_credential" not in listing["items"][0]
    assert listing["items"][0]["status"] == "active"
    assert listing["items"][0]["secret_available"] is False

    accepted = ingest(env.owner_a, issued["device_credential"], event_payload(device_id))
    assert accepted.status_code == 201, accepted.text
    used = env.owner_a.get(
        "/api/organisations/device-credentials", params={"device_id": device_id},
    ).json()["items"][0]
    assert used["last_used_at"] is not None

    revoked = env.owner_a.post(
        f"/api/organisations/device-credentials/{issued['credential_id']}/revoke",
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "revoked"
    assert ingest(env.owner_a, issued["device_credential"], event_payload(device_id)).status_code == 401

    rotate_revoked = env.owner_a.post(
        f"/api/organisations/device-credentials/{issued['credential_id']}/rotate",
    )
    assert rotate_revoked.status_code == 409

    replacement = issue_credential(env.owner_a, device_id)
    assert replacement["credential_id"] != issued["credential_id"]
    assert ingest(env.owner_a, replacement["device_credential"], event_payload(device_id)).status_code == 201

    rotated = env.owner_a.post(
        f"/api/organisations/device-credentials/{replacement['credential_id']}/rotate",
    )
    assert rotated.status_code == 201, rotated.text
    assert rotated.json()["previous_credential_id"] == replacement["credential_id"]
    assert ingest(env.owner_a, replacement["device_credential"], event_payload(device_id)).status_code == 401
    assert ingest(env.owner_a, rotated.json()["device_credential"], event_payload(device_id)).status_code == 201

    statuses = {
        item["credential_id"]: item["status"]
        for item in env.owner_a.get("/api/organisations/device-credentials").json()["items"]
    }
    assert statuses[issued["credential_id"]] == "revoked"
    assert statuses[replacement["credential_id"]] == "revoked"
    assert statuses[rotated.json()["credential_id"]] == "active"

    assert env.owner_b.get("/api/organisations/device-credentials").json()["total"] == 0
    assert env.owner_b.post(
        f"/api/organisations/device-credentials/{rotated.json()['credential_id']}/revoke",
    ).status_code == 404
    assert env.owner_b.post(
        f"/api/organisations/device-credentials/{rotated.json()['credential_id']}/rotate",
    ).status_code == 404

    con = sqlite3.connect(env.stage2.platform_path)
    con.execute(
        "UPDATE device_registry SET registration_status='disabled' WHERE device_id=?",
        (device_id,),
    )
    con.commit()
    con.close()
    assert ingest(env.owner_a, rotated.json()["device_credential"], event_payload(device_id)).status_code == 401

    actions = audit_actions(env.stage2, env.identity_a["organisation"]["organisation_id"])
    assert "DEVICE_CREDENTIAL_ISSUED" in actions
    assert "DEVICE_CREDENTIAL_REVOKED" in actions
    assert "DEVICE_CREDENTIAL_ROTATED" in actions


def test_live_ingestion_hardening_rejects_unsafe_payloads(organisations, monkeypatch):
    env = organisations
    organisation_id = env.identity_a["organisation"]["organisation_id"]
    device_id = "hardening-device"
    assert register_device(env.owner_a, device_id).status_code == 201
    credential = issue_credential(env.owner_a, device_id)["device_credential"]

    accepted = event_payload(device_id)
    assert ingest(env.owner_a, credential, accepted).status_code == 201

    con = sqlite3.connect(tenant_paths(organisation_id, "live").evidence_db)
    con.row_factory = sqlite3.Row
    stored = dict(con.execute(
        "SELECT synthetic,provenance,source_id,source_sequence FROM evidence WHERE event_id=?",
        (accepted["event_id"],),
    ).fetchone())
    con.close()
    assert stored == {
        "synthetic": 0,
        "provenance": "live_device",
        "source_id": accepted["source_id"],
        "source_sequence": 1,
    }

    rejected = [
        ("synthetic", event_payload(device_id, synthetic=True), 403),
        ("event type", event_payload(device_id, event_type="ransomware_note"), 422),
        ("source type", event_payload(device_id, source_type="unknown_sensor"), 422),
        ("severity", event_payload(device_id, severity="info"), 422),
        ("scenario", event_payload(device_id, scenario_id="Z"), 422),
        ("naive timestamp", event_payload(device_id, timestamp="2026-11-30T10:00:00"), 422),
        ("negative sequence", event_payload(device_id, source_sequence=-1), 422),
        ("oversized description", event_payload(device_id, description="x" * 2001), 422),
        ("secret metadata key", event_payload(device_id, metadata={"password": "hunter2"}), 422),
        (
            "deep metadata",
            event_payload(device_id, metadata={"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}),
            422,
        ),
        (
            "oversized metadata",
            event_payload(device_id, metadata={f"key{i}": "x" * 400 for i in range(50)}),
            422,
        ),
    ]
    for label, payload, expected in rejected:
        response = ingest(env.owner_a, credential, payload)
        assert response.status_code == expected, (label, response.status_code, response.text)

    mismatch = ingest(
        env.owner_a, credential,
        event_payload("different-device", event_id=str(uuid.uuid4())),
    )
    assert mismatch.status_code == 403

    duplicate_id = ingest(env.owner_a, credential, accepted)
    assert duplicate_id.status_code == 409
    duplicate_sequence = ingest(
        env.owner_a, credential,
        event_payload(
            device_id, event_id=str(uuid.uuid4()), source_id=accepted["source_id"],
            source_sequence=accepted["source_sequence"],
        ),
    )
    assert duplicate_sequence.status_code == 409
    assert duplicate_sequence.json()["classification"] == "duplicate_source_sequence"

    oversized_request = env.owner_a.post(
        "/api/events",
        content=b"x" * 70000,
        headers={"content-type": "application/json", "X-Device-Credential": credential},
    )
    assert oversized_request.status_code == 413

    rate_device = "rate-device"
    assert register_device(env.owner_a, rate_device).status_code == 201
    rate_credential = issue_credential(env.owner_a, rate_device)["device_credential"]
    monkeypatch.setattr(ingestion, "INGEST_RATE_LIMIT_PER_MINUTE", 2)
    for sequence in (1, 2):
        assert ingest(
            env.owner_a, rate_credential,
            event_payload(
                rate_device, event_id=str(uuid.uuid4()),
                source_id="rate-source", source_sequence=sequence,
            ),
        ).status_code == 201
    limited = ingest(
        env.owner_a, rate_credential,
        event_payload(
            rate_device, event_id=str(uuid.uuid4()),
            source_id="rate-source", source_sequence=3,
        ),
    )
    assert limited.status_code == 429

    shared_source = "shared-source"
    for index, shared_device in enumerate(("shared-device-one", "shared-device-two")):
        assert register_device(env.owner_a, shared_device).status_code == 201
        shared_credential = issue_credential(env.owner_a, shared_device)["device_credential"]
        response = ingest(
            env.owner_a, shared_credential,
            event_payload(
                shared_device, event_id=str(uuid.uuid4()),
                source_id=shared_source, source_sequence=1,
            ),
        )
        assert response.status_code == 201, (index, response.text)


def test_checkpoint_consistency_blocks_ingestion_until_explicit_reconcile(organisations):
    env = organisations
    organisation_id = env.identity_a["organisation"]["organisation_id"]
    device_id = "checkpoint-device"
    assert register_device(env.owner_a, device_id).status_code == 201
    credential = issue_credential(env.owner_a, device_id)["device_credential"]

    assert ingest(
        env.owner_a, credential,
        event_payload(device_id, event_id=str(uuid.uuid4()), source_id="checkpoint-source", source_sequence=1),
    ).status_code == 201

    evidence_db = tenant_paths(organisation_id, "live").evidence_db
    con = sqlite3.connect(evidence_db)
    con.execute("UPDATE checkpoint_state SET pending_checkpoint=1 WHERE id=1")
    con.commit()
    con.close()

    blocked = ingest(
        env.owner_a, credential,
        event_payload(device_id, event_id=str(uuid.uuid4()), source_id="checkpoint-source", source_sequence=2),
    )
    assert blocked.status_code == 503
    assert "reconciliation" in blocked.json()["detail"].lower()

    status = env.owner_a.get("/api/integrity/status").json()
    assert status["status"] == "integrity_failed"
    assert any(item["type"] == "checkpoint_update_pending" for item in status["violations"])

    reconciled = env.owner_a.post("/api/integrity/checkpoint/reconcile")
    assert reconciled.status_code == 200, reconciled.text
    assert reconciled.json()["status"] == "verified"
    assert reconciled.json()["violations"] == []

    assert ingest(
        env.owner_a, credential,
        event_payload(device_id, event_id=str(uuid.uuid4()), source_id="checkpoint-source", source_sequence=2),
    ).status_code == 201

    checkpoint_path = tenant_paths(organisation_id, "live").checkpoint
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    checkpoint["latest_hash"] = "0" * 64
    checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")

    tampered = env.owner_a.get("/api/integrity/status").json()
    assert tampered["status"] == "integrity_failed"
    assert any(item["type"] == "checkpoint_authentication_failed" for item in tampered["violations"])

    repaired = env.owner_a.post("/api/integrity/checkpoint/reconcile")
    assert repaired.status_code == 200, repaired.text
    assert repaired.json()["status"] == "verified"

    con = sqlite3.connect(evidence_db)
    con.execute("DELETE FROM evidence WHERE chain_sequence=1")
    con.commit()
    con.close()

    refused = env.owner_a.post("/api/integrity/checkpoint/reconcile")
    assert refused.status_code == 409
    assert "not valid" in refused.json()["detail"].lower()


def test_demo_and_live_realms_are_isolated_and_cross_realm_ids_are_rejected(organisations, monkeypatch):
    env = organisations
    started = env.owner_a.post(
        "/api/simulation/start", json={"scenario_id": "B", "device_id": "demo-device"},
    )
    assert started.status_code == 200, started.text
    assert started.json()["data_realm"] == "demo"
    assert env.owner_a.get("/api/demo/events").json()["total"] == 5
    assert env.owner_a.get("/api/events").json()["total"] == 0
    demo_verification = env.owner_a.post("/api/demo/integrity/verify")
    assert demo_verification.status_code == 200, demo_verification.text
    assert demo_verification.json()["status"] == "verified"
    assert demo_verification.json()["data_realm"] == "demo"

    live_device = "live-device"
    assert register_device(env.owner_a, live_device).status_code == 201
    live_credential = issue_credential(env.owner_a, live_device)["device_credential"]
    assert ingest(
        env.owner_a, live_credential,
        event_payload(
            live_device, event_id=str(uuid.uuid4()), scenario_id="B",
            source_id="live-source", source_sequence=1, session_id="live-session",
        ),
    ).status_code == 201
    assert env.owner_a.get("/api/events").json()["total"] == 1
    assert env.owner_a.get("/api/demo/events").json()["total"] == 5

    demo_created = env.owner_a.post(
        "/api/demo/investigations",
        json={"scenario_id": "B", "device_id": "demo-device", "include_ai": False},
    )
    assert demo_created.status_code == 201, demo_created.text
    demo_investigation = demo_created.json()
    demo_id = demo_investigation["investigation_id"]
    assert demo_investigation["evidence_snapshot"]["events"]
    assert all(event["synthetic"] for event in demo_investigation["evidence_snapshot"]["events"])
    assert env.owner_a.get("/api/investigations").json()["total"] == 0
    assert env.owner_a.get(f"/api/investigations/{demo_id}").status_code == 404

    live_created = env.owner_a.post(
        "/api/investigations",
        json={"scenario_id": "B", "device_id": live_device, "include_ai": False},
    )
    assert live_created.status_code == 201, live_created.text
    live_id = live_created.json()["investigation_id"]
    assert env.owner_a.get("/api/demo/investigations").json()["total"] == 1
    assert env.owner_a.get(f"/api/demo/investigations/{live_id}").status_code == 404

    assert env.owner_a.post("/api/reports", json={"investigation_id": demo_id}).status_code == 404
    demo_report = env.owner_a.post("/api/demo/reports", json={"investigation_id": demo_id})
    assert demo_report.status_code == 200, demo_report.text
    assert env.owner_a.get("/api/reports").json()["total"] == 0
    assert env.owner_a.post("/api/demo/reports", json={"investigation_id": live_id}).status_code == 404

    live_reset = env.owner_a.post("/api/organisation/reset")
    assert live_reset.status_code == 200, live_reset.text
    live_response_id = env.owner_a.get("/api/responses/audit").json()["items"][0]["response_id"]
    cross_realm_execute = env.owner_a.post(
        "/api/demo/responses/execute",
        json={"response_id": live_response_id, "human_approved": True},
    )
    assert cross_realm_execute.status_code == 404

    synced = env.owner_a.post(
        "/api/demo/organisation/sync",
        json={
            "investigation_id": demo_id,
            "evidence_version": demo_investigation["evidence_version"],
        },
    )
    assert synced.status_code == 200, synced.text
    options = env.owner_a.get(
        "/api/demo/responses/options", params={"investigation_id": demo_id},
    ).json()
    session_id = response_session_id(demo_investigation)
    target = next(
        item for item in options["targets"]
        if item["entity_type"] == "session" and item["entity_id"] == session_id
    )
    evaluation = env.owner_a.post(
        "/api/demo/responses/evaluate",
        json={
            "investigation_id": demo_id,
            "evidence_version": demo_investigation["evidence_version"],
            "action_type": "REVOKE_SUSPICIOUS_SESSION",
            "target_entity_id": target["entity_id"],
        },
    )
    assert evaluation.status_code == 200, evaluation.text
    assert evaluation.json()["decision"] == "HUMAN_APPROVAL_REQUIRED"
    demo_response_id = evaluation.json()["response_id"]
    assert env.owner_a.post(
        "/api/responses/execute",
        json={"response_id": demo_response_id, "human_approved": True},
    ).status_code == 404
    executed = env.owner_a.post(
        "/api/demo/responses/execute",
        json={"response_id": demo_response_id, "human_approved": True},
    )
    assert executed.status_code == 200, executed.text
    assert executed.json()["execution_result"]["executed"] is True
    assert all(
        item["response_id"] != demo_response_id
        for item in env.owner_a.get("/api/responses/audit").json()["items"]
    )

    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
    assert env.owner_a.get("/api/demo/events").status_code == 404
    assert env.owner_a.post(
        "/api/simulation/start", json={"scenario_id": "A", "device_id": "disabled-demo"},
    ).status_code == 404
    assert env.owner_a.get(f"/api/demo/investigations/{demo_id}").status_code == 404


def test_ai_redaction_minimises_live_evidence_and_secrets():
    event = {
        "event_id": "event-1",
        "timestamp": "2026-11-30T10:00:00Z",
        "event_type": "successful_login",
        "severity": "low",
        "device_id": "device-1",
        "source_id": "source-1",
        "source_type": "windows_endpoint",
        "session_id": "session-1",
        "username": "alice",
        "source_ip": "10.1.2.3",
        "description": "Login with password=hunter2 token=abc123",
        "metadata": {
            "category": "authentication",
            "process_name": "cmd.exe",
            "password": "hunter2",
            "token": "abc123",
            "customer_note": "unrelated personal data",
            "nested": {"api_key": "xyz"},
        },
        "synthetic": False,
    }
    redacted = redact_event_for_ai(event)
    assert redacted["username"] == "[identity-redacted]"
    assert redacted["source_ip"] == "[ip-redacted]"
    assert "hunter2" not in redacted["description"]
    assert "abc123" not in redacted["description"]
    assert "[REDACTED]" in redacted["description"]
    assert set(redacted["metadata"]) == {"category", "process_name"}
    assert redacted["metadata"]["category"] == "authentication"
    assert redacted["metadata"]["process_name"] == "cmd.exe"
    serialized = json.dumps(redacted).lower()
    for secret in ("hunter2", "abc123", "password", "token", "api_key", "unrelated personal data"):
        assert secret not in serialized

    synthetic = redact_event_for_ai({**event, "synthetic": True})
    assert synthetic["username"] == "alice"
    assert synthetic["source_ip"] == "10.1.2.3"
    assert "hunter2" not in synthetic["description"]

    events = [
        {**event, "state": "VERIFIED", "synthetic": False},
        {**event, "event_id": "event-2", "state": "EXCLUDED", "synthetic": False},
        {**event, "event_id": "event-3", "state": "VERIFIED", "duplicate_of": "event-1", "synthetic": False},
    ]
    eligible = investigation_service._ai_evidence(events)
    assert [item["event_id"] for item in eligible] == ["event-1"]
    assert eligible[0]["username"] == "[identity-redacted]"
    assert set(eligible[0]["metadata"]) == {"category", "process_name"}


def test_csrf_origin_session_cookie_and_logout_hardening(stage2):
    client = new_client()
    registration = client.post(
        "/api/auth/register-overseer",
        json={
            "full_name": "Cookie Overseer",
            "email": "cookie-overseer@example.com",
            "password": PASSWORD,
            "confirm_password": PASSWORD,
            "organisation_name": "Cookie Organisation",
            "organisation_type": "business",
        },
    )
    assert registration.status_code == 201, registration.text
    cookie = registration.headers.get("set-cookie", "")
    assert "sentinel_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie
    assert registration.headers.get("cache-control") == "no-store"
    assert "session_token" not in registration.text
    csrf_token = registration.json()["csrf_token"]
    client.headers.update({"X-CSRF-Token": csrf_token})

    assert client.get("/api/auth/me").status_code == 200
    client.headers.pop("X-CSRF-Token")
    assert client.post(
        "/api/organisations/devices", json={"device_id": "csrf-missing"},
    ).status_code == 403
    client.headers["X-CSRF-Token"] = "incorrect-token"
    assert client.post(
        "/api/organisations/devices", json={"device_id": "csrf-wrong"},
    ).status_code == 403
    client.headers["X-CSRF-Token"] = csrf_token
    assert client.post(
        "/api/organisations/devices",
        json={"device_id": "origin-check"},
        headers={"Origin": "https://evil.example"},
    ).status_code == 403
    assert client.post(
        "/api/organisations/devices",
        json={"device_id": "origin-check"},
        headers={"Origin": "http://localhost:5173"},
    ).status_code == 201

    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_overseer_cross_organisation_resource_access_is_denied(organisations):
    env = organisations
    device_id = "cross-org-device"
    assert register_device(env.owner_a, device_id).status_code == 201
    credential_data = issue_credential(env.owner_a, device_id)
    credential = credential_data["device_credential"]
    accepted = ingest(
        env.owner_a, credential,
        event_payload(
            device_id, event_id=str(uuid.uuid4()), scenario_id="B",
            source_id="cross-org-source", source_sequence=1,
        ),
    )
    assert accepted.status_code == 201, accepted.text
    event_id = accepted.json()["event_id"]

    investigation = env.owner_a.post(
        "/api/investigations",
        json={"scenario_id": "B", "device_id": device_id, "include_ai": False},
    )
    assert investigation.status_code == 201, investigation.text
    investigation_id = investigation.json()["investigation_id"]

    report = env.owner_a.post("/api/reports", json={"investigation_id": investigation_id})
    assert report.status_code == 200, report.text
    report_id = report.json()["report_id"]

    assert env.owner_a.post("/api/organisation/reset").status_code == 200
    response_id = env.owner_a.get("/api/responses/audit").json()["items"][0]["response_id"]

    assert env.owner_b.get(f"/api/events/{event_id}").status_code == 404
    assert env.owner_b.get(f"/api/devices/{device_id}").status_code == 404
    assert env.owner_b.get(f"/api/investigations/{investigation_id}").status_code == 404
    assert env.owner_b.get(f"/api/investigations/{investigation_id}/graph").status_code == 404
    assert env.owner_b.get(f"/api/reports/{report_id}").status_code == 404
    assert env.owner_b.post(
        "/api/responses/execute", json={"response_id": response_id, "human_approved": True},
    ).status_code == 404
    assert env.owner_b.patch(
        f"/api/organisations/devices/{device_id}", json={"owner_user_id": None},
    ).status_code == 404
    assert env.owner_b.post(
        "/api/organisations/device-credentials", json={"device_id": device_id},
    ).status_code == 404
    assert env.owner_b.post(
        f"/api/organisations/device-credentials/{credential_data['credential_id']}/revoke",
    ).status_code == 404

    assert env.owner_a.get(f"/api/events/{event_id}").status_code == 200
    assert env.owner_a.get(f"/api/investigations/{investigation_id}").status_code == 200
    assert env.owner_a.get(f"/api/reports/{report_id}").status_code == 200


def test_full_demo_workflow_investigation_stress_response_and_report(organisations, monkeypatch):
    env = organisations
    unavailable = {"available": False, "reason": "Gemini is disabled for this deterministic test."}
    monkeypatch.setattr(investigation_service, "gemini_status", lambda: unavailable)
    monkeypatch.setattr(evaluation_service, "gemini_status", lambda: unavailable)

    started = env.owner_a.post(
        "/api/simulation/start", json={"scenario_id": "B", "device_id": "workflow-device"},
    )
    assert started.status_code == 200, started.text
    assert env.owner_a.get("/api/demo/events").json()["total"] == 5

    created = env.owner_a.post(
        "/api/demo/investigations",
        json={"scenario_id": "B", "device_id": "workflow-device", "include_ai": False},
    )
    assert created.status_code == 201, created.text
    investigation = created.json()
    investigation_id = investigation["investigation_id"]
    assert investigation["evidence_snapshot"]["integrity_status"] == "verified"
    assert len(investigation["evidence_snapshot"]["events"]) == 5
    assert investigation["stale"] is False

    baseline = env.owner_a.post(
        "/api/demo/evaluations/baseline",
        json={"scenario_id": "B", "device_id": "workflow-device"},
    )
    assert baseline.status_code == 200, baseline.text
    baseline_body = baseline.json()
    assert baseline_body["baseline_status"] == "pending_live_gemini"
    assert baseline_body["engine_metrics"]["true_positive"] >= 1
    assert baseline_body["baseline_metrics"] is None

    first_event = investigation["evidence_snapshot"]["events"][0]
    excluded = env.owner_a.post(
        f"/api/demo/investigations/{investigation_id}/stress-test",
        json={"action": "exclude", "evidence_id": first_event["event_id"]},
    )
    assert excluded.status_code == 200, excluded.text
    assert first_event["event_id"] in excluded.json()["stress_state"]["excluded_evidence_ids"]
    restored = env.owner_a.post(
        f"/api/demo/investigations/{investigation_id}/stress-test",
        json={"action": "restore"},
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["stress_state"]["excluded_evidence_ids"] == []

    tampered = env.owner_a.post("/api/demo/tamper")
    assert tampered.status_code == 200, tampered.text
    assert tampered.json()["status"] == "tampered"
    applied = env.owner_a.post(
        f"/api/demo/investigations/{investigation_id}/stress-test",
        json={"action": "apply_sandbox_integrity"},
    )
    assert applied.status_code == 200, applied.text
    assert first_event["event_id"] in applied.json()["stress_state"]["sandbox_failed_evidence_ids"]
    assert applied.json()["stress_state"]["sandbox_verification"]["status"] == "integrity_failed"

    assert env.owner_a.post(
        f"/api/demo/investigations/{investigation_id}/stress-test",
        json={"action": "restore"},
    ).status_code == 200
    assert env.owner_a.post("/api/demo/restore").status_code == 200
    revalidated = env.owner_a.post(
        f"/api/demo/investigations/{investigation_id}/revalidate", json={},
    )
    assert revalidated.status_code == 200, revalidated.text
    assert revalidated.json()["stale"] is False

    detail = env.owner_a.get(f"/api/demo/investigations/{investigation_id}").json()
    synced = env.owner_a.post(
        "/api/demo/organisation/sync",
        json={"investigation_id": investigation_id, "evidence_version": detail["evidence_version"]},
    )
    assert synced.status_code == 200, synced.text

    options = env.owner_a.get(
        "/api/demo/responses/options", params={"investigation_id": investigation_id},
    ).json()
    session_id = response_session_id(detail)
    target = next(
        item for item in options["targets"]
        if item["entity_type"] == "session" and item["entity_id"] == session_id
    )
    payload = {
        "investigation_id": investigation_id,
        "evidence_version": detail["evidence_version"],
        "action_type": "REVOKE_SUSPICIOUS_SESSION",
        "target_entity_id": target["entity_id"],
    }
    preview = env.owner_a.post("/api/demo/responses/preview", json=payload)
    assert preview.status_code == 200, preview.text
    assert preview.json()["decision"] == "HUMAN_APPROVAL_REQUIRED"
    assert preview.json()["organisation_state_changed"] is False

    evaluation = env.owner_a.post("/api/demo/responses/evaluate", json=payload)
    assert evaluation.status_code == 200, evaluation.text
    assert evaluation.json()["decision"] == "HUMAN_APPROVAL_REQUIRED"
    response_id = evaluation.json()["response_id"]

    evidence_before = env.owner_a.get("/api/demo/events").json()["total"]
    executed = env.owner_a.post(
        "/api/demo/responses/execute",
        json={"response_id": response_id, "human_approved": True},
    )
    assert executed.status_code == 200, executed.text
    assert executed.json()["execution_result"]["executed"] is True
    assert env.owner_a.get("/api/demo/events").json()["total"] == evidence_before

    audit = env.owner_a.get(
        "/api/demo/responses/audit", params={"investigation_id": investigation_id},
    ).json()
    assert audit["total"] == 1
    assert [event["event_type"] for event in audit["items"][0]["events"]].count("EXECUTED") == 1

    report = env.owner_a.post("/api/demo/reports", json={"investigation_id": investigation_id})
    assert report.status_code == 200, report.text
    report_body = report.json()
    assert report_body["evidence_integrity"] == "verified"
    assert report_body["response_audit"]
    assert env.owner_a.get(f"/api/demo/reports/{report_body['report_id']}").status_code == 200
    assert env.owner_a.get("/api/demo/reports").json()["total"] == 1

    assert env.owner_a.get("/api/events").json()["total"] == 0
    assert env.owner_a.get("/api/investigations").json()["total"] == 0
    assert env.owner_a.get("/api/reports").json()["total"] == 0
    assert env.owner_a.get("/api/integrity/status").json()["record_count"] == 0

def test_client_to_client_device_and_telemetry_isolation(organisations):
    env = organisations
    first = "client-a1-isolated"
    second = "client-a2-isolated"
    assert register_device(
        env.owner_a, first, env.client_identity_a1["user"]["user_id"], "A1 isolated laptop",
    ).status_code == 201
    assert register_device(
        env.owner_a, second, env.client_identity_a2["user"]["user_id"], "A2 isolated laptop",
    ).status_code == 201
    first_credential = issue_credential(env.owner_a, first)["device_credential"]
    second_credential = issue_credential(env.owner_a, second)["device_credential"]
    assert ingest(env.owner_a, first_credential, event_payload(first)).status_code == 201
    assert ingest(env.owner_a, second_credential, event_payload(second)).status_code == 201

    first_devices = env.client_a1.get("/api/client/devices").json()
    second_devices = env.client_a2.get("/api/client/devices").json()
    assert [item["device_id"] for item in first_devices["items"]] == [first]
    assert [item["device_id"] for item in second_devices["items"]] == [second]

    assert env.client_a1.get(f"/api/client/devices/{first}/telemetry").status_code == 200
    assert env.client_a1.get(f"/api/client/devices/{second}/telemetry").status_code == 404
    assert env.client_a1.get(f"/api/client/devices/{second}/status").status_code == 404
    assert env.client_a2.get(f"/api/client/devices/{first}/telemetry").status_code == 404
    assert env.client_a2.get(f"/api/client/devices/{second}/telemetry").status_code == 200

    first_telemetry = env.client_a1.get(f"/api/client/devices/{first}/telemetry").json()
    assert first_telemetry["total"] == 1
    assert first_telemetry["items"][0]["event_type"] == "successful_login"

    registry = env.owner_a.get("/api/organisations/devices").json()
    assert {item["device_id"] for item in registry["items"]} >= {first, second}


def test_concurrent_live_ingestion_serialises_chain_appends(organisations):
    env = organisations
    device_id = "concurrent-device"
    assert register_device(env.owner_a, device_id).status_code == 201
    credential = issue_credential(env.owner_a, device_id)["device_credential"]

    def send(index):
        client = new_client()
        payload = event_payload(
            device_id,
            event_id=str(uuid.uuid4()),
            source_id=f"concurrent-source-{index}",
            source_sequence=1,
        )
        response = client.post(
            "/api/events", json=payload, headers={"X-Device-Credential": credential},
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(send, range(16)))

    assert statuses == [201] * 16
    listed = env.owner_a.get("/api/events", params={"page_size": 50}).json()
    assert listed["total"] == 16
    assert sorted(item["chain_sequence"] for item in listed["items"]) == list(range(1, 17))
    verification = env.owner_a.get("/api/integrity/status").json()
    assert verification["status"] == "verified", verification
    assert verification["record_count"] == 16


def test_checkpoint_write_failure_blocks_ingestion_and_reconciles(organisations, monkeypatch):
    env = organisations
    organisation_id = env.identity_a["organisation"]["organisation_id"]
    device_id = "checkpoint-write-device"
    assert register_device(env.owner_a, device_id).status_code == 201
    credential = issue_credential(env.owner_a, device_id)["device_credential"]

    checkpoint_path = tenant_paths(organisation_id, "live").checkpoint
    assert env.owner_a.get("/api/integrity/status").json()["status"] == "verified"
    previous_checkpoint = checkpoint_path.read_bytes()
    original = Path.replace

    def fail_checkpoint(source, target):
        if target == checkpoint_path:
            raise OSError("simulated checkpoint file replacement failure")
        return original(source, target)

    monkeypatch.setattr(Path, "replace", fail_checkpoint)
    failed = ingest(
        env.owner_a, credential,
        event_payload(device_id, event_id=str(uuid.uuid4()), source_id="checkpoint-write", source_sequence=1),
    )
    assert failed.status_code == 503
    assert "reconciliation" in failed.json()["detail"].lower()

    preserved = env.owner_a.get("/api/events").json()
    assert preserved["total"] == 1
    assert checkpoint_path.read_bytes() == previous_checkpoint
    status = env.owner_a.get("/api/integrity/status").json()
    assert status["status"] == "integrity_failed"
    assert any(item["type"] == "checkpoint_update_pending" for item in status["violations"])

    blocked = ingest(
        env.owner_a, credential,
        event_payload(device_id, event_id=str(uuid.uuid4()), source_id="checkpoint-write", source_sequence=2),
    )
    assert blocked.status_code == 503

    monkeypatch.setattr(Path, "replace", original)
    reconciled = env.owner_a.post("/api/integrity/checkpoint/reconcile")
    assert reconciled.status_code == 200, reconciled.text
    assert reconciled.json()["status"] == "verified"
    assert reconciled.json()["record_count"] == 1
    assert env.owner_a.get("/api/events").json()["items"][0]["event_hash"] == preserved["items"][0]["event_hash"]

    accepted = ingest(
        env.owner_a, credential,
        event_payload(device_id, event_id=str(uuid.uuid4()), source_id="checkpoint-write", source_sequence=2),
    )
    assert accepted.status_code == 201
    assert env.owner_a.get("/api/events").json()["total"] == 2
    checkpoint = json.loads(tenant_paths(organisation_id, "live").checkpoint.read_text(encoding="utf-8"))
    assert checkpoint["chain_sequence"] == 2


def test_missing_checkpoint_recovery_and_shortened_tail_refusal(tenant_api):
    owner = tenant_api.client
    paths = tenant_paths(tenant_api.organisation_id)
    device = "recovery-device"
    credential = issue_credential(owner, device)["device_credential"]
    assert ingest(owner, credential, event_payload(device)).status_code == 201
    original = paths.checkpoint.read_bytes()
    paths.checkpoint.unlink()  # Isolated test vault only.
    assert ingest(owner, credential, event_payload(device)).status_code == 503
    assert not paths.checkpoint.exists()
    assert owner.post("/api/integrity/checkpoint/reconcile").json()["status"] == "verified"
    assert paths.checkpoint.read_bytes() == original
    with sqlite3.connect(paths.evidence_db) as con:
        con.execute("DELETE FROM evidence WHERE chain_sequence=1")
    con.close()
    assert ingest(owner, credential, event_payload(device)).status_code == 503
    assert owner.post("/api/integrity/checkpoint/reconcile").status_code == 409
    assert paths.checkpoint.read_bytes() == original
