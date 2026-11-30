import json
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import CORS_ORIGINS, DB_PATH, CHECKPOINT_PATH, INGESTION_TOKEN, validate_security_settings
from .database import init_db, connect
from .schemas import DemoTamperRequest, EventCreate, SimulationRequest
from .services.evidence_vault import ingest
from .services.integrity import verify, create_checkpoint, utc_now
from .services.scenarios import SCENARIOS, generate_scenario_events
from .services.sqlite_backup import backup_database
from .routes.investigations import router as investigation_router
from .routes.responses import router as response_router
from .services.response_store import sync_synthetic_sessions

app = FastAPI(title="SENTINEL TRACE API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(investigation_router)
app.include_router(response_router)

simulation_state = {"running": False, "scenario_id":"A", "device_id":"device-alpha", "thread":None}

@app.on_event("startup")
def startup():
    validate_security_settings()
    init_db()
    con=connect()
    has_evidence=con.execute("SELECT EXISTS(SELECT 1 FROM evidence)").fetchone()[0]
    con.close()
    if not CHECKPOINT_PATH.exists() and not has_evidence:
        create_checkpoint()

@app.exception_handler(Exception)
async def unhandled(request, exc):
    return JSONResponse(status_code=500, content={"detail":"Internal server error","error":"server_error"})

@app.get("/api/health")
def health():
    con=connect(); count=con.execute("SELECT COUNT(*) n FROM evidence").fetchone()["n"]; con.close()
    return {"status":"healthy","evidence_records":count,"timestamp":utc_now()}

@app.post("/api/events")
def post_event(event: EventCreate, x_ingestion_token: str | None = Header(default=None)):
    if x_ingestion_token != INGESTION_TOKEN:
        raise HTTPException(status_code=401, detail="Invalid ingestion token")
    result=ingest(event.model_dump())
    if result["duplicate"]:
        return JSONResponse(status_code=409, content={"detail":"Duplicate event ID","event_id":result["event_id"],"classification":"duplicate_submission"})
    return JSONResponse(status_code=201, content=result)

def row_to_event(row):
    d=dict(row)
    d["metadata"]=json.loads(d.pop("metadata_json"))
    d["synthetic"]=bool(d["synthetic"])
    d["integrity_status"]="unverified"
    return d

@app.get("/api/events")
def events(page:int=Query(1,ge=1),page_size:int=Query(50,ge=1,le=500),device_id:str|None=None,event_type:str|None=None,severity:str|None=None,scenario_id:str|None=None):
    con=connect(); clauses=[]; params=[]
    for col,val in [("device_id",device_id),("event_type",event_type),("severity",severity),("scenario_id",scenario_id)]:
        if val: clauses.append(f"{col}=?"); params.append(val)
    where=" WHERE "+" AND ".join(clauses) if clauses else ""
    total=con.execute("SELECT COUNT(*) n FROM evidence"+where,params).fetchone()["n"]
    params.extend([page_size,(page-1)*page_size])
    rows=con.execute("SELECT * FROM evidence"+where+" ORDER BY chain_sequence DESC LIMIT ? OFFSET ?",params).fetchall()
    con.close()
    integrity=verify()
    failed={v["event_id"] for v in integrity["violations"] if v.get("event_id") and v["type"] in ("record_modified","chain_break")}
    out=[]
    for r in rows:
        item=row_to_event(r)
        item["integrity_status"]="verified" if integrity["status"]=="verified" else ("integrity_failed" if item["event_id"] in failed else "unverified")
        out.append(item)
    return {"items":out,"page":page,"page_size":page_size,"total":total}

@app.get("/api/events/{event_id}")
def event_detail(event_id:str):
    con=connect(); row=con.execute("SELECT * FROM evidence WHERE event_id=?", (event_id,)).fetchone(); con.close()
    if not row: raise HTTPException(status_code=404,detail="Evidence record not found")
    item=row_to_event(row); status=verify()
    item["integrity_status"]="verified" if status["status"]=="verified" else ("integrity_failed" if any(v.get("event_id")==event_id for v in status["violations"]) else "unverified")
    return item

@app.get("/api/devices")
def devices():
    con=connect(); rows=con.execute("SELECT * FROM devices ORDER BY device_id").fetchall(); con.close()
    now=datetime.now(timezone.utc)
    out=[]
    for r in rows:
        d=dict(r); hb=d["last_heartbeat"]
        state="Unknown"
        if hb:
            age=(now-datetime.fromisoformat(hb.replace("Z","+00:00"))).total_seconds()
            latest=connect()
            last_event=latest.execute("SELECT event_type FROM evidence WHERE device_id=? ORDER BY chain_sequence DESC LIMIT 1",(d["device_id"],)).fetchone()
            latest.close()
            state="Not reporting" if (last_event and last_event["event_type"]=="device_disconnection") or age>=30 else "Online"
        d["reporting_status"]=state
        out.append(d)
    return {"items":out,"total":len(out)}

@app.get("/api/devices/{device_id}")
def device_detail(device_id:str):
    con=connect(); row=con.execute("SELECT * FROM devices WHERE device_id=?", (device_id,)).fetchone(); con.close()
    if not row: raise HTTPException(status_code=404,detail="Device not found")
    d=dict(row)
    if d["last_heartbeat"]:
        con=connect()
        last_event=con.execute("SELECT event_type FROM evidence WHERE device_id=? ORDER BY chain_sequence DESC LIMIT 1",(device_id,)).fetchone()
        con.close()
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(d["last_heartbeat"].replace("Z","+00:00"))).total_seconds()
        d["reporting_status"]="Not reporting" if (last_event and last_event["event_type"]=="device_disconnection") or age>=30 else "Online"
    else:
        d["reporting_status"]="Unknown"
    return d

@app.post("/api/integrity/verify")
def verify_integrity():
    result=verify()
    con=connect(); con.execute("INSERT INTO verification_history(verified_at,overall_status,violations,chain_length) VALUES(?,?,?,?)",
      (utc_now(),result["status"],json.dumps(result["violations"]),result["record_count"])); con.commit(); con.close()
    return result

@app.get("/api/integrity/status")
def integrity_status(): return verify()

@app.get("/api/dashboard/stats")
def stats():
    con=connect()
    total=con.execute("SELECT COUNT(*) n FROM evidence").fetchone()["n"]
    suspicious=con.execute("SELECT COUNT(*) n FROM evidence WHERE severity IN ('high','critical')").fetchone()["n"]
    recent=[row_to_event(r) for r in con.execute("SELECT * FROM evidence ORDER BY chain_sequence DESC LIMIT 8").fetchall()]
    con.close()
    integrity=verify()
    failed={v["event_id"] for v in integrity["violations"] if v.get("event_id") and v["type"] in ("record_modified","chain_break")}
    for event in recent:
        event["integrity_status"]="verified" if integrity["status"]=="verified" else ("integrity_failed" if event["event_id"] in failed else "unverified")
    dev=devices()
    online=sum(1 for d in dev["items"] if d["reporting_status"]=="Online")
    not_reporting=len(dev["items"])-online
    return {"total_events":total,"online_devices":online,"not_reporting_devices":not_reporting,
      "verified_evidence":0 if integrity["status"]!="verified" else total,"integrity_failures":len(integrity["violations"]),
      "suspicious_activity":suspicious,"recent_events":recent,"system_health":"healthy","evidence_chain_status":integrity["status"]}

@app.get("/api/scenarios")
def scenarios():
    return {"items":[{"id":key,"name":value["name"],"description":value["description"]} for key,value in SCENARIOS.items()]}

@app.post("/api/simulation/start")
def start(req:SimulationRequest):
    if req.scenario_id not in SCENARIOS:
        raise HTTPException(status_code=422,detail="Unknown synthetic scenario")
    generated=generate_scenario_events(req.scenario_id,req.device_id)
    stored=[ingest(event) for event in generated]
    sync_synthetic_sessions(generated)
    simulation_state.update(running=True,scenario_id=req.scenario_id,device_id=req.device_id)
    return {"status":"started","scenario_id":req.scenario_id,"device_id":req.device_id,"events_created":sum(not item["duplicate"] for item in stored)}

@app.post("/api/simulation/stop")
def stop():
    if simulation_state["running"]:
        device_id=simulation_state["device_id"]
        event=generate_scenario_events("A",device_id)[0]
        event.update(event_type="device_disconnection",description="Synthetic device stopped reporting",metadata={"category":"device status","simulated":True})
        ingest(event)
    simulation_state["running"]=False
    return {"status":"stopped","evidence_preserved":True}

@app.post("/api/simulation/reset")
def reset():
    simulation_state["running"]=False
    con=connect()
    con.execute("DELETE FROM verification_history")
    con.execute("DELETE FROM evidence")
    con.execute("DELETE FROM devices")
    con.commit(); con.close(); create_checkpoint()
    return {"status":"reset"}

sandbox_db=DB_PATH.parent/"sandbox-evidence.db"

def _refresh_sandbox_copy():
    for path in (sandbox_db, Path(f"{sandbox_db}-wal"), Path(f"{sandbox_db}-shm")):
        path.unlink(missing_ok=True)
    backup_database(sandbox_db)

@app.post("/api/demo/tamper")
def demo_tamper(request: DemoTamperRequest | None = None):
    sandbox_refreshed=False
    if not sandbox_db.exists():
        backup_database(sandbox_db)
    con=connect(sandbox_db)
    row=con.execute(
        "SELECT * FROM evidence WHERE event_id=?" if request else "SELECT * FROM evidence LIMIT 1",
        (request.event_id,) if request else (),
    ).fetchone()
    if request and not row:
        con.close()
        original=connect(DB_PATH)
        source_row=original.execute("SELECT 1 FROM evidence WHERE event_id=?", (request.event_id,)).fetchone()
        original.close()
        if not source_row:
            raise HTTPException(status_code=404, detail="Evidence record not found in the original vault")
        _refresh_sandbox_copy()
        sandbox_refreshed=True
        con=connect(sandbox_db)
        row=con.execute("SELECT * FROM evidence WHERE event_id=?", (request.event_id,)).fetchone()
        if not row:
            con.close()
            raise HTTPException(status_code=404, detail="Evidence record could not be copied to the sandbox")
    if not row: con.close(); return {"status":"no_evidence","detail":"Reset or ingest evidence first"}
    con.execute("UPDATE evidence SET description=? WHERE event_id=?",("SANDBOX MODIFIED DESCRIPTION",row["event_id"]))
    con.commit(); con.close()
    return {
        "status":"tampered",
        "isolated_copy":str(sandbox_db.name),
        "event_id":row["event_id"],
        "sandbox_refreshed":sandbox_refreshed,
    }

@app.post("/api/demo/remove-evidence")
def demo_remove():
    if not sandbox_db.exists():
        backup_database(sandbox_db)
    con=connect(sandbox_db); row=con.execute("SELECT * FROM evidence LIMIT 1").fetchone()
    if not row: con.close(); return {"status":"no_evidence"}
    con.execute("DELETE FROM evidence WHERE event_id=?",(row["event_id"],)); con.commit(); con.close()
    return {"status":"removed","isolated_copy":str(sandbox_db.name),"event_id":row["event_id"]}

@app.post("/api/demo/restore")
def demo_restore():
    if not DB_PATH.exists():
        raise HTTPException(status_code=404, detail="Original evidence vault is unavailable")
    _refresh_sandbox_copy()
    return {"status":"restored","original_vault_unchanged":True,"sandbox_database":sandbox_db.name}

@app.post("/api/demo/verify")
def demo_verify():
    if not sandbox_db.exists():
        return {"status":"unverified","violations":[{"type":"sandbox_missing","detail":"Create a sandbox tamper or removal first"}],"record_count":0,"checkpoint_ok":False}
    return verify(sandbox_db,CHECKPOINT_PATH)
