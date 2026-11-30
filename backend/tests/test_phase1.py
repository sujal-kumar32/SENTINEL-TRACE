import os
import tempfile
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DATA = tempfile.TemporaryDirectory(prefix="sentinel-phase1-tests-")
TEST_ROOT = Path(TEST_DATA.name)
os.environ["SENTINEL_DB_PATH"] = str(TEST_ROOT / "api.db")
os.environ["SENTINEL_CHECKPOINT_PATH"] = str(TEST_ROOT / "api-checkpoint.json")
os.environ["SENTINEL_HMAC_SECRET"] = "pytest-only-hmac-key-32-chars-minimum"
os.environ["SENTINEL_INGESTION_TOKEN"] = "pytest-only-ingestion-token"

from app.database import init_db, connect
from app.services.evidence_vault import ingest
from app.services.integrity import hash_record, verify, checkpoint_path_for, create_checkpoint
from app.main import app
from app.config import INGESTION_TOKEN
from app import main
from app.services.sqlite_backup import backup_database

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
    assert verify(db)["status"]=="verified"

def test_modified_evidence_detection(db):
    ingest(event(),db)
    con=connect(db); con.execute("UPDATE evidence SET description='tampered'"); con.commit(); con.close()
    result=verify(db)
    assert result["status"]=="integrity_failed"
    assert any(v["type"]=="record_modified" for v in result["violations"])

def test_missing_evidence_detection(db):
    ingest(event(),db); ingest(event("evt-2",2),db)
    con=connect(db); con.execute("DELETE FROM evidence WHERE event_id='evt-1'"); con.commit(); con.close()
    result=verify(db)
    assert result["status"]=="integrity_failed"
    assert any(v["type"] in ("sequence_inconsistency","chain_break","checkpoint_mismatch") for v in result["violations"])

def test_checkpoint_verification(db):
    ingest(event(),db)
    result=verify(db)
    assert result["checkpoint_ok"] is True
    assert result["status"]=="verified"

def test_checkpoint_authentication_failure(db):
    ingest(event(),db)
    checkpoint=checkpoint_path_for(db)
    payload=json.loads(checkpoint.read_text())
    payload["hmac"]="0"*64
    checkpoint.write_text(json.dumps(payload))
    result=verify(db)
    assert result["checkpoint_ok"] is False
    assert result["status"]=="integrity_failed"
    assert any(v["type"]=="checkpoint_authentication_failed" for v in result["violations"])

def test_startup_does_not_replace_existing_checkpoint(db,monkeypatch):
    ingest(event(),db)
    checkpoint=checkpoint_path_for(db)
    before=checkpoint.read_bytes()
    monkeypatch.setattr(main,"init_db",lambda:init_db(db))
    monkeypatch.setattr(main,"connect",lambda:connect(db))
    monkeypatch.setattr(main,"CHECKPOINT_PATH",checkpoint)
    main.startup()
    assert checkpoint.read_bytes()==before
    assert verify(db)["status"]=="verified"

def test_simulation_stop_preserves_events():
    client=TestClient(app)
    response=client.post("/api/simulation/start",json={"scenario_id":"A","device_id":"test-device"})
    assert response.status_code==200
    before=client.get("/api/events",params={"device_id":"test-device"}).json()["total"]
    client.post("/api/simulation/stop")
    after=client.get("/api/events",params={"device_id":"test-device"}).json()["total"]
    assert before==3
    assert after==before+1
    rows=client.get("/api/events",params={"device_id":"test-device","page_size":20}).json()["items"]
    assert rows[0]["event_type"]=="device_disconnection"

def test_device_heartbeat_status(db):
    heartbeat=event()
    heartbeat["event_type"]="device_heartbeat"
    ingest(heartbeat,db)
    con=connect(db); row=con.execute("SELECT * FROM devices").fetchone(); con.close()
    assert row["last_received_event"]
    assert row["last_heartbeat"]

def test_scenario_generation():
    import sys
    sys.path.insert(0,str(Path(__file__).parents[2]/"simulator"))
    from scenarios import SCENARIOS
    assert set(SCENARIOS)=={"A","B","C"}
    assert [len(SCENARIOS[key]["events"]) for key in ("A","B","C")]==[2,4,3]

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

def test_demo_sandbox_lifecycle_is_isolated(tmp_path,monkeypatch):
    original=tmp_path/"original.db"; sandbox=tmp_path/"sandbox.db"; checkpoint=tmp_path/"checkpoint.json"
    init_db(original)
    ingest(event(),original); ingest(event("evt-2",2),original)
    create_checkpoint(original,checkpoint)
    monkeypatch.setattr(main,"DB_PATH",original)
    monkeypatch.setattr(main,"CHECKPOINT_PATH",checkpoint)
    monkeypatch.setattr(main,"sandbox_db",sandbox)
    monkeypatch.setattr(main,"backup_database",lambda destination:backup_database(destination,original))
    client=TestClient(app)

    tamper=client.post("/api/demo/tamper")
    assert tamper.status_code==200
    assert tamper.json()["status"]=="tampered"
    result=client.post("/api/demo/verify").json()
    assert result["status"]=="integrity_failed"
    assert any(v["type"]=="record_modified" for v in result["violations"])
    assert verify(original,checkpoint)["status"]=="verified"

    removal=client.post("/api/demo/remove-evidence")
    assert removal.status_code==200
    assert removal.json()["status"]=="removed"
    assert client.post("/api/demo/verify").json()["record_count"]==1
    assert verify(original,checkpoint)["record_count"]==2

    restored=client.post("/api/demo/restore")
    assert restored.status_code==200
    assert restored.json()["original_vault_unchanged"] is True
    result=client.post("/api/demo/verify").json()
    assert result["status"]=="verified"
    assert result["record_count"]==2
    assert verify(original,checkpoint)["status"]=="verified"

def test_simulation_endpoint_generates_each_scenario():
    client=TestClient(app)
    expected={"A":3,"B":5,"C":4}
    for scenario_id,count in expected.items():
        response=client.post("/api/simulation/start",json={"scenario_id":scenario_id,"device_id":f"test-{scenario_id}"})
        assert response.status_code==200
        assert response.json()["events_created"]==count
        rows=client.get("/api/events",params={"scenario_id":scenario_id,"device_id":f"test-{scenario_id}"}).json()["items"]
        assert len(rows)==count
        assert all(row["synthetic"] for row in rows)

def test_source_sequence_gap_detection(db):
    ingest(event("evt-1",1),db)
    ingest(event("evt-2",3),db)
    result=verify(db)
    assert any(v["type"]=="source_sequence_gap" for v in result["violations"])
