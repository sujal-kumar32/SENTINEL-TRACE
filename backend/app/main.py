import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from filelock import Timeout as VaultLockTimeout
from starlette.datastructures import Headers

from .agents.ai_provider import ai_status as get_ai_status
from .config import (
    CORS_ORIGINS,
    DEMO_MODE_ENABLED,
    ENROLMENT_ATTEMPT_WINDOW_MINUTES,
    APP_ENV,
    MAX_EVENT_REQUEST_BYTES,
    validate_security_settings,
)
from .database import connect
from .schemas import DemoTamperRequest, EventCreate, SimulationRequest
from .services.evidence_vault import ingest
from .services.integrity import (
    CheckpointConsistencyError,
    reconcile_checkpoint,
    verify,
    utc_now,
)
from .services.ingestion import (
    IngestionForbidden,
    IngestionRateLimited,
    IngestionRejected,
    check_rate_limit,
    validate_live_event,
)
from .services.scenarios import SCENARIOS, generate_scenario_events
from .services.sqlite_backup import backup_database
from .routes.investigations import router as investigation_router
from .routes.investigations import demo_router as demo_investigation_router
from .routes.responses import router as response_router
from .routes.responses import demo_router as demo_response_router
from .routes.client import router as client_router
from .routes.enrolment import router as enrolment_router
from .routes.auth import (
    active_overseer,
    authenticated_device,
    require_demo_overseer,
    resource_ownership,
    router as auth_router,
)
from .services.response_store import sync_synthetic_sessions
from .services.platform_store import init_platform_db
from .services.auth_service import AuthError, AuthRateLimited
from .services.client_service import overseer_devices
from .tenant_context import current_organisation_id, current_data_realm, tenant_paths

app = FastAPI(title="SENTINEL TRACE API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_credentials=True, allow_methods=["*"], allow_headers=["*", "X-CSRF-Token"])


class RequestSizeLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = MAX_EVENT_REQUEST_BYTES if scope["path"] in {
            "/api/events", "/api/devices/enrol", "/api/collector/heartbeat",
        } else 1024 * 1024
        try:
            length = int(Headers(scope=scope).get("content-length", "0"))
        except ValueError:
            return await JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)(scope, receive, send)
        message = "Request payload is too large."
        if length > limit:
            return await JSONResponse({"detail": message}, status_code=413)(scope, receive, send)
        received = 0

        async def limited_receive():
            nonlocal received
            part = await receive()
            received += len(part.get("body", b""))
            if received > limit:
                raise HTTPException(status_code=413, detail=message)
            return part

        await self.app(scope, limited_receive, send)


app.add_middleware(RequestSizeLimit)
app.include_router(investigation_router)
app.include_router(demo_investigation_router)
app.include_router(response_router)
app.include_router(demo_response_router)
app.include_router(client_router)
app.include_router(auth_router)
app.include_router(enrolment_router)

@app.on_event("startup")
def startup():
    validate_security_settings()
    init_platform_db()

@app.exception_handler(Exception)
async def unhandled(request, exc):
    return JSONResponse(status_code=500, content={"detail":"Internal server error","error":"server_error"})


@app.exception_handler(VaultLockTimeout)
async def vault_busy(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Vault busy. Retry later."})


@app.exception_handler(CheckpointConsistencyError)
async def checkpoint_unavailable(request, exc):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(AuthError)
async def enrolment_error(request, exc):
    headers = {"Cache-Control": "no-store"}
    if isinstance(exc, AuthRateLimited):
        headers["Retry-After"] = str(60 * ENROLMENT_ATTEMPT_WINDOW_MINUTES)
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)}, headers=headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    if request.url.path in {"/api/devices/enrol", "/api/collector/heartbeat"}:
        # Pydantic validation details can include input values (including a bearer code).
        return JSONResponse(status_code=422, content={"detail": "Invalid collector request."},
                            headers={"Cache-Control": "no-store"})
    if request.method == "POST" and request.url.path == "/api/events":
        # Retain field-level diagnostics without returning rejected telemetry.
        errors = [{k: error[k] for k in ("loc", "msg", "type")} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})
    return await request_validation_exception_handler(request, exc)

@app.get("/api/health")
def health():
    return {"status":"healthy","timestamp":utc_now()}

@app.get("/api/capabilities")
def capabilities():
    demo_available = DEMO_MODE_ENABLED and APP_ENV != "production"
    ai = get_ai_status()
    return {
        "demo_mode": {
            "available": demo_available,
            "reason": (
                "Authorised local demonstration mode is available."
                if demo_available
                else "Demo mode is disabled or prohibited in production."
            ),
        },
        "ai": {
            "provider": ai["provider"],
            "model": ai["model"],
        },
        "collector_download": True,
    }

@app.get("/api/download/collector")
def download_collector():
    root = Path(__file__).resolve().parents[2]
    executable = root / "collector" / "dist" / "SentinelTraceCollector.exe"
    if executable.exists():
        return FileResponse(
            executable,
            media_type="application/vnd.microsoft.portable-executable",
            filename="SentinelTraceCollector.exe",
        )
    source_dir = root / "collector"
    import io
    import zipfile
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source_dir.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                archive.write(path, path.relative_to(root))
    buffer.seek(0)
    temp = root / "collector" / "dist" / "SentinelTraceCollector-source.zip"
    temp.parent.mkdir(parents=True, exist_ok=True)
    temp.write_bytes(buffer.getvalue())
    return FileResponse(
        temp,
        media_type="application/zip",
        filename="SentinelTraceCollector-source.zip",
    )

@app.post("/api/events")
def post_event(event: EventCreate, device=Depends(authenticated_device)):
    if event.device_id != device.device_id:
        raise HTTPException(status_code=403, detail="Event device ID does not match the authenticated device credential.")
    try:
        validate_live_event(event)
        check_rate_limit(device.device_id)
    except IngestionForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except IngestionRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IngestionRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    try:
        result=ingest(event.model_dump())
    except CheckpointConsistencyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if result["duplicate"]:
        return JSONResponse(status_code=409, content={"detail":"Duplicate event ID or source sequence","event_id":result["event_id"],"classification":result.get("classification","duplicate_submission")})
    return JSONResponse(status_code=201, content=result)

def row_to_event(row):
    d=dict(row)
    d["metadata"]=json.loads(d.pop("metadata_json"))
    d["synthetic"]=bool(d["synthetic"])
    d["provenance"]=d.get("provenance") or ("synthetic_demo" if d["synthetic"] else "live_device")
    d["integrity_status"]="unverified"
    return d

@app.get("/api/events")
def events(page:int=Query(1,ge=1),page_size:int=Query(50,ge=1,le=500),device_id:str|None=None,event_type:str|None=None,severity:str|None=None,scenario_id:str|None=None,user=Depends(active_overseer)):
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
    return {"items":out,"page":page,"page_size":page_size,"total":total,"data_realm":"live"}

@app.get("/api/events/{event_id}", dependencies=[Depends(resource_ownership("event", "event_id"))])
def event_detail(event_id:str,user=Depends(active_overseer)):
    con=connect(); row=con.execute("SELECT * FROM evidence WHERE event_id=?", (event_id,)).fetchone(); con.close()
    if not row: raise HTTPException(status_code=404,detail="Evidence record not found")
    item=row_to_event(row); status=verify()
    item["integrity_status"]="verified" if status["status"]=="verified" else ("integrity_failed" if any(v.get("event_id")==event_id for v in status["violations"]) else "unverified")
    return item

def _devices_payload():
    if current_data_realm() == "live" and current_organisation_id():
        return overseer_devices(current_organisation_id())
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

@app.get("/api/devices")
def devices(user=Depends(active_overseer)):
    return {**_devices_payload(),"data_realm":"live"}

@app.get("/api/devices/{device_id}")
def device_detail(device_id:str,user=Depends(active_overseer)):
    items = overseer_devices(user.organisation_id, device_id=device_id)["items"]
    if not items:
        raise HTTPException(status_code=404, detail="Device not found")
    return items[0]

@app.post("/api/integrity/verify")
def verify_integrity(user=Depends(active_overseer)):
    result=verify()
    con=connect(); con.execute("INSERT INTO verification_history(verified_at,overall_status,violations,chain_length) VALUES(?,?,?,?)",
      (utc_now(),result["status"],json.dumps(result["violations"]),result["record_count"])); con.commit(); con.close()
    return result

@app.get("/api/integrity/status")
def integrity_status(user=Depends(active_overseer)): return verify()

@app.post("/api/integrity/checkpoint/reconcile")
def reconcile_integrity_checkpoint(user=Depends(active_overseer)):
    try:
        result = reconcile_checkpoint()
    except CheckpointConsistencyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    con=connect()
    con.execute("INSERT INTO verification_history(verified_at,overall_status,violations,chain_length) VALUES(?,?,?,?)",
      (utc_now(),result["status"],json.dumps(result["violations"]),result["record_count"]))
    con.commit(); con.close()
    return result

def _dashboard_stats():
    con=connect()
    total=con.execute("SELECT COUNT(*) n FROM evidence").fetchone()["n"]
    suspicious=con.execute("SELECT COUNT(*) n FROM evidence WHERE severity IN ('high','critical')").fetchone()["n"]
    recent=[row_to_event(r) for r in con.execute("SELECT * FROM evidence ORDER BY chain_sequence DESC LIMIT 8").fetchall()]
    con.close()
    integrity=verify()
    failed={v["event_id"] for v in integrity["violations"] if v.get("event_id") and v["type"] in ("record_modified","chain_break")}
    for event in recent:
        event["integrity_status"]="verified" if integrity["status"]=="verified" else ("integrity_failed" if event["event_id"] in failed else "unverified")
    dev=_devices_payload()
    online=sum(1 for d in dev["items"] if d["reporting_status"]=="Online")
    not_reporting=len(dev["items"])-online
    return {"total_events":total,"online_devices":online,"not_reporting_devices":not_reporting,
      "verified_evidence":0 if integrity["status"]!="verified" else total,"integrity_failures":len(integrity["violations"]),
      "suspicious_activity":suspicious,"recent_events":recent,"system_health":"healthy","evidence_chain_status":integrity["status"]}

@app.get("/api/dashboard/stats")
def stats(user=Depends(active_overseer)):
    return {**_dashboard_stats(),"data_realm":"live"}

@app.get("/api/scenarios")
def scenarios(user=Depends(active_overseer)):
    return {"items":[{"id":key,"name":value["name"],"description":value["description"]} for key,value in SCENARIOS.items()]}

@app.post("/api/simulation/start")
def start(req:SimulationRequest,user=Depends(require_demo_overseer)):
    if req.scenario_id not in SCENARIOS:
        raise HTTPException(status_code=422,detail="Unknown synthetic scenario")
    run_id=str(uuid.uuid4())
    con=connect()
    con.execute("INSERT INTO simulation_runs(run_id,scenario_id,device_id,started_at,status) VALUES(?,?,?,?,?)",
      (run_id,req.scenario_id,req.device_id,utc_now(),"running"))
    con.commit(); con.close()
    generated=generate_scenario_events(req.scenario_id,req.device_id)
    for event in generated:
        event["simulation_run_id"] = run_id
    stored=[ingest(event) for event in generated]
    sync_synthetic_sessions(generated)
    return {"status":"started","run_id":run_id,"scenario_id":req.scenario_id,"device_id":req.device_id,"events_created":sum(not item["duplicate"] for item in stored),"data_realm":"demo"}

@app.post("/api/simulation/stop")
def stop(user=Depends(require_demo_overseer)):
    con=connect()
    active=con.execute("SELECT run_id,scenario_id,device_id FROM simulation_runs WHERE status='running' ORDER BY started_at DESC LIMIT 1").fetchone()
    if active:
        device_id=active["device_id"]
        event=generate_scenario_events(active["scenario_id"],device_id)[0]
        event["simulation_run_id"]=active["run_id"]
        event.update(event_type="device_disconnection",description="Synthetic device stopped reporting",metadata={"category":"device status","simulated":True})
        ingest(event)
        con.execute("UPDATE simulation_runs SET status='stopped',stopped_at=? WHERE run_id=? AND status='running'",(utc_now(),active["run_id"]))
        con.commit()
    con.close()
    return {"status":"stopped","evidence_preserved":True,"data_realm":"demo"}

@app.post("/api/simulation/reset")
def reset(user=Depends(require_demo_overseer)):
    con=connect()
    con.execute("UPDATE simulation_runs SET status='stopped',stopped_at=? WHERE status='running'",(utc_now(),))
    con.commit(); con.close()
    return {"status":"reset","evidence_preserved":True,"data_realm":"demo"}

@app.get("/api/demo/events")
def demo_events(user=Depends(require_demo_overseer),page:int=Query(1,ge=1),page_size:int=Query(50,ge=1,le=500),device_id:str|None=None,event_type:str|None=None,severity:str|None=None,scenario_id:str|None=None):
    filters=[("device_id",device_id),("event_type",event_type),("severity",severity),("scenario_id",scenario_id)]
    clauses=[f"{column}=?" for column,value in filters if value]
    params=[value for _,value in filters if value]
    where=" WHERE "+" AND ".join(clauses) if clauses else ""
    con=connect()
    total=con.execute("SELECT COUNT(*) n FROM evidence"+where,params).fetchone()["n"]
    rows=con.execute("SELECT * FROM evidence"+where+" ORDER BY chain_sequence DESC LIMIT ? OFFSET ?",[*params,page_size,(page-1)*page_size]).fetchall()
    con.close()
    integrity=verify()
    failed={v["event_id"] for v in integrity["violations"] if v.get("event_id") and v["type"] in ("record_modified","chain_break")}
    items=[]
    for row in rows:
        item=row_to_event(row)
        item["integrity_status"]="verified" if integrity["status"]=="verified" else ("integrity_failed" if item["event_id"] in failed else "unverified")
        items.append(item)
    return {"items":items,"page":page,"page_size":page_size,"total":total,"data_realm":"demo"}

@app.get("/api/demo/devices")
def demo_devices(user=Depends(require_demo_overseer)):
    return {**_devices_payload(),"data_realm":"demo"}

@app.get("/api/demo/integrity/status")
def demo_integrity_status(user=Depends(require_demo_overseer)):
    return {**verify(),"data_realm":"demo"}

@app.post("/api/demo/integrity/verify")
def demo_verify_integrity(user=Depends(require_demo_overseer)):
    result=verify()
    con=connect(); con.execute("INSERT INTO verification_history(verified_at,overall_status,violations,chain_length) VALUES(?,?,?,?)",
      (utc_now(),result["status"],json.dumps(result["violations"]),result["record_count"])); con.commit(); con.close()
    return {**result,"data_realm":"demo"}

@app.post("/api/demo/integrity/checkpoint/reconcile")
def demo_reconcile_integrity_checkpoint(user=Depends(require_demo_overseer)):
    try:
        result = reconcile_checkpoint()
    except CheckpointConsistencyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    con=connect()
    con.execute("INSERT INTO verification_history(verified_at,overall_status,violations,chain_length) VALUES(?,?,?,?)",
      (utc_now(),result["status"],json.dumps(result["violations"]),result["record_count"]))
    con.commit(); con.close()
    return {**result,"data_realm":"demo"}

@app.get("/api/demo/dashboard/stats")
def demo_dashboard_stats(user=Depends(require_demo_overseer)):
    return {**_dashboard_stats(),"data_realm":"demo"}

def _refresh_sandbox_copy():
    sandbox_db=tenant_paths().sandbox_db
    for path in (sandbox_db, Path(f"{sandbox_db}-wal"), Path(f"{sandbox_db}-shm")):
        path.unlink(missing_ok=True)
    backup_database(sandbox_db)

@app.post("/api/demo/tamper")
def demo_tamper(request: DemoTamperRequest | None = None,user=Depends(require_demo_overseer)):
    return _sandbox_tamper(request)

@app.post("/api/sandbox/tamper")
def sandbox_tamper(request: DemoTamperRequest | None = None,user=Depends(active_overseer)):
    return _sandbox_tamper(request)

def _sandbox_tamper(request):
    sandbox_db=tenant_paths().sandbox_db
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
        original=connect()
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
def demo_remove(user=Depends(require_demo_overseer)):
    return _sandbox_remove()

@app.post("/api/sandbox/remove-evidence")
def sandbox_remove(user=Depends(active_overseer)):
    return _sandbox_remove()

def _sandbox_remove():
    sandbox_db=tenant_paths().sandbox_db
    if not sandbox_db.exists():
        backup_database(sandbox_db)
    con=connect(sandbox_db); row=con.execute("SELECT * FROM evidence LIMIT 1").fetchone()
    if not row: con.close(); return {"status":"no_evidence"}
    con.execute("DELETE FROM evidence WHERE event_id=?",(row["event_id"],)); con.commit(); con.close()
    return {"status":"removed","isolated_copy":str(sandbox_db.name),"event_id":row["event_id"]}

@app.post("/api/demo/restore")
def demo_restore(user=Depends(require_demo_overseer)):
    return _sandbox_restore()

@app.post("/api/sandbox/restore")
def sandbox_restore(user=Depends(active_overseer)):
    return _sandbox_restore()

def _sandbox_restore():
    sandbox_db=tenant_paths().sandbox_db
    if not tenant_paths().evidence_db.exists():
        raise HTTPException(status_code=404, detail="Original evidence vault is unavailable")
    _refresh_sandbox_copy()
    return {"status":"restored","original_vault_unchanged":True,"sandbox_database":sandbox_db.name}

@app.post("/api/demo/verify")
def demo_verify(user=Depends(require_demo_overseer)):
    return _sandbox_verify()

@app.post("/api/sandbox/verify")
def sandbox_verify(user=Depends(active_overseer)):
    return _sandbox_verify()

def _sandbox_verify():
    paths=tenant_paths()
    sandbox_db=paths.sandbox_db
    if not sandbox_db.exists():
        return {"status":"unverified","violations":[{"type":"sandbox_missing","detail":"Create a sandbox tamper or removal first"}],"record_count":0,"checkpoint_ok":False}
    return verify(sandbox_db,paths.checkpoint)
