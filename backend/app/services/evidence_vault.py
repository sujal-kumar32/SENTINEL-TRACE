import json
from ..database import connect, vault_write_lock
from .integrity import (
    CheckpointConsistencyError,
    assert_checkpoint_ready,
    checkpoint_path_for,
    create_checkpoint,
    hash_record,
    mark_checkpoint_pending,
    record_checkpoint_failure,
    utc_now,
)

def ingest(event: dict, db_path=None, checkpoint_path=None):
    with vault_write_lock(db_path):
        return _ingest_locked(event, db_path, checkpoint_path)


def _ingest_locked(event: dict, db_path=None, checkpoint_path=None):
    con = connect(db_path)
    try:
        con.execute("BEGIN IMMEDIATE")
        top = con.execute("SELECT chain_sequence,event_hash FROM evidence ORDER BY chain_sequence DESC LIMIT 1").fetchone()
        assert_checkpoint_ready(con, top, checkpoint_path_for(db_path, checkpoint_path))
        existing = con.execute("SELECT event_id FROM evidence WHERE event_id=?", (event["event_id"],)).fetchone()
        if existing:
            con.rollback()
            return {"duplicate": True, "event_id": event["event_id"]}
        duplicate_source = con.execute(
            """SELECT event_id FROM evidence
               WHERE device_id=? AND source_id=? AND source_sequence=?""",
            (event["device_id"], event["source_id"], event["source_sequence"]),
        ).fetchone()
        if duplicate_source:
            con.rollback()
            return {
                "duplicate": True,
                "event_id": event["event_id"],
                "classification": "duplicate_source_sequence",
            }
        chain_sequence = top["chain_sequence"] + 1 if top else 1
        previous_hash = top["event_hash"] if top else ""
        receipt = utc_now()
        record = dict(event)
        record["receipt_timestamp"] = receipt
        record["previous_record_hash"] = previous_hash
        record["chain_sequence"] = chain_sequence
        timestamp = event["timestamp"]
        if hasattr(timestamp, "isoformat"):
            record["timestamp"] = timestamp.isoformat(timespec="seconds").replace("+00:00","Z")
        else:
            record["timestamp"] = str(timestamp)
        record["event_hash"] = hash_record(record)
        provenance = "synthetic_demo" if record["synthetic"] else "live_device"
        con.execute("""INSERT INTO evidence (
          event_id,scenario_id,device_id,source_id,source_type,source_sequence,timestamp,
          event_type,severity,username,session_id,source_ip,description,metadata_json,synthetic,
          receipt_timestamp,event_hash,previous_record_hash,chain_sequence,simulation_run_id,provenance
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
          record["event_id"],record["scenario_id"],record["device_id"],record["source_id"],record["source_type"],
          record["source_sequence"],record["timestamp"],record["event_type"],record["severity"],record.get("username"),
          record.get("session_id"),record.get("source_ip"),record["description"],json.dumps(record["metadata"],sort_keys=True),
          1 if record["synthetic"] else 0,receipt,record["event_hash"],previous_hash,chain_sequence,
          record.get("simulation_run_id"),provenance
        ))
        heartbeat = receipt if record["event_type"] == "device_heartbeat" else None
        con.execute("""INSERT INTO devices(device_id,device_name,last_heartbeat,last_received_event,total_received_events)
          VALUES(?,?,?,?,1) ON CONFLICT(device_id) DO UPDATE SET
          last_heartbeat=COALESCE(excluded.last_heartbeat,last_heartbeat),
          last_received_event=excluded.last_received_event,total_received_events=total_received_events+1""",
          (record["device_id"],record["device_id"],heartbeat,receipt))
        mark_checkpoint_pending(con, chain_sequence, record["event_hash"])
        con.commit()
        try:
            create_checkpoint(db_path, checkpoint_path)
        except Exception as exc:
            record_checkpoint_failure(db_path, chain_sequence, exc)
            raise CheckpointConsistencyError(
                "Evidence was committed, but its checkpoint could not be updated. "
                "Further ingestion is blocked until an explicit checkpoint reconciliation succeeds."
            ) from exc
        return {"duplicate":False,"event_id":record["event_id"],"chain_sequence":chain_sequence,"event_hash":record["event_hash"],"provenance":provenance}
    finally:
        con.close()
