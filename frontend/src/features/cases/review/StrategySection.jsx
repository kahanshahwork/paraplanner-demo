import { useCallback, useEffect, useState } from "react";
import { api } from "../../../api/client";
import Working from "../../../components/Working";
import AskOrin, { OrinButton } from "../../../components/AskOrin";
import StrategyPlan from "../../draft/StrategyPlan";
import { Answer, CopyAll } from "../../fixes/FixBox";
import "../../draft/draft.css";
import "../../fixes/fixes.css";

/** The questions of the strategies the adviser added. An input is only saved: it goes to the
    draft with the review's answers, and only while its strategy stays in the plan. */
function Check({ caseId, version }) {
  const [check, setCheck] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => api.getStrategyCheck(caseId).then(setCheck).catch((e) => setError(String(e.message || e))), [caseId]);
  useEffect(() => { load(); }, [load, version]);
  const running = check?.state === "running";
  useEffect(() => { if (!running) return undefined; const t = setInterval(load, 2000); return () => clearInterval(t); }, [running, load]);
  if (!check || (!check.strategies.length && !check.unchecked.length)) return null;
  const run = async () => {
    setError("");
    try { await api.runStrategyCheck(caseId); await load(); } catch (e) { setError(String(e.message || e)); }
  };
  const save = async (q, answer) => {
    try { setCheck(await api.answerStrategyCheck(caseId, q.id, answer)); } catch (e) { setError(String(e.message || e)); }
  };
  const requests = check.strategies.flatMap((s) => s.questions.filter((q) => !q.already_asked && !q.answer));
  return (
    <div className="st-check">
      <h3>Strategies you added</h3>
      {check.unchecked.length > 0 && <p className="dr-dim">Not yet checked: {check.unchecked.join(", ")}.</p>}
      <AskOrin>
        <OrinButton small onClick={run} disabled={running}>Ask Orin to check what they need</OrinButton>
        <CopyAll requests={requests} />
        {running && <Working small label="Orin is checking the strategies" />}
      </AskOrin>
      {(error || check.error) && <p className="dr-error" role="alert">{error || check.error}</p>}
      {check.strategies.map((s) => (
        <section key={s.name}>
          <h4>{s.name} {s.allowed === "no" && <em className="dr-pill red">Not allowed</em>}</h4>
          {s.allowed === "no" && <p>{s.reason}</p>}
          {!s.questions.length && <p className="dr-dim">Nothing more is needed.</p>}
          {s.questions.map((q) => (q.already_asked
            ? <p key={q.id} className="dr-dim">Covered by the review question: {q.already_asked}</p>
            : (
              <div key={q.id} className="fx">
                <dl className="fx-need">
                  <dt>We need</dt><dd>{q.what}</dd>
                  {q.from && <><dt>Ask</dt><dd>{q.from}</dd></>}
                  {q.why && <><dt>Why</dt><dd>{q.why}</dd></>}
                </dl>
                {q.answer && <p className="fx-done">Your answer is saved: {q.answer}</p>}
                <Answer value={q.answer} label="Save answer" placeholder="Type what you know" onSave={(a) => save(q, a)} />
              </div>
            )))}
        </section>
      ))}
    </div>
  );
}

/** Optional, and shut until opened: look at strategies before the review's questions go out. */
export default function StrategySection({ caseId }) {
  const [open, setOpen] = useState(false);
  const [plan, setPlan] = useState(null);
  const [saved, setSaved] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => { setPlan(null); setOpen(false); }, [caseId]);
  useEffect(() => {
    if (!open || plan) return;
    api.draftSetup(caseId).then((d) => setPlan(d.plan)).catch((e) => setError(String(e.message || e)));
  }, [open, plan, caseId]);
  return (
    <details className="card st-section no-print" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary><strong>Strategies</strong> <span className="dr-optional">optional</span></summary>
      <div className="dr">
        {error && <p className="dr-error" role="alert">{error}</p>}
        {plan && <StrategyPlan key={caseId} caseId={caseId} kind="soa" initial={plan} chatIds={[]} open={open}
                               onSaved={(p) => { setPlan(p); setSaved((n) => n + 1); }} />}
        {plan && <Check caseId={caseId} version={saved} />}
      </div>
    </details>
  );
}
