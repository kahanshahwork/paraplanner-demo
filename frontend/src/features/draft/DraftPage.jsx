import { RowMenu } from "../../components/ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { FileDown, Pencil, ShieldCheck, Sparkles, Trash2, Undo2 } from "lucide-react";
import { api } from "../../api/client";
import { ask, tell } from "../../lib/ask";
import BackLink from "../../components/BackLink";
import Working from "../../components/Working";
import ReasoningPulse from "../../components/ReasoningPulse";
import Annotated from "../annotate/Annotated";
import RichMessage from "../rich/RichMessage";
import { exportToWord, safeFilename } from "../rich/exportWord";
import FixBox, { CopyAll } from "../fixes/FixBox";
import { openRequests, readyForAll } from "../fixes/fixes";
import { KIND, STATUS, byGroup, counts, isDone, matterOf, queryPack } from "./drafting";
import { useAuth } from "../auth/AuthContext";
import { withAuthority } from "./authority";
import "./draft.css";

const LEVEL = { must: "Before issue", good: "Worth checking" };
const TONE = { must: "red", good: "blue" };
const NAMES = { must: "Before issue", good: "Worth checking", idea: "Suggestion" };

/** The next step for one matter of the adviser notes. */
function Step({ i, step, full }) {
  if (i.status === "dismissed") return null;
  return (
    <FixBox fix={step.fixes[i.id]} suggestion={i.kind === "suggestion"} answer={i.answer || ""} full={full}
            preparing={step.preparing.includes(i.id)} busy={step.busy}
            onApply={() => step.apply([i.id])} onAnswer={(answer) => step.save(i, { answer })}
            onPrepare={isDone(i) ? null : () => step.prepare([i])} />
  );
}

/** One matter, opened: what is wrong and the next step. */
function Matter({ i, step }) {
  return (
    <>
      <Step i={i} step={step} full />
      <h4>What was found</h4><p>{i.what}</p>
      {i.do && !step.fixes[i.id] && <><h4>How to settle it</h4><p>{i.do}</p></>}
      <div className="an-actions">
        {!isDone(i) ? <button type="button" className="btn btn-sm" onClick={() => step.save(i, { status: "dismissed" })}>Set aside</button>
          : i.status === "dismissed" && <button type="button" className="btn btn-sm" onClick={() => step.save(i, { status: i.answer ? "answered" : "open" })}>Reopen</button>}
      </div>
    </>
  );
}

/** The adviser notes as a short table, group by group, before any reading of the whole. */
function Overview({ issues, step, onOpen }) {
  const c = counts(issues);
  return (
    <div className="ov">
      <div className="dr-counts">
        {[["red", c.must, "to settle before issue"], ["blue", c.good + c.best, "worth checking"], ["violet", c.idea, c.idea === 1 ? "suggestion" : "suggestions"], ["green", c.done, "settled or set aside"]]
          .filter(([, count]) => count > 0).map(([tone, count, text]) => <em key={tone} className={`dr-pill ${tone}`}>{count} {text}</em>)}
      </div>
      {!issues.length && <p className="dr-dim">No separate matters were listed with this draft. Read the full notes.</p>}
      {byGroup(issues).map((g) => (
        <section key={g.name}>
          <h3>{g.name} <span className="dr-dim">{g.items.length}</span></h3>
          <table className="dr-table ov-table">
            <tbody>{g.items.map((i) => (
              <tr key={i.id} className={isDone(i) ? "done" : ""}>
                <td className="ov-level"><em className={`dr-pill ${i.kind === "suggestion" ? "violet" : TONE[i.level]}`}>{i.kind === "suggestion" ? "Suggestion" : LEVEL[i.level]}</em></td>
                <td><button type="button" className="dr-link" onClick={() => onOpen(i)}>{i.title}</button><span>{i.what}</span></td>
                <td className="ov-do">{isDone(i) ? <em className="dr-pill">{STATUS[i.status]}</em> : step.fixes[i.id] || step.preparing.includes(i.id)
                  ? <Step i={i} step={step} />
                  : <>{i.do}<br /><Step i={i} step={step} /></>}
                  {["need", "decide", "figure"].includes(step.fixes[i.id]?.state) && !isDone(i)
                    && <button type="button" className="dr-link" onClick={() => onOpen(i)}>Answer it</button>}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </section>
      ))}
    </div>
  );
}

export default function DraftPage() {
  const { draftId } = useParams();
  const { firm } = useAuth();
  const nav = useNavigate();
  const [rec, setRec] = useState(null);
  const [names, setNames] = useState({ client: "", kase: "" });
  const [view, setView] = useState("overview");
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Timed on this computer's clock: the one serving the app may not agree with it.
  const think = useRef({ since: 0, seen: 0, at: 0 });
  if (rec?.progress?.stage === "reasoning") {
    if (!think.current.since) think.current.since = Date.now();
    if (think.current.seen !== rec.progress.think_at) Object.assign(think.current, { seen: rec.progress.think_at, at: Date.now() });
  } else think.current = { since: 0, seen: 0, at: 0 };

  const load = useCallback(() => api.getDraft(draftId).then((r) => { setRec(r); setError(""); })
    .catch((e) => setError(String(e.message || e))), [draftId]);
  useEffect(() => { setRec(null); setView("overview"); setEditing(null); load(); }, [load]);
  const moving = rec?.state === "running" || Boolean(rec?.progress);
  useEffect(() => { if (!moving) return undefined; const t = setInterval(load, 1500); return () => clearInterval(t); }, [moving, load]);
  const cid = rec?.client_id, kid = rec?.case_id;
  useEffect(() => {
    if (!cid) return;
    Promise.all([api.getClient(cid), api.getCase(cid, kid)]).then(([a, b]) => setNames({ client: a.display_name, kase: b.name })).catch(() => {});
  }, [cid, kid]);

  const act = async (fn) => {
    setBusy(true); setError("");
    try { const r = await fn(); if (r?.draft_id && r.document !== undefined) setRec(r); else await load(); }
    catch (e) { setError(String(e.message || e)); }
    setBusy(false);
  };
  const saveIssue = useCallback(async (i, patch) => {
    try {
      const updated = await api.patchDraftIssue(draftId, i.id, patch);
      setRec((r) => {
        const fixes = { ...r.fixes };
        if (patch.answer !== undefined) delete fixes[i.id];
        return { ...r, fixes, prepare_error: null, issues: r.issues.map((x) => (x.id === i.id ? updated : x)) };
      });
    } catch (e) { setError(String(e.message || e)); }
  }, [draftId]);

  const prepare = useCallback(async (list) => {
    setError("");
    try { await api.prepareDraftFixes(draftId, list.map(matterOf)); }
    catch (e) { setError(String(e.message || e)); }
    await load();
  }, [draftId, load]);
  // New drafts have every matter made ready; a new answer has its own matter made ready.
  // Once for each set, so a run that brings nothing back is not asked for again.
  const asked = useRef("");
  useEffect(() => {
    if (rec?.state !== "done" || rec.progress || rec.prepare_error) return;
    const todo = rec.issues.filter((i) => !isDone(i) && !rec.fixes?.[i.id] && (rec.prepare_wanted || i.status === "answered"));
    const key = todo.map((i) => `${i.id}:${i.answer || ""}`).join("|");
    if (!todo.length || asked.current === `${draftId}|${key}`) return;
    asked.current = `${draftId}|${key}`;
    prepare(todo);
  }, [rec, draftId, prepare]);

  const step = {
    fixes: rec?.fixes || {}, preparing: (rec?.progress && rec.preparing) || [], busy,
    save: saveIssue, prepare,
    apply: (ids) => act(() => api.applyDraftFixes(draftId, ids)),
  };
  const items = (rec?.issues || []).map((i) => ({
    id: i.id, level: i.kind === "suggestion" ? "idea" : i.level, title: i.title, line: i.what,
    quote: i.quote, heading: i.heading, done: isDone(i), tag: i.status === "open" ? "" : STATUS[i.status],
    quick: !isDone(i) && (step.fixes[i.id] || step.preparing.includes(i.id)) ? <Step i={i} step={step} /> : null,
    body: <Matter i={i} step={step} />,
  }));

  if (!rec) return error ? <p className="dr-error" role="alert">This draft could not be opened. {error}</p> : <p className="dr-dim">Opening…</p>;
  const matters = rec.issues.map((i) => ({ id: i.id, suggestion: i.kind === "suggestion", done: isDone(i) }));
  const ready = readyForAll(matters, step.fixes);
  const requests = openRequests(matters, step.fixes);
  const unprepared = rec.issues.filter((i) => !isDone(i) && !step.fixes[i.id]);
  const done = rec.state === "done";
  const label = [names.client, names.kase].filter(Boolean).join(", ");
  const word = () => act(async () => {
    const client = await api.getClient(cid);
    const adviser = client.advisor_id ? (await api.listAdvisors().catch(() => [])) : [];
    const list = Array.isArray(adviser) ? adviser : adviser.advisors || [];
    const whole = withAuthority(rec.document, { kind: rec.kind, client: names.client, licensee: firm || "",
      adviser: list.find((a) => a.advisor_id === client.advisor_id)?.name || "" });
    const warnings = await exportToWord(whole, `${safeFilename(`${KIND[rec.kind]} - ${label}`) || "Advice"}.docx`, { footerLeft: label });
    if (warnings.length) tell({ title: "The Word file was made", body: warnings.join(" ") });
  });
  // What only the adviser can answer goes to them in one file, the way the initial review's queries do.
  const pack = done ? queryPack(rec.issues, label, step.fixes) : "";
  const sendQueries = () => act(() => exportToWord(pack, `${safeFilename(`Adviser queries - ${label}`) || "Adviser queries"}.docx`, { footerLeft: label }));
  const check = () => act(async () => {
    const r = await api.checkDraftCompliance(draftId);
    await api.runComplianceReview(r.review_id);
    nav(`/compliance/${r.review_id}`);
  });
  const remove = async () => {
    if (!(await ask({ title: "Delete this draft?", body: "The document and its matters are deleted. The case and its documents stay.", action: "Delete", danger: true }))) return;
    try { await api.deleteDraft(draftId); nav("/drafts", { replace: true }); } catch (e) { setError(String(e.message || e)); }
  };

  return (
    <div className="dr">
      <header className="dr-head">
        <div>
          <BackLink to="/drafts" label="SoA and RoA" />
          <h1>{KIND[rec.kind]}</h1>
          <p><Link to={`/clients/${cid}/cases/${kid}`}>{label || "The case"}</Link>, by {rec.by}</p>
        </div>
        <div className="dr-headacts">
          {done && <button type="button" className="btn" onClick={word} disabled={busy}><FileDown size={16} aria-hidden="true" />Word</button>}
          {done && rec.can_undo && <button type="button" className="btn" onClick={() => act(() => api.undoDraft(draftId))} disabled={busy || moving}><Undo2 size={16} aria-hidden="true" />Undo</button>}
          {done && rec.compliance_review_id && !rec.compliance_stale && <Link className="btn" to={`/compliance/${rec.compliance_review_id}`}><ShieldCheck size={16} aria-hidden="true" />Compliance findings</Link>}
          {done && (!rec.compliance_review_id || rec.compliance_stale) && <button type="button" className="btn" onClick={check} disabled={busy || moving}><ShieldCheck size={16} aria-hidden="true" />{rec.compliance_review_id ? "Check compliance again" : "Check compliance"}</button>}
          {!moving && <RowMenu label="More for this draft" items={[
            ...(done ? [{ label: "Edit the words", icon: Pencil, onSelect: () => { setView("document"); setEditing(rec.document); } }] : []),
            ...(pack ? [{ label: "Queries for the adviser", icon: FileDown, onSelect: sendQueries }] : []),
            { label: "Delete draft", icon: Trash2, danger: true, onSelect: remove },
          ]} />}
        </div>
      </header>
      {error && <p className="dr-error" role="alert">{error}</p>}

      {rec.state === "running" && (
        <section className="dr-card dr-run">
          <div className="dr-runhead">
            <h2>{rec.progress?.stage === "notes" ? "The document is written. Now listing the matters to settle." : "Writing the draft"}</h2>
            {think.current.since ? <ReasoningPulse since={think.current.since} lastAt={think.current.at} /> : <Working />}
            <span className="dr-dim">You can leave this page; it carries on.</span>
            <button type="button" className="btn btn-sm" onClick={() => act(() => api.stopDraft(draftId))}>Stop</button>
          </div>
          {rec.progress?.preview && <div className="dr-preview markdown"><RichMessage text={rec.progress.preview} streaming /></div>}
        </section>
      )}
      {(rec.state === "failed" || rec.state === "stopped" || rec.state === "ready") && (
        <section className="dr-card">
          <h2>{rec.state === "stopped" ? "Stopped" : "This draft is not written"}</h2>
          <p>{rec.error}</p>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => act(() => api.rewriteDraft(draftId))}>Write it again</button>
        </section>
      )}

      {done && (
        <>
          {typeof rec.reasoned === "boolean" && (
            <p className="dr-dim">{rec.reasoned || rec.reasoning_tokens
              ? `Orin reasoned before writing this${rec.reasoning_tokens ? ` (${rec.reasoning_tokens.toLocaleString()} reasoning tokens)` : ""}.`
              : "The model sent no sign of reasoning for this draft. Check the reasoning effort for this task in the admin panel."}</p>
          )}
          {rec.cut_off && <p className="dr-error">This draft reached the length limit before it finished. Check the end of it, and make a new draft if something is missing.</p>}
          {rec.compliance_stale && <p className="dr-note">The document has changed since it was checked for compliance.</p>}
          {rec.prepare_error && <p className="dr-error" role="alert">{rec.prepare_error}</p>}
          {rec.progress && (
            <div className="dr-applybar"><span>Orin is preparing the wording and the requests. The document does not change until you apply.</span>
              <button type="button" className="btn btn-sm" onClick={() => act(() => api.stopDraft(draftId))}>Stop</button></div>
          )}
          {!rec.progress && (ready.length > 0 || requests.length > 0 || unprepared.length > 0) && (
            <div className="dr-applybar">
              <span>{ready.length > 0 && <><b>{ready.length}</b> ready to apply. </>}{requests.length > 0 && <><b>{requests.length}</b> waiting on someone else.</>}</span>
              {unprepared.length > 0 && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => prepare(unprepared)}>Prepare fixes ({unprepared.length})</button>}
              <CopyAll requests={requests} />
              {ready.length > 0 && <button type="button" className="btn btn-primary" disabled={busy} onClick={() => step.apply(ready)}><Sparkles size={16} aria-hidden="true" />Apply all {ready.length}</button>}
            </div>
          )}
          {rec.carried?.length > 0 && (
            <p className="dr-status"><Link to={`/clients/${cid}/cases/${kid}/review`} className="dr-pill amber">
              {rec.carried.length} {rec.carried.length === 1 ? "review question" : "review questions"} still open</Link></p>
          )}
          <div className="dr-tabs" role="group" aria-label="Parts of this draft">
            {[["overview", "Adviser notes"], ["document", "Document with comments"], ["notes", "Full notes"]].map(([id, text]) => (
              <button key={id} type="button" aria-pressed={view === id} onClick={() => { setView(id); setEditing(null); }}>{text}</button>
            ))}
          </div>
          {view === "overview" && <Overview issues={rec.issues} step={step} onOpen={() => setView("document")} />}
          {view === "document" && (editing === null
            ? <Annotated items={items} version={rec.document} names={NAMES}><div className="markdown"><RichMessage text={rec.document} /></div></Annotated>
            : (
              <section className="dr-card">
                <textarea className="dr-editor" value={editing} onChange={(e) => setEditing(e.target.value)} aria-label="The document" />
                <div className="dr-actions">
                  <button type="button" className="btn btn-primary" onClick={() => act(async () => { const r = await api.editDraft(draftId, editing); setEditing(null); return r; })}>Save</button>
                  <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
                  <span className="dr-dim">Edits you make cost nothing and can be undone.</span>
                </div>
              </section>
            ))}
          {view === "notes" && <section className="dr-card markdown"><RichMessage text={rec.notes || "No notes came with this draft."} /></section>}
        </>
      )}
    </div>
  );
}
