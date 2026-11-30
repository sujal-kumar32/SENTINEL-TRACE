import json
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import CORS_ORIGINS, DB_PATH, INGESTION_TOKEN
from .database import init_db, connect
from .schemas import EventCreate, SimulationRequest
from .services.evidence_vault import ingest
from .services.integrity import verify, create_checkpoint, utc_now

app = FastAPI(title="SENTINEL TRACE API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

simulation_state = {"running": False, "scenario_id":"A", "device_id":"device-alpha", "thread":None}

@app.on_event("startup")
def startup():
    init_db()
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
    params.extend([(page-1)*page_size,page_size])
    rows=con.execute("SELECT * FROM evidence"+where+" ORDER BY chain_sequence DESC LIMIT ? OFFSET ?",params).fetchall()
    con.close()
    integrity=verify()
    failed={v["event_id"] for v in integrity["violations"] if v["type"] in ("record_modified","chain_break")}
    out=[]
    for r in rows:
        item=row_to_event(r); item["integrity_status"]="integrity_failed" if item["event_id"] in failed else "verified"
        out.append(item)
    return {"items":out,"page":page,"page_size":page_size,"total":total}

@app.get("/api/events/{event_id}")
def event_detail(event_id:str):
    con=connect(); row=con.execute("SELECT * FROM evidence WHERE event_id=?", (event_id,)).fetchone(); con.close()
    if not row: raise HTTPException(status_code=404,detail="Evidence record not found")
    item=row_to_event(row); status=verify()
    item["integrity_status"]="integrity_failed" if any(v.get("event_id")==event_id for v in status["violations"]) else "verified"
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
            state="Online" if age<30 and simulation_state["running"] else "Not reporting"
        d["reporting_status"]=state
        out.append(d)
    return {"items":out,"total":len(out)}

@app.get("/api/devices/{device_id}")
def device_detail(device_id:str):
    con=connect(); row=con.execute("SELECT * FROM devices WHERE device_id=?", (device_id,)).fetchone(); con.close()
    if not row: raise HTTPException(status_code=404,detail="Device not found")
    d=dict(row); d["reporting_status"]="Online" if simulation_state["running"] else "Not reporting"; return d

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
    dev=devices()
    online=sum(1 for d in dev["items"] if d["reporting_status"]=="Online")
    not_reporting=len(dev["items"])-online
    return {"total_events":total,"online_devices":online,"not_reporting_devices":not_reporting,
      "verified_evidence":0 if integrity["status"]!="verified" else total,"integrity_failures":len(integrity["violations"]),
      "suspicious_activity":suspicious,"recent_events":recent,"system_health":"healthy","evidence_chain_status":integrity["status"]}

@app.get("/api/scenarios")
def scenarios():
    return {"items":[
      {"id":"A","name":"Normal employee activity","description":"Ordinary logins and file access.","ground_truth":"benign_normal_activity"},
      {"id":"B","name":"Suspected account compromise","description":"Authentication anomalies, sensitive access and outbound transfer.","ground_truth":"suspicious_account_compromise"},
      {"id":"C","name":"Legitimate admin or VPN activity","description":"Administrative activity with a benign explanation.","ground_truth":"legitimate_administration"}
    ]}

@app.post("/api/simulation/start")
def start(req:SimulationRequest):
    simulation_state.update(running=True,scenario_id=req.scenario_id,device_id=req.device_id)
    return {"status":"started","scenario_id":req.scenario_id,"device_id":req.device_id}

@app.post("/api/simulation/stop")
def stop(): simulation_state["running"]=False; return {"status":"stopped","evidence_preserved":True}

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

@app.post("/api/demo/tamper")
def demo_tamper():
    shutil.copy2(DB_PATH,sandbox_db)
    con=connect(sandbox_db); row=con.execute("SELECT * FROM evidence LIMIT 1").fetchone()
    if not row: con.close(); return {"status":"no_evidence","detail":"Reset or ingest evidence first"}
    con.execute("UPDATE evidence SET description=? WHERE event_id=?",("SANDBOX MODIFIED DESCRIPTION",row["event_id"]))
    con.commit(); con.close()
    return {"status":"tampered","isolated_copy":str(sandbox_db.name),"event_id":row["event_id"]}

@app.post("/api/demo/remove-evidence")
def demo_remove():
    shutil.copy2(DB_PATH,sandbox_db)
    con=connect(sandbox_db); row=con.execute("SELECT * FROM evidence LIMIT 1").fetchone()
    if not row: con.close(); return {"status":"no_evidence"}
    con.execute("DELETE FROM evidence WHERE event_id=?",(row["event_id"],)); con.commit(); con.close()
    return {"status":"removed","isolated_copy":str(sandbox_db.name),"event_id":row["event_id"]}

@app.post("/api/demo/restore")
def demo_restore():
    sandbox_db.unlink(missing_ok=True)
    if not DB_PATH.exists(): init_db()
    return {"status":"restored","original_vault_unchanged":True}

@app.post("/api/demo/verify")
def demo_verify():
    if not sandbox_db.exists():
        return {"status":"unverified","violations":[{"type":"sandbox_missing","detail":"Create a sandbox tamper or removal first"}],"record_count":0,"checkpoint_ok":False}
    return verify(sandbox_db)
