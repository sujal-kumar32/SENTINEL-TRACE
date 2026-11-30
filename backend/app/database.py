import sqlite3
from pathlib import Path
from .config import DB_PATH

def connect(db_path: Path | None = None):
    path = db_path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con

def init_db(db_path: Path | None = None):
    con = connect(db_path)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS evidence (
      event_id TEXT PRIMARY KEY,
      scenario_id TEXT NOT NULL,
      device_id TEXT NOT NULL,
      source_id TEXT NOT NULL,
      source_type TEXT NOT NULL,
      source_sequence INTEGER NOT NULL,
      timestamp TEXT NOT NULL,
      event_type TEXT NOT NULL,
      severity TEXT NOT NULL,
      username TEXT,
      session_id TEXT,
      source_ip TEXT,
      description TEXT NOT NULL,
      metadata_json TEXT NOT NULL,
      synthetic INTEGER NOT NULL DEFAULT 1,
      receipt_timestamp TEXT NOT NULL,
      event_hash TEXT NOT NULL,
      previous_record_hash TEXT NOT NULL,
      chain_sequence INTEGER NOT NULL UNIQUE
    );
    CREATE TABLE IF NOT EXISTS devices (
      device_id TEXT PRIMARY KEY,
      device_name TEXT NOT NULL,
      last_heartbeat TEXT,
      last_received_event TEXT,
      total_received_events INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS verification_history (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      verified_at TEXT NOT NULL,
      overall_status TEXT NOT NULL,
      violations TEXT NOT NULL,
      chain_length INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS investigations (
      investigation_id TEXT PRIMARY KEY,
      scenario_id TEXT NOT NULL,
      created_at TEXT NOT NULL,
      evidence_version TEXT NOT NULL,
      snapshot_json TEXT NOT NULL,
      investigator_json TEXT,
      skeptic_json TEXT,
      claims_json TEXT NOT NULL,
      graph_json TEXT NOT NULL,
      recovery_json TEXT NOT NULL,
      response_eligibility_json TEXT NOT NULL,
      ai_status TEXT NOT NULL,
      ai_metadata_json TEXT NOT NULL DEFAULT '{}',
      stress_state_json TEXT NOT NULL
    );
    """)
    investigation_columns = {
        row["name"] for row in con.execute("PRAGMA table_info(investigations)").fetchall()
    }
    if "ai_metadata_json" not in investigation_columns:
        con.execute("ALTER TABLE investigations ADD COLUMN ai_metadata_json TEXT NOT NULL DEFAULT '{}'")
    con.commit()
    con.close()
