import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import { ask } from "../../lib/ask";

const KINDS = { soa: "Statement of Advice", roa: "Record of Advice" };
const today = () => new Date().toLocaleDateString("en-CA");

/** What was issued from this case, the record of advice started from it, and, in a case made
    from an earlier one, what has changed since. */
export default function RoaCase({ clientId, caseId, info }) {
  const nav = useNavigate();
  const [issued, setIssued] = useState([]);
  const [found, setFound] = useState(null);
  const [copy, setCopy] = useState({ kind: info.parent_case_id ? "roa" : "soa", dated: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.issued(caseId).then((r) => setIssued(r.issued)).catch(() => {});
    api.roaChanges(caseId).then((r) => setFound(r.changes)).catch(() => {});
  }, [caseId]);

  const run = async (fn) => {
    setBusy(true); setError("");
    try { await fn(); } catch (e) { setError(String(e.message || e)); }
    finally { setBusy(false); }
  };
  const add = (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) run(async () => {
      await api.addIssued(caseId, { document: file, ...copy });
      setIssued((await api.issued(caseId)).issued);
    });
  };
  const remove = (issueId) => run(async () => {
    await api.removeIssued(caseId, issueId);
    setIssued((await api.issued(caseId)).issued);
  });
  const make = async () => {
    const name = await ask({ title: "Name the new record of advice case", action: "Create",
      body: issued.length ? "It starts from this client information and the advice recorded as issued."
        : "Nothing is recorded as issued here yet, so the earlier advice will have to be added to the new case.",
      field: { label: "Case name" } });
    if (name) run(async () => {
      const made = await api.makeRoaCase(caseId, { name, year: String(new Date().getFullYear()) });
      nav(`/clients/${clientId}/cases/${made.case_id}`);
    });
  };

  return (
    <div className="card roacase">
      {info.parent_case_id && (
        <section>
          <h3>Record of advice case</h3>
          <p>Started from <Link to={`/clients/${clientId}/cases/${info.parent_case_id}`}>the earlier case</Link>.
            Add only what is new at Extraction, then approve it at Verify.</p>
          {found && <Changes found={found} />}
        </section>
      )}
      <details className="roacase-issued">
        <summary>Advice issued to the client{issued.length ? ` (${issued.length})` : ""}</summary>
        {!issued.length && <p className="muted">Nothing recorded yet. Record a draft as issued from its page, or add the signed copy here.</p>}
        <ul>
          {issued.map((e) => (
            <li key={e.issue_id}>{KINDS[e.kind]}, {e.dated}: {e.name}
              <button type="button" className="btn btn-sm" disabled={busy} onClick={() => remove(e.issue_id)}>Remove</button></li>
          ))}
        </ul>
        <div className="roacase-row">
          <label>Kind
            <select value={copy.kind} onChange={(e) => setCopy({ ...copy, kind: e.target.value })}>
              <option value="soa">{KINDS.soa}</option><option value="roa">{KINDS.roa}</option>
            </select>
          </label>
          <label>Date on it
            <input type="date" max={today()} value={copy.dated} onChange={(e) => setCopy({ ...copy, dated: e.target.value })} />
          </label>
          <label>Signed copy
            <input type="file" accept=".docx,.pdf,.txt,.md" disabled={busy || !copy.dated} onChange={add} />
          </label>
        </div>
      <div className="roacase-row">
        <button type="button" className="btn btn-primary" disabled={busy || !info.ccm_version} onClick={make}>
          Create a record of advice case from this one</button>
        {!info.ccm_version && <span className="muted">Approve the client information first.</span>}
      </div>
      </details>
      {error && <p className="roacase-error" role="alert">{error}</p>}
    </div>
  );
}

/** Line by line, as the app works it out. Nothing here is written by a model. */
export function Changes({ found }) {
  const groups = [
    ["Changed", found.changed, (r) => `${r.area} / ${r.label}: was ${r.was}, now ${r.now}`],
    ["New", found.added, (r) => `${r.area} / ${r.label}: ${r.now}`],
    ["No longer held", found.removed, (r) => `${r.area} / ${r.label}: was ${r.was}`],
    ["Not rechecked", found.unchecked, (r) => `${r.area} / ${r.label}: ${r.now} (as at ${r.as_at})`],
  ];
  return (
    <div>
      {found.unapproved && <p className="roacase-error">New documents have been read but not approved. Approve them at Verify before drafting.</p>}
      {groups.map(([title, rows, line]) => (
        <details key={title} open={title === "Changed" && rows.length > 0}>
          <summary>{title}: {rows.length}</summary>
          <ul>{rows.map((r) => <li key={r.param_id}>{line(r)}</li>)}</ul>
        </details>
      ))}
    </div>
  );
}
