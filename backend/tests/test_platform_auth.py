import hashlib
import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes.auth import router as auth_router
from app.services import auth_service, platform_store


@pytest.fixture
def auth_client(tmp_path, monkeypatch):
    database_path = tmp_path / "platform.db"
    monkeypatch.setattr(platform_store, "PLATFORM_DB_PATH", database_path)
    monkeypatch.setattr(auth_service, "AUTH_LOGIN_ATTEMPT_LIMIT", 10)
    monkeypatch.setattr(auth_service, "AUTH_SESSION_TTL_HOURS", 12)
    monkeypatch.setattr(auth_service, "AUTH_INVITATION_TTL_HOURS", 24)
    platform_store.init_platform_db()
    app = FastAPI()
    app.include_router(auth_router)
    return TestClient(app), database_path


def overseer_payload(email="owner@example.com"):
    return {
        "full_name": "Example Owner",
        "email": email,
        "password": "a-very-long-test-password",
        "confirm_password": "a-very-long-test-password",
        "organisation_name": "Example School",
        "organisation_type": "school",
    }


def test_overseer_registration_hashes_password_and_creates_private_session(auth_client):
    client, database_path = auth_client

    response = client.post("/api/auth/register-overseer", json=overseer_payload())

    assert response.status_code == 201
    result = response.json()
    assert result["user"]["role"] == "overseer"
    assert result["organisation"]["name"] == "Example School"
    assert "session_token" not in result
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    con = sqlite3.connect(database_path)
    password_hash = con.execute("SELECT password_hash FROM users").fetchone()[0]
    con.close()
    assert password_hash.startswith("$argon2id$")
    assert password_hash != "a-very-long-test-password"
    assert client.get("/api/auth/me").json()["user"]["email"] == "owner@example.com"


def test_client_invitation_is_org_scoped_single_use_and_role_limited(auth_client):
    client, database_path = auth_client
    registration = client.post("/api/auth/register-overseer", json=overseer_payload())
    csrf = registration.json()["csrf_token"]
    invitation = client.post(
        "/api/organisations/invitations",
        json={"email": "client@example.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert invitation.status_code == 201
    token = invitation.json()["invitation_token"]
    con = sqlite3.connect(database_path)
    token_hash = con.execute(
        "SELECT token_hash FROM organisation_invitations WHERE invitation_id=?",
        (invitation.json()["invitation_id"],),
    ).fetchone()[0]
    con.close()
    assert token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token_hash != token

    client_account = client.post(
        "/api/auth/register-client",
        json={
            "full_name": "Example Client",
            "email": "client@example.com",
            "password": "another-long-test-password",
            "confirm_password": "another-long-test-password",
            "invitation_token": token,
        },
    )
    assert client_account.status_code == 201
    assert client_account.json()["user"]["role"] == "client"
    assert client.get("/api/organisations/current").json()["organisation_id"] == registration.json()["organisation"]["organisation_id"]
    assert client.get("/api/organisations/members").status_code == 403
    assert client.post(
        "/api/organisations/invitations",
        json={"email": "other@example.com"},
        headers={"X-CSRF-Token": client_account.json()["csrf_token"]},
    ).status_code == 403
    replay = client.post(
        "/api/auth/register-client",
        json={
            "full_name": "Second Client",
            "email": "client@example.com",
            "password": "another-long-test-password",
            "confirm_password": "another-long-test-password",
            "invitation_token": token,
        },
    )
    assert replay.status_code == 401


def test_invitation_email_mismatch_and_expiration_are_rejected(auth_client):
    client, database_path = auth_client
    registration = client.post("/api/auth/register-overseer", json=overseer_payload())
    csrf = registration.json()["csrf_token"]
    invitation = client.post(
        "/api/organisations/invitations",
        json={"email": "invited@example.com"},
        headers={"X-CSRF-Token": csrf},
    ).json()
    body = {
        "full_name": "Wrong Person",
        "email": "other@example.com",
        "password": "another-long-test-password",
        "confirm_password": "another-long-test-password",
        "invitation_token": invitation["invitation_token"],
    }
    assert client.post("/api/auth/register-client", json=body).status_code == 403
    con = sqlite3.connect(database_path)
    con.execute(
        "UPDATE organisation_invitations SET expires_at='2000-01-01T00:00:00+00:00' WHERE invitation_id=?",
        (invitation["invitation_id"],),
    )
    con.commit()
    con.close()
    body["email"] = "invited@example.com"
    assert client.post("/api/auth/register-client", json=body).status_code == 401


def test_login_rate_limit_and_logout_revoke_server_side_session(auth_client, monkeypatch):
    client, database_path = auth_client
    client.post("/api/auth/register-overseer", json=overseer_payload())
    monkeypatch.setattr(auth_service, "AUTH_LOGIN_ATTEMPT_LIMIT", 2)
    credentials = {"email": "owner@example.com", "password": "incorrect-password"}
    assert client.post("/api/auth/login", json=credentials).status_code == 401
    assert client.post("/api/auth/login", json=credentials).status_code == 401
    assert client.post("/api/auth/login", json=credentials).status_code == 429
    monkeypatch.setattr(auth_service, "AUTH_LOGIN_ATTEMPT_LIMIT", 10)
    success = client.post(
        "/api/auth/login",
        json={"email": "OWNER@example.com", "password": "a-very-long-test-password"},
    )
    assert success.status_code == 200
    csrf = success.json()["csrf_token"]
    token = client.cookies.get(auth_service.SESSION_COOKIE_NAME)
    assert token
    logout = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert logout.status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    con = sqlite3.connect(database_path)
    revoked_at = con.execute(
        "SELECT revoked_at FROM account_sessions WHERE session_hash=?",
        (hashlib.sha256(token.encode()).hexdigest(),),
    ).fetchone()[0]
    con.close()
    assert revoked_at


def test_authenticated_mutation_requires_csrf_and_expired_session_is_rejected(auth_client, monkeypatch):
    client, database_path = auth_client
    registration = client.post("/api/auth/register-overseer", json=overseer_payload())
    assert client.post(
        "/api/organisations/invitations",
        json={"email": "no-csrf@example.com"},
    ).status_code == 403
    token = client.cookies.get(auth_service.SESSION_COOKIE_NAME)
    con = sqlite3.connect(database_path)
    con.execute(
        "UPDATE account_sessions SET expires_at='2000-01-01T00:00:00+00:00' WHERE session_hash=?",
        (hashlib.sha256(token.encode()).hexdigest(),),
    )
    con.commit()
    con.close()
    assert client.get("/api/auth/me").status_code == 401


def test_duplicate_overseer_registration_and_password_confirmation_are_rejected(auth_client):
    client, _ = auth_client
    assert client.post("/api/auth/register-overseer", json=overseer_payload()).status_code == 201
    duplicate = client.post("/api/auth/register-overseer", json=overseer_payload("OWNER@example.com"))
    assert duplicate.status_code == 409
    invalid = overseer_payload("other@example.com")
    invalid["confirm_password"] = "different-long-password"
    assert client.post("/api/auth/register-overseer", json=invalid).status_code == 422


def test_overseer_membership_queries_cannot_cross_organisations(auth_client):
    client, _ = auth_client
    first = client.post("/api/auth/register-overseer", json=overseer_payload("first@example.com")).json()
    first_members = client.get("/api/organisations/members").json()
    second = client.post("/api/auth/register-overseer", json=overseer_payload("second@example.com")).json()
    second_members = client.get("/api/organisations/members").json()

    assert first["organisation"]["organisation_id"] != second["organisation"]["organisation_id"]
    assert first_members["total"] == second_members["total"] == 1
    assert first_members["items"][0]["user_id"] != second_members["items"][0]["user_id"]
