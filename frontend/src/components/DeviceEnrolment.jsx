import React, {useEffect, useRef, useState} from "react";
import api, {getApiErrorMessage} from "../services/api";

export function DeviceEnrolment({members, pending, reload}) {
  const [owner, setOwner] = useState("");
  const [adding, setAdding] = useState(false);
  const [issued, setIssued] = useState(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const input = useRef(null);

  useEffect(() => {
    if (pending) setIssued(current => pending.some(item => item.code_id === current?.code_id) ? current : null);
  }, [pending]);

  useEffect(() => {
    if (!issued) return;
    const timeout = setTimeout(() => setIssued(null), Math.max(0, Date.parse(issued.expires_at) - Date.now()));
    return () => clearTimeout(timeout);
  }, [issued]);

  async function generate(event) {
    event.preventDefault();
    setBusy(true);
    setNotice("");
    setIssued(null);
    try {
      const {data} = await api.post("/api/devices/enrolment-codes", owner ? {owner_user_id: owner} : {});
      setIssued(data);
      await reload();
    } catch (error) {
      setNotice(getApiErrorMessage(error, "Could not generate an enrolment code."));
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(issued.code);
      setNotice("Code copied.");
    } catch {
      input.current?.select();
      setNotice("The browser could not copy the code. Press Ctrl+C to copy the selected code.");
    }
  }

  async function revoke(item) {
    setBusy(true);
    setNotice("");
    try {
      await api.post(`/api/devices/enrolment-codes/${item.code_id}/revoke`);
      if (issued?.code_id === item.code_id) setIssued(null);
      setNotice("Enrolment code revoked.");
    } catch (error) {
      setNotice(getApiErrorMessage(error, "Could not revoke the enrolment code."));
    } finally {
      await reload();
      setBusy(false);
    }
  }

  return <section className="card space-y-4 p-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="font-semibold">Secure device enrolment</h2>
        <p className="text-sm text-slate-400">Authorise one computer for an organisation member, including yourself.</p></div>
      <button className="btn" onClick={() => {setAdding(!adding); setIssued(null); setNotice("");}}>
        {adding ? "Close Add Device" : "Add Device"}
      </button>
    </div>
    {adding && <form className="flex flex-wrap items-end gap-3" onSubmit={generate}>
      <label>Authorised member
        <select className="mt-1 block" value={owner} onChange={e => {setOwner(e.target.value); setIssued(null);}}>
          <option value="">Myself (this Overseer)</option>
          {members.map(m => <option key={m.user_id} value={m.user_id}>{m.full_name} · {m.email}</option>)}
        </select>
      </label>
      <button className="btn" disabled={busy}>Generate Enrolment Code</button>
    </form>}
    {issued && <div className="space-y-2 rounded border border-amber-800 p-3">
      <p>Share this single-use code privately with the selected member. It cannot be retrieved later.</p>
      <input aria-label="One-time enrolment code" className="w-full font-mono" ref={input}
        value={issued.code} readOnly onFocus={event => event.target.select()}/>
      <p>Expires <time dateTime={issued.expires_at}>{new Date(issued.expires_at).toLocaleString()}</time></p>
      <button className="btn mr-2" onClick={copy}>Copy Code</button>
      <button className="btn" onClick={() => {setIssued(null); setNotice("");}}>Dismiss code</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
    <h3 className="font-semibold">Pending enrolments</h3>
    {pending === null ? <p>Loading enrolments…</p> : pending.length === 0 ? <p>No pending enrolments.</p> :
      <ul className="space-y-2">{pending.map(item => <li key={item.code_id} className="flex flex-wrap items-center justify-between gap-2">
        <div>{item.owner_full_name} <small className="block text-slate-400">Expires {new Date(item.expires_at).toLocaleString()} · {item.code_id}</small></div>
        <button className="btn btn-danger" disabled={busy} onClick={() => revoke(item)}>Revoke Enrolment Code</button>
      </li>)}</ul>}
  </section>;
}

export function ClientEnrolmentInstructions({enrolments}) {
  if (!enrolments) return <p>Loading your enrolment instructions…</p>;
  return <section className="card space-y-4 p-5">
    <h2 className="font-semibold">Your pending enrolments</h2>
    {enrolments.total === 0 ? <p>No pending enrolments assigned to you.</p> :
      <ul>{enrolments.items.map(item => <li key={item.code_id}>
        Expires {new Date(item.expires_at).toLocaleString()} · Reference {item.code_id}
      </li>)}</ul>}
    <h3 className="font-semibold">Collector installation instructions</h3>
    <ol className="list-decimal space-y-2 pl-5">{enrolments.installation_instructions.map(step => <li key={step}>{step}</li>)}</ol>
  </section>;
}
