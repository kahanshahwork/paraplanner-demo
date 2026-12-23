import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { GitBranch, PenLine, Plus } from "lucide-react";
import { api } from "../../api/client";
import { whenShort } from "../../lib/datetime";
import { KIND } from "./drafting";
import "./draft.css";

export default function DraftList() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [kind, setKind] = useState("");
  useEffect(() => {
    api.listDrafts().then((r) => setRows(r.drafts)).catch((e) => setError(String(e.message || e)));
  }, []);
  const shown = (rows || []).filter((r) => !kind || r.kind === kind);
  return (
    <div className="dr">
      <header className="dr-head">
        <div><h1>SoA and RoA</h1><p>Every advice document is written here. Each draft keeps its own matters to settle.</p></div>
        <div className="dr-headacts">
          <Link className="btn" to="/strategy"><GitBranch size={16} aria-hidden="true" />Strategy suggestions</Link>
          <Link className="btn" to="/drafts/new?kind=roa"><Plus size={16} aria-hidden="true" />New Record of Advice</Link>
          <Link className="btn btn-primary" to="/drafts/new?kind=soa"><Plus size={16} aria-hidden="true" />New Statement of Advice</Link>
        </div>
      </header>
      {error && <p className="dr-error" role="alert">{error}</p>}
      <div className="dr-tabs" role="group" aria-label="Kind">
        {[["", "All"], ["soa", "Statements"], ["roa", "Records"]].map(([id, label]) => (
          <button key={id} type="button" aria-pressed={kind === id} onClick={() => setKind(id)}>{label}</button>
        ))}
      </div>
      {rows === null && !error && <p className="dr-dim">Opening…</p>}
      {rows && !shown.length && (
        <div className="dr-card dr-emptycard"><PenLine size={22} aria-hidden="true" />
          <p><strong>No drafts yet.</strong> Start one: choose the client and case, and Orin writes from the approved client information.</p></div>
      )}
      {shown.length > 0 && (
        <table className="dr-table">
          <thead><tr><th>Client and case</th><th>Document</th><th>Still to settle</th><th>Updated</th></tr></thead>
          <tbody>{shown.map((r) => (
            <tr key={r.draft_id}>
              <td><Link to={`/drafts/${r.draft_id}`}><strong>{r.client_name}</strong></Link><span>{r.case_name}</span></td>
              <td>{KIND[r.kind]}</td>
              <td>{r.state !== "done" ? <em className="dr-pill">{r.state === "running" ? "Being written" : "Not finished"}</em>
                : <>{r.before_issue > 0 && <em className="dr-pill red">{r.before_issue} before issue</em>}
                    {r.other_matters > 0 && <em className="dr-pill amber">{r.other_matters} other</em>}
                    {!r.before_issue && !r.other_matters && <em className="dr-pill green">Nothing open</em>}</>}</td>
              <td>{whenShort(r.updated_at)}<span>{r.by}</span></td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}
