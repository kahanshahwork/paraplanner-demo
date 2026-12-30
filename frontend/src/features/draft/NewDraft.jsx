import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { GitBranch, MessageSquare, StickyNote } from "lucide-react";
import { api } from "../../api/client";
import { whenShort } from "../../lib/datetime";
import BackLink from "../../components/BackLink";
import AskOrin, { OrinButton } from "../../components/AskOrin";
import RoaPanel from "../chat/RoaPanel";
import { KIND } from "./drafting";
import StrategyPlan from "./StrategyPlan";
import Reasons from "./Reasons";
import SidePanel, { Tile } from "./SidePanel";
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
  const [panel, setPanel] = useState("");
  const [assess, setAssess] = useState({ running: false, assessed: false });

  useEffect(() => { api.listChatCases().then(setCases).catch((e) => setError(String(e.message || e))); }, []);
  useEffect(() => {
    setInfo(null); setError(""); setRoaReady(false); setPanel(""); setAssess({ running: false, assessed: false });
    if (!caseId) return;
    api.draftSetup(caseId).then((d) => {
      setInfo(d); setRoaReady(d.roa_ready);
      setPicked(new Set(d.chats.filter((c) => c.messages > 0 && !c.earlier_round).map((c) => c.chat_id)));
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

  const n = (count, one) => `${count} ${one}${count === 1 ? "" : "s"}`;
  const strategy = !info ? "" : assess.running ? "Assessing now" : [
    info.plan.steps.length && n(info.plan.steps.length, "step"),
    info.plan.considered.length && `${info.plan.considered.length} to assess`,
    assess.assessed && "assessed",
    planned && !usePlan && "not used for this draft",
  ].filter(Boolean).join(", ");
  const chats = info?.chats.length ? `${picked.size} of ${info.chats.length} included` : "";

  return (
    <div className="dr dr-new">
      <header className="dr-head"><div><BackLink to="/drafts" label="SoA and RoA" /><h1>New {KIND[kind]}</h1></div></header>
      <div className={`sp-layout${info ? "" : " alone"}`}>
        <div className="sp-main">
          <section className="dr-card">
            <div className="dr-row">
              <label className="dr-wide">Client and case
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
                {!info.review.done ? <em className="dr-pill amber">Initial review not run</em>
                  : info.review.open ? <em className={`dr-pill ${info.review.blocking ? "red" : "amber"}`}>{info.review.open} review matter{info.review.open === 1 ? "" : "s"} open</em>
                  : <em className="dr-pill green">Initial review settled</em>}
                <Link to={`/clients/${info.client_id}/cases/${caseId}/review`}>Open the review</Link>
              </p>
            )}
            {error && <p className="dr-error" role="alert">{error}</p>}
            {info && (
              <AskOrin>
                <OrinButton className="sp-make" onClick={make} disabled={busy || (kind === "roa" && !roaReady)}>
                  {busy ? "Starting…" : `Ask Orin to write the ${kind === "roa" ? "RoA" : "SoA"}`}
                </OrinButton>
                {kind === "roa" && !roaReady && <span className="dr-dim">Add the earlier advice and record your check first.</span>}
                {info.drafts.length > 0 && <Link to={`/drafts/${info.drafts[0].draft_id}`}>Open the latest draft</Link>}
              </AskOrin>
            )}
          </section>
          {info && kind === "roa" && (
            <section className="dr-card"><h2>Earlier advice and check</h2><RoaPanel key={caseId} caseId={caseId} onReady={setRoaReady} /></section>
          )}
        </div>

        {info && (
          <aside className="sp-rail" aria-label="Add if you want to">
            <p>Add if you want to</p>
            <Tile icon={GitBranch} title="Strategy" summary={strategy} onOpen={() => setPanel("strategy")} />
            <Tile icon={MessageSquare} title="Chats" summary={chats} onOpen={() => setPanel("chats")} />
            <Tile icon={StickyNote} title="Instructions" summary={instructions.trim() ? "Added" : ""} onOpen={() => setPanel("notes")} />
          </aside>
        )}
      </div>

      {info && (
        <>
          <SidePanel title="Strategy" open={panel === "strategy"} onClose={() => setPanel("")}>
            <p className="dr-dim">Set out the adviser's strategies and their order, and ask Orin to assess them and others. The choice stays the adviser's. Skip this and Orin works from the case.</p>
            <StrategyPlan key={caseId} caseId={caseId} kind={kind} initial={info.plan} chatIds={[...picked]} open={panel === "strategy"}
                          onStatus={setAssess} onSaved={(plan) => setInfo((i) => ({ ...i, plan }))} />
            {panel === "strategy" && <Reasons key={`${caseId}-reasons`} caseId={caseId} kind={kind} />}
            {planned ? <label className="dr-inline"><input type="checkbox" checked={usePlan} onChange={(e) => setUsePlan(e.target.checked)} />Write the draft to this plan</label> : null}
          </SidePanel>
          <SidePanel title="Chats about this case" open={panel === "chats"} onClose={() => setPanel("")}>
            <p className="dr-dim">What you told Orin in these chats goes into the draft. Earlier drafted documents do not.</p>
            {!info.chats.length && <p className="dr-dim">No chats are about this case yet.</p>}
            <ul className="dr-checks">
              {info.chats.map((c) => (
                <li key={c.chat_id}><label>
                  <input type="checkbox" checked={picked.has(c.chat_id)} onChange={() => toggle(c.chat_id)} />
                  <span>{c.title}</span><small>{c.messages} from you{c.updated_at ? `, ${whenShort(c.updated_at)}` : ""}{c.earlier_round ? ", before the latest fresh reading" : ""}</small>
                </label></li>
              ))}
            </ul>
          </SidePanel>
          <SidePanel title="Instructions" open={panel === "notes"} onClose={() => setPanel("")}>
            <textarea className="sp-text" rows={8} value={instructions} onChange={(e) => setInstructions(e.target.value)}
                      aria-label="Instructions for this draft" placeholder="Anything this draft should do or leave out." />
          </SidePanel>
        </>
      )}
    </div>
  );
}
