import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import enrolment_service, ingestion, platform_store
from app.tenant_context import tenant_paths
from test_stage2_security import event_payload, invite_client, register_overseer


CODES = "/api/devices/enrolment-codes"
ENROL = "/api/devices/enrol"
HEARTBEAT = "/api/collector/heartbeat"
CLIENT_CODES = "/api/client/enrolment-codes"
REGISTRY = "/api/organisations/devices"
CREDENTIALS = "/api/organisations/device-credentials"
METADATA = {"computer_name": "Lab computer", "hostname": "shared-label",
            "operating_system": "Windows 11", "collector_version": "0.1-test"}


def issue(owner, member=None):
    response = owner.post(CODES, json={"owner_user_id": member} if member else {})
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def redeem(code):
    return TestClient(app).post(ENROL, json={"code": code, **METADATA})


def enrolled(owner, member=None):
    response = redeem(issue(owner, member)["code"])
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def device_client(result):
    return TestClient(app, headers={"X-Device-Credential": result["device_credential"]})


def test_self_enrolment_fresh_identity_verifiers_and_minimal_response(tenant_api):
    owner = tenant_api.client
    issued = issue(owner)
    response = redeem(issued["code"])
    assert response.status_code == 201
    assert "set-cookie" not in response.headers
    first = response.json()
    assert set(first) == {"device_id", "device_credential", "heartbeat_interval_seconds"}
    second = enrolled(owner)
    assert UUID(first["device_id"]) != UUID(second["device_id"])
    assert first["device_credential"] != second["device_credential"]
    history = owner.get(CODES).json()["items"]
    assert [item["status"] for item in history] == ["used", "used"]
    assert {item["owner_user_id"] for item in history} == {tenant_api.owner_user_id}
    assert owner.get(CODES, params={"include_history": False}).json()["total"] == 0
    devices = owner.get(REGISTRY).json()["items"]
    assert len(devices) == 2
    for device in devices:
        assert all(device[key] == value for key, value in METADATA.items())
        assert device["organisation_id"] == tenant_api.organisation_id
        assert device["owner_user_id"] == tenant_api.owner_user_id
        assert device["reporting_status"] == "Unknown" and device["credential_status"] == "active"
        assert device["enrolled_at"] and device["last_heartbeat"] is None
    with closing(sqlite3.connect(tenant_api.platform_path)) as con:
        digest, verifier = con.execute("SELECT code_fingerprint,code_hash FROM device_enrolment_codes WHERE code_id=?",
                                       (issued["code_id"],)).fetchone()
        assert digest == hashlib.sha256(issued["code"].encode()).hexdigest()
        assert verifier.startswith("$argon2id$")
        stored = con.execute("SELECT token_hash FROM device_credentials WHERE device_id=?", (first["device_id"],)).fetchone()[0]
        assert stored == hashlib.sha256(first["device_credential"].encode()).hexdigest()
        dump = "\n".join(con.iterdump())
        for secret in (issued["code"], first["device_credential"]):
            assert secret not in dump
        for path in (REGISTRY, CREDENTIALS, CODES, "/api/auth/me"):
            body = owner.get(path).text
            assert not any(value in body for value in (issued["code"], first["device_credential"], digest, verifier, stored))


@pytest.mark.parametrize("state", ["expired", "revoked", "used", "unknown"])
def test_unavailable_code_is_generic_and_cannot_create_a_device(tenant_api, state):
    owner = tenant_api.client
    issued = issue(owner)
    code = issued["code"]
    if state == "expired":
        with closing(sqlite3.connect(tenant_api.platform_path)) as con, con:
            con.execute("UPDATE device_enrolment_codes SET expires_at='2001-01-01T00:00:00+00:00'")
    elif state == "revoked":
        path = f"{CODES}/{issued['code_id']}/revoke"
        assert owner.post(path).json()["status"] == "revoked"
        assert owner.post(path).status_code == 200
    elif state == "used":
        assert redeem(code).status_code == 201
    else:
        code = "not-an-enrolment-code"
    rejected = redeem(code)
    assert rejected.status_code == 401 and rejected.json() == {"detail": enrolment_service.INVALID_CODE}
    assert owner.get(REGISTRY).json()["total"] == int(state == "used")
    assert owner.get(CREDENTIALS).json()["total"] == int(state == "used")


def test_simultaneous_redemption_consumes_and_audits_exactly_once(tenant_api):
    issued = issue(tenant_api.client)
    start = Barrier(6)

    def attempt(_):
        start.wait(timeout=10)
        return redeem(issued["code"]).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sorted(pool.map(attempt, range(6))) == [201] + [401] * 5
    with closing(sqlite3.connect(tenant_api.platform_path)) as con:
        assert con.execute("SELECT COUNT(*) FROM device_registry").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM device_credentials").fetchone()[0] == 1
        audit = con.execute("SELECT action,subject_id FROM platform_audit_log WHERE action LIKE 'DEVICE_%' ORDER BY audit_id").fetchall()
        device = con.execute("SELECT used_device_id FROM device_enrolment_codes WHERE used_at IS NOT NULL").fetchone()[0]
        assert audit == [("DEVICE_ENROLMENT_CODE_CREATED", issued["code_id"]), ("DEVICE_ENROLLED", device),
                         ("DEVICE_ENROLMENT_CODE_REDEEMED", issued["code_id"])]


def test_failed_redemption_transaction_can_be_retried(tenant_api):
    issued = issue(tenant_api.client)
    with closing(sqlite3.connect(tenant_api.platform_path)) as con, con:
        con.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON platform_audit_log
                       WHEN NEW.action='DEVICE_ENROLLED' BEGIN SELECT RAISE(ABORT,'test failure'); END""")
    collector = TestClient(app, raise_server_exceptions=False)
    response = collector.post(ENROL, json={"code": issued["code"]})
    assert response.status_code == 500 and issued["code"] not in response.text
    assert tenant_api.client.get(REGISTRY).json()["total"] == 0
    assert tenant_api.client.get(CREDENTIALS).json()["total"] == 0
    assert tenant_api.client.get(CODES).json()["items"][0]["status"] == "pending"
    with closing(sqlite3.connect(tenant_api.platform_path)) as con, con:
        con.execute("DROP TRIGGER fail_audit")
    assert redeem(issued["code"]).status_code == 201


def test_code_binding_role_csrf_and_cross_organisation(tenant_api):
    owner = tenant_api.client
    other = TestClient(app)
    other_user = register_overseer(other, "other@example.com", "Other organisation")
    member, identity = invite_client(owner, "assigned@example.com")
    foreign_id = other_user["user"]["user_id"]
    assert owner.post(CODES, json={"owner_user_id": foreign_id}).status_code == 403
    assert owner.post(CODES, json={"owner_user_id": "unknown"}).status_code == 403
    assert owner.post(CODES, json={"ttl_minutes": 61}).status_code == 422
    assert owner.post(CODES, json={}, headers={"X-CSRF-Token": ""}).status_code == 403
    issued = issue(owner, identity["user"]["user_id"])
    revoke = f"{CODES}/{issued['code_id']}/revoke"
    assert other.get(CODES).json()["total"] == 0
    assert other.post(revoke).status_code == 404
    assert other.post(ENROL, json={"code": issued["code"]}).status_code == 403
    assert member.post(CODES, json={}).status_code == 403
    assert member.get(CODES).status_code == 403 and member.post(revoke).status_code == 403
    collector = TestClient(app)
    assert collector.get(CODES).status_code == 401
    for field in ("organisation_id", "owner_user_id", "device_id", "hardware_serial"):
        response = collector.post(ENROL, json={"code": issued["code"], field: foreign_id})
        assert response.status_code == 422 and issued["code"] not in response.text
    assert redeem(issued["code"]).status_code == 201
    assert other.get(REGISTRY).json()["total"] == 0
    assert owner.post(revoke).status_code == 409


@pytest.mark.parametrize("account", ["assignee", "issuer"])
def test_redemption_rechecks_active_memberships(tenant_api, account):
    _, identity = invite_client(tenant_api.client, "assigned@example.com")
    member_id = identity["user"]["user_id"]
    code = issue(tenant_api.client, member_id)["code"]
    with closing(sqlite3.connect(tenant_api.platform_path)) as con, con:
        con.execute("UPDATE users SET disabled_at='2026-01-01' WHERE user_id=?",
                    (member_id if account == "assignee" else tenant_api.owner_user_id,))
    assert redeem(code).status_code == 401
    with closing(sqlite3.connect(tenant_api.platform_path)) as con:
        assert con.execute("SELECT used_at FROM device_enrolment_codes").fetchone()[0] is None


def test_guess_limit_is_persistent_and_recovers_after_window(tenant_api, monkeypatch):
    monkeypatch.setattr(enrolment_service, "ENROLMENT_ATTEMPT_LIMIT", 2)
    issued = issue(tenant_api.client)
    assert redeem("invalid-one").status_code == 401
    assert redeem("invalid-two").status_code == 401
    blocked = redeem(issued["code"])
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    with closing(sqlite3.connect(tenant_api.platform_path)) as con, con:
        assert con.execute("SELECT COUNT(*) FROM enrolment_attempts").fetchone()[0] == 2
        con.execute("UPDATE enrolment_attempts SET attempted_at='2001-01-01'")
    assert redeem(issued["code"]).status_code == 201


def test_owned_instructions_status_and_live_telemetry(tenant_api):
    owner = tenant_api.client
    member, identity = invite_client(owner, "assigned@example.com")
    peer, _ = invite_client(owner, "peer@example.com")
    issued = issue(owner, identity["user"]["user_id"])
    instructions = member.get(CLIENT_CODES).json()
    assert set(instructions["items"][0]) == {"code_id", "created_at", "expires_at"}
    assert instructions["items"][0]["code_id"] == issued["code_id"]
    assert instructions["installation_instructions"] and issued["code"] not in str(instructions)
    assert peer.get(CLIENT_CODES).json()["total"] == 0
    device = redeem(issued["code"]).json()
    device_id = device["device_id"]
    path = f"/api/client/devices/{device_id}"
    sender = device_client(device)
    assert member.get(CLIENT_CODES).json()["total"] == 0
    assert member.get(path + "/status").json()["connection_status"] == "Unknown"
    assert TestClient(app).post(HEARTBEAT, json={}).status_code == 401
    heartbeat = sender.post(HEARTBEAT, json={"collector_version": "0.2-test"})
    assert heartbeat.status_code == 200
    timestamp = heartbeat.json()["last_heartbeat"]
    status = member.get(path + "/status").json()
    assert status["connection_status"] == "Online" and status["last_heartbeat"] == timestamp
    assert member.get(path).json()["collector_version"] == "0.2-test"
    assert owner.get(REGISTRY).json()["items"][0]["reporting_status"] == "Online"
    assert owner.get("/api/dashboard/stats").json()["online_devices"] == 1
    assert owner.get("/api/devices/" + device_id).json()["last_heartbeat"] == timestamp
    assert owner.get("/api/events").json()["total"] == 0
    assert sender.post("/api/events", json=event_payload(device_id)).status_code == 201
    assert member.get(path + "/telemetry").json()["total"] == 1
    assert peer.get(path + "/telemetry").status_code == 404
    assert peer.get(path + "/status").status_code == 404
    assert peer.get("/api/client/devices").json()["total"] == 0
    with closing(sqlite3.connect(tenant_api.platform_path)) as con, con:
        con.execute("UPDATE device_registry SET last_heartbeat='2001-01-01T00:00:00+00:00'")
    assert member.get(path + "/status").json()["connection_status"] == "Not reporting"


def test_impersonation_revocation_and_original_evidence_preservation(tenant_api):
    owner = tenant_api.client
    initial = enrolled(owner)
    original = device_client(initial)
    assert original.post("/api/events", json=event_payload(initial["device_id"])).status_code == 201
    records = owner.get("/api/events").json()["items"]
    path = tenant_paths(tenant_api.organisation_id).checkpoint
    checkpoint = path.read_bytes()
    other = enrolled(owner)
    sender = device_client(other)
    assert sender.post(HEARTBEAT, json={"device_id": initial["device_id"]}).status_code == 422
    assert sender.post("/api/events", json=event_payload(initial["device_id"])).status_code == 403
    assert sender.post(HEARTBEAT, json={"hostname": METADATA["hostname"]}).status_code == 200
    assert owner.get("/api/devices/" + initial["device_id"]).json()["last_heartbeat"] is None
    for url in (CODES, REGISTRY, CREDENTIALS, "/api/events", "/api/auth/me", "/api/reports"):
        assert sender.get(url).status_code == 401
    assert sender.post(CODES, json={}).status_code == 401
    credential = owner.get(CREDENTIALS, params={"device_id": other["device_id"]}).json()["items"][0]
    assert owner.post(f"{CREDENTIALS}/{credential['credential_id']}/revoke").status_code == 200
    assert sender.post(HEARTBEAT, json={}).status_code == 401
    assert sender.post("/api/events", json=event_payload(other["device_id"])).status_code == 401
    assert path.read_bytes() == checkpoint
    assert owner.get("/api/events").json()["items"] == records
    assert owner.get("/api/integrity/status").json()["status"] == "verified"


def test_existing_platform_registry_upgrades_without_changing_old_device(tenant_api):
    owner = tenant_api.client
    owner.post(REGISTRY, json={"device_id": "old-device"}).raise_for_status()
    secret = owner.post(CREDENTIALS, json={"device_id": "old-device"}).json()["device_credential"]
    with closing(sqlite3.connect(tenant_api.platform_path)) as con, con:
        for column in ("computer_name", "hostname", "operating_system", "collector_version",
                       "last_heartbeat", "enrolment_code_id", "enrolled_at"):
            con.execute(f"ALTER TABLE device_registry DROP COLUMN {column}")
        con.execute("DROP TABLE device_enrolment_codes")
        con.execute("DROP TABLE enrolment_attempts")
    platform_store.init_platform_db()
    platform_store.init_platform_db()
    row = owner.get(REGISTRY).json()["items"][0]
    assert row["device_id"] == "old-device" and row["owner_user_id"] == tenant_api.owner_user_id
    assert row["enrolled_at"] is None and row["hostname"] is None
    assert device_client({"device_credential": secret}).post("/api/events", json=event_payload("old-device")).status_code == 201
    assert enrolled(owner)["device_id"] != "old-device"


def test_collector_request_bounds_and_heartbeat_quota(tenant_api, monkeypatch):
    sender = device_client(enrolled(tenant_api.client))
    oversized_json = b'{"computer_name":"' + b"a" * 70000 + b'"}'
    streamed = sender.post(HEARTBEAT, content=iter([oversized_json]), headers={"Content-Type": "application/json"})
    assert streamed.status_code == 413
    monkeypatch.setattr(ingestion, "INGEST_RATE_LIMIT_PER_MINUTE", 1)
    assert sender.post(HEARTBEAT, json={}).status_code == 200
    assert sender.post(HEARTBEAT, json={}).status_code == 429
