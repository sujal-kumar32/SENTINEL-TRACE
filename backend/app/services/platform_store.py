import sqlite3
from pathlib import Path

from ..config import PLATFORM_DB_PATH


def connect_platform_db(db_path: Path | None = None):
    path = db_path or PLATFORM_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def _ensure_column(con, table, column, definition):
    columns = {
        row["name"] for row in con.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if column not in columns:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_platform_db(db_path: Path | None = None):
    con = connect_platform_db(db_path)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users (
      user_id TEXT PRIMARY KEY,
      email TEXT NOT NULL UNIQUE,
      full_name TEXT NOT NULL,
      password_hash TEXT NOT NULL,
      created_at TEXT NOT NULL,
      disabled_at TEXT
    );
    CREATE TABLE IF NOT EXISTS organisations (
      organisation_id TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      organisation_type TEXT NOT NULL CHECK(
        organisation_type IN ('school','university','business','ngo','other')
      ),
      created_by TEXT NOT NULL REFERENCES users(user_id),
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS organisation_memberships (
      membership_id TEXT PRIMARY KEY,
      organisation_id TEXT NOT NULL REFERENCES organisations(organisation_id) ON DELETE CASCADE,
      user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
      role TEXT NOT NULL CHECK(role IN ('overseer','client')),
      created_at TEXT NOT NULL,
      UNIQUE(organisation_id,user_id)
    );
    CREATE INDEX IF NOT EXISTS idx_memberships_user
      ON organisation_memberships(user_id,organisation_id);
    CREATE TABLE IF NOT EXISTS organisation_invitations (
      invitation_id TEXT PRIMARY KEY,
      organisation_id TEXT NOT NULL REFERENCES organisations(organisation_id) ON DELETE CASCADE,
      email TEXT NOT NULL,
      token_hash TEXT NOT NULL UNIQUE,
      invited_by TEXT NOT NULL REFERENCES users(user_id),
      created_at TEXT NOT NULL,
      expires_at TEXT NOT NULL,
      accepted_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_invitations_org_email
      ON organisation_invitations(organisation_id,email,expires_at);
    CREATE TABLE IF NOT EXISTS account_sessions (
      session_hash TEXT PRIMARY KEY,
      user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
      organisation_id TEXT NOT NULL REFERENCES organisations(organisation_id) ON DELETE CASCADE,
      csrf_token TEXT NOT NULL,
      created_at TEXT NOT NULL,
      expires_at TEXT NOT NULL,
      revoked_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_sessions_user
      ON account_sessions(user_id,expires_at);
    CREATE TABLE IF NOT EXISTS device_registry (
      device_id TEXT PRIMARY KEY,
      organisation_id TEXT NOT NULL REFERENCES organisations(organisation_id) ON DELETE CASCADE,
      owner_user_id TEXT REFERENCES users(user_id),
      display_name TEXT NOT NULL,
      registration_status TEXT NOT NULL DEFAULT 'registered' CHECK(
        registration_status IN ('registered','legacy','disabled')
      ),
      credential_status TEXT NOT NULL DEFAULT 'unissued' CHECK(
        credential_status IN ('unissued','active','revoked','expired')
      ),
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_device_registry_org_owner
      ON device_registry(organisation_id,owner_user_id);
    CREATE TABLE IF NOT EXISTS device_credentials (
      credential_id TEXT PRIMARY KEY,
      organisation_id TEXT NOT NULL REFERENCES organisations(organisation_id) ON DELETE CASCADE,
      device_id TEXT NOT NULL,
      token_hash TEXT NOT NULL UNIQUE,
      created_by TEXT NOT NULL REFERENCES users(user_id),
      created_at TEXT NOT NULL,
      expires_at TEXT,
      revoked_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_device_credentials_org_device
      ON device_credentials(organisation_id,device_id,revoked_at);
    CREATE TABLE IF NOT EXISTS device_enrolment_codes (
      code_id TEXT PRIMARY KEY,
      organisation_id TEXT NOT NULL REFERENCES organisations(organisation_id) ON DELETE CASCADE,
      code_fingerprint TEXT NOT NULL UNIQUE,
      code_hash TEXT NOT NULL,
      created_by TEXT NOT NULL REFERENCES users(user_id),
      owner_user_id TEXT NOT NULL REFERENCES users(user_id),
      created_at TEXT NOT NULL,
      expires_at TEXT NOT NULL,
      used_at TEXT,
      used_device_id TEXT,
      revoked_at TEXT,
      revoked_by TEXT REFERENCES users(user_id)
    );
    CREATE INDEX IF NOT EXISTS idx_enrolment_codes_org_expiry
      ON device_enrolment_codes(organisation_id,expires_at,used_at,revoked_at);
    CREATE TABLE IF NOT EXISTS enrolment_attempts (
      attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
      ip_hash TEXT NOT NULL,
      attempted_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_enrolment_attempts_ip_time
      ON enrolment_attempts(ip_hash,attempted_at);
    CREATE INDEX IF NOT EXISTS idx_enrolment_attempts_time
      ON enrolment_attempts(attempted_at);
    CREATE TABLE IF NOT EXISTS login_attempts (
      attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
      email_hash TEXT NOT NULL,
      ip_hash TEXT NOT NULL,
      attempted_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_login_attempts_email_time
      ON login_attempts(email_hash,attempted_at);
    CREATE INDEX IF NOT EXISTS idx_login_attempts_ip_time
      ON login_attempts(ip_hash,attempted_at);
    CREATE TABLE IF NOT EXISTS platform_audit_log (
      audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
      organisation_id TEXT REFERENCES organisations(organisation_id),
      actor_user_id TEXT REFERENCES users(user_id),
      action TEXT NOT NULL,
      subject_id TEXT,
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_platform_audit_org_time
      ON platform_audit_log(organisation_id,created_at);
    """)
    con.execute("BEGIN IMMEDIATE")
    _ensure_column(con, "device_credentials", "revoked_by", "TEXT REFERENCES users(user_id)")
    _ensure_column(con, "device_credentials", "rotated_from", "TEXT")
    _ensure_column(con, "device_credentials", "last_used_at", "TEXT")
    _ensure_column(con, "device_registry", "computer_name", "TEXT")
    _ensure_column(con, "device_registry", "hostname", "TEXT")
    _ensure_column(con, "device_registry", "operating_system", "TEXT")
    _ensure_column(con, "device_registry", "collector_version", "TEXT")
    _ensure_column(con, "device_registry", "last_heartbeat", "TEXT")
    _ensure_column(con, "device_registry", "enrolment_code_id", "TEXT")
    _ensure_column(con, "device_registry", "enrolled_at", "TEXT")
    con.commit()
    con.close()
