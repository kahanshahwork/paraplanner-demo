import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Plus, Sparkles, Trash2 } from "lucide-react";
import { api } from "../../api/client";
import Working from "../../components/Working";
import { whenShort } from "../../lib/datetime";
import { STEP_FIELDS, emptyStep, nextStep } from "./drafting";
import StrategyOptions from "./StrategyOptions";

/** The adviser's scope, their own strategies, an ordered flow, and Orin's assessment.
    Everything here is optional, and the adviser's own set is never replaced. */
export default function StrategyPlan({ caseId, kind, initial, chatIds, onSaved, open, onStatus }) {
  const [plan, setPlan] = useState(initial);
  const [dirty, setDirty] = useState(false);
  const [idea, setIdea] = useState("");
  const [options, setOptions] = useState(null);
  const [error, setError] = useState("");
  const [openStep, setOpenStep] = useState(null);
  useEffect(() => { setPlan(initial); setDirty(false); }, [caseId]);   // eslint-disable-line react-hooks/exhaustive-deps

  const load = useCallback(() => api.getStrategy(caseId).then(setOptions).catch((e) => setError(String(e.message || e))), [caseId]);
  useEffect(() => { setOptions(null); load(); }, [load]);
  const running = options?.state === "running";
  useEffect(() => { if (!running) return undefined; const t = setInterval(load, 2000); return () => clearInterval(t); }, [running, load]);

  const change = (p) => { setPlan(p); setDirty(true); };
  const save = async (p = plan) => {
    setError("");
    try { const saved = await api.savePlan(caseId, p); setPlan(saved); setDirty(false); onSaved(saved); return true; }
    catch (e) { setError(String(e.message || e)); return false; }
  };
  const steps = plan.steps;
  // Closing the panel keeps what was typed, so the draft never uses an older plan than the one on screen.
  useEffect(() => { if (!open && dirty) save(); }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
  // Leaving the page keeps what was typed too.
  const unsaved = useRef(null);
  unsaved.current = dirty ? plan : null;
  useEffect(() => () => { if (unsaved.current) api.savePlan(caseId, unsaved.current).catch(() => {}); }, [caseId]);
  const assessed = Boolean(options?.result);
  useEffect(() => { onStatus?.({ running: Boolean(running), assessed }); }, [running, assessed]);   // eslint-disable-line react-hooks/exhaustive-deps
  const setStep = (i, k, v) => change({ ...plan, steps: steps.map((s, n) => (n === i ? { ...s, [k]: v } : s)) });
  const move = (i, d) => { const next = [...steps]; const [s] = next.splice(i, 1); next.splice(i + d, 0, s); if (openStep === i) setOpenStep(i + d); else if (openStep === i + d) setOpenStep(i); change({ ...plan, steps: next }); };
  const addIdea = () => { const t = idea.trim(); if (!t) return; change({ ...plan, considered: [...plan.considered, t] }); setIdea(""); };
  // The reason goes with the step only when the adviser gave it, the file states it, or they take it.
  const useInFlow = (s, withReason) => {
    const note = [s.verdict === "suits_with_changes" ? s.changes : "",
                  withReason && s.why?.text ? `Reason: ${s.why.text}` : ""].filter(Boolean).join(" ").slice(0, 600);
    const p = { ...plan, steps: [...steps, { ...nextStep(steps), strategy: s.name, amount: s.amount || "",
                                             source: s.source || "", destination: s.destination || "", note }] };
    save(p);
  };
  const assess = async () => {
    if (!(await save())) return;
    try { await api.runStrategy(caseId, chatIds, kind); await load(); } catch (e) { setError(String(e.message || e)); }
  };

  return (
    <div className="st">
      <label className="st-label">Scope of this advice
        <textarea rows={2} value={plan.scope} onChange={(e) => change({ ...plan, scope: e.target.value })}
                  placeholder="What the advice covers and what it leaves out, as agreed with the client." />
      </label>

      <h3>Strategies the adviser has in mind</h3>
      <ul className="st-chips">
        {plan.considered.map((s, i) => (
          <li key={`${i}-${s}`}>{s}<button type="button" aria-label={`Remove ${s}`} onClick={() => change({ ...plan, considered: plan.considered.filter((_, n) => n !== i) })}>×</button></li>
        ))}
      </ul>
      <div className="dr-row">
        <input className="dr-wide" value={idea} onChange={(e) => setIdea(e.target.value)} aria-label="Add a strategy"
               onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addIdea(); } }} placeholder="Name a strategy and press Enter" />
        <button type="button" className="btn btn-sm" onClick={addIdea}>Add</button>
      </div>

      <h3>Scored suggestions <span className="dr-optional">optional</span></h3>
      <div className="dr-actions">
        <button type="button" className="btn btn-sm btn-primary" onClick={assess} disabled={running}>
          <Sparkles size={14} aria-hidden="true" />{options?.result ? "Assess again" : "Assess strategies for this case"}</button>
      </div>
      {error && <p className="dr-error" role="alert">{error}</p>}

      {running && <div className="st-running"><Working task="soa" /><button type="button" className="btn btn-sm" onClick={() => api.stopStrategy(caseId)}>Stop</button></div>}
      {!running && options?.error && <p className="dr-error" role="alert">{options.error}</p>}
      {options?.result && (
        <>
          <p className="dr-dim">Assessed {whenShort(options.at)} against client information version {options.picture_version}. Change the plan, then assess again.</p>
          <StrategyOptions result={options.result} onUse={useInFlow} used={steps.map((s) => s.strategy)} />
        </>
      )}
      <h3>Strategy flow <span className="dr-optional">optional</span></h3>
      <p className="dr-dim">Put the steps in the order you expect. Say in a step what it waits on. Orin checks the order and tells you if a step cannot happen where it sits.</p>
      <ol className="st-flow">
        {steps.map((s, i) => {
          const shown = openStep === i;
          const path = [s.amount, s.source && `from ${s.source}`, s.destination && `to ${s.destination}`].filter(Boolean).join(" ");
          return (
            <li key={i}>
              <div className="st-step">
                <header>
                  <button type="button" className="st-line" aria-expanded={shown} onClick={() => setOpenStep(shown ? null : i)}>
                    {shown ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
                    <b>Step {i + 1}</b><strong>{s.strategy || "Not named yet"}</strong><span>{path}</span>
                  </button>
                  <button type="button" aria-label="Move up" disabled={!i} onClick={() => move(i, -1)}><ArrowUp size={14} aria-hidden="true" /></button>
                  <button type="button" aria-label="Move down" disabled={i === steps.length - 1} onClick={() => move(i, 1)}><ArrowDown size={14} aria-hidden="true" /></button>
                  <button type="button" aria-label="Remove step" onClick={() => { setOpenStep(null); change({ ...plan, steps: steps.filter((_, n) => n !== i) }); }}><Trash2 size={14} aria-hidden="true" /></button>
                </header>
                {shown && <div className="st-fields">
                  {STEP_FIELDS.map(([k, label, hint]) => (
                    <label key={k} className={k === "strategy" || k === "note" ? "st-full" : ""}>{label}
                      <input value={s[k]} placeholder={hint} onChange={(e) => setStep(i, k, e.target.value)} />
                    </label>
                  ))}
                </div>}
              </div>
            </li>
          );
        })}
      </ol>
      <div className="dr-actions">
        <button type="button" className="btn btn-sm" onClick={() => { setOpenStep(steps.length); change({ ...plan, steps: [...steps, steps.length ? nextStep(steps) : emptyStep()] }); }}>
          <Plus size={14} aria-hidden="true" />Add a step</button>
        <button type="button" className="btn btn-sm" onClick={() => save()} disabled={!dirty}>{dirty ? "Save the plan" : "Saved"}</button>
      </div>
    </div>
  );
}
