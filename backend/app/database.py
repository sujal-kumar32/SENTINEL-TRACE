import sqlite3
from pathlib import Path
from filelock import FileLock
from .config import DB_PATH
from .tenant_context import current_organisation_id, tenant_paths

def evidence_path(db_path=None):
    organisation_id = current_organisation_id()
    return Path(db_path or (tenant_paths(organisation_id).evidence_db if organisation_id else DB_PATH))


def vault_write_lock(db_path=None):
    # SQLite's writer lock ends before the separately stored checkpoint is published.
    path = evidence_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return FileLock(str(path) + ".lock", timeout=30)


def connect(db_path: Path | None = None):
    path = evidence_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con

def init_db(db_path: Path | None = None):
    con = connect(db_path)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS simulation_runs (
      run_id TEXT PRIMARY KEY,
      scenario_id TEXT NOT NULL,
      device_id TEXT NOT NULL,
      started_at TEXT NOT NULL,
      stopped_at TEXT,
      status TEXT NOT NULL CHECK(status IN ('running','stopped')),
      UNIQUE(run_id,scenario_id,device_id)
    );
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
      chain_sequence INTEGER NOT NULL UNIQUE,
      simulation_run_id TEXT,
      FOREIGN KEY(simulation_run_id,scenario_id,device_id)
        REFERENCES simulation_runs(run_id,scenario_id,device_id)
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
    CREATE TABLE IF NOT EXISTS checkpoint_state (
      id INTEGER PRIMARY KEY CHECK(id=1),
      expected_sequence INTEGER NOT NULL DEFAULT 0,
      expected_hash TEXT NOT NULL DEFAULT '',
      checkpoint_sequence INTEGER NOT NULL DEFAULT 0,
      checkpoint_hash TEXT NOT NULL DEFAULT '',
      pending_checkpoint INTEGER NOT NULL DEFAULT 0,
      last_error TEXT,
      failed_at TEXT,
      updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS checkpoint_failures (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      detected_at TEXT NOT NULL,
      chain_sequence INTEGER NOT NULL,
      error TEXT NOT NULL,
      resolved_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_simulation_runs_status
      ON simulation_runs(status,started_at);
    CREATE INDEX IF NOT EXISTS idx_evidence_device_chain
      ON evidence(device_id,chain_sequence);
    """)
    investigation_columns = {
        row["name"] for row in con.execute("PRAGMA table_info(investigations)").fetchall()
    }
    if "ai_metadata_json" not in investigation_columns:
        con.execute("ALTER TABLE investigations ADD COLUMN ai_metadata_json TEXT NOT NULL DEFAULT '{}'")
    evidence_columns = {
        row["name"] for row in con.execute("PRAGMA table_info(evidence)").fetchall()
    }
    if "provenance" not in evidence_columns:
        con.execute("ALTER TABLE evidence ADD COLUMN provenance TEXT NOT NULL DEFAULT 'live_device'")
        con.execute(
            """UPDATE evidence SET provenance=CASE
                 WHEN synthetic=1 THEN 'synthetic_demo'
                 ELSE 'live_device'
               END"""
        )
    con.commit()
    con.close()
