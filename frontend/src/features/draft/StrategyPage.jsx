import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { PenLine } from "lucide-react";
import { api } from "../../api/client";
import BackLink from "../../components/BackLink";
import StrategyPlan from "./StrategyPlan";
import Reasons from "./Reasons";
import { KIND } from "./drafting";
import "./draft.css";

/** Strategy suggestions on their own page: choose the case, plan and assess. No draft is needed,
    and the plan saved here is the one a draft of the same case is written to. */
export default function StrategyPage() {
  const [params, setParams] = useSearchParams();
  const caseId = params.get("case") || "";
  const kind = params.get("kind") === "roa" ? "roa" : "soa";
  const [cases, setCases] = useState(null);
  const [info, setInfo] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => { api.listChatCases().then(setCases).catch((e) => setError(String(e.message || e))); }, []);
  useEffect(() => {
    setInfo(null); setError("");
    if (!caseId) return undefined;
    let current = true;
    api.draftSetup(caseId).then((d) => { if (current) setInfo({ ...d, caseId }); })
      .catch((e) => { if (current) setError(String(e.message || e)); });
    return () => { current = false; };
  }, [caseId]);

  const set = (k, v) => { const p = new URLSearchParams(params); p.set(k, v); setParams(p, { replace: true }); };

  return (
    <div className="dr sg">
      <header className="dr-head">
        <div>
          <BackLink to="/drafts" label="SoA and RoA" />
          <h1>Strategy suggestions</h1>
          <p>Orin scores strategies against this client's goals. The choice stays the adviser's.</p>
        </div>
      </header>
      <section className="dr-card">
        <div className="dr-row">
          <label className="dr-wide">Client and case
            <select value={caseId} onChange={(e) => set("case", e.target.value)}>
              <option value="">Choose a client and case</option>
              {(cases || []).map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
            </select>
          </label>
          <label>For a
            <select value={kind} onChange={(e) => set("kind", e.target.value)}>
              <option value="soa">{KIND.soa}</option><option value="roa">{KIND.roa}</option>
            </select>
          </label>
        </div>
        {cases && !cases.length && <p className="dr-dim">A case appears here once its client information is approved.</p>}
        {error && <p className="dr-error" role="alert">{error}</p>}
      </section>
      {info && info.caseId === caseId && (
        <section className="dr-card">
          <StrategyPlan key={caseId} caseId={caseId} kind={kind} initial={info.plan} open
                        chatIds={info.chats.filter((c) => c.messages > 0 && !c.earlier_round).map((c) => c.chat_id)}
                        onSaved={(plan) => setInfo((i) => (i && i.caseId === caseId ? { ...i, plan } : i))} />
          <Reasons key={`${caseId}-reasons`} caseId={caseId} kind={kind} />
          <div className="dr-actions">
            <Link className="btn btn-primary" to={`/drafts/new?kind=${kind}&case=${caseId}`}>
              <PenLine size={16} aria-hidden="true" />Go on to make the {kind === "roa" ? "RoA" : "SoA"}</Link>
          </div>
        </section>
      )}
    </div>
  );
}
