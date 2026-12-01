import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hmac import compare_digest

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerifyMismatchError

from ..config import (
    AUTH_INVITATION_TTL_HOURS,
    AUTH_LOGIN_ATTEMPT_LIMIT,
    AUTH_LOGIN_WINDOW_MINUTES,
    AUTH_SESSION_TTL_HOURS,
    COLLECTOR_OFFLINE_AFTER_SECONDS,
    CORS_ORIGINS,
)
from ..auth_schemas import normalize_email, validate_full_name
from .platform_store import connect_platform_db


SESSION_COOKIE_NAME = "sentinel_session"
PASSWORD_HASHER = PasswordHasher(type=Type.ID)
DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash("not-a-real-password-for-timing")


class AuthError(RuntimeError):
    status_code = 400


class AuthUnauthorized(AuthError):
    status_code = 401


class AuthForbidden(AuthError):
    status_code = 403


class AuthConflict(AuthError):
    status_code = 409


class AuthNotFound(AuthError):
    status_code = 404


class AuthRateLimited(AuthError):
    status_code = 429


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    email: str
    full_name: str
    organisation_id: str
    organisation_name: str
    role: str
    session_hash: str
    csrf_token: str


@dataclass(frozen=True)
class AuthenticatedDevice:
    organisation_id: str
    device_id: str


def _now():
    return datetime.now(timezone.utc)


def _iso(value):
    return value.astimezone(timezone.utc).isoformat()


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _audit(con, organisation_id, actor_user_id, action, subject_id=None):
    con.execute(
        """INSERT INTO platform_audit_log(
             organisation_id,actor_user_id,action,subject_id,created_at
           ) VALUES(?,?,?,?,?)""",
        (organisation_id, actor_user_id, action, subject_id, _iso(_now())),
    )


def _create_session(con, user_id, organisation_id):
    raw_session = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    now = _now()
    expires = now + timedelta(hours=AUTH_SESSION_TTL_HOURS)
    session_hash = _hash(raw_session)
    con.execute(
        """INSERT INTO account_sessions(
             session_hash,user_id,organisation_id,csrf_token,created_at,expires_at
           ) VALUES(?,?,?,?,?,?)""",
        (session_hash, user_id, organisation_id, csrf_token, _iso(now), _iso(expires)),
    )
    return raw_session, csrf_token, expires


def _public_identity(con, user_id, organisation_id):
    row = con.execute(
        """SELECT u.user_id,u.email,u.full_name,o.organisation_id,
                  o.name AS organisation_name,m.role
           FROM users u
           JOIN organisation_memberships m ON m.user_id=u.user_id
           JOIN organisations o ON o.organisation_id=m.organisation_id
           WHERE u.user_id=? AND o.organisation_id=? AND u.disabled_at IS NULL""",
        (user_id, organisation_id),
    ).fetchone()
    if not row:
        raise AuthUnauthorized("Account membership is unavailable.")
    return dict(row)


def create_overseer(data):
    email = normalize_email(data.email)
    full_name = validate_full_name(data.full_name)
    user_id, organisation_id = str(uuid.uuid4()), str(uuid.uuid4())
    membership_id = str(uuid.uuid4())
    now = _iso(_now())
    password_hash = PASSWORD_HASHER.hash(data.password)
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise AuthConflict("An account already exists for this email.")
        con.execute(
            """INSERT INTO users(user_id,email,full_name,password_hash,created_at)
               VALUES(?,?,?,?,?)""",
            (user_id, email, full_name, password_hash, now),
        )
        con.execute(
            """INSERT INTO organisations(
                 organisation_id,name,organisation_type,created_by,created_at
               ) VALUES(?,?,?,?,?)""",
            (organisation_id, data.organisation_name.strip(), data.organisation_type, user_id, now),
        )
        con.execute(
            """INSERT INTO organisation_memberships(
                 membership_id,organisation_id,user_id,role,created_at
               ) VALUES(?,?,?,?,?)""",
            (membership_id, organisation_id, user_id, "overseer", now),
        )
        raw_session, csrf_token, expires = _create_session(con, user_id, organisation_id)
        _audit(con, organisation_id, user_id, "OVERSEER_REGISTERED", user_id)
        con.commit()
        return {
            "identity": _public_identity(con, user_id, organisation_id),
            "session_token": raw_session,
            "csrf_token": csrf_token,
            "expires_at": _iso(expires),
        }
    finally:
        con.close()


def create_invitation(email, actor: AuthenticatedUser):
    normalized = normalize_email(email)
    raw_token = secrets.token_urlsafe(32)
    now = _now()
    expires = now + timedelta(hours=AUTH_INVITATION_TTL_HOURS)
    invitation_id = str(uuid.uuid4())
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            """INSERT INTO organisation_invitations(
                 invitation_id,organisation_id,email,token_hash,invited_by,
                 created_at,expires_at
               ) VALUES(?,?,?,?,?,?,?)""",
            (
                invitation_id, actor.organisation_id, normalized, _hash(raw_token),
                actor.user_id, _iso(now), _iso(expires),
            ),
        )
        _audit(con, actor.organisation_id, actor.user_id, "CLIENT_INVITED", invitation_id)
        con.commit()
    finally:
        con.close()
    return {
        "invitation_id": invitation_id,
        "email": normalized,
        "invitation_token": raw_token,
        "expires_at": _iso(expires),
        "single_use": True,
    }


DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _validated_device_id(device_id):
    cleaned = (device_id or "").strip()
    if not DEVICE_ID_PATTERN.fullmatch(cleaned):
        raise AuthError("A valid device ID is required.")
    return cleaned


def _validated_display_name(value, fallback):
    cleaned = " ".join((value or "").split())
    if not cleaned:
        return fallback
    if len(cleaned) > 120 or any(ord(character) < 32 for character in cleaned):
        raise AuthError("The device display name is not valid.")
    return cleaned


def _membership_role(con, organisation_id, user_id):
    row = con.execute(
        """SELECT m.role FROM organisation_memberships m
           JOIN users u ON u.user_id=m.user_id
           WHERE m.organisation_id=? AND m.user_id=? AND u.disabled_at IS NULL""",
        (organisation_id, user_id),
    ).fetchone()
    return row["role"] if row else None


def _registry_row(con, device_id):
    row = con.execute(
        "SELECT * FROM device_registry WHERE device_id=?", (device_id,),
    ).fetchone()
    return dict(row) if row else None


def _ensure_registry_row(
    con, organisation_id, device_id, display_name=None, owner_user_id=None,
    registration_status="registered", *, new_only=False,
):
    existing = _registry_row(con, device_id)
    now = _iso(_now())
    if existing:
        if new_only:
            raise AuthConflict("Device identity unavailable. Retry enrolment.")
        if existing["organisation_id"] != organisation_id:
            raise AuthConflict("This device ID is already registered to another organisation.")
        if display_name is not None:
            con.execute(
                "UPDATE device_registry SET display_name=?,updated_at=? WHERE device_id=?",
                (_validated_display_name(display_name, existing["display_name"]), now, device_id),
            )
        return _registry_row(con, device_id)
    if owner_user_id is not None and _membership_role(con, organisation_id, owner_user_id) is None:
        raise AuthForbidden("The selected device owner is not a member of this organisation.")
    con.execute(
        """INSERT INTO device_registry(
             device_id,organisation_id,owner_user_id,display_name,registration_status,
             credential_status,created_at,updated_at
           ) VALUES(?,?,?,?,?,'unissued',?,?)""",
        (
            device_id, organisation_id, owner_user_id,
            _validated_display_name(display_name, device_id), registration_status, now, now,
        ),
    )
    return _registry_row(con, device_id)


def _read_registry(con, organisation_id, device_id=None, owner_user_id=None):
    query = """SELECT r.device_id,r.organisation_id,r.owner_user_id,r.display_name,
                  r.registration_status,r.created_at,r.updated_at,
                  COALESCE((SELECT CASE WHEN c.expires_at<=? THEN 'expired' ELSE 'active' END
                            FROM device_credentials c WHERE c.organisation_id=r.organisation_id
                            AND c.device_id=r.device_id AND c.revoked_at IS NULL
                            ORDER BY c.created_at DESC LIMIT 1),r.credential_status) AS credential_status,
                  r.computer_name,r.hostname,r.operating_system,r.collector_version,
                  r.last_heartbeat,r.enrolment_code_id,r.enrolled_at,
                  u.full_name AS owner_full_name,u.email AS owner_email
           FROM device_registry r
           LEFT JOIN users u ON u.user_id=r.owner_user_id
           WHERE r.organisation_id=?"""
    params = [_iso(_now()), organisation_id]
    if owner_user_id is not None:
        query += " AND r.owner_user_id=?"
        params.append(owner_user_id)
    if device_id is not None:
        query += " AND r.device_id=?"
        params.append(device_id)
    return [dict(row) for row in con.execute(query + " ORDER BY r.display_name,r.device_id", params)]


def _registry_public(con, organisation_id, device_id):
    items = _read_registry(con, organisation_id, device_id)
    return items[0] if items else None


def _credential_status(row):
    if row["revoked_at"]:
        return "revoked"
    if row["expires_at"] and row["expires_at"] <= _iso(_now()):
        return "expired"
    return "active"


def reporting_status_for_heartbeat(last_heartbeat):
    if not last_heartbeat:
        return "Unknown"
    try:
        heartbeat = datetime.fromisoformat(str(last_heartbeat).replace("Z", "+00:00"))
        age = (_now() - heartbeat).total_seconds()
    except (TypeError, ValueError):
        return "Unknown"
    return "Online" if age <= COLLECTOR_OFFLINE_AFTER_SECONDS else "Not reporting"


def _refresh_registry_credential_status(con, organisation_id, device_id):
    rows = con.execute(
        """SELECT revoked_at,expires_at FROM device_credentials
           WHERE organisation_id=? AND device_id=?""",
        (organisation_id, device_id),
    ).fetchall()
    statuses = {_credential_status(row) for row in rows}
    if "active" in statuses:
        status = "active"
    elif "expired" in statuses:
        status = "expired"
    elif "revoked" in statuses:
        status = "revoked"
    else:
        status = "unissued"
    con.execute(
        """UPDATE device_registry SET credential_status=?,updated_at=?
           WHERE organisation_id=? AND device_id=?""",
        (status, _iso(_now()), organisation_id, device_id),
    )
    return status


def register_device(actor: AuthenticatedUser, device_id, display_name=None, owner_user_id=None):
    device_id = _validated_device_id(device_id)
    owner = owner_user_id or actor.user_id
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        if _membership_role(con, actor.organisation_id, owner) is None:
            raise AuthForbidden("The selected device owner is not a member of this organisation.")
        existing = _registry_row(con, device_id)
        if existing and existing["organisation_id"] != actor.organisation_id:
            raise AuthConflict("This device ID is already registered to another organisation.")
        if existing:
            if owner_user_id is not None and existing["owner_user_id"] != owner:
                raise AuthConflict("This device is already registered; use the ownership update endpoint.")
            con.execute(
                "UPDATE device_registry SET display_name=?,updated_at=? WHERE device_id=?",
                (_validated_display_name(display_name, existing["display_name"]), _iso(_now()), device_id),
            )
        else:
            _ensure_registry_row(
                con, actor.organisation_id, device_id, display_name, owner,
                registration_status="registered",
            )
            _audit(con, actor.organisation_id, actor.user_id, "DEVICE_REGISTERED", device_id)
        con.commit()
        return _registry_public(con, actor.organisation_id, device_id)
    finally:
        con.close()


def assign_device_owner(actor: AuthenticatedUser, device_id, owner_user_id, display_name=None):
    device_id = _validated_device_id(device_id)
    if owner_user_id is not None:
        owner_user_id = owner_user_id.strip() or None
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        if owner_user_id is not None and _membership_role(con, actor.organisation_id, owner_user_id) is None:
            raise AuthForbidden("The selected device owner is not a member of this organisation.")
        existing = _registry_row(con, device_id)
        if existing and existing["organisation_id"] != actor.organisation_id:
            raise AuthNotFound("Device not found.")
        if not existing:
            _ensure_registry_row(
                con, actor.organisation_id, device_id, display_name, None,
                registration_status="legacy",
            )
            existing = _registry_row(con, device_id)
        previous_owner = existing["owner_user_id"]
        now = _iso(_now())
        con.execute(
            """UPDATE device_registry
               SET owner_user_id=?,display_name=?,updated_at=?
               WHERE organisation_id=? AND device_id=?""",
            (
                owner_user_id,
                _validated_display_name(display_name, existing["display_name"]),
                now, actor.organisation_id, device_id,
            ),
        )
        if owner_user_id is None:
            action = "DEVICE_OWNER_UNASSIGNED"
        elif previous_owner is None:
            action = "DEVICE_OWNER_ASSIGNED"
        elif previous_owner != owner_user_id:
            action = "DEVICE_OWNER_REASSIGNED"
        else:
            action = "DEVICE_OWNER_CONFIRMED"
        _audit(con, actor.organisation_id, actor.user_id, action, device_id)
        con.commit()
        return _registry_public(con, actor.organisation_id, device_id)
    finally:
        con.close()


def update_device_display_name(actor: AuthenticatedUser, device_id, display_name):
    device_id = _validated_device_id(device_id)
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        existing = _registry_row(con, device_id)
        if not existing or existing["organisation_id"] != actor.organisation_id:
            raise AuthNotFound("Device not found.")
        con.execute(
            "UPDATE device_registry SET display_name=?,updated_at=? WHERE device_id=?",
            (_validated_display_name(display_name, existing["display_name"]), _iso(_now()), device_id),
        )
        _audit(con, actor.organisation_id, actor.user_id, "DEVICE_DETAILS_UPDATED", device_id)
        con.commit()
        return _registry_public(con, actor.organisation_id, device_id)
    finally:
        con.close()


def list_device_registry(organisation_id, *, device_id=None, owner_user_id=None):
    con = connect_platform_db()
    try:
        return _read_registry(con, organisation_id, device_id, owner_user_id)
    finally:
        con.close()


def list_device_credentials(actor: AuthenticatedUser, device_id=None):
    con = connect_platform_db()
    try:
        query = """SELECT credential_id,device_id,created_at,expires_at,revoked_at,
                          revoked_by,rotated_from,last_used_at
                   FROM device_credentials WHERE organisation_id=?"""
        params = [actor.organisation_id]
        if device_id:
            query += " AND device_id=?"
            params.append(_validated_device_id(device_id))
        query += " ORDER BY created_at DESC"
        rows = con.execute(query, params).fetchall()
        return [
            {
                **dict(row),
                "status": _credential_status(row),
                "secret_available": False,
            }
            for row in rows
        ]
    finally:
        con.close()


def _insert_device_credential(con, organisation_id, device_id, created_by, now):
    raw_token = secrets.token_urlsafe(40)
    credential_id = str(uuid.uuid4())
    con.execute(
        """UPDATE device_credentials SET revoked_at=?,revoked_by=?
           WHERE organisation_id=? AND device_id=? AND revoked_at IS NULL""",
        (_iso(now), created_by, organisation_id, device_id),
    )
    con.execute(
        """INSERT INTO device_credentials(
             credential_id,organisation_id,device_id,token_hash,created_by,created_at
           ) VALUES(?,?,?,?,?,?)""",
        (
            credential_id, organisation_id, device_id, _hash(raw_token),
            created_by, _iso(now),
        ),
    )
    _refresh_registry_credential_status(con, organisation_id, device_id)
    return raw_token, credential_id


def create_device_credential(device_id, actor: AuthenticatedUser):
    device_id = _validated_device_id(device_id)
    now = _now()
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        existing = _registry_row(con, device_id)
        if existing and existing["organisation_id"] != actor.organisation_id:
            raise AuthNotFound("Device not found.")
        _ensure_registry_row(con, actor.organisation_id, device_id)
        raw_token, credential_id = _insert_device_credential(
            con, actor.organisation_id, device_id, actor.user_id, now,
        )
        _audit(con, actor.organisation_id, actor.user_id, "DEVICE_CREDENTIAL_ISSUED", device_id)
        con.commit()
    finally:
        con.close()
    return {
        "credential_id": credential_id,
        "device_id": device_id,
        "device_credential": raw_token,
        "created_at": _iso(now),
        "shown_once": True,
    }


def revoke_device_credential(actor: AuthenticatedUser, credential_id):
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            """SELECT * FROM device_credentials
               WHERE credential_id=? AND organisation_id=?""",
            (credential_id, actor.organisation_id),
        ).fetchone()
        if not row:
            raise AuthNotFound("Device credential not found.")
        if not row["revoked_at"]:
            now = _iso(_now())
            con.execute(
                """UPDATE device_credentials SET revoked_at=?,revoked_by=?
                   WHERE credential_id=? AND organisation_id=? AND revoked_at IS NULL""",
                (now, actor.user_id, credential_id, actor.organisation_id),
            )
            _refresh_registry_credential_status(con, actor.organisation_id, row["device_id"])
            _audit(
                con, actor.organisation_id, actor.user_id,
                "DEVICE_CREDENTIAL_REVOKED", row["device_id"],
            )
        con.commit()
        updated = con.execute(
            """SELECT credential_id,device_id,created_at,expires_at,revoked_at,revoked_by
               FROM device_credentials WHERE credential_id=?""",
            (credential_id,),
        ).fetchone()
        return {**dict(updated), "status": _credential_status(updated), "secret_available": False}
    finally:
        con.close()


def rotate_device_credential(actor: AuthenticatedUser, credential_id):
    raw_token = secrets.token_urlsafe(40)
    new_credential_id = str(uuid.uuid4())
    now = _now()
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            """SELECT * FROM device_credentials
               WHERE credential_id=? AND organisation_id=?""",
            (credential_id, actor.organisation_id),
        ).fetchone()
        if not row:
            raise AuthNotFound("Device credential not found.")
        if row["revoked_at"]:
            raise AuthConflict("A revoked device credential cannot be rotated. Issue a new credential.")
        con.execute(
            """UPDATE device_credentials SET revoked_at=?,revoked_by=?
               WHERE credential_id=? AND organisation_id=? AND revoked_at IS NULL""",
            (_iso(now), actor.user_id, credential_id, actor.organisation_id),
        )
        con.execute(
            """INSERT INTO device_credentials(
                 credential_id,organisation_id,device_id,token_hash,created_by,created_at,rotated_from
               ) VALUES(?,?,?,?,?,?,?)""",
            (
                new_credential_id, actor.organisation_id, row["device_id"],
                _hash(raw_token), actor.user_id, _iso(now), credential_id,
            ),
        )
        _refresh_registry_credential_status(con, actor.organisation_id, row["device_id"])
        _audit(
            con, actor.organisation_id, actor.user_id,
            "DEVICE_CREDENTIAL_ROTATED", row["device_id"],
        )
        con.commit()
    finally:
        con.close()
    return {
        "credential_id": new_credential_id,
        "previous_credential_id": credential_id,
        "device_id": row["device_id"],
        "device_credential": raw_token,
        "created_at": _iso(now),
        "shown_once": True,
    }


def validate_device_credential(con, raw_token):
    if not raw_token:
        raise AuthUnauthorized("A device credential is required.")
    row = con.execute(
        """SELECT c.credential_id,c.organisation_id,c.device_id,c.expires_at,c.revoked_at,
                  r.organisation_id AS registry_org,r.registration_status
           FROM device_credentials c LEFT JOIN device_registry r ON r.device_id=c.device_id
           WHERE c.token_hash=?""",
        (_hash(raw_token),),
    ).fetchone()
    if (not row or _credential_status(row) != "active" or row["registration_status"] == "disabled"
            or row["registry_org"] not in (None, row["organisation_id"])):
        raise AuthUnauthorized("The device credential is invalid or revoked.")
    con.execute("UPDATE device_credentials SET last_used_at=? WHERE credential_id=?",
                (_iso(_now()), row["credential_id"]))
    return AuthenticatedDevice(organisation_id=row["organisation_id"], device_id=row["device_id"])


def authenticate_device_credential(raw_token):
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        device = validate_device_credential(con, raw_token)
        con.commit()
        return device
    finally:
        con.close()


def register_client(data):
    email = normalize_email(data.email)
    full_name = validate_full_name(data.full_name)
    token_hash = _hash(data.invitation_token)
    user_id = str(uuid.uuid4())
    membership_id = str(uuid.uuid4())
    password_hash = PASSWORD_HASHER.hash(data.password)
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        invitation = con.execute(
            """SELECT * FROM organisation_invitations
               WHERE token_hash=? AND accepted_at IS NULL""",
            (token_hash,),
        ).fetchone()
        if not invitation:
            raise AuthUnauthorized("The invitation is invalid, expired or already used.")
        if invitation["expires_at"] <= _iso(_now()):
            raise AuthUnauthorized("The invitation is invalid, expired or already used.")
        if not compare_digest(invitation["email"], email):
            raise AuthForbidden("The invitation was issued to a different email address.")
        if con.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise AuthConflict("An account already exists for this email.")
        now = _iso(_now())
        con.execute(
            """INSERT INTO users(user_id,email,full_name,password_hash,created_at)
               VALUES(?,?,?,?,?)""",
            (user_id, email, full_name, password_hash, now),
        )
        con.execute(
            """INSERT INTO organisation_memberships(
                 membership_id,organisation_id,user_id,role,created_at
               ) VALUES(?,?,?,?,?)""",
            (membership_id, invitation["organisation_id"], user_id, "client", now),
        )
        con.execute(
            "UPDATE organisation_invitations SET accepted_at=? WHERE invitation_id=? AND accepted_at IS NULL",
            (now, invitation["invitation_id"]),
        )
        raw_session, csrf_token, expires = _create_session(
            con, user_id, invitation["organisation_id"],
        )
        _audit(con, invitation["organisation_id"], user_id, "CLIENT_INVITATION_ACCEPTED", user_id)
        con.commit()
        return {
            "identity": _public_identity(con, user_id, invitation["organisation_id"]),
            "session_token": raw_session,
            "csrf_token": csrf_token,
            "expires_at": _iso(expires),
        }
    finally:
        con.close()


def login(email, password, remote_address):
    normalized = normalize_email(email)
    email_hash = _hash(normalized)
    ip_hash = _hash(remote_address or "unknown")
    now = _now()
    cutoff = _iso(now - timedelta(minutes=AUTH_LOGIN_WINDOW_MINUTES))
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        count = con.execute(
            """SELECT COUNT(*) FROM login_attempts
               WHERE attempted_at>=? AND (email_hash=? OR ip_hash=?)""",
            (cutoff, email_hash, ip_hash),
        ).fetchone()[0]
        if count >= AUTH_LOGIN_ATTEMPT_LIMIT:
            con.rollback()
            raise AuthRateLimited("Too many login attempts. Try again later.")
        user = con.execute(
            """SELECT u.user_id,u.email,u.full_name,u.password_hash,m.organisation_id
               FROM users u
               JOIN organisation_memberships m ON m.user_id=u.user_id
               WHERE u.email=? AND u.disabled_at IS NULL
               ORDER BY m.created_at,m.membership_id LIMIT 1""",
            (normalized,),
        ).fetchone()
        try:
            PASSWORD_HASHER.verify(
                user["password_hash"] if user else DUMMY_PASSWORD_HASH,
                password,
            )
            valid = user is not None
        except VerifyMismatchError:
            valid = False
        if not valid:
            con.execute(
                "INSERT INTO login_attempts(email_hash,ip_hash,attempted_at) VALUES(?,?,?)",
                (email_hash, ip_hash, _iso(now)),
            )
            con.commit()
            raise AuthUnauthorized("Email or password is incorrect.")
        con.execute(
            "DELETE FROM login_attempts WHERE email_hash=? OR ip_hash=?",
            (email_hash, ip_hash),
        )
        raw_session, csrf_token, expires = _create_session(
            con, user["user_id"], user["organisation_id"],
        )
        _audit(con, user["organisation_id"], user["user_id"], "USER_LOGIN", user["user_id"])
        con.commit()
        return {
            "identity": _public_identity(con, user["user_id"], user["organisation_id"]),
            "session_token": raw_session,
            "csrf_token": csrf_token,
            "expires_at": _iso(expires),
        }
    finally:
        con.close()


def authenticate(session_token):
    if not session_token:
        raise AuthUnauthorized("Sign in is required.")
    session_hash = _hash(session_token)
    con = connect_platform_db()
    try:
        row = con.execute(
            """SELECT s.session_hash,s.csrf_token,s.expires_at,s.revoked_at,
                      u.user_id,u.email,u.full_name,u.disabled_at,
                      o.organisation_id,o.name AS organisation_name,m.role
               FROM account_sessions s
               JOIN users u ON u.user_id=s.user_id
               JOIN organisations o ON o.organisation_id=s.organisation_id
               JOIN organisation_memberships m
                 ON m.user_id=s.user_id AND m.organisation_id=s.organisation_id
               WHERE s.session_hash=?""",
            (session_hash,),
        ).fetchone()
        if (
            not row or row["revoked_at"] or row["disabled_at"]
            or row["expires_at"] <= _iso(_now())
        ):
            raise AuthUnauthorized("Sign in is required.")
        return AuthenticatedUser(
            user_id=row["user_id"],
            email=row["email"],
            full_name=row["full_name"],
            organisation_id=row["organisation_id"],
            organisation_name=row["organisation_name"],
            role=row["role"],
            session_hash=row["session_hash"],
            csrf_token=row["csrf_token"],
        )
    finally:
        con.close()


def logout(user: AuthenticatedUser):
    con = connect_platform_db()
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "UPDATE account_sessions SET revoked_at=? WHERE session_hash=? AND revoked_at IS NULL",
            (_iso(_now()), user.session_hash),
        )
        _audit(con, user.organisation_id, user.user_id, "USER_LOGOUT", user.user_id)
        con.commit()
    finally:
        con.close()


def organisation_members(organisation_id):
    con = connect_platform_db()
    try:
        rows = con.execute(
            """SELECT u.user_id,u.email,u.full_name,m.role,m.created_at AS joined_at
               FROM organisation_memberships m
               JOIN users u ON u.user_id=m.user_id
               WHERE m.organisation_id=? AND u.disabled_at IS NULL
               ORDER BY m.created_at,u.email""",
            (organisation_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        con.close()


def validate_csrf(user: AuthenticatedUser, token):
    if not token or not compare_digest(user.csrf_token, token):
        raise AuthForbidden("A valid CSRF token is required.")


def validate_origin(origin):
    if origin and origin not in CORS_ORIGINS:
        raise AuthForbidden("Request origin is not allowed.")
