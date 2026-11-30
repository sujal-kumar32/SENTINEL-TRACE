import React,{useEffect,useMemo,useRef,useState} from "react";
import {Activity,ShieldCheck,HardDrive,MonitorCog,FlaskConical,Bot,RadioTower,FileText,RefreshCw,AlertTriangle,CheckCircle2,Download} from "lucide-react";
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {Background,Controls,MiniMap,ReactFlow} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import api from "./services/api";

const nav=[
 ["Overview",Activity],["Cyber Black Box",HardDrive],["Evidence Integrity",ShieldCheck],["Device Monitor",MonitorCog],["Incident Simulation",FlaskConical],
 ["AI Investigation",Bot],["Response Center",RadioTower,true],["Reports",FileText,true]
];

function Badge({text,type="normal"}){const c={normal:"bg-slate-700 text-slate-200",verified:"bg-emerald-950 text-emerald-300",failed:"bg-red-950 text-red-300",warning:"bg-amber-950 text-amber-300"};return <span className={`rounded-full px-2 py-1 text-xs ${c[type]||c.normal}`}>{text}</span>}
function Stat({title,value,icon:Icon,color="text-cyan-300"}){return <div className="card p-4"><div className="flex justify-between"><div><p className="text-sm text-slate-400">{title}</p><p className="mt-2 text-3xl font-semibold text-slate-100">{value}</p></div><Icon className={color}/></div></div>}
function ModelCard({title,subtitle,icon:Icon,status,tone,metric}){const tilt=e=>{const box=e.currentTarget.getBoundingClientRect();const px=(e.clientX-box.left)/box.width-.5;const py=(e.clientY-box.top)/box.height-.5;e.currentTarget.style.setProperty("--rx",`${-py*7}deg`);e.currentTarget.style.setProperty("--ry",`${px*7}deg`)};const reset=e=>{e.currentTarget.style.setProperty("--rx","0deg");e.currentTarget.style.setProperty("--ry","0deg")};return <article className={`model-card model-${tone}`} onMouseMove={tilt} onMouseLeave={reset}><div className="model-icon"><Icon size={21}/></div><div className="model-info"><p>{subtitle}</p><h3>{title}</h3><div className="model-meta"><span><i/> {status}</span><b>{metric}</b></div></div></article>}

function integrityViolationMessage(violation,subject){
 const event=violation.event_id?` (event ${violation.event_id})`:"";
 switch(violation.type){
  case "checkpoint_mismatch":
   return `${subject} contains ${violation.expected} records, but its checkpoint references ${violation.actual}.${subject==="Sandbox"?" Restore the sandbox to sync it with the original vault.":""}`;
  case "checkpoint_authentication_failed":
   return "The checkpoint HMAC could not be authenticated.";
  case "checkpoint_missing":
   return "The checkpoint is missing or could not be read.";
  case "record_modified":
   return `The stored hash does not match this evidence record${event}; it may have been changed.`;
  case "chain_break":
   return `The hash-chain link is broken${event}.`;
  case "sequence_inconsistency":
   return `Evidence sequence is inconsistent${event}: expected ${violation.expected}, found ${violation.actual}.`;
  case "source_sequence_gap":
   return `Source ${violation.source_id} has a sequence gap${event}: expected ${violation.expected}, found ${violation.actual}.`;
  default:
   return `Integrity check reported an issue${event}: ${violation.type}.`;
 }
}

function IntegrityViolationList({violations,subject,tone="text-red-300"}){
 return <ul className={`mt-3 list-disc space-y-1 pl-5 text-sm ${tone}`}>{violations.map((violation,index)=><li key={`${violation.type}-${violation.event_id||index}`}>{integrityViolationMessage(violation,subject)}</li>)}</ul>
}

function EvidenceGlobe({status,recordCount,violationCount,onSelected}){
 const mount=useRef(null);
 const [selected,setSelected]=useState("Core");
 useEffect(()=>{
  const host=mount.current;if(!host)return;
  const scene=new THREE.Scene();
  const camera=new THREE.PerspectiveCamera(38,host.clientWidth/host.clientHeight,.1,100);
  camera.position.set(0,1.2,8);
  const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio,2));
  renderer.setSize(host.clientWidth,host.clientHeight);
  renderer.outputColorSpace=THREE.SRGBColorSpace;
  host.appendChild(renderer.domElement);
  const controls=new OrbitControls(camera,renderer.domElement);
  controls.enableDamping=true;controls.dampingFactor=.055;
  controls.enablePan=false;controls.minDistance=5.5;controls.maxDistance=11;
  controls.autoRotate=true;controls.autoRotateSpeed=.45;

  scene.add(new THREE.AmbientLight(0x83d5df,.8));
  const key=new THREE.DirectionalLight(0x67e8f9,2.2);key.position.set(4,5,6);scene.add(key);
  const rim=new THREE.PointLight(status==="verified"?0x34d399:0xfb7185,18,12);rim.position.set(-4,-2,-2);scene.add(rim);

  const core=new THREE.Mesh(
   new THREE.IcosahedronGeometry(1.42,2),
   new THREE.MeshPhysicalMaterial({color:0x12364a,emissive:status==="verified"?0x0b4a3a:0x4a1020,emissiveIntensity:.38,metalness:.55,roughness:.26,transmission:.12,clearcoat:.8})
  );core.userData.name="Cyber Black Box";
  scene.add(core);
  const wire=new THREE.LineSegments(
   new THREE.WireframeGeometry(new THREE.IcosahedronGeometry(1.48,2)),
   new THREE.LineBasicMaterial({color:0x67e8f9,transparent:true,opacity:.38})
  );scene.add(wire);

  const rings=[];
  [[2.05,.18,0],[2.55,-.55,0],[1.95,.75,0]].forEach((ringData,index)=>{
   const ring=new THREE.Mesh(new THREE.TorusGeometry(ringData[0],.012,8,160),new THREE.MeshBasicMaterial({color:index===0?0x67e8f9:0x22d3ee,transparent:true,opacity:.48}));
   ring.rotation.set(ringData[1],ringData[2],index*.55);ring.userData.spin=(index%2?-.003:.004);scene.add(ring);rings.push(ring);
  });
  const nodes=[];
  const nodeSpecs=[
   {name:"Evidence",detail:`${recordCount} records`,position:[1.65,.85,.4],color:0x67e8f9},
   {name:"Integrity",detail:`${violationCount} violations`,position:[-1.65,.85,.4],color:violationCount?0xfb7185:0x34d399},
   {name:"Checkpoint",detail:status==="verified"?"Authenticated":"Review required",position:[0,-1.45,.5],color:status==="verified"?0x34d399:0xfbbf24}
  ];
  nodeSpecs.forEach((spec)=>{
   const group=new THREE.Group();group.position.set(...spec.position);group.userData.name=spec.name;group.userData.detail=spec.detail;
   const body=new THREE.Mesh(new THREE.SphereGeometry(.24,24,24),new THREE.MeshPhysicalMaterial({color:spec.color,emissive:spec.color,emissiveIntensity:.55,roughness:.2,metalness:.3}));
   body.userData.name=spec.name;body.userData.detail=spec.detail;
   const halo=new THREE.Mesh(new THREE.RingGeometry(.24,.29,32),new THREE.MeshBasicMaterial({color:spec.color,transparent:true,opacity:.7,side:THREE.DoubleSide}));
   group.add(body,halo);scene.add(group);nodes.push(body);
   const connector=new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0,0,0),new THREE.Vector3(...spec.position)]),new THREE.LineBasicMaterial({color:spec.color,transparent:true,opacity:.22}));
   scene.add(connector);
  });

  const particleCount=220;const positions=new Float32Array(particleCount*3);
  for(let i=0;i<particleCount;i++){const radius=3+Math.random()*3.2;const theta=Math.random()*Math.PI*2;const phi=Math.acos(2*Math.random()-1);positions[i*3]=radius*Math.sin(phi)*Math.cos(theta);positions[i*3+1]=radius*Math.cos(phi);positions[i*3+2]=radius*Math.sin(phi)*Math.sin(theta)}
  const particles=new THREE.Points(new THREE.BufferGeometry().setAttribute("position",new THREE.BufferAttribute(positions,3)),new THREE.PointsMaterial({color:0x67e8f9,size:.018,transparent:true,opacity:.7}));
  scene.add(particles);

  const raycaster=new THREE.Raycaster();const pointer=new THREE.Vector2();const label=host.parentElement?.querySelector(".globe-label");
  const pointerMove=e=>{const rect=renderer.domElement.getBoundingClientRect();pointer.x=((e.clientX-rect.left)/rect.width)*2-1;pointer.y=-((e.clientY-rect.top)/rect.height)*2+1;raycaster.setFromCamera(pointer,camera);const hit=raycaster.intersectObjects(nodes,false)[0];renderer.domElement.style.cursor=hit?"pointer":"grab";if(hit&&label){label.textContent=`${hit.object.userData.name} · ${hit.object.userData.detail}`;label.classList.add("visible")}else if(label)label.classList.remove("visible")};
  const click=e=>{const rect=renderer.domElement.getBoundingClientRect();pointer.x=((e.clientX-rect.left)/rect.width)*2-1;pointer.y=-((e.clientY-rect.top)/rect.height)*2+1;raycaster.setFromCamera(pointer,camera);const hit=raycaster.intersectObjects(nodes,false)[0];if(hit){setSelected(hit.object.userData.name);onSelected?.(hit.object.userData.name)}};
  renderer.domElement.addEventListener("pointermove",pointerMove);renderer.domElement.addEventListener("click",click);
  let frame;const animate=()=>{frame=requestAnimationFrame(animate);core.rotation.y+=.002;wire.rotation.y-=.0018;rings.forEach(r=>r.rotation.z+=r.userData.spin);particles.rotation.y+=.00035;controls.update();renderer.render(scene,camera)};animate();
  const resize=()=>{if(!host.clientWidth||!host.clientHeight)return;camera.aspect=host.clientWidth/host.clientHeight;camera.updateProjectionMatrix();renderer.setSize(host.clientWidth,host.clientHeight)};
  window.addEventListener("resize",resize);
  return()=>{cancelAnimationFrame(frame);window.removeEventListener("resize",resize);renderer.domElement.removeEventListener("pointermove",pointerMove);renderer.domElement.removeEventListener("click",click);controls.dispose();renderer.dispose();host.removeChild(renderer.domElement)};
 },[status,recordCount,violationCount,onSelected]);
 return <div className="evidence-globe"><div className="globe-label"/><div ref={mount} className="globe-canvas"/><div className="globe-selected"><span>FOCUS</span><strong>{selected}</strong></div></div>
}

function App(){
 const [page,setPage]=useState("Overview"); const [data,setData]=useState(null); const [events,setEvents]=useState([]); const [devices,setDevices]=useState([]); const [integrity,setIntegrity]=useState(null); const [integrityBusy,setIntegrityBusy]=useState(false); const [integrityMessage,setIntegrityMessage]=useState(null); const [sandboxIntegrity,setSandboxIntegrity]=useState(null); const [sandboxBusy,setSandboxBusy]=useState(""); const [sandboxMessage,setSandboxMessage]=useState(null); const [error,setError]=useState(""); const [loading,setLoading]=useState(true);
 const [globeFocus,setGlobeFocus]=useState("Cyber Black Box");
 const [search,setSearch]=useState("");const [severity,setSeverity]=useState("");
 const load=async()=>{setLoading(true);setError("");try{const [s,e,d,i]=await Promise.all([api.get("/api/dashboard/stats"),api.get("/api/events",{params:{page_size:100}}),api.get("/api/devices"),api.get("/api/integrity/status")]);setData(s.data);setEvents(e.data.items);setDevices(d.data.items);setIntegrity(i.data)}catch(e){setError("Cannot reach the FastAPI backend at "+(import.meta.env.VITE_API_URL||"http://localhost:8000"))}finally{setLoading(false)}};
 const verifyIntegrity=async()=>{setIntegrityBusy(true);setIntegrityMessage(null);try{const response=await api.post("/api/integrity/verify");const result=response.data;setIntegrity(result);setIntegrityMessage(result.status==="verified"?{type:"success",text:`Verification complete: ${result.record_count} records checked. The SHA-256 chain and HMAC checkpoint are valid.`}:{type:"error",text:`Verification complete: ${result.violations.length} integrity finding(s) detected. Review the findings below.`});await load()}catch(e){setIntegrityMessage({type:"error",text:e.response?.data?.detail||e.message||"Evidence verification failed."})}finally{setIntegrityBusy(false)}};
 const refreshSandbox=async()=>{const result=await api.post("/api/demo/verify");setSandboxIntegrity(result.data);return result.data};
 const runSandboxAction=async(action,label)=>{setSandboxBusy(action);setSandboxMessage(null);try{const response=await api.post(`/api/demo/${action}`);const result=await refreshSandbox();const detail=response.data.detail?` — ${response.data.detail}`:"";const event=response.data.event_id?` (event ${response.data.event_id})`:"";const outcome=response.data.status==="no_evidence"?"warning":"success";setSandboxMessage({type:outcome,text:`${label}: ${response.data.status}${event}${detail}. Sandbox verification: ${result.status}.`});await load()}catch(e){setSandboxMessage({type:"error",text:e.response?.data?.detail||e.message||"Sandbox operation failed."})}finally{setSandboxBusy("")}};
 useEffect(()=>{load();const id=setInterval(load,5000);return()=>clearInterval(id)},[]);
 useEffect(()=>{if(page==="Evidence Integrity"){setSandboxMessage(null);refreshSandbox().catch(e=>setSandboxMessage({type:"error",text:e.response?.data?.detail||e.message||"Could not load sandbox verification."}))}},[page]);
 const filtered=events.filter(e=>(e.event_id+e.event_type+e.device_id).toLowerCase().includes(search.toLowerCase())&&(!severity||e.severity===severity));

 let body;
 if(error) body=<div className="card p-8 text-center"><AlertTriangle className="mx-auto text-red-400"/><p className="mt-3 text-red-300">{error}</p><button className="btn mt-4" onClick={load}>Retry connection</button></div>;
 else if(page==="Overview") body=<div className="space-y-5">
 <section className="command-hero card" onMouseMove={e=>{const box=e.currentTarget.getBoundingClientRect();const px=(e.clientX-box.left)/box.width-.5;const py=(e.clientY-box.top)/box.height-.5;e.currentTarget.style.setProperty("--hero-rx",`${-py*3}deg`);e.currentTarget.style.setProperty("--hero-ry",`${px*3}deg`)}} onMouseLeave={e=>{e.currentTarget.style.setProperty("--hero-rx","0deg");e.currentTarget.style.setProperty("--hero-ry","0deg")}}>
  <div className="hero-copy">
   <div className="hero-kicker"><span className="live-dot"/> LIVE CYBER BLACK BOX</div>
   <h2>Evidence Command Centre</h2>
   <p>Preserving, chaining and continuously validating the security record.</p>
  </div>
  <EvidenceGlobe
   status={data?.evidence_chain_status||"unverified"}
   recordCount={data?.total_events||0}
   violationCount={data?.integrity_failures||0}
   onSelected={setGlobeFocus}
  />
 </section>
 <section className="mission-strip" aria-label="Guided incident check">
  <button className={globeFocus==="Evidence"?"mission-step active": "mission-step"} onClick={()=>setPage("Cyber Black Box")}><span>01</span><div><small>EXPLORE</small><strong>Review preserved evidence</strong></div></button>
  <button className={globeFocus==="Integrity"?"mission-step active": "mission-step"} onClick={()=>setPage("Evidence Integrity")}><span>02</span><div><small>VERIFY</small><strong>Check the cryptographic chain</strong></div></button>
  <button className={globeFocus==="Checkpoint"?"mission-step active": "mission-step"} onClick={()=>setPage("Device Monitor")}><span>03</span><div><small>MONITOR</small><strong>Confirm device reporting</strong></div></button>
 </section>
 <div className="grid grid-cols-2 gap-4 xl:grid-cols-5"><Stat title="Received events" value={data?.total_events||0} icon={Activity}/><Stat title="Online devices" value={data?.online_devices||0} icon={MonitorCog} color="text-emerald-400"/><Stat title="Not reporting" value={data?.not_reporting_devices||0} icon={AlertTriangle} color="text-amber-400"/><Stat title="Verified evidence" value={data?.verified_evidence||0} icon={ShieldCheck} color="text-emerald-400"/><Stat title="Suspicious activity" value={data?.suspicious_activity||0} icon={AlertTriangle} color="text-red-400"/></div>
 <section className="model-grid">
  <ModelCard title="Ingestion Engine" subtitle="Evidence capture" icon={RadioTower} status="Active" tone="cyan" metric={`${data?.total_events||0} records`} />
  <ModelCard title="Cryptographic Core" subtitle="SHA-256 chain" icon={ShieldCheck} status={data?.evidence_chain_status==="verified"?"Verified":"Review"} tone={data?.evidence_chain_status==="verified"?"green":"red"} metric={`${data?.integrity_failures||0} violations`} />
  <ModelCard title="Device Sentinel" subtitle="Reporting monitor" icon={MonitorCog} status={(data?.online_devices||0)>0?"Online":"Not reporting"} tone={(data?.online_devices||0)>0?"green":"amber"} metric={`${data?.not_reporting_devices||0} stopped`} />
 </section>
 <div className="grid gap-5 xl:grid-cols-[1.55fr_.75fr]">
  <div className="card p-5"><div className="section-heading"><div><p className="eyebrow">LIVE EVENT STREAM</p><h2>Recent security events</h2></div><span className="stream-count">{data?.recent_events?.length||0} shown</span></div><EventTable rows={data?.recent_events||[]}/></div>
  <div className="card signal-card"><div className="section-heading"><div><p className="eyebrow">SYSTEM SIGNAL</p><h2>Vault health</h2></div><Badge text={data?.evidence_chain_status||"unverified"} type={data?.evidence_chain_status==="verified"?"verified":"failed"}/></div><div className="vault-checks"><div><span className={integrity?.checkpoint_ok?"check-indicator good":"check-indicator bad"}/><div><strong>Checkpoint authentication</strong><small>{integrity?.checkpoint_ok?"HMAC verified":"Checkpoint invalid or unavailable"}</small></div></div><div><span className={data?.evidence_chain_status==="verified"?"check-indicator good":"check-indicator bad"}/><div><strong>Evidence chain</strong><small>{data?.verified_evidence||0} verified records · {data?.integrity_failures||0} integrity findings</small></div></div></div><div className="signal-footer"><span><b>{data?.verified_evidence||0}</b> verified</span><span><b>{data?.integrity_failures||0}</b> failures</span></div></div>
 </div>
 </div>;
 else if(page==="Cyber Black Box") body=<div className="card p-5"><div className="mb-4 flex flex-wrap gap-3"><input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Search evidence"/><select value={severity} onChange={e=>setSeverity(e.target.value)}><option value="">All severities</option><option>low</option><option>medium</option><option>high</option><option>critical</option></select></div><EventTable rows={filtered}/></div>;
 else if(page==="Evidence Integrity") body=<div className="grid gap-5 lg:grid-cols-2">
  <div className="card p-5">
   <h2 className="font-semibold">Hash chain status</h2>
   <p className="mt-4 text-2xl">{integrity?.status}</p>
   <p className="mt-2 text-sm text-slate-400">{integrity?.record_count||0} records · checkpoint {integrity?.checkpoint_ok?"valid":"missing or invalid"}</p>
   <button className="btn mt-5 flex items-center gap-2" disabled={integrityBusy} onClick={verifyIntegrity}><RefreshCw size={14} className={integrityBusy?"animate-spin":""}/>{integrityBusy?"Verifying…":"Verify Evidence"}</button>
   {integrityMessage&&<p role={integrityMessage.type==="error"?"alert":"status"} aria-live="polite" className={`mt-4 text-sm ${integrityMessage.type==="error"?"text-red-300":"text-emerald-300"}`}>{integrityMessage.text}</p>}
  </div>
  <div className="card p-5">
   <h2 className="font-semibold">Sandbox integrity demonstration</h2>
   <div className="mt-4 flex flex-wrap gap-2">
    <button className="btn btn-amber flex items-center gap-2" disabled={Boolean(sandboxBusy)} onClick={()=>runSandboxAction("tamper","Tamper test copy")}><RefreshCw size={14} className={sandboxBusy==="tamper"?"animate-spin":""}/>{sandboxBusy==="tamper"?"Tampering…":"Tamper test copy"}</button>
    <button className="btn btn-danger flex items-center gap-2" disabled={Boolean(sandboxBusy)} onClick={()=>runSandboxAction("remove-evidence","Remove test record")}><RefreshCw size={14} className={sandboxBusy==="remove-evidence"?"animate-spin":""}/>{sandboxBusy==="remove-evidence"?"Removing…":"Remove test record"}</button>
    <button className="btn flex items-center gap-2" disabled={Boolean(sandboxBusy)} onClick={()=>runSandboxAction("restore","Restore sandbox")}><RefreshCw size={14} className={sandboxBusy==="restore"?"animate-spin":""}/>{sandboxBusy==="restore"?"Restoring…":"Restore sandbox"}</button>
   </div>
   <p className="mt-4 text-sm text-slate-400">Operations affect only an isolated disposable database copy.</p>
   {sandboxMessage&&<p role="status" aria-live="polite" className={`mt-4 text-sm ${sandboxMessage.type==="error"?"text-red-300":sandboxMessage.type==="warning"?"text-amber-300":"text-emerald-300"}`}>{sandboxMessage.text}</p>}
   {sandboxIntegrity&&<div className="mt-4 rounded-lg border border-slate-700 bg-slate-950/40 p-3" aria-live="polite">
    <div className="flex flex-wrap items-center justify-between gap-2">
     <h3 className="font-medium">Sandbox verification: <span className={sandboxIntegrity.status==="verified"?"text-emerald-300":"text-red-300"}>{sandboxIntegrity.status}</span></h3>
     <span className="text-xs text-slate-400">{sandboxIntegrity.record_count} records · checkpoint {sandboxIntegrity.checkpoint_ok?"valid":"invalid"}</span>
    </div>
    {sandboxIntegrity.violations?.length?<IntegrityViolationList violations={sandboxIntegrity.violations} subject="Sandbox"/>:<p className="mt-3 text-sm text-emerald-300">No sandbox violations detected.</p>}
   </div>}
  </div>
  <div className="card p-5 lg:col-span-2">
   <h2 className="font-semibold">Original vault integrity</h2>
   {integrity?.violations?.length?<IntegrityViolationList violations={integrity.violations} subject="Original vault"/>:<p className="mt-3 text-emerald-300">No original-vault violations detected. The demonstration uses a separate sandbox copy.</p>}
  </div>
 </div>;
 else if(page==="Device Monitor") body=<div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{devices.map(d=><div className="card p-5" key={d.device_id}><div className="flex justify-between"><h3>{d.device_name||d.device_id}</h3><Badge text={d.reporting_status} type={d.reporting_status==="Online"?"verified":"warning"}/></div><p className="mt-4 text-sm text-slate-400">Last heartbeat</p><p>{d.last_heartbeat||"Never"}</p><p className="mt-3 text-sm text-slate-400">Preserved events</p><p className="text-xl">{d.total_received_events||0}</p></div>)}</div>;
 else if(page==="Incident Simulation") body=<Simulation load={load}/>;
 else if(page==="AI Investigation") body=<InvestigationWorkspace onNavigate={setPage}/>;
 else if(page==="Response Center") body=<ResponseCenter onNavigate={setPage}/>;
 else if(page==="Reports") body=<ReportsWorkspace onNavigate={setPage}/>;
 else body=<div className="card p-10 text-center"><Badge text="PHASE 3" type="verified"/><h2 className="mt-4 text-xl">{page}</h2><p className="mt-2 text-slate-400">Simulated response and report workflows are enabled. No real-world containment is performed.</p></div>;

 return <div className="min-h-screen bg-[#07101f]"><aside className="fixed inset-y-0 left-0 w-60 border-r border-slate-800 bg-[#091525] p-4"><div className="mb-8 flex items-center gap-2 px-2"><ShieldCheck className="text-cyan-400"/><div><p className="font-bold text-slate-100">SENTINEL TRACE</p><p className="text-[10px] tracking-widest text-slate-500">CYBER BLACK BOX</p></div></div><nav className="space-y-1">{nav.map(([label,Icon,planned])=>{const active=page===label;return <button key={label} onClick={()=>setPage(label)} className={`nav-item ${active?"active":""}`}><Icon size={18}/><span>{label}</span>{planned&&<span className="ml-auto text-[9px] text-cyan-400">P3</span>}</button>})}</nav></aside><main className="ml-60 p-6"><header className="mb-6 flex items-center justify-between"><div><p className="text-sm text-slate-500">NEXTGEN AI HACKATHON 2026</p><h1 className="text-2xl font-semibold">{page}</h1></div><button className="btn flex items-center gap-2" onClick={load}><RefreshCw size={16}/>Refresh</button></header>{loading&&!data?<div className="card p-8">Loading dashboard…</div>:body}</main></div>
}

function EventTable({rows}){if(!rows.length)return <div className="p-8 text-center text-slate-400">No security evidence received yet.</div>;return <div className="table-wrap"><table><thead><tr><th>Event ID</th><th>Timestamp</th><th>Device</th><th>Event type</th><th>Severity</th><th>Evidence hash</th><th>Integrity</th></tr></thead><tbody>{rows.map(r=><tr key={r.event_id}><td className="font-mono text-xs">{r.event_id.slice(0,8)}…</td><td>{r.timestamp}</td><td>{r.device_id}</td><td>{r.event_type}</td><td><Badge text={r.severity} type={r.severity==="critical"||r.severity==="high"?"failed":r.severity==="medium"?"warning":"normal"}/></td><td className="font-mono text-xs">{r.event_hash?.slice(0,16)}…</td><td><Badge text={r.integrity_status||"unverified"} type={r.integrity_status==="integrity_failed"?"failed":"verified"}/></td></tr>)}</tbody></table></div>}

function Simulation({load}){
 const [scenario,setScenario]=useState("A");
 const [message,setMessage]=useState(null);
 const [busy,setBusy]=useState("");
 const run=async(action)=>{
  setBusy(action);setMessage(null);
  try{
   const response=await api.post(`/api/simulation/${action}`,action==="start"?{scenario_id:scenario,device_id:"device-alpha"}:{});
   await load();
   let text;
   if(action==="start"){
    const count=response.data.events_created??0;
    text=count>0?`Scenario ${scenario} started. ${count} new synthetic events added to the evidence vault.`:`Scenario ${scenario} started. No new events were added because these records already exist.`;
   }else if(action==="stop"){
    text="Simulation stopped. Existing evidence was preserved.";
   }else{
    text="The local evidence vault, device records and verification history were reset.";
   }
   setMessage({type:"success",text});
  }catch(e){
   setMessage({type:"error",text:e.response?.data?.detail||e.message||"Simulation action failed."});
  }finally{setBusy("")}
 };
 return <div className="space-y-5"><div className="card p-5"><h2 className="font-semibold">Synthetic incident scenario</h2><div className="mt-4 flex flex-wrap gap-3"><select value={scenario} onChange={e=>setScenario(e.target.value)} disabled={Boolean(busy)}><option value="A">A — Normal employee activity</option><option value="B">B — Suspected account compromise</option><option value="C">C — Legitimate admin or VPN activity</option></select><button className="btn" disabled={Boolean(busy)} onClick={()=>run("start")}>{busy==="start"?"Starting…":"Start simulation"}</button><button className="btn btn-danger" disabled={Boolean(busy)} onClick={()=>run("stop")}>{busy==="stop"?"Stopping…":"Stop device"}</button><button className="btn" disabled={Boolean(busy)} onClick={()=>run("reset")}>{busy==="reset"?"Resetting…":"Reset"}</button></div>{message&&<p role={message.type==="error"?"alert":"status"} aria-live="polite" className={`mt-4 text-sm ${message.type==="error"?"text-red-300":"text-emerald-300"}`}>{message.text}</p>}</div><div className="grid gap-4 md:grid-cols-3"><Stat title="Scenario" value={scenario} icon={FlaskConical}/><Stat title="Data source" value="Synthetic" icon={CheckCircle2} color="text-emerald-400"/><Stat title="Device" value="device-alpha" icon={MonitorCog}/></div></div>
}

function InvestigationWorkspace({onNavigate}){
 const [scenario,setScenario]=useState("B");
 const [deviceId,setDeviceId]=useState("");
 const [investigation,setInvestigation]=useState(null);
 const [aiStatus,setAiStatus]=useState(null);
 const [baselineEvaluation,setBaselineEvaluation]=useState(null);
 const [stressResult,setStressResult]=useState(null);
 const [busy,setBusy]=useState("");
 const [error,setError]=useState("");
 const [message,setMessage]=useState("");
 const [selectedNode,setSelectedNode]=useState(null);
 const [challengeClaim,setChallengeClaim]=useState("possible_unauthorised_data_transfer");

 const loadInvestigation=async(id)=>{
  const response=await api.get(`/api/investigations/${id}`);
  setInvestigation(response.data);
  setSelectedNode(null);
  return response.data;
 };

 useEffect(()=>{
  let active=true;
  Promise.all([api.get("/api/ai/status"),api.get("/api/investigations")])
   .then(async([status,list])=>{
    if(!active)return;
    setAiStatus(status.data);
    if(list.data.items.length){
     const latest=await api.get(`/api/investigations/${list.data.items[0].investigation_id}`);
     if(active)setInvestigation(latest.data);
    }
   })
   .catch(e=>{if(active)setError(e.response?.data?.detail||"Could not load investigation services.")});
  return()=>{active=false};
 },[]);

 const startInvestigation=async()=>{
  setBusy("start");setError("");setMessage("");setBaselineEvaluation(null);setStressResult(null);
  try{
   const response=await api.post("/api/investigations",{scenario_id:scenario,device_id:deviceId||undefined,include_ai:true});
   setInvestigation(response.data);
   setMessage("Investigation snapshot created from verified vault evidence.");
  }catch(e){setError(e.response?.data?.detail||e.message||"Investigation could not be started.")}
  finally{setBusy("")}
 };

 const refresh=async()=>{
  if(!investigation)return;
  setBusy("refresh");setError("");
  try{await loadInvestigation(investigation.investigation_id);setMessage("Investigation results refreshed from the saved evidence snapshot.")}
  catch(e){setError(e.response?.data?.detail||e.message||"Investigation could not be refreshed.")}
  finally{setBusy("")}
 };

 const revalidate=async()=>{
  if(!investigation)return;
  setBusy("revalidate");setError("");setMessage("");
  try{
   await api.post(`/api/investigations/${investigation.investigation_id}/revalidate`,{});
   await loadInvestigation(investigation.investigation_id);
   setMessage("Evidence revalidated. Dependent claims and graph were recalculated deterministically.");
  }catch(e){setError(e.response?.data?.detail||e.message||"Evidence revalidation failed.")}
  finally{setBusy("")}
 };

 const compareBaseline=async()=>{
  setBusy("baseline");setError("");setMessage("");
  try{
   const response=await api.post("/api/evaluations/baseline",{scenario_id:investigation?.scenario_id||scenario,device_id:investigation?.evidence_snapshot?.device_id||deviceId||undefined});
   setBaselineEvaluation(response.data);
  }catch(e){setError(e.response?.data?.detail||e.message||"Baseline evaluation failed.")}
  finally{setBusy("")}
 };

 const runStress=async(action,payload={})=>{
  if(!investigation)return;
  setBusy(action);setError("");setMessage("");
  try{
   const url=action==="restore"
    ?`/api/investigations/${investigation.investigation_id}/stress-test/reset`
    :action==="add_alternative"
     ?`/api/investigations/${investigation.investigation_id}/stress-test/add-alternative`
     :`/api/investigations/${investigation.investigation_id}/stress-test`;
   const response=action==="restore"
    ?await api.post(url)
    :action==="apply_sandbox_integrity"
     ?await (async()=>{
       const target=snapshot.find(event=>event.event_type==="unusual_outbound_data_transfer"&&event.state==="VERIFIED")||snapshot.find(event=>event.state==="VERIFIED");
       if(!target)throw new Error("No verified snapshot evidence is available to challenge.");
       await api.post("/api/demo/tamper",{event_id:target.event_id});
       return api.post(url,{action});
      })()
     :await api.post(url,action==="add_alternative"?payload:{action,...payload});
   const result=response.data;
   setStressResult(result);
   setInvestigation(current=>({...current,claims:result.after_claims,graph:result.graph,recovery:result.recovery,response_eligibility:result.response_eligibility,stress_state:result.stress_state}));
   const changed=result.change_summary?.changed_claims||[];
   setMessage(changed.length?`${changed.length} claim state(s) changed after ${action.replaceAll("_"," ")}.`:`${action.replaceAll("_"," ")} complete. No claim state changed.`);
  }catch(e){setError(e.response?.data?.detail||e.message||"Evidence stress test failed.")}
  finally{setBusy("")}
 };

 const nodes=useMemo(()=>{
  const entries=investigation?.graph?.nodes||[];
  const columns={evidence:0,source:300,user:300,device:300,session:300,claim:650,missing:1000};
  const counts={};
  return entries.map(item=>{
   const column=columns[item.type]??300;
   const key=String(column);
   const row=counts[key]||0;counts[key]=row+1;
   return {id:item.id,type:"default",position:{x:column,y:row*92},className:`investigation-node node-${String(item.state||"").toLowerCase()}`,data:{label:<div><strong>{item.label}</strong><small>{item.state}</small></div>,node:item}};
  });
 },[investigation?.graph]);
 const edges=useMemo(()=>(investigation?.graph?.edges||[]).map((edge,index)=>({id:`edge-${index}`,source:edge.source,target:edge.target,label:edge.type,type:"smoothstep",style:{stroke:edge.type==="CONTRADICTS"?"#fb7185":edge.type==="MISSING_REQUIREMENT"?"#fbbf24":"#38bdf8"},labelStyle:{fill:"#94a3b8",fontSize:9}})),[investigation?.graph]);

 const snapshot=investigation?.evidence_snapshot?.events||[];
 const stress=investigation?.stress_state||{};
 const actualFailures=stress.sandbox_verification;
 const claims=investigation?.claims||[];

 return <div className="space-y-5">
  <section className="card p-5">
   <div className="flex flex-wrap items-start justify-between gap-4">
    <div><p className="eyebrow">EVIDENCE SURVIVAL ENGINE</p><h2 className="mt-2 text-xl font-semibold">Investigate, challenge and revalidate evidence</h2><p className="mt-2 max-w-3xl text-sm text-slate-400">Claims are evaluated by deterministic evidence rules. Gemini proposals, when configured, remain separate and cannot override integrity or claim validation.</p></div>
    <Badge text={aiStatus?.available?"Gemini configured":"Deterministic-only"} type={aiStatus?.available?"normal":"warning"}/>
   </div>
   {aiStatus?.reason&&<p className="mt-3 text-sm text-amber-300">{aiStatus.reason}</p>}
   <div className="mt-4 flex flex-wrap items-end gap-3">
    <label className="text-sm text-slate-300">Scenario<select className="mt-1 block" value={scenario} onChange={e=>setScenario(e.target.value)}><option value="A">A — Normal activity</option><option value="B">B — Suspected compromise</option><option value="C">C — Admin / VPN activity</option></select></label>
    <label className="text-sm text-slate-300">Device filter (optional)<input className="mt-1 block" value={deviceId} onChange={e=>setDeviceId(e.target.value)} placeholder="All devices"/></label>
    <button className="btn flex items-center gap-2" disabled={Boolean(busy)} onClick={startInvestigation}><RefreshCw size={14} className={busy==="start"?"animate-spin":""}/>{busy==="start"?"Investigating…":"Start investigation"}</button>
    {investigation&&<><button className="btn" disabled={Boolean(busy)} onClick={revalidate}>{busy==="revalidate"?"Revalidating…":"Revalidate evidence"}</button><button className="btn" disabled={Boolean(busy)} onClick={refresh}>Refresh results</button><button className="btn" disabled={Boolean(busy)} onClick={compareBaseline}>{busy==="baseline"?"Evaluating…":"Run Gemini-only comparison"}</button></>}
    <button className="btn" onClick={()=>onNavigate("Incident Simulation")}>Generate synthetic evidence</button>
   </div>
   {investigation&&<div className="mt-4 flex flex-wrap gap-3 text-xs text-slate-400"><span>Investigation {investigation.investigation_id}</span><span>{snapshot.length} snapshot records</span><span>AI: {investigation.ai_status}</span>{investigation.stale&&<span className="text-amber-300">Evidence changed since snapshot — revalidate before stress testing</span>}</div>}
   {message&&<p role="status" aria-live="polite" className="mt-3 text-sm text-emerald-300">{message}</p>}
   {error&&<p role="alert" className="mt-3 text-sm text-red-300">{error}</p>}
  </section>

  {!investigation?<section className="card p-8 text-center text-slate-400">Select a scenario and start an investigation. It will use only records that exist in the evidence vault.</section>:<>
   {investigation.stale&&<div className="card border-amber-700 p-4 text-sm text-amber-200">New or changed vault evidence makes this saved snapshot stale. Revalidate to refresh the snapshot; this does not change original evidence.</div>}
   <div className="grid gap-5 xl:grid-cols-2">
    <section className="card p-5"><h2 className="font-semibold">Investigator Agent</h2>{investigation.investigator?<><p className="mt-3 text-slate-200">{investigation.investigator.summary}</p><h3 className="mt-4 text-sm font-semibold text-cyan-300">Proposed hypotheses</h3><div className="mt-2 space-y-3">{investigation.investigator.hypotheses.map(h=><article key={h.hypothesis_id} className="rounded-lg border border-slate-700 p-3"><div className="flex flex-wrap justify-between gap-2"><strong>{h.title}</strong><Badge text={h.preliminary_assessment} type="warning"/></div><p className="mt-2 text-sm text-slate-400">{h.description}</p><p className="mt-2 text-xs text-slate-500">Evidence IDs: {h.supporting_evidence_ids.join(", ")||"none cited"}</p></article>)}</div><details className="mt-4 text-sm"><summary className="cursor-pointer text-cyan-300">Observations, entities and timeline</summary><pre className="mt-2 max-h-64 overflow-auto text-xs text-slate-400">{JSON.stringify({observations:investigation.investigator.observations,affected_entities:investigation.investigator.affected_entities,timeline:investigation.investigator.timeline,missing_evidence:investigation.investigator.missing_evidence,recommended_steps:investigation.investigator.recommended_investigation_steps,limitations:investigation.investigator.limitations},null,2)}</pre></details></>:<p className="mt-3 text-sm text-slate-400">No Gemini proposal is available. Deterministic findings remain active; no AI response is fabricated.</p>}</section>
    <section className="card p-5"><h2 className="font-semibold">Skeptic Agent</h2>{investigation.skeptic?<><h3 className="mt-3 text-sm text-amber-300">Alternative explanations</h3><ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-300">{investigation.skeptic.alternative_explanations.map((item,index)=><li key={index}>{item}</li>)}</ul><h3 className="mt-4 text-sm text-amber-300">Objections and missing evidence</h3><ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-300">{[...investigation.skeptic.objections,...investigation.skeptic.unsupported_claims,...investigation.skeptic.missing_evidence,...investigation.skeptic.recommended_checks].map((item,index)=><li key={index}>{item}</li>)}</ul><p className="mt-3 text-xs text-slate-500">Contradictory evidence IDs: {investigation.skeptic.contradictory_evidence_ids.join(", ")||"none cited"}</p></>:<p className="mt-3 text-sm text-slate-400">Skeptic output is unavailable until Gemini is configured and a validated Investigator response is returned.</p>}</section>
   </div>

   {investigation.ai_errors?.length>0&&<section className="card p-4 text-sm text-amber-200"><h2 className="font-semibold">AI status details</h2><ul className="mt-2 list-disc pl-5">{investigation.ai_errors.map((item,index)=><li key={index}>{item}</li>)}</ul></section>}
   {Object.values(investigation.ai_token_usage||{}).some(Boolean)&&<p className="text-xs text-slate-500">Gemini token usage: {JSON.stringify(investigation.ai_token_usage)}</p>}
   {baselineEvaluation&&<section className="card p-5"><div className="flex flex-wrap justify-between gap-3"><div><h2 className="font-semibold">Gemini-only baseline comparison</h2><p className="mt-1 text-xs text-slate-400">{baselineEvaluation.evaluation_scope}</p></div><Badge text={baselineEvaluation.baseline_status} type={baselineEvaluation.baseline_status==="completed"?"verified":"warning"}/></div>{baselineEvaluation.baseline_reason&&<p className="mt-3 text-sm text-amber-300">{baselineEvaluation.baseline_reason}</p>}<div className="mt-4 grid gap-3 md:grid-cols-2">{[["Evidence Survival Engine",baselineEvaluation.engine_metrics],["Gemini-only baseline",baselineEvaluation.baseline_metrics]].map(([label,metrics])=><div className="rounded-lg border border-slate-700 p-3" key={label}><h3 className="font-medium">{label}</h3>{metrics?<><p className="mt-2 text-sm text-slate-300">{metrics.true_positive} expected claim types matched · {metrics.false_positive} extra · {metrics.false_negative} missed</p><p className="mt-1 text-xs text-slate-500">Synthetic expected types: {metrics.expected_synthetic_claim_types.join(", ")||"none"}</p></>:<p className="mt-2 text-sm text-slate-400">No live baseline result; no output is fabricated.</p>}</div>)}</div>{baselineEvaluation.unsupported_evidence_references?.length>0&&<p className="mt-3 text-sm text-red-300">Unrecognized evidence references: {baselineEvaluation.unsupported_evidence_references.join(", ")}</p>}<ul className="mt-3 list-disc pl-5 text-xs text-slate-500">{baselineEvaluation.limitations.map((item,index)=><li key={index}>{item}</li>)}</ul></section>}
   {investigation.ai_validation?.validated_hypotheses?.length>0&&<section className="card p-5"><h2 className="font-semibold">Deterministic AI-claim validation</h2><div className="mt-3 grid gap-3 md:grid-cols-2">{investigation.ai_validation.validated_hypotheses.map(item=><div className="rounded-lg border border-slate-700 p-3" key={item.hypothesis_id}><div className="flex justify-between gap-2"><strong>{item.ai_proposed_hypothesis.title}</strong><Badge text={item.validation_status} type={item.validation_status==="SUPPORTED"?"verified":"warning"}/></div><p className="mt-2 text-sm text-slate-400">{item.validation_reason}</p></div>)}</div></section>}

   <section className="card p-5"><div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="font-semibold">Validated findings</h2><p className="mt-1 text-xs text-slate-400">Supported means the configured evidence rules are met; it is not proof of a real-world fact.</p></div><Badge text={investigation.evidence_snapshot.integrity_status} type={investigation.evidence_snapshot.integrity_status==="verified"?"verified":"failed"}/></div><div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-3">{claims.map(claim=><article key={claim.claim_id} className="rounded-lg border border-slate-700 bg-slate-950/30 p-3"><div className="flex items-start justify-between gap-2"><strong className="text-sm">{claim.title}</strong><Badge text={claim.status} type={claim.status==="SUPPORTED"?"verified":claim.status==="CONTESTED"||claim.status==="REFUTED"?"failed":"warning"}/></div><p className="mt-2 text-xs text-slate-400">{claim.reason}</p><p className="mt-2 text-xs text-slate-500">Supports: {claim.supporting_evidence_ids.join(", ")||"none"}</p>{claim.contradictory_evidence_ids.length>0&&<p className="mt-1 text-xs text-red-300">Contradictions: {claim.contradictory_evidence_ids.join(", ")}</p>}{claim.missing_evidence_types.length>0&&<p className="mt-1 text-xs text-amber-300">Missing: {claim.missing_evidence_types.join(", ")}</p>}</article>)}</div></section>

   <section className="card p-5"><div className="flex flex-wrap justify-between gap-3"><div><h2 className="font-semibold">Evidence dependency graph</h2><p className="mt-1 text-xs text-slate-400">Backend-derived evidence, entity, claim and missing-requirement relationships. Drag/zoom/pan to explore; click a node for details.</p></div><div className="flex flex-wrap gap-2 text-xs text-slate-400"><span>Verified</span><span>Missing</span><span>Integrity failed / contradiction</span></div></div><div className="mt-4 h-[520px] overflow-hidden rounded-lg border border-slate-800 bg-slate-950/40"><ReactFlow nodes={nodes} edges={edges} fitView nodesDraggable={false} nodesConnectable={false} onNodeClick={(_,node)=>setSelectedNode(node.data.node)}><Background color="#294256"/><Controls/><MiniMap pannable zoomable/></ReactFlow></div>{selectedNode&&<div className="mt-3 rounded-lg border border-slate-700 p-3"><div className="flex justify-between"><strong>{selectedNode.label}</strong><button className="text-xs text-cyan-300" onClick={()=>setSelectedNode(null)}>Close</button></div><p className="mt-1 text-xs text-slate-400">Type: {selectedNode.type} · State: {selectedNode.state}</p>{selectedNode.details&&<pre className="mt-2 overflow-auto text-xs text-slate-400">{JSON.stringify(selectedNode.details,null,2)}</pre>}</div>}</section>

   <section className="card p-5"><div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="font-semibold">Cyber Evidence Stress Test</h2><p className="mt-1 max-w-3xl text-sm text-slate-400">Exclusions affect only this investigation snapshot. Applying sandbox findings requires an actual failed result from the isolated cryptographic sandbox. No original vault record is changed.</p></div><button className="btn btn-danger" disabled={Boolean(busy)} onClick={()=>runStress("restore")}>Restore investigation snapshot</button></div>
    <div className="mt-4 flex flex-wrap items-center gap-2"><button className="btn btn-amber" disabled={Boolean(busy)} onClick={()=>runStress("apply_sandbox_integrity")}>Tamper isolated copy & apply verified result</button><select value={challengeClaim} onChange={e=>setChallengeClaim(e.target.value)}>{claims.map(claim=><option key={claim.claim_id} value={claim.claim_id}>{claim.title}</option>)}</select><button className="btn" disabled={Boolean(busy)} onClick={()=>runStress("add_contradiction",{claim_id:challengeClaim})}>Add simulated contradiction</button></div>
    {actualFailures&&<div className="mt-3 text-sm text-amber-300"><p>Sandbox verification: {actualFailures.status}; {actualFailures.violations.length} integrity finding(s) applied only to matching investigation evidence.</p><IntegrityViolationList violations={actualFailures.violations} subject="Sandbox" tone="text-amber-300"/></div>}
    <div className="mt-4 overflow-auto"><table><thead><tr><th>Evidence</th><th>Time</th><th>Source / session</th><th>State</th><th>Stress test</th></tr></thead><tbody>{snapshot.map(event=>{const state=stress.sandbox_failed_evidence_ids?.includes(event.event_id)?"INTEGRITY_FAILED":stress.excluded_evidence_ids?.includes(event.event_id)?"EXCLUDED":event.state;return <tr key={event.event_id}><td><strong>{event.event_type}</strong><small className="block font-mono text-xs text-slate-500">{event.event_id}</small></td><td>{event.timestamp}</td><td>{event.source_id}<small className="block text-xs text-slate-500">{event.session_id||"no session"}</small></td><td><Badge text={state} type={state==="VERIFIED"?"verified":state==="INTEGRITY_FAILED"?"failed":"warning"}/></td><td>{state==="EXCLUDED"?<button className="btn text-xs" disabled={Boolean(busy)} onClick={()=>runStress("add_alternative",{evidence_id:event.event_id})}>Restore as alternative</button>:state==="VERIFIED"?<button className="btn btn-danger text-xs" disabled={Boolean(busy)} onClick={()=>runStress("exclude",{evidence_id:event.event_id})}>Exclude</button>:<span className="text-xs text-slate-500">Not eligible</span>}</td></tr>})}</tbody></table></div>
   </section>
   {stressResult&&<section className="card p-5"><h2 className="font-semibold">Stress-test comparison</h2><p className="mt-1 text-xs text-slate-400">Changes below are computed from the prior and current deterministic claim results.</p>{stressResult.change_summary.changed_claims.length?<div className="mt-3 overflow-auto"><table><thead><tr><th>Claim</th><th>Before</th><th>After</th><th>Why</th></tr></thead><tbody>{stressResult.change_summary.changed_claims.map(item=><tr key={item.claim_id}><td>{item.claim_id}</td><td>{item.before}</td><td>{item.after}</td><td>{item.reason}</td></tr>)}</tbody></table></div>:<p className="mt-3 text-sm text-slate-400">No claim state changed in this operation.</p>}<p className="mt-3 text-xs text-slate-400">Changed: {stressResult.claims_affected.join(", ")||"none"} · Unchanged: {stressResult.claims_unchanged.join(", ")||"none"}</p>{stressResult.affected_evidence_ids.length>0&&<p className="mt-2 font-mono text-xs text-amber-300">Affected evidence: {stressResult.affected_evidence_ids.join(", ")}</p>}</section>}

   {investigation.stress_state?.simulated_contradictions?.length>0&&<div className="card border-amber-700 p-3 text-sm text-amber-200">Simulated challenge only: {investigation.stress_state.simulated_contradictions.map(item=>item.label).join(" ")}</div>}
   {investigation.response_eligibility&&<section className="card p-5"><h2 className="font-semibold">Phase 3 response eligibility interface</h2><div className="mt-3 flex flex-wrap items-center gap-3"><Badge text={investigation.response_eligibility.eligibility_status} type={investigation.response_eligibility.eligibility_status==="ELIGIBLE_FOR_SIMULATION"?"verified":"warning"}/><span className="text-sm text-slate-300">{investigation.response_eligibility.explanation}</span></div><p className="mt-2 text-xs text-slate-500">Proposed action: {investigation.response_eligibility.action_type}. No real-world action is executed.</p></section>}

   <section className="card p-5"><h2 className="font-semibold">Alternative evidence source recommendations</h2><p className="mt-1 text-xs text-slate-400">Suggested sources only; SENTINEL TRACE has not accessed these systems or recovered their records.</p><div className="mt-3 grid gap-2 md:grid-cols-2">{investigation.recovery.map(source=><div className="rounded-lg border border-slate-700 p-3" key={source.source_type}><div className="flex justify-between gap-2"><strong className="text-sm">{source.label}</strong><Badge text={source.currently_available?"Available":"Not connected"} type={source.currently_available?"verified":"warning"}/></div><p className="mt-2 text-xs text-slate-400">May resolve: {source.could_resolve_requirements.join(", ")}</p><p className="mt-1 text-xs text-slate-500">Related claims: {source.relevant_claim_ids.join(", ")}</p></div>)}</div></section>
  </>}
 </div>;
}

function ResponseCenter({onNavigate}){
 const [investigations,setInvestigations]=useState([]);
 const [investigationId,setInvestigationId]=useState("");
 const [investigation,setInvestigation]=useState(null);
 const [options,setOptions]=useState(null);
 const [organisation,setOrganisation]=useState(null);
 const [actionType,setActionType]=useState("REVOKE_SUSPICIOUS_SESSION");
 const [targetId,setTargetId]=useState("");
 const [preview,setPreview]=useState(null);
 const [evaluation,setEvaluation]=useState(null);
 const [audit,setAudit]=useState([]);
 const [busy,setBusy]=useState("");
 const [error,setError]=useState("");
 const [message,setMessage]=useState("");

 useEffect(()=>{
  let active=true;
  Promise.all([api.get("/api/investigations"),api.get("/api/organisation/state")])
   .then(([list,org])=>{
    if(!active)return;
    setInvestigations(list.data.items);
    setOrganisation(org.data);
    if(list.data.items.length)setInvestigationId(list.data.items[0].investigation_id);
   })
   .catch(e=>{if(active)setError(e.response?.data?.detail||"Could not load response services.")});
  return()=>{active=false};
 },[]);

 useEffect(()=>{
  if(!investigationId)return;
  let active=true;
  setBusy("load");setError("");setPreview(null);setEvaluation(null);
  Promise.all([
   api.get(`/api/investigations/${investigationId}`),
   api.get("/api/responses/options",{params:{investigation_id:investigationId}}),
   api.get("/api/responses/audit",{params:{investigation_id:investigationId}})
  ]).then(([detail,available,history])=>{
   if(!active)return;
   setInvestigation(detail.data);setOptions(available.data);setAudit(history.data.items);
   const evidenceSessionId=responseEvidenceSession(detail.data);
   setTargetId(available.data.targets.find(item=>item.entity_type==="session"&&item.entity_id===evidenceSessionId)?.entity_id||"");
  }).catch(e=>{if(active)setError(e.response?.data?.detail||"Could not load the selected investigation response data.")})
   .finally(()=>{if(active)setBusy("")});
  return()=>{active=false};
 },[investigationId]);

 const targets=(options?.targets||[]).filter(item=>{
  if(actionType==="REVOKE_SUSPICIOUS_SESSION")return item.entity_type==="session";
  if(actionType==="RESTRICT_ACCOUNT")return item.entity_type==="account";
  if(actionType==="ISOLATE_VIRTUAL_DEVICE")return item.entity_type==="device";
  return true;
 });
 const refreshAudit=async()=>{
  const [history,org]=await Promise.all([
   api.get("/api/responses/audit",{params:{investigation_id:investigationId}}),
   api.get("/api/organisation/state")
  ]);
  setAudit(history.data.items);setOrganisation(org.data);
 };
 const syncEvidence=async()=>{
  if(!investigation)return;
  setBusy("sync");setError("");setMessage("");
  try{
   const result=await api.post("/api/organisation/sync",{investigation_id:investigationId,evidence_version:investigation.evidence_version});
   setOrganisation(result.data.organisation);
   const available=await api.get("/api/responses/options",{params:{investigation_id:investigationId}});
   setOptions(available.data);
   const evidenceSessionId=responseEvidenceSession(investigation);
   setTargetId(available.data.targets.find(item=>item.entity_type==="session"&&item.entity_id===evidenceSessionId)?.entity_id||"");
   setMessage(`${result.data.synthetic_sessions_added_or_refreshed} synthetic session(s) synced into the virtual organisation.`);
  }catch(e){setError(e.response?.data?.detail||e.message||"Synthetic evidence sync failed.")}
  finally{setBusy("")}
 };
 const revalidate=async()=>{
  if(!investigation)return;
  setBusy("revalidate");setError("");setMessage("");
  try{
   await api.post(`/api/investigations/${investigationId}/revalidate`,{});
   const [detail,available]=await Promise.all([
    api.get(`/api/investigations/${investigationId}`),
    api.get("/api/responses/options",{params:{investigation_id:investigationId}})
   ]);
   setInvestigation(detail.data);setOptions(available.data);setPreview(null);setEvaluation(null);
   const evidenceSessionId=responseEvidenceSession(detail.data);
   setTargetId(available.data.targets.find(item=>item.entity_type==="session"&&item.entity_id===evidenceSessionId)?.entity_id||"");
   setMessage("Investigation evidence revalidated. Policy and eligibility will use the refreshed snapshot.");
  }catch(e){setError(e.response?.data?.detail||e.message||"Investigation revalidation failed.")}
  finally{setBusy("")}
 };
 const runPreview=async()=>{
  if(!investigation||!actionType)return;
  setBusy("preview");setError("");setMessage("");setEvaluation(null);
  try{
   const result=await api.post("/api/responses/preview",{investigation_id:investigationId,evidence_version:investigation.evidence_version,action_type:actionType,target_entity_id:targetId||null});
   setPreview(result.data);
  }catch(e){setError(e.response?.data?.detail||e.message||"Response preview failed.")}
  finally{setBusy("")}
 };
 const recordDecision=async()=>{
  if(!investigation)return;
  setBusy("evaluate");setError("");setMessage("");
  try{
   const result=await api.post("/api/responses/evaluate",{investigation_id:investigationId,evidence_version:investigation.evidence_version,action_type:actionType,target_entity_id:targetId||null});
   setEvaluation(result.data);
   await refreshAudit();
   setMessage("Policy decision recorded in the response audit.");
  }catch(e){setError(e.response?.data?.detail||e.message||"Policy evaluation failed.")}
  finally{setBusy("")}
 };
 const approveAndExecute=async()=>{
  if(!evaluation)return;
  setBusy("execute");setError("");setMessage("");
  try{
   const result=await api.post("/api/responses/execute",{response_id:evaluation.response_id,human_approved:true});
   setEvaluation(result.data);
   await refreshAudit();
   setMessage(result.data.execution_result?.executed?"Human-approved virtual action executed and verified.":result.data.explanation);
  }catch(e){setError(e.response?.data?.detail||e.message||"Simulated response was not executed.")}
  finally{setBusy("")}
 };
 const resetOrganisation=async()=>{
  if(!window.confirm("Reset only the virtual organisation? Evidence and response audit history will be preserved."))return;
  setBusy("reset");setError("");setMessage("");
  try{
   const result=await api.post("/api/organisation/reset");
   setOrganisation(result.data);setEvaluation(null);setPreview(null);
   await refreshAudit();
   setMessage("Virtual organisation reset. Evidence and response audit history were preserved.");
  }catch(e){setError(e.response?.data?.detail||e.message||"Virtual organisation reset failed.")}
  finally{setBusy("")}
 };

 const policyResult=preview||evaluation;
 return <div className="space-y-5">
  <section className="card p-5">
   <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="eyebrow">SIMULATION ONLY · HUMAN APPROVAL REQUIRED</p><h2 className="mt-2 text-xl font-semibold">Evidence-gated response workflow</h2><p className="mt-2 max-w-3xl text-sm text-slate-400">Review a what-if preview, record the deterministic policy result, then explicitly approve an allowed action. No host, network, real account or external system is changed.</p></div><Badge text="Virtual organisation" type="verified"/></div>
   <div className="mt-4 flex flex-wrap items-end gap-3">
    {investigations.length>0?<label className="text-sm text-slate-300">Investigation<select className="mt-1 block max-w-xl" value={investigationId} onChange={e=>setInvestigationId(e.target.value)}>{investigations.map(item=><option key={item.investigation_id} value={item.investigation_id}>{item.scenario_id} · {item.investigation_id.slice(0,8)} · {item.created_at}</option>)}</select></label>:<button className="btn" onClick={()=>onNavigate("AI Investigation")}>Create an investigation</button>}
    {investigation&&<><label className="text-sm text-slate-300">Action<select className="mt-1 block" value={actionType} onChange={e=>{setActionType(e.target.value);setPreview(null);setEvaluation(null)}}>{(options?.actions||[]).map(item=><option key={item.action_type} value={item.action_type}>{item.label}{item.execution_supported?" · executable in simulation":" · preview only"}</option>)}</select></label><label className="text-sm text-slate-300">Virtual target<select className="mt-1 block max-w-md" value={targetId} onChange={e=>{setTargetId(e.target.value);setPreview(null);setEvaluation(null)}}><option value="">Select a target</option>{targets.map(item=><option key={item.entity_id} value={item.entity_id}>{item.label} · {item.status}</option>)}</select></label>{investigation.stale&&<button className="btn" disabled={Boolean(busy)} onClick={revalidate}>{busy==="revalidate"?"Revalidating…":"Revalidate evidence"}</button>}<button className="btn" disabled={Boolean(busy)||investigation.stale} onClick={syncEvidence}>{busy==="sync"?"Syncing…":"Sync verified synthetic evidence"}</button><button className="btn" disabled={Boolean(busy)||!targetId||investigation.stale} onClick={runPreview}>{busy==="preview"?"Previewing…":"Preview impact"}</button></>}
   </div>
   {investigation?.stale&&<p className="mt-3 text-sm text-amber-300">This investigation is stale. Revalidate before syncing or requesting a response.</p>}
   {message&&<p role="status" aria-live="polite" className="mt-3 text-sm text-emerald-300">{message}</p>}
   {error&&<p role="alert" className="mt-3 text-sm text-red-300">{error}</p>}
  </section>
  {policyResult&&<section className="card p-5">
   <div className="flex flex-wrap items-center justify-between gap-3"><div><p className="eyebrow">{evaluation?"RECORDED POLICY DECISION":"WHAT-IF PREVIEW"}</p><h2 className="mt-1 text-lg font-semibold">{policyResult.action_type}</h2></div><Badge text={policyResult.decision} type={policyResult.decision==="HUMAN_APPROVAL_REQUIRED"?"warning":policyResult.decision==="APPROVED_FOR_SIMULATION"?"verified":"failed"}/></div>
   <p className="mt-3 text-sm text-slate-300">{policyResult.explanation}</p>
   {policyResult.blocking_conditions?.length>0&&<ul className="mt-3 list-disc pl-5 text-sm text-amber-300">{policyResult.blocking_conditions.map((item,index)=><li key={index}>{item}</li>)}</ul>}
   <div className="mt-4 grid gap-3 md:grid-cols-3"><div className="rounded-lg border border-slate-700 p-3"><small className="text-slate-400">Affected sessions</small><p className="mt-1 text-sm">{policyResult.operational_impact?.affected_sessions?.join(", ")||"None"}</p></div><div className="rounded-lg border border-slate-700 p-3"><small className="text-slate-400">Affected virtual devices</small><p className="mt-1 text-sm">{policyResult.operational_impact?.affected_devices?.join(", ")||"None"}</p></div><div className="rounded-lg border border-slate-700 p-3"><small className="text-slate-400">Evidence IDs</small><p className="mt-1 break-all text-xs">{policyResult.evidence_ids?.join(", ")||"None"}</p></div></div>
   <div className="mt-4 flex flex-wrap gap-2">{!evaluation&&<button className="btn" disabled={Boolean(busy)||preview?.decision==="INVALID_ACTION"} onClick={recordDecision}>{busy==="evaluate"?"Evaluating…":"Record policy decision"}</button>}{evaluation?.decision==="HUMAN_APPROVAL_REQUIRED"&&<button className="btn btn-amber" disabled={Boolean(busy)} onClick={approveAndExecute}>{busy==="execute"?"Executing in simulation…":"Approve & execute in simulation"}</button>}</div>
   {evaluation?.decision==="HUMAN_APPROVAL_REQUIRED"&&<p className="mt-3 text-xs text-amber-300">The button above is the explicit human approval. Execution rechecks evidence integrity, freshness, target identity and policy before changing virtual state.</p>}
  </section>}
  <section className="grid gap-5 xl:grid-cols-2">
   <div className="card p-5"><div className="flex items-center justify-between gap-3"><div><h2 className="font-semibold">Simulated organisation</h2><p className="mt-1 text-xs text-slate-400">Isolated local state; never connected to production systems.</p></div><button className="btn text-xs" disabled={Boolean(busy)} onClick={resetOrganisation}>{busy==="reset"?"Resetting…":"Reset virtual state"}</button></div><div className="mt-4 max-h-96 space-y-2 overflow-auto">{(organisation?.entities||[]).map(entity=><div key={entity.entity_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 p-3"><div><strong className="text-sm">{entity.label}</strong><small className="block text-xs text-slate-500">{entity.entity_type} · {entity.username||entity.device_id||entity.session_id||entity.entity_id}</small></div><Badge text={entity.status} type={entity.status==="ACTIVE"||entity.status==="ONLINE"?"verified":"warning"}/></div>)}</div></div>
   <div className="card p-5"><h2 className="font-semibold">Response audit trail</h2><p className="mt-1 text-xs text-slate-400">Append-only lifecycle events for proposals, policy blocks, approvals, execution and virtual resets.</p><div className="mt-4 max-h-96 space-y-3 overflow-auto">{audit.length?audit.map(item=><article key={item.response_id} className="rounded-lg border border-slate-800 p-3"><div className="flex flex-wrap justify-between gap-2"><strong className="text-sm">{item.action_type}</strong><Badge text={item.decision} type={item.executed_at?"verified":"warning"}/></div><small className="mt-1 block text-slate-500">{item.created_at} · {item.response_id}</small><ol className="mt-3 space-y-2 border-l border-slate-700 pl-3">{(item.events||[]).map((event,index)=><li key={`${event.event_type}-${index}`}><strong className="text-xs text-cyan-300">{event.event_type}</strong><p className="text-xs text-slate-400">{event.created_at} · {event.detail?.explanation||event.decision}</p></li>)}</ol></article>):<p className="text-sm text-slate-400">No response decisions have been recorded for this investigation.</p>}</div></div>
  </section>
 </div>;
}

function responseEvidenceSession(investigation){
 const requiredClaimIds=new Set(["possible_account_compromise","possible_unauthorised_data_transfer"]);
 const evidenceIds=new Set((investigation.claims||[])
  .filter(claim=>requiredClaimIds.has(claim.claim_id)&&claim.status==="SUPPORTED")
  .flatMap(claim=>claim.supporting_evidence_ids||[]));
 const sessionIds=new Set(investigation.evidence_snapshot.events
  .filter(event=>evidenceIds.has(event.event_id)&&event.state==="VERIFIED"&&event.session_id)
  .map(event=>event.session_id));
 return sessionIds.size===1?[...sessionIds][0]:"";
}

function ReportsWorkspace({onNavigate}){
 const [investigations,setInvestigations]=useState([]);
 const [investigationId,setInvestigationId]=useState("");
 const [reports,setReports]=useState([]);
 const [report,setReport]=useState(null);
 const [busy,setBusy]=useState("");
 const [error,setError]=useState("");
 const [message,setMessage]=useState("");
 useEffect(()=>{
  let active=true;
  Promise.all([api.get("/api/investigations"),api.get("/api/reports")])
   .then(async([list,history])=>{
    if(!active)return;
    setInvestigations(list.data.items);setReports(history.data.items);
    if(list.data.items.length)setInvestigationId(list.data.items[0].investigation_id);
    if(history.data.items.length){
     const latest=await api.get(`/api/reports/${history.data.items[0].report_id}`);
     if(active)setReport(latest.data);
    }
   }).catch(e=>{if(active)setError(e.response?.data?.detail||"Could not load reports.")});
  return()=>{active=false};
 },[]);
 const generate=async()=>{
  if(!investigationId)return;
  setBusy("generate");setError("");setMessage("");
  try{
   const created=await api.post("/api/reports",{investigation_id:investigationId});
   const history=await api.get("/api/reports");
   setReport(created.data);setReports(history.data.items);
   setMessage("Report generated and saved from the selected investigation snapshot.");
  }catch(e){setError(e.response?.data?.detail||e.message||"Report generation failed.")}
  finally{setBusy("")}
 };
 const openReport=async(reportId)=>{
  setBusy("open");setError("");
  try{const response=await api.get(`/api/reports/${reportId}`);setReport(response.data)}
  catch(e){setError(e.response?.data?.detail||e.message||"Could not load the selected report.")}
  finally{setBusy("")}
 };
 const download=()=>{
  if(!report)return;
  const blob=new Blob([JSON.stringify(report,null,2)],{type:"application/json"});
  const url=URL.createObjectURL(blob);const link=document.createElement("a");
  link.href=url;link.download=`sentinel-report-${report.report_id}.json`;
  document.body.appendChild(link);link.click();link.remove();URL.revokeObjectURL(url);
 };
 return <div className="space-y-5">
  <section className="card p-5"><p className="eyebrow">DETERMINISTIC INVESTIGATION REPORT</p><h2 className="mt-2 text-xl font-semibold">Evidence-grounded reporting</h2><p className="mt-2 max-w-3xl text-sm text-slate-400">Reports capture the saved snapshot, integrity status, deterministic claims, recommendations and response audit. Synthetic ground truth and unverified AI performance are not presented as real-world findings.</p><div className="mt-4 flex flex-wrap items-end gap-3">{investigations.length?<label className="text-sm text-slate-300">Investigation<select className="mt-1 block max-w-xl" value={investigationId} onChange={e=>setInvestigationId(e.target.value)}>{investigations.map(item=><option key={item.investigation_id} value={item.investigation_id}>{item.scenario_id} · {item.investigation_id.slice(0,8)} · {item.created_at}</option>)}</select></label>:<button className="btn" onClick={()=>onNavigate("AI Investigation")}>Create an investigation</button>}{investigationId&&<button className="btn" disabled={Boolean(busy)} onClick={generate}>{busy==="generate"?"Generating…":"Generate report"}</button>}{report&&<button className="btn flex items-center gap-2" onClick={download}><Download size={14}/>Download JSON</button>}</div>{message&&<p role="status" aria-live="polite" className="mt-3 text-sm text-emerald-300">{message}</p>}{error&&<p role="alert" className="mt-3 text-sm text-red-300">{error}</p>}</section>
  <div className="grid gap-5 xl:grid-cols-[.65fr_1.35fr]">
   <section className="card p-5"><h2 className="font-semibold">Saved reports</h2><div className="mt-3 space-y-2">{reports.length?reports.map(item=><button key={item.report_id} className="w-full rounded-lg border border-slate-800 p-3 text-left hover:border-cyan-700" disabled={Boolean(busy)} onClick={()=>openReport(item.report_id)}><strong className="block text-sm">{item.investigation_id.slice(0,12)}…</strong><small className="text-slate-400">{item.created_at}</small></button>):<p className="text-sm text-slate-400">No reports saved yet.</p>}</div></section>
   <section className="card p-5">{report?<><div className="flex flex-wrap items-start justify-between gap-3"><div><h2 className="font-semibold">Report summary</h2><p className="mt-1 text-xs text-slate-400">Generated {report.generated_at} · {report.report_id}</p></div><div className="flex gap-2"><Badge text={report.evidence_integrity} type={report.evidence_integrity==="verified"?"verified":"failed"}/>{report.stale&&<Badge text="STALE" type="warning"/>}</div></div><div className="mt-4 grid gap-3 md:grid-cols-3"><Stat title="Evidence records" value={report.evidence_summary.total} icon={FileText}/><Stat title="Verified" value={report.evidence_summary.verified} icon={CheckCircle2} color="text-emerald-400"/><Stat title="Response records" value={report.response_audit.length} icon={RadioTower}/></div><h3 className="mt-5 font-medium">Deterministic claims</h3><div className="mt-2 space-y-2">{report.deterministic_claims.map(claim=><div key={claim.claim_id} className="flex items-center justify-between gap-3 rounded-lg border border-slate-800 p-3"><span className="text-sm">{claim.title}</span><Badge text={claim.status} type={claim.status==="SUPPORTED"?"verified":claim.status==="CONTESTED"||claim.status==="REFUTED"?"failed":"warning"}/></div>)}</div><h3 className="mt-5 font-medium">Limitations</h3><ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-slate-400">{report.limitations.map((item,index)=><li key={index}>{item}</li>)}</ul></>:<p className="text-sm text-slate-400">Choose or generate a report to review its findings.</p>}</section>
  </div>
 </div>;
}

export default App;
