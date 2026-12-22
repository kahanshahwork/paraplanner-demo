import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { PenLine } from "lucide-react";
import { api } from "../../api/client";
import { whenShort } from "../../lib/datetime";
import RoaPanel from "../chat/RoaPanel";
import { KIND } from "./drafting";
import StrategyPlan from "./StrategyPlan";
import "./draft.css";

/** Choose the client's case, what goes in with it, and press once. The plan is optional. */
export default function NewDraft() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") === "roa" ? "roa" : "soa";
  const caseId = params.get("case") || "";
  const [cases, setCases] = useState(null);
  const [info, setInfo] = useState(null);
  const [picked, setPicked] = useState(new Set());
  const [instructions, setInstructions] = useState("");
  const [usePlan, setUsePlan] = useState(true);
  const [roaReady, setRoaReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => { api.listChatCases().then(setCases).catch((e) => setError(String(e.message || e))); }, []);
  useEffect(() => {
    setInfo(null); setError(""); setRoaReady(false);
    if (!caseId) return;
    api.draftSetup(caseId).then((d) => {
      setInfo(d); setRoaReady(d.roa_ready);
      setPicked(new Set(d.chats.filter((c) => c.messages > 0).map((c) => c.chat_id)));
    }).catch((e) => setError(String(e.message || e)));
  }, [caseId]);

  const set = (k, v) => { const p = new URLSearchParams(params); p.set(k, v); setParams(p, { replace: true }); };
  const toggle = (id) => setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const planned = info && (info.plan.steps.length || info.plan.considered.length || info.plan.scope);
  const make = async () => {
    setBusy(true); setError("");
    try {
      const r = await api.createDraft({ case_id: caseId, kind, instructions, chat_ids: [...picked], use_plan: usePlan });
      nav(`/drafts/${r.draft_id}`);
    } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };

  return (
    <div className="dr">
      <header className="dr-head"><div><p className="dr-crumb"><Link to="/drafts">SoA and RoA</Link></p><h1>New {KIND[kind]}</h1></div></header>
      <section className="dr-card">
        <h2><b>1</b> Client and case</h2>
        <div className="dr-row">
          <label className="dr-wide">Case
            <select value={caseId} onChange={(e) => set("case", e.target.value)}>
              <option value="">Choose a client and case</option>
              {(cases || []).map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
            </select>
          </label>
          <label>Document
            <select value={kind} onChange={(e) => set("kind", e.target.value)}>
              <option value="soa">{KIND.soa}</option><option value="roa">{KIND.roa}</option>
            </select>
          </label>
        </div>
        {cases && !cases.length && <p className="dr-dim">A case appears here once its client information is approved.</p>}
        {info && (
          <p className="dr-status">
            <em className="dr-pill green">Client information, version {info.picture_version}</em>
            {!info.review.done ? <em className="dr-pill amber">Initial review not run</em>
              : info.review.open ? <em className={`dr-pill ${info.review.blocking ? "red" : "amber"}`}>{info.review.open} review questions still open</em>
              : <em className="dr-pill green">Initial review settled</em>}
            <Link to={`/clients/${info.client_id}/cases/${caseId}/review`}>Open the initial review</Link>
          </p>
        )}
      </section>

      {info && kind === "roa" && (
        <section className="dr-card"><h2>Earlier advice and check</h2><RoaPanel key={caseId} caseId={caseId} onReady={setRoaReady} /></section>
      )}

      {info && (
        <>
          <section className="dr-card">
            <h2><b>2</b> Chats about this case</h2>
            <p className="dr-dim">What you told Orin in these chats goes into the draft. Earlier drafted documents do not.</p>
            {!info.chats.length && <p className="dr-dim">No chats are about this case yet.</p>}
            <ul className="dr-checks">
              {info.chats.map((c) => (
                <li key={c.chat_id}><label>
                  <input type="checkbox" checked={picked.has(c.chat_id)} onChange={() => toggle(c.chat_id)} />
                  <span>{c.title}</span><small>{c.messages} from you{c.updated_at ? `, ${whenShort(c.updated_at)}` : ""}</small>
                </label></li>
              ))}
            </ul>
          </section>

          <section className="dr-card">
            <h2><b>3</b> Strategy <span className="dr-optional">optional</span></h2>
            <p className="dr-dim">Set out the adviser's strategies and their order, and ask Orin to assess them and others. The choice stays the adviser's. Skip this and Orin works from the case.</p>
            <StrategyPlan caseId={caseId} kind={kind} initial={info.plan} chatIds={[...picked]}
                          onSaved={(plan) => setInfo((i) => ({ ...i, plan }))} />
            {planned ? <label className="dr-inline"><input type="checkbox" checked={usePlan} onChange={(e) => setUsePlan(e.target.checked)} />Write the draft to this plan</label> : null}
          </section>

          <section className="dr-card">
            <h2><b>4</b> Instructions <span className="dr-optional">optional</span></h2>
            <textarea rows={4} value={instructions} onChange={(e) => setInstructions(e.target.value)}
                      aria-label="Instructions for this draft" placeholder="Anything this draft should do or leave out." />
            {error && <p className="dr-error" role="alert">{error}</p>}
            <div className="dr-actions">
              <button type="button" className="btn btn-primary" onClick={make} disabled={busy || (kind === "roa" && !roaReady)}>
                <PenLine size={16} aria-hidden="true" />{busy ? "Starting…" : `Make the ${kind === "roa" ? "RoA" : "SoA"}`}
              </button>
              {kind === "roa" && !roaReady && <span className="dr-dim">Add the earlier advice and record your check first.</span>}
              {info.drafts.length > 0 && <Link to={`/drafts/${info.drafts[0].draft_id}`}>Open the latest draft for this case</Link>}
            </div>
          </section>
        </>
      )}
      {!info && error && <p className="dr-error" role="alert">{error}</p>}
    </div>
  );
}
