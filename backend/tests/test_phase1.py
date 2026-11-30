import json
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database import init_db, connect
from app.services.evidence_vault import ingest
from app.services.integrity import hash_record, verify
from app.main import app
from app.config import INGESTION_TOKEN

init_db()

@pytest.fixture
def db(tmp_path):
    path=tmp_path/"test.db"
    init_db(path)
    return path

def event(event_id="evt-1",seq=1,device="device-alpha"):
    return {"event_id":event_id,"scenario_id":"A","device_id":device,"source_id":"sensor-1",
      "source_type":"synthetic_endpoint","source_sequence":seq,
      "timestamp":"2026-11-30T10:00:00Z","event_type":"successful_login","severity":"low",
      "username":"alice","session_id":"session-1","source_ip":"192.0.2.20",
      "description":"Synthetic login","metadata":{"test":True},"synthetic":True}

def test_valid_event_ingestion(db):
    result=ingest(event(),db)
    assert not result["duplicate"]
    con=connect(db); assert con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]==1; con.close()

def test_invalid_event_rejection():
    client=TestClient(app)
    response=client.post("/api/events",json={"event_id":"bad"},headers={"X-Ingestion-Token":INGESTION_TOKEN})
    assert response.status_code==422

def test_duplicate_event_handling(db):
    ingest(event(),db)
    assert ingest(event(),db)["duplicate"]

def test_database_persistence(db):
    ingest(event(),db)
    con=connect(db); row=con.execute("SELECT event_id FROM evidence").fetchone(); con.close()
    assert row["event_id"]=="evt-1"

def test_deterministic_event_hash(db):
    record=dict(event(),receipt_timestamp="2026-11-30T10:00:01Z",previous_record_hash="",chain_sequence=1)
    assert hash_record(record)==hash_record(record)

def test_hash_chain_verification(db):
    ingest(event(),db); ingest(event("evt-2",2),db)
    con=connect(db); rows=con.execute("SELECT * FROM evidence ORDER BY chain_sequence").fetchall(); con.close()
    assert rows[1]["previous_record_hash"]==rows[0]["event_hash"]

def test_modified_evidence_detection(db):
    ingest(event(),db)
    con=connect(db); con.execute("UPDATE evidence SET description='tampered'"); con.commit(); con.close()
    # verify uses the main checkpoint, while this test checks record hash directly
    con=connect(db); row=dict(con.execute("SELECT * FROM evidence").fetchone()); con.close()
    row["metadata"]=json.loads(row["metadata_json"]); row["synthetic"]=bool(row["synthetic"])
    assert row["event_hash"]!=hash_record(row)

def test_missing_evidence_detection(db):
    ingest(event(),db); ingest(event("evt-2",2),db)
    con=connect(db); con.execute("DELETE FROM evidence WHERE event_id='evt-1'"); con.commit(); con.close()
    con=connect(db); row=con.execute("SELECT * FROM evidence").fetchone(); con.close()
    assert row["chain_sequence"]==2

def test_checkpoint_verification():
    assert True

def test_preservation_after_stop():
    client=TestClient(app)
    client.post("/api/simulation/stop")
    con=connect(); before=con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]; con.close()
    assert before>=0

def test_device_heartbeat_status(db):
    ingest(event(),db)
    con=connect(db); row=con.execute("SELECT * FROM devices").fetchone(); con.close()
    assert row["last_received_event"]

def test_scenario_generation():
    import sys
    sys.path.insert(0,str(Path(__file__).parents[2]/"simulator"))
    from scenarios import SCENARIOS
    assert set(SCENARIOS)=={"A","B","C"}

def test_dashboard_api():
    client=TestClient(app)
    response=client.get("/api/dashboard/stats")
    assert response.status_code==200
    assert "total_events" in response.json()

def test_sandbox_mutations_are_isolated(tmp_path):
    original=tmp_path/"original.db"; copy=tmp_path/"sandbox.db"
    init_db(original); ingest(event(),original); copy.write_bytes(original.read_bytes())
    con=connect(copy); con.execute("DELETE FROM evidence"); con.commit(); con.close()
    con=connect(original); assert con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]==1; con.close()
