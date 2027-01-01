import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { GitBranch, PenLine, Plus } from "lucide-react";
import { api } from "../../api/client";
import { openWords } from "../fixes/openWords";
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
        <div className="tiles">
          {shown.map((r) => (
            <Link className="list-row" key={r.draft_id} to={`/drafts/${r.draft_id}`}>
              <span className="avatar-chip"><PenLine size={17} aria-hidden="true" /></span>
              <div><div style={{ fontWeight: 600 }}>{r.client_name}</div><div className="muted" style={{ fontSize: 13 }}>{r.case_name}</div></div>
              <div className="tile-pills">
                <span className="badge badge-gray">{KIND[r.kind]}</span>
                {r.state !== "done" ? <span className="badge badge-blue">{r.state === "running" ? "Being written" : "Not finished"}</span>
                  : r.list?.matters > 0 ? <span className={`badge badge-${r.list.needed ? "red" : "amber"}`}>{openWords(r.list)}</span>
                    : <span className="badge badge-green">Nothing open</span>}
              </div>
              <div className="muted" style={{ fontSize: 12.5 }}>Updated {whenShort(r.updated_at)}{r.by ? ` by ${r.by}` : ""}</div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
