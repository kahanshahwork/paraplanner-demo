import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import EnterAdvice from "./EnterAdvice";
import { Changes } from "../cases/RoaCase";

const today = () => new Date().toLocaleDateString("en-CA");
const KINDS = { soa: "Statement of Advice", roa: "Record of Advice" };

/** What a record of advice stands on: the earlier advice, and what the adviser has confirmed
    since. Both are kept with the case. The chat cannot send until both are here. */
export default function RoaPanel({ caseId, onReady }) {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(true);
  const [error, setError] = useState("");
  const [found, setFound] = useState(null);
  useEffect(() => { api.roaChanges(caseId).then((r) => setFound(r.changes)).catch(() => {}); }, [caseId]);
  const [busy, setBusy] = useState(false);
  const [doc, setDoc] = useState({ kind: "soa", dated: "" });
  const [check, setCheck] = useState({ status: "", checked_on: today(), how: "", changes: "" });

  const take = (d, first) => {
    setData(d);
    const ready = d.documents.length > 0 && !!d.check;
    onReady(ready);
    if (first) {
      setOpen(!ready);
      if (d.check) setCheck({ ...d.check, checked_on: d.check.checked_on || today() });
    }
  };
  useEffect(() => {
    api.roaInputs(caseId).then((d) => take(d, true)).catch((e) => setError(String(e.message || e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

  const run = async (fn) => {
    setBusy(true); setError("");
    try { take(await fn()); } catch (e) { setError(String(e.message || e)); }
    finally { setBusy(false); }
  };
  const add = (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) run(() => api.addRoaDocument(caseId, { document: file, kind: doc.kind, dated: doc.dated }));
  };
  const remove = async (d) => {
    if (!window.confirm(`Remove ${d.name}? It will no longer be read for this case's records of advice.`)) return;
    run(() => api.removeRoaDocument(caseId, d.doc_id));
  };
  const save = (e) => {
    e.preventDefault();
    run(() => api.setRoaCheck(caseId, {
      status: check.status, checked_on: check.status === "not_confirmed" ? "" : check.checked_on,
      how: check.status === "not_confirmed" ? "" : check.how,
      changes: check.status === "unchanged" ? "" : check.changes,
    }));
  };

  if (!data) return error ? <div className="roapanel"><p className="roapanel-error" role="alert">{error}</p></div> : null;
  const summary = [
    data.documents.length ? `${data.documents.length} earlier advice ${data.documents.length === 1 ? "document" : "documents"}` : "No earlier advice yet",
    !data.check ? "nothing from the adviser yet" : data.check.status === "not_confirmed" ? "not yet confirmed by the adviser" : `confirmed by the adviser, ${data.check.checked_on}`,
  ].join(", ");

  return (
    <div className="roapanel">
      <button type="button" className="roapanel-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span aria-hidden="true">{open ? "▾" : "▸"}</span><strong>Earlier advice and check</strong><span>{summary}</span>
      </button>
      {open && (
        <div className="roapanel-body">
          <section>
            <h3>Earlier advice</h3>
            <ul>
              {data.documents.map((d) => (
                <li key={d.doc_id}>
                  <span>{KINDS[d.kind]}, {d.dated}: {d.name}
                    {d.from_case && " (from the earlier case)"}
                    {d.unread_pages?.length > 0 && ` (${d.unread_pages.length} scanned pages not read)`}</span>
                  <button type="button" className="btn btn-sm" aria-label={`Remove ${d.name}`} onClick={() => remove(d)} disabled={busy}>Remove</button>
                </li>
              ))}
            </ul>
            <div className="roapanel-row">
              <label>Kind
                <select value={doc.kind} onChange={(e) => setDoc({ ...doc, kind: e.target.value })}>
                  <option value="soa">{KINDS.soa}</option>
                  <option value="roa">{KINDS.roa}</option>
                </select>
              </label>
              <label>Date on it
                <input type="date" value={doc.dated} max={today()} onChange={(e) => setDoc({ ...doc, dated: e.target.value })} />
              </label>
              <label>Word or PDF
                <input type="file" accept=".docx,.pdf,.txt,.md" onChange={add} disabled={busy || !doc.dated} />
              </label>
            </div>
            <EnterAdvice caseId={caseId} busy={busy} onSave={(body) => run(() => api.enterRoaAdvice(caseId, body))} />
            {!data.documents.length && (
              <p>There was no earlier Statement of Advice from us? <Link className="btn btn-sm" to={`/drafts/new?case=${caseId}&kind=soa`}>Draft a Statement of Advice instead</Link></p>
            )}
          </section>
          {found && <section><h3>What the app has recorded as different</h3><Changes found={found} />
            {found.changed.length + found.added.length + found.removed.length > 0 && (
              <button type="button" className="btn btn-sm" onClick={() => setCheck((c) => ({ ...c, status: "changed",
                changes: [...found.changed.map((r) => `${r.label}: was ${r.was}, now ${r.now}`),
                  ...found.added.map((r) => `New: ${r.label} ${r.now}`),
                  ...found.removed.map((r) => `No longer held: ${r.label}`)].join("\n") }))}>
                Start "What changed" from this list</button>
            )}
            <p>You still say when and how it was confirmed.</p></section>}
          <form onSubmit={save}>
            <h3>What the adviser has confirmed</h3>
            <fieldset>
              <legend>The client's objectives, finances, needs, and anything else the earlier advice rested on</legend>
              {[["unchanged", "Nothing significant has changed"], ["changed", "Some things have changed"],
                ["not_confirmed", "Not confirmed yet, ask the adviser"]].map(([value, label], i) => (
                <label key={value}><input type="radio" name="status" required={i === 0} checked={check.status === value}
                  onChange={() => setCheck({ ...check, status: value })} />{label}</label>
              ))}
            </fieldset>
            {check.status && check.status !== "not_confirmed" && (
              <div className="roapanel-row">
                <label>When
                  <input type="date" required value={check.checked_on} max={today()} onChange={(e) => setCheck({ ...check, checked_on: e.target.value })} />
                </label>
                <label className="wide">How
                  <input type="text" required maxLength={300} value={check.how} onChange={(e) => setCheck({ ...check, how: e.target.value })} />
                </label>
              </div>
            )}
            {(check.status === "changed" || check.status === "not_confirmed") && (
              <label>{check.status === "changed" ? "What changed" : "What you know so far (optional)"}
                <textarea rows={3} required={check.status === "changed"} value={check.changes} onChange={(e) => setCheck({ ...check, changes: e.target.value })} />
              </label>
            )}
            <button type="submit" className="btn btn-sm btn-primary" disabled={busy}>Save</button>
          </form>
          {error && <p className="roapanel-error" role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}
