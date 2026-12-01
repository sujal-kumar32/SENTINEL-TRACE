import json
import sqlite3
from datetime import datetime, timezone

from ..config import DB_PATH
from ..tenant_context import current_organisation_id, tenant_paths


RESPONSE_DB_PATH = DB_PATH.parent / "response-simulation.db"


def _now():
    return datetime.now(timezone.utc).isoformat()


def connect_response_db(db_path=None):
    organisation_id = current_organisation_id()
    path = db_path or (tenant_paths(organisation_id).response_db if organisation_id else RESPONSE_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def _base_entities():
    now = _now()
    return [
        ("device:employee-workstation", "device", "ONLINE", "Employee workstation", None, "employee-workstation", None, {"role": "employee endpoint"}, now),
        ("device:administrator-workstation", "device", "ONLINE", "Administrator workstation", None, "administrator-workstation", None, {"role": "administrator endpoint"}, now),
        ("device:file-server", "device", "ONLINE", "File server", None, "file-server", None, {"role": "file storage"}, now),
        ("device:network-gateway", "device", "ONLINE", "Network gateway", None, "network-gateway", None, {"role": "network gateway"}, now),
        ("service:identity-management", "service", "ONLINE", "Identity management", None, None, None, {}, now),
        ("account:employee", "account", "ACTIVE", "Sample employee account", "employee.sample", None, None, {}, now),
        ("account:administrator", "account", "ACTIVE", "Sample administrator account", "administrator.sample", None, None, {}, now),
        ("session:employee-baseline", "session", "ACTIVE", "Sample employee session", "employee.sample", "employee-workstation", "session-employee-baseline", {"account_id": "account:employee"}, now),
        ("session:administrator-baseline", "session", "ACTIVE", "Sample administrator session", "administrator.sample", "administrator-workstation", "session-administrator-baseline", {"account_id": "account:administrator"}, now),
        ("connection:employee-baseline", "connection", "OPEN_SIMULATION", "Sample employee network connection", "employee.sample", "employee-workstation", "session-employee-baseline", {"gateway_id": "device:network-gateway"}, now),
        ("connection:administrator-baseline", "connection", "OPEN_SIMULATION", "Sample administrator network connection", "administrator.sample", "administrator-workstation", "session-administrator-baseline", {"gateway_id": "device:network-gateway"}, now),
    ]


def _insert_entity(con, entity):
    (entity_id, entity_type, status, label, username, device_id, session_id, metadata, updated_at) = entity
    con.execute(
        """INSERT OR IGNORE INTO organisation_entities(
             entity_id,entity_type,status,label,username,device_id,session_id,metadata_json,updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (entity_id, entity_type, status, label, username, device_id, session_id, json.dumps(metadata), updated_at),
    )


def init_response_db(db_path=None):
    con = connect_response_db(db_path)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS organisation_entities (
      entity_id TEXT PRIMARY KEY,
      entity_type TEXT NOT NULL,
      status TEXT NOT NULL,
      label TEXT NOT NULL,
      username TEXT,
      device_id TEXT,
      session_id TEXT,
      metadata_json TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_org_session ON organisation_entities(session_id);
    CREATE INDEX IF NOT EXISTS idx_org_user ON organisation_entities(username);
    CREATE TABLE IF NOT EXISTS response_audit (
      response_id TEXT PRIMARY KEY,
      investigation_id TEXT,
      evidence_version TEXT,
      action_type TEXT NOT NULL,
      target_entity_id TEXT,
      claim_ids_json TEXT NOT NULL,
      evidence_ids_json TEXT NOT NULL,
      decision TEXT NOT NULL,
      blocking_conditions_json TEXT NOT NULL,
      approval_status TEXT NOT NULL,
      created_at TEXT NOT NULL,
      executed_at TEXT,
      previous_state_json TEXT,
      resulting_state_json TEXT,
      execution_result_json TEXT NOT NULL,
      explanation TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_response_audit_investigation
      ON response_audit(investigation_id, created_at);
    CREATE TABLE IF NOT EXISTS response_audit_events (
      audit_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
      response_id TEXT NOT NULL,
      event_type TEXT NOT NULL,
      decision TEXT NOT NULL,
      created_at TEXT NOT NULL,
      detail_json TEXT NOT NULL,
      FOREIGN KEY(response_id) REFERENCES response_audit(response_id)
    );
    CREATE INDEX IF NOT EXISTS idx_response_audit_events_response
      ON response_audit_events(response_id,audit_event_id);
    CREATE TABLE IF NOT EXISTS investigation_reports (
      report_id TEXT PRIMARY KEY,
      investigation_id TEXT NOT NULL,
      created_at TEXT NOT NULL,
      report_json TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS evaluation_runs (
      run_id TEXT PRIMARY KEY,
      created_at TEXT NOT NULL,
      result_json TEXT NOT NULL
    );
    """)
    if not con.execute("SELECT EXISTS(SELECT 1 FROM organisation_entities)").fetchone()[0]:
        for entity in _base_entities():
            _insert_entity(con, entity)
    con.commit()
    con.close()


def _upsert_active_entity(con, entity):
    (entity_id, entity_type, status, label, username, device_id, session_id, metadata, updated_at) = entity
    con.execute(
        """INSERT INTO organisation_entities(
             entity_id,entity_type,status,label,username,device_id,session_id,metadata_json,updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?)
           ON CONFLICT(entity_id) DO UPDATE SET
             label=excluded.label,
             username=COALESCE(excluded.username,organisation_entities.username),
             device_id=COALESCE(excluded.device_id,organisation_entities.device_id),
             session_id=COALESCE(excluded.session_id,organisation_entities.session_id),
             metadata_json=excluded.metadata_json,
             updated_at=excluded.updated_at""",
        (entity_id, entity_type, status, label, username, device_id, session_id, json.dumps(metadata), updated_at),
    )


def sync_synthetic_sessions(events):
    init_response_db()
    grouped = {}
    for event in events:
        if not event.get("synthetic") or event.get("state", "VERIFIED") != "VERIFIED":
            continue
        session_id = event.get("session_id")
        if not session_id:
            continue
        current = grouped.setdefault(session_id, {})
        for field in ("username", "device_id", "source_ip"):
            if event.get(field):
                current[field] = event[field]

    con = connect_response_db()
    con.execute("BEGIN IMMEDIATE")
    now = _now()
    for session_id, details in grouped.items():
        username = details.get("username")
        device_id = details.get("device_id")
        account_id = f"account:{username}" if username else None
        if username:
            _upsert_active_entity(con, (
                account_id, "account", "ACTIVE", f"Synthetic account {username}",
                username, None, None, {"synthetic": True}, now,
            ))
        if device_id:
            _upsert_active_entity(con, (
                f"device:{device_id}", "device", "ONLINE", f"Synthetic device {device_id}",
                None, device_id, None, {"synthetic": True}, now,
            ))
        metadata = {"synthetic": True, "account_id": account_id}
        _upsert_active_entity(con, (
            f"session:{session_id}", "session", "ACTIVE", f"Synthetic session {session_id}",
            username, device_id, session_id, metadata, now,
        ))
        _upsert_active_entity(con, (
            f"connection:{session_id}", "connection", "OPEN_SIMULATION",
            f"Synthetic connection {session_id}", username, device_id, session_id,
            {"synthetic": True, "gateway_id": "device:network-gateway", "source_ip": details.get("source_ip")},
            now,
        ))
    con.commit()
    con.close()
    return len(grouped)


def list_entities():
    init_response_db()
    con = connect_response_db()
    rows = con.execute(
        "SELECT * FROM organisation_entities ORDER BY entity_type,entity_id"
    ).fetchall()
    con.close()
    entities = []
    for row in rows:
        entity = dict(row)
        entity["metadata"] = json.loads(entity.pop("metadata_json"))
        entities.append(entity)
    relationships = []
    for entity in entities:
        metadata = entity["metadata"]
        if entity["entity_type"] == "session":
            for kind, target in (("BELONGS_TO", metadata.get("account_id")), ("USES_DEVICE", entity.get("device_id"))):
                if target:
                    relationships.append({"from": entity["entity_id"], "type": kind, "to": target if ":" in target else f"device:{target}"})
        elif entity["entity_type"] == "connection":
            for kind, target in (("USES_SESSION", entity.get("session_id")), ("USES_GATEWAY", metadata.get("gateway_id"))):
                if target:
                    relationships.append({"from": entity["entity_id"], "type": kind, "to": target if ":" in target else f"session:{target}"})
    return {"entities": entities, "relationships": relationships, "simulation_only": True}


def get_entity(entity_id):
    init_response_db()
    con = connect_response_db()
    row = con.execute("SELECT * FROM organisation_entities WHERE entity_id=?", (entity_id,)).fetchone()
    con.close()
    if not row:
        return None
    entity = dict(row)
    entity["metadata"] = json.loads(entity.pop("metadata_json"))
    return entity


def reset_organisation():
    init_response_db()
    con = connect_response_db()
    con.execute("BEGIN IMMEDIATE")
    con.execute("DELETE FROM organisation_entities")
    for entity in _base_entities():
        _insert_entity(con, entity)
    con.commit()
    con.close()
    return list_entities()
