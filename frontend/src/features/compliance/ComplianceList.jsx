import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Plus, ShieldCheck } from "lucide-react";
import { api } from "../../api/client";
import { whenShort } from "../../lib/datetime";
import { Empty, PageHead, Skeleton } from "../../components/ui";
import { count } from "../clients/status";
import "./compliance.css";

const STATE = { ready: ["Not started", "gray"], running: ["Running", "blue"], failed: ["Did not finish", "red"], stopped: ["Stopped", "gray"] };

/** Every compliance review in this team, newest first. */
export default function ComplianceList() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.listComplianceReviews().then((r) => setRows(r.reviews)).catch((e) => { setError(String(e.message || e)); setRows([]); });
  }, []);
  const start = <Link className="btn btn-primary" to="/compliance/new"><Plus size={17} aria-hidden="true" />New review</Link>;
  return (
    <>
      <PageHead title="Compliance" sub="Check a finished advice document against the law and against the client's own file, whoever wrote it.">{rows?.length > 0 && start}</PageHead>
      {error && <p className="field-error" role="alert">{error}</p>}
      {!rows ? <Skeleton rows={4} /> : rows.length === 0 && !error ? (
        <div className="rows">
          <Empty icon={ShieldCheck} title="No reviews yet" action={start}>
            Add an SoA and the client's documents. You get what is mandatory and missing, how to fix it, and separate
            suggestions for good and best practice.
          </Empty>
        </div>
      ) : (
        <div className="tiles">
          {rows.map((r) => (
            <Link className="list-row" key={r.review_id} to={`/compliance/${r.review_id}`}>
              <span className="avatar-chip"><ShieldCheck size={18} aria-hidden="true" /></span>
              <div><div style={{ fontWeight: 600 }}>{r.document}</div><div className="muted" style={{ fontSize: 13 }}>{r.client_name}, {r.case_name}</div></div>
              <div className="tile-pills">
                {r.state === "done"
                  ? <span className={`badge ${r.by_severity?.critical ? "badge-red" : r.to_fix ? "badge-amber" : "badge-gray"}`}>{r.incomplete ? "Incomplete" : r.to_fix ? `${count(r.to_fix, "thing")} to fix` : "Nothing to fix"}</span>
                  : <span className={`badge badge-${STATE[r.state][1]}`}>{STATE[r.state][0]}</span>}
                <span className="badge badge-gray">{whenShort(r.at)}</span>
              </div>
            </Link>
          ))}
        </div>
      )}
    </>
  );
}
