import React,{useEffect,useRef,useState} from "react";
import {Activity,ShieldCheck,HardDrive,MonitorCog,FlaskConical,Bot,RadioTower,FileText,RefreshCw,AlertTriangle,CheckCircle2} from "lucide-react";
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import api from "./services/api";

const nav=[
 ["Overview",Activity],["Cyber Black Box",HardDrive],["Evidence Integrity",ShieldCheck],["Device Monitor",MonitorCog],["Incident Simulation",FlaskConical],
 ["AI Investigation",Bot,true],["Response Center",RadioTower,true],["Reports",FileText,true]
];

function Badge({text,type="normal"}){const c={normal:"bg-slate-700 text-slate-200",verified:"bg-emerald-950 text-emerald-300",failed:"bg-red-950 text-red-300",warning:"bg-amber-950 text-amber-300"};return <span className={`rounded-full px-2 py-1 text-xs ${c[type]||c.normal}`}>{text}</span>}
function Stat({title,value,icon:Icon,color="text-cyan-300"}){return <div className="card p-4"><div className="flex justify-between"><div><p className="text-sm text-slate-400">{title}</p><p className="mt-2 text-3xl font-semibold text-slate-100">{value}</p></div><Icon className={color}/></div></div>}
function ModelCard({title,subtitle,icon:Icon,status,tone,metric}){const tilt=e=>{const box=e.currentTarget.getBoundingClientRect();const px=(e.clientX-box.left)/box.width-.5;const py=(e.clientY-box.top)/box.height-.5;e.currentTarget.style.setProperty("--rx",`${-py*7}deg`);e.currentTarget.style.setProperty("--ry",`${px*7}deg`)};const reset=e=>{e.currentTarget.style.setProperty("--rx","0deg");e.currentTarget.style.setProperty("--ry","0deg")};return <article className={`model-card model-${tone}`} onMouseMove={tilt} onMouseLeave={reset}><div className="model-icon"><Icon size={21}/></div><div className="model-info"><p>{subtitle}</p><h3>{title}</h3><div className="model-meta"><span><i/> {status}</span><b>{metric}</b></div></div></article>}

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

  const raycaster=new THREE.Raycaster();const pointer=new THREE.Vector2();const label=host.querySelector(".globe-label");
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
 const [page,setPage]=useState("Overview"); const [data,setData]=useState(null); const [events,setEvents]=useState([]); const [devices,setDevices]=useState([]); const [integrity,setIntegrity]=useState(null); const [sandboxIntegrity,setSandboxIntegrity]=useState(null); const [sandboxBusy,setSandboxBusy]=useState(""); const [sandboxMessage,setSandboxMessage]=useState(null); const [error,setError]=useState(""); const [loading,setLoading]=useState(true);
 const [globeFocus,setGlobeFocus]=useState("Cyber Black Box");
 const [search,setSearch]=useState("");const [severity,setSeverity]=useState("");
 const load=async()=>{setLoading(true);setError("");try{const [s,e,d,i]=await Promise.all([api.get("/api/dashboard/stats"),api.get("/api/events",{params:{page_size:100}}),api.get("/api/devices"),api.get("/api/integrity/status")]);setData(s.data);setEvents(e.data.items);setDevices(d.data.items);setIntegrity(i.data)}catch(e){setError("Cannot reach the FastAPI backend at "+(import.meta.env.VITE_API_URL||"http://localhost:8000"))}finally{setLoading(false)}};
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
 else if(page==="Evidence Integrity") body=<div className="grid gap-5 lg:grid-cols-2"><div className="card p-5"><h2 className="font-semibold">Hash chain status</h2><p className="mt-4 text-2xl">{integrity?.status}</p><p className="mt-2 text-sm text-slate-400">{integrity?.record_count||0} records · checkpoint {integrity?.checkpoint_ok?"valid":"missing or invalid"}</p><button className="btn mt-5" onClick={async()=>{await api.post("/api/integrity/verify");load()}}>Verify Evidence</button></div><div className="card p-5"><h2 className="font-semibold">Sandbox integrity demonstration</h2><div className="mt-4 flex flex-wrap gap-2"><button className="btn btn-amber flex items-center gap-2" disabled={Boolean(sandboxBusy)} onClick={()=>runSandboxAction("tamper","Tamper test copy")}><RefreshCw size={14} className={sandboxBusy==="tamper"?"animate-spin":""}/>{sandboxBusy==="tamper"?"Tampering…":"Tamper test copy"}</button><button className="btn btn-danger flex items-center gap-2" disabled={Boolean(sandboxBusy)} onClick={()=>runSandboxAction("remove-evidence","Remove test record")}><RefreshCw size={14} className={sandboxBusy==="remove-evidence"?"animate-spin":""}/>{sandboxBusy==="remove-evidence"?"Removing…":"Remove test record"}</button><button className="btn flex items-center gap-2" disabled={Boolean(sandboxBusy)} onClick={()=>runSandboxAction("restore","Restore sandbox")}><RefreshCw size={14} className={sandboxBusy==="restore"?"animate-spin":""}/>{sandboxBusy==="restore"?"Restoring…":"Restore sandbox"}</button></div><p className="mt-4 text-sm text-slate-400">Operations affect only an isolated disposable database copy.</p>{sandboxMessage&&<p role="status" aria-live="polite" className={`mt-4 text-sm ${sandboxMessage.type==="error"?"text-red-300":sandboxMessage.type==="warning"?"text-amber-300":"text-emerald-300"}`}>{sandboxMessage.text}</p>}{sandboxIntegrity&&<div className="mt-4 rounded-lg border border-slate-700 bg-slate-950/40 p-3" aria-live="polite"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-medium">Sandbox verification: <span className={sandboxIntegrity.status==="verified"?"text-emerald-300":"text-red-300"}>{sandboxIntegrity.status}</span></h3><span className="text-xs text-slate-400">{sandboxIntegrity.record_count} records · checkpoint {sandboxIntegrity.checkpoint_ok?"valid":"invalid"}</span></div>{sandboxIntegrity.violations?.length?<pre className="mt-3 overflow-auto text-sm text-red-300">{JSON.stringify(sandboxIntegrity.violations,null,2)}</pre>:<p className="mt-3 text-sm text-emerald-300">No sandbox violations detected.</p>}</div>}</div><div className="card p-5 lg:col-span-2"><h2 className="font-semibold">Original vault integrity</h2>{integrity?.violations?.length?<pre className="mt-3 overflow-auto text-sm text-red-300">{JSON.stringify(integrity.violations,null,2)}</pre>:<p className="mt-3 text-emerald-300">No original-vault violations detected. The demonstration uses a separate sandbox copy.</p>}</div></div>;
 else if(page==="Device Monitor") body=<div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{devices.map(d=><div className="card p-5" key={d.device_id}><div className="flex justify-between"><h3>{d.device_name||d.device_id}</h3><Badge text={d.reporting_status} type={d.reporting_status==="Online"?"verified":"warning"}/></div><p className="mt-4 text-sm text-slate-400">Last heartbeat</p><p>{d.last_heartbeat||"Never"}</p><p className="mt-3 text-sm text-slate-400">Preserved events</p><p className="text-xl">{d.total_received_events||0}</p></div>)}</div>;
 else if(page==="Incident Simulation") body=<Simulation load={load}/>;
 else body=<div className="card p-10 text-center"><Badge text="PLANNED FOR PHASE 2" type="warning"/><h2 className="mt-4 text-xl">{page}</h2><p className="mt-2 text-slate-400">This module is reserved for future AI investigation and response capabilities.</p></div>;

 return <div className="min-h-screen bg-[#07101f]"><aside className="fixed inset-y-0 left-0 w-60 border-r border-slate-800 bg-[#091525] p-4"><div className="mb-8 flex items-center gap-2 px-2"><ShieldCheck className="text-cyan-400"/><div><p className="font-bold text-slate-100">SENTINEL TRACE</p><p className="text-[10px] tracking-widest text-slate-500">CYBER BLACK BOX</p></div></div><nav className="space-y-1">{nav.map(([label,Icon,planned])=>{const active=page===label;return <button key={label} onClick={()=>setPage(label)} className={`nav-item ${active?"active":""}`}><Icon size={18}/><span>{label}</span>{planned&&<span className="ml-auto text-[9px] text-amber-400">P2</span>}</button>})}</nav></aside><main className="ml-60 p-6"><header className="mb-6 flex items-center justify-between"><div><p className="text-sm text-slate-500">NEXTGEN AI HACKATHON 2026</p><h1 className="text-2xl font-semibold">{page}</h1></div><button className="btn flex items-center gap-2" onClick={load}><RefreshCw size={16}/>Refresh</button></header>{loading&&!data?<div className="card p-8">Loading dashboard…</div>:body}</main></div>
}

function EventTable({rows}){if(!rows.length)return <div className="p-8 text-center text-slate-400">No security evidence received yet.</div>;return <div className="table-wrap"><table><thead><tr><th>Event ID</th><th>Timestamp</th><th>Device</th><th>Event type</th><th>Severity</th><th>Evidence hash</th><th>Integrity</th></tr></thead><tbody>{rows.map(r=><tr key={r.event_id}><td className="font-mono text-xs">{r.event_id.slice(0,8)}…</td><td>{r.timestamp}</td><td>{r.device_id}</td><td>{r.event_type}</td><td><Badge text={r.severity} type={r.severity==="critical"||r.severity==="high"?"failed":r.severity==="medium"?"warning":"normal"}/></td><td className="font-mono text-xs">{r.event_hash?.slice(0,16)}…</td><td><Badge text={r.integrity_status||"unverified"} type={r.integrity_status==="integrity_failed"?"failed":"verified"}/></td></tr>)}</tbody></table></div>}

function Simulation({load}){const [scenario,setScenario]=useState("A");const [message,setMessage]=useState("");const run=async(action)=>{try{const r=await api.post(`/api/simulation/${action}`,action==="start"?{scenario_id:scenario,device_id:"device-alpha"}:{});setMessage(JSON.stringify(r.data));load()}catch(e){setMessage(e.response?.data?.detail||"Simulation action failed")}};return <div className="space-y-5"><div className="card p-5"><h2 className="font-semibold">Synthetic incident scenario</h2><div className="mt-4 flex flex-wrap gap-3"><select value={scenario} onChange={e=>setScenario(e.target.value)}><option value="A">A — Normal employee activity</option><option value="B">B — Suspected account compromise</option><option value="C">C — Legitimate admin or VPN activity</option></select><button className="btn" onClick={()=>run("start")}>Start simulation</button><button className="btn btn-danger" onClick={()=>run("stop")}>Stop device</button><button className="btn" onClick={async()=>{await api.post("/api/simulation/reset");load();setMessage("Synthetic simulation reset")}}>Reset</button></div>{message&&<p className="mt-4 text-sm text-cyan-300">{message}</p>}</div><div className="grid gap-4 md:grid-cols-3"><Stat title="Scenario" value={scenario} icon={FlaskConical}/><Stat title="Data source" value="Synthetic" icon={CheckCircle2} color="text-emerald-400"/><Stat title="Device" value="device-alpha" icon={MonitorCog}/></div></div>}

export default App;
