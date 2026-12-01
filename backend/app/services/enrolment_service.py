import secrets
import uuid
from contextlib import closing
from datetime import timedelta

from argon2.exceptions import VerificationError

from ..config import (
    COLLECTOR_HEARTBEAT_INTERVAL_SECONDS, ENROLMENT_ATTEMPT_LIMIT,
    ENROLMENT_ATTEMPT_WINDOW_MINUTES, ENROLMENT_CODE_TTL_MINUTES,
)
from .auth_service import (
    PASSWORD_HASHER, AuthConflict, AuthForbidden, AuthNotFound, AuthRateLimited,
    AuthUnauthorized, _audit, _ensure_registry_row, _hash, _insert_device_credential,
    _iso, _membership_role, _now, validate_device_credential,
)
from .platform_store import connect_platform_db
from .ingestion import check_rate_limit


INVALID_CODE = "The enrolment code is invalid, expired or unavailable."
CODE_LIST = """SELECT c.code_id,c.owner_user_id,u.full_name AS owner_full_name,
                      c.created_at,c.expires_at,c.revoked_at,c.used_at,c.used_device_id
               FROM device_enrolment_codes c JOIN users u ON u.user_id=c.owner_user_id
               WHERE c.organisation_id=?"""
INSTALLATION_INSTRUCTIONS = [
    "There is no Windows collector installer in Stage 3. No installation is required to view this portal.",
    "When your organisation supplies an approved collector, confirm the computer and the HTTPS server address with your Overseer before installing it.",
    "Enter the code shared privately by your Overseer on that computer. Never enter your account password into a collector.",
    "After enrolment, check My Devices and Connection Status for the first heartbeat. Ask your Overseer for a new code if yours expires.",
]


def create_enrolment_code(actor, data):
    owner = data.owner_user_id or actor.user_id
    ttl = data.ttl_minutes or ENROLMENT_CODE_TTL_MINUTES
    code_id = str(uuid.uuid4())
    code = "ST-" + secrets.token_urlsafe(32)
    verifier = PASSWORD_HASHER.hash(code)
    with closing(connect_platform_db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if not _membership_role(con, actor.organisation_id, owner):
            raise AuthForbidden("Select an active member of this organisation.")
        now = _now()
        expires = _iso(now + timedelta(minutes=ttl))
        con.execute(
            """INSERT INTO device_enrolment_codes
               (code_id,organisation_id,owner_user_id,created_by,code_fingerprint,
                code_hash,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?)""",
            (code_id, actor.organisation_id, owner, actor.user_id, _hash(code),
             verifier, _iso(now), expires),
        )
        _audit(con, actor.organisation_id, actor.user_id, "DEVICE_ENROLMENT_CODE_CREATED", code_id)
    return {"code_id": code_id, "code": code, "owner_user_id": owner, "expires_at": expires}


def _status(row, now):
    if row["used_at"]:
        return "used"
    if row["revoked_at"]:
        return "revoked"
    return "expired" if row["expires_at"] <= now else "pending"


def list_enrolment_codes(actor, include_history=True):
    query = CODE_LIST
    params = [actor.organisation_id]
    now = _iso(_now())
    if not include_history:
        query += " AND c.used_at IS NULL AND c.revoked_at IS NULL AND c.expires_at>?"
        params.append(now)
    with closing(connect_platform_db()) as con:
        rows = con.execute(query + " ORDER BY c.created_at DESC", params)
        items = [{**dict(row), "status": _status(row, now)} for row in rows]
    return {"items": items, "total": len(items)}


def list_member_pending_enrolments(user):
    with closing(connect_platform_db()) as con:
        rows = con.execute(
            """SELECT code_id,created_at,expires_at FROM device_enrolment_codes
               WHERE organisation_id=? AND owner_user_id=? AND revoked_at IS NULL
                 AND used_at IS NULL AND expires_at>? ORDER BY created_at DESC""",
            (user.organisation_id, user.user_id, _iso(_now())),
        )
        items = [dict(row) for row in rows]
    return {"items": items, "total": len(items), "installation_instructions": INSTALLATION_INSTRUCTIONS}


def revoke_enrolment_code(actor, code_id):
    with closing(connect_platform_db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(CODE_LIST + " AND c.code_id=?", (actor.organisation_id, code_id)).fetchone()
        if not row:
            raise AuthNotFound("Enrolment code not found.")
        now = _iso(_now())
        state = _status(row, now)
        if state == "pending":
            con.execute("UPDATE device_enrolment_codes SET revoked_at=?,revoked_by=? WHERE code_id=?",
                        (now, actor.user_id, code_id))
            _audit(con, actor.organisation_id, actor.user_id, "DEVICE_ENROLMENT_CODE_REVOKED", code_id)
        elif state != "revoked":
            raise AuthConflict("Only pending enrolment codes can be revoked.")
    return {"code_id": code_id, "status": "revoked"}


def _valid_code(row, code, now):
    if not row or _status(row, now) != "pending":
        return False
    try:
        return PASSWORD_HASHER.verify(row["code_hash"], code)
    except VerificationError:
        return False


def redeem_enrolment_code(data, remote_address):
    ip_hash = _hash(remote_address or "unknown")
    code = data.code.get_secret_value().strip()
    with closing(connect_platform_db()) as con, con:
        # The quota, membership, device, credential, consumption and audits all
        # see the same writer transaction, including across server processes.
        con.execute("BEGIN IMMEDIATE")
        now = _now()
        cutoff = _iso(now - timedelta(minutes=ENROLMENT_ATTEMPT_WINDOW_MINUTES))
        con.execute("DELETE FROM enrolment_attempts WHERE attempted_at<?", (cutoff,))
        failures = con.execute("SELECT COUNT(*) FROM enrolment_attempts WHERE ip_hash=?", (ip_hash,)).fetchone()[0]
        if failures >= ENROLMENT_ATTEMPT_LIMIT:
            raise AuthRateLimited("Too many enrolment attempts. Try again later.")
        row = con.execute("SELECT * FROM device_enrolment_codes WHERE code_fingerprint=?",
                          (_hash(code),)).fetchone()
        if not _valid_code(row, code, _iso(now)):
            con.execute("INSERT INTO enrolment_attempts(ip_hash,attempted_at) VALUES(?,?)", (ip_hash, _iso(now)))
            con.commit()  # Persist the failed attempt before reporting rejection.
            raise AuthUnauthorized(INVALID_CODE)
        org, owner, issuer = row["organisation_id"], row["owner_user_id"], row["created_by"]
        if not _membership_role(con, org, owner) or _membership_role(con, org, issuer) != "overseer":
            raise AuthUnauthorized(INVALID_CODE)
        device_id = str(uuid.uuid4())
        now = _now()
        consumed = con.execute(
            """UPDATE device_enrolment_codes SET used_at=?,used_device_id=?
               WHERE code_id=? AND used_at IS NULL AND revoked_at IS NULL AND expires_at>?""",
            (_iso(now), device_id, row["code_id"], _iso(now)),
        )
        if consumed.rowcount != 1:
            raise AuthUnauthorized(INVALID_CODE)
        _ensure_registry_row(con, org, device_id, data.computer_name or data.hostname, owner, new_only=True)
        con.execute(
            """UPDATE device_registry SET computer_name=?,hostname=?,operating_system=?,collector_version=?,
                      enrolment_code_id=?,enrolled_at=? WHERE device_id=? AND organisation_id=?""",
            (data.computer_name, data.hostname, data.operating_system, data.collector_version,
             row["code_id"], _iso(now), device_id, org),
        )
        credential, _ = _insert_device_credential(con, org, device_id, issuer, now)
        _audit(con, org, None, "DEVICE_ENROLLED", device_id)
        _audit(con, org, None, "DEVICE_ENROLMENT_CODE_REDEEMED", row["code_id"])
    return {"device_id": device_id, "device_credential": credential,
            "heartbeat_interval_seconds": COLLECTOR_HEARTBEAT_INTERVAL_SECONDS}


def heartbeat(raw_credential, data):
    with closing(connect_platform_db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        device = validate_device_credential(con, raw_credential)
        check_rate_limit(device.device_id)
        now = _iso(_now())
        updated = con.execute(
            """UPDATE device_registry SET last_heartbeat=?,updated_at=?,
                      computer_name=COALESCE(?,computer_name), hostname=COALESCE(?,hostname),
                      operating_system=COALESCE(?,operating_system), collector_version=COALESCE(?,collector_version)
               WHERE organisation_id=? AND device_id=? AND registration_status!='disabled'""",
            (now, now, data.computer_name, data.hostname, data.operating_system, data.collector_version,
             device.organisation_id, device.device_id),
        )
        if updated.rowcount != 1:
            raise AuthUnauthorized("A registered device credential is required.")
    return {"device_id": device.device_id, "last_heartbeat": now,
            "heartbeat_interval_seconds": COLLECTOR_HEARTBEAT_INTERVAL_SECONDS}
