import hashlib
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path
from ..config import HMAC_SECRET, CHECKPOINT_PATH
from ..database import connect

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def hash_record(record: dict) -> str:
    fields = [
        "event_id","scenario_id","device_id","source_id","source_type","source_sequence",
        "timestamp","event_type","severity","username","session_id","source_ip",
        "description","metadata","synthetic","receipt_timestamp","previous_record_hash","chain_sequence"
    ]
    payload = {key: record.get(key) for key in fields}
    return hashlib.sha256(canonical(payload).encode()).hexdigest()

def checkpoint_payload(chain_sequence: int, latest_hash: str) -> dict:
    payload = {"chain_sequence": chain_sequence, "latest_hash": latest_hash}
    payload["hmac"] = hmac.new(HMAC_SECRET, canonical(payload).encode(), hashlib.sha256).hexdigest()
    return payload

def create_checkpoint(db_path=None):
    con = connect(db_path)
    row = con.execute("SELECT chain_sequence,event_hash FROM evidence ORDER BY chain_sequence DESC LIMIT 1").fetchone()
    con.close()
    payload = checkpoint_payload(row["chain_sequence"] if row else 0, row["event_hash"] if row else "")
    CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CHECKPOINT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload

def verify(db_path=None):
    con = connect(db_path)
    rows = con.execute("SELECT * FROM evidence ORDER BY chain_sequence ASC").fetchall()
    violations = []
    expected_seq = 1
    previous = ""
    for row in rows:
        record = dict(row)
        record["metadata"] = json.loads(record["metadata_json"])
        record["synthetic"] = bool(record["synthetic"])
        if record["chain_sequence"] != expected_seq:
            violations.append({"type":"sequence_inconsistency","event_id":record["event_id"],"expected":expected_seq,"actual":record["chain_sequence"]})
        if record["previous_record_hash"] != previous:
            violations.append({"type":"chain_break","event_id":record["event_id"]})
        if record["event_hash"] != hash_record(record):
            violations.append({"type":"record_modified","event_id":record["event_id"]})
        previous = record["event_hash"]
        expected_seq += 1
    con.close()
    checkpoint_ok = True
    try:
        saved = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
        payload = {"chain_sequence":saved["chain_sequence"],"latest_hash":saved["latest_hash"]}
        expected_hmac = hmac.new(HMAC_SECRET, canonical(payload).encode(), hashlib.sha256).hexdigest()
        checkpoint_ok = hmac.compare_digest(expected_hmac, saved.get("hmac",""))
        latest_hash = previous
        latest_seq = expected_seq - 1
        if saved["chain_sequence"] != latest_seq or saved["latest_hash"] != latest_hash:
            violations.append({"type":"checkpoint_mismatch","expected":latest_seq,"actual":saved["chain_sequence"]})
    except Exception:
        checkpoint_ok = False
        violations.append({"type":"checkpoint_missing"})
    status = "verified" if not violations else "integrity_failed"
    return {"status":status,"violations":violations,"record_count":len(rows),"checkpoint_ok":checkpoint_ok}
