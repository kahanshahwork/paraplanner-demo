import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { FileDown, Pencil, ShieldCheck, Sparkles, Trash2, Undo2 } from "lucide-react";
import { api } from "../../api/client";
import { ask, tell } from "../../lib/ask";
import Working from "../../components/Working";
import Annotated from "../annotate/Annotated";
import RichMessage from "../rich/RichMessage";
import { exportToWord, safeFilename } from "../rich/exportWord";
import { KIND, STATUS, byGroup, counts, isDone, matterOf, queryPack } from "./drafting";
import "./draft.css";

const LEVEL = { must: "Before issue", good: "Worth checking" };
const TONE = { must: "red", good: "amber" };
const NAMES = { must: "Before issue", good: "Worth checking", idea: "Suggestion" };

/** One matter, opened: what is wrong, how to settle it, and the box to answer in. */
function Matter({ i, onSave }) {
  const [answer, setAnswer] = useState(i.answer || "");
  useEffect(() => setAnswer(i.answer || ""), [i.answer]);
  return (
    <>
      <h4>What the matter is</h4><p>{i.what}</p>
      {i.do && <><h4>How to settle it</h4><p>{i.do}</p></>}
      {!isDone(i) && (
        <>
          <h4>Adviser's answer or your direction</h4>
          <textarea rows={2} value={answer} onChange={(e) => setAnswer(e.target.value)}
                    placeholder="Type the fact or the decision. It is applied when you choose to apply answers." />
        </>
      )}
      <div className="an-actions">
        {!isDone(i) && <button type="button" className="btn btn-sm btn-primary" disabled={answer.trim() === (i.answer || "")} onClick={() => onSave(i, { answer })}>Keep answer</button>}
        {!isDone(i) && !i.answer && i.do && <button type="button" className="btn btn-sm" onClick={() => onSave(i, { answer: "Make the correction described." })}>Ask Orin to fix it</button>}
        {!isDone(i) ? <button type="button" className="btn btn-sm" onClick={() => onSave(i, { status: "dismissed" })}>Set aside</button>
          : <button type="button" className="btn btn-sm" onClick={() => onSave(i, { status: i.answer ? "answered" : "open" })}>Reopen</button>}
      </div>
    </>
  );
}

/** The adviser notes as a short table, group by group, before any reading of the whole. */
function Overview({ issues, onOpen }) {
  const c = counts(issues);
  return (
    <div className="ov">
      <div className="ov-stats">
        <div className="red"><b>{c.must}</b><span>to settle before issue</span></div>
        <div className="amber"><b>{c.good + c.best}</b><span>worth checking</span></div>
        <div className="violet"><b>{c.idea}</b><span>suggestions</span></div>
        <div className="green"><b>{c.done}</b><span>settled or set aside</span></div>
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
                <td className="ov-do">{i.do}</td>
                <td><em className="dr-pill">{STATUS[i.status]}</em></td>
              </tr>
            ))}</tbody>
          </table>
        </section>
      ))}
    </div>
  );
}

/** What a revision proposes, passage by passage, before anything moves. */
function Proposal({ revision, onApply, busy }) {
  const usable = revision.changes.filter((c) => c.applies);
  const [pick, setPick] = useState(() => new Set(usable.map((c) => c.index)));
  return (
    <section className="dr-card pr">
      <h2>Proposed changes</h2>
      <p className="dr-dim">Only these passages would change. Nothing has moved yet.</p>
      {revision.changes.map((c) => (
        <div key={c.index} className="pr-change">
          <label className="dr-inline"><input type="checkbox" disabled={!c.applies} checked={pick.has(c.index)}
            onChange={() => setPick((s) => { const n = new Set(s); if (n.has(c.index)) n.delete(c.index); else n.add(c.index); return n; })} />
            {c.applies ? `Change ${c.index + 1}` : `Change ${c.index + 1} cannot be applied. ${c.why_not}`}</label>
          <div className="pr-sides">
            <div className="pr-old"><h4>Now</h4><RichMessage text={c.old} /></div>
            <div className="pr-new"><h4>Proposed</h4>{c.new ? <RichMessage text={c.new} /> : <p><em>Removed</em></p>}</div>
          </div>
        </div>
      ))}
      {revision.unsettled.length > 0 && <><h4>Could not be settled</h4><ul>{revision.unsettled.map((u, i) => <li key={i}>{u}</li>)}</ul></>}
      <div className="dr-actions">
        <button type="button" className="btn btn-primary" disabled={busy || !pick.size} onClick={() => onApply([...pick])}>Apply {pick.size} {pick.size === 1 ? "change" : "changes"}</button>
        <button type="button" className="btn" disabled={busy} onClick={() => onApply([])}>Discard</button>
      </div>
    </section>
  );
}

export default function DraftPage() {
  const { draftId } = useParams();
  const nav = useNavigate();
  const [rec, setRec] = useState(null);
  const [names, setNames] = useState({ client: "", kase: "" });
  const [view, setView] = useState("overview");
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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
      setRec((r) => ({ ...r, issues: r.issues.map((x) => (x.id === i.id ? updated : x)) }));
    } catch (e) { setError(String(e.message || e)); }
  }, [draftId]);

  const items = useMemo(() => (rec?.issues || []).map((i) => ({
    id: i.id, level: i.kind === "suggestion" ? "idea" : i.level, title: i.title, line: i.what,
    quote: i.quote, heading: i.heading, done: isDone(i), tag: i.status === "open" ? "" : STATUS[i.status],
    body: <Matter i={i} onSave={saveIssue} />,
  })), [rec?.issues, saveIssue]);

  if (!rec) return error ? <p className="dr-error" role="alert">This draft could not be opened. {error}</p> : <p className="dr-dim">Opening…</p>;
  const answered = rec.issues.filter((i) => i.status === "answered");
  const done = rec.state === "done";
  const label = [names.client, names.kase].filter(Boolean).join(", ");
  const word = () => act(async () => {
    const warnings = await exportToWord(rec.document, `${safeFilename(`${KIND[rec.kind]} - ${label}`) || "Advice"}.docx`, { footerLeft: label });
    if (warnings.length) tell({ title: "The Word file was made", body: warnings.join(" ") });
  });
  const apply = () => act(() => api.reviseDraft(draftId, answered.map(matterOf)));
  // What only the adviser can answer goes to them in one file, the way the initial review's queries do.
  const pack = done ? queryPack(rec.issues, label) : "";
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
          <p className="dr-crumb"><Link to="/drafts">SoA and RoA</Link></p>
          <h1>{KIND[rec.kind]}</h1>
          <p><Link to={`/clients/${cid}/cases/${kid}`}>{label || "The case"}</Link>, by {rec.by}</p>
        </div>
        <div className="dr-headacts">
          {pack && <button type="button" className="btn" onClick={sendQueries} disabled={busy}><FileDown size={16} aria-hidden="true" />Queries for the adviser</button>}
          {done && <button type="button" className="btn" onClick={word} disabled={busy}><FileDown size={16} aria-hidden="true" />Word</button>}
          {done && rec.can_undo && <button type="button" className="btn" onClick={() => act(() => api.undoDraft(draftId))} disabled={busy || moving}><Undo2 size={16} aria-hidden="true" />Undo</button>}
          {done && <button type="button" className="btn" onClick={() => { setView("document"); setEditing(rec.document); }} disabled={moving}><Pencil size={16} aria-hidden="true" />Edit</button>}
          {done && rec.compliance_review_id && !rec.compliance_stale && <Link className="btn" to={`/compliance/${rec.compliance_review_id}`}><ShieldCheck size={16} aria-hidden="true" />Compliance findings</Link>}
          {done && (!rec.compliance_review_id || rec.compliance_stale) && <button type="button" className="btn" onClick={check} disabled={busy || moving}><ShieldCheck size={16} aria-hidden="true" />{rec.compliance_review_id ? "Check compliance again" : "Check compliance"}</button>}
          {!moving && <button type="button" className="btn" aria-label="Delete draft" onClick={remove}><Trash2 size={16} aria-hidden="true" /></button>}
        </div>
      </header>
      {error && <p className="dr-error" role="alert">{error}</p>}

      {rec.state === "running" && (
        <section className="dr-card">
          <h2>{rec.progress?.stage === "notes" ? "The document is written. Now listing the matters to settle." : "Writing the draft"}</h2>
          <Working task={rec.kind} />
          <p className="dr-dim">You can leave this page; it carries on.</p>
          <button type="button" className="btn" onClick={() => act(() => api.stopDraft(draftId))}>Stop</button>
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
          {rec.cut_off && <p className="dr-error">This draft reached the length limit before it finished. Check the end of it, and make a new draft if something is missing.</p>}
          {rec.compliance_stale && <p className="dr-note">The document has changed since it was checked for compliance.</p>}
          {rec.revision_error && <p className="dr-error" role="alert">{rec.revision_error}</p>}
          {rec.skipped_changes > 0 && <p className="dr-note">{rec.skipped_changes} proposed changes no longer matched the document and were left out.</p>}
          {rec.progress && (
            <section className="dr-card"><h2>Writing the changes</h2><Working task={rec.kind} />
              <button type="button" className="btn btn-sm" onClick={() => act(() => api.stopDraft(draftId))}>Stop</button></section>
          )}
          {rec.revision && <Proposal key={rec.revision.at} revision={rec.revision} busy={busy} onApply={(a) => act(() => api.settleRevision(draftId, a))} />}
          {answered.length > 0 && !rec.revision && !rec.progress && (
            <div className="dr-applybar">
              <span><b>{answered.length}</b> {answered.length === 1 ? "answer is" : "answers are"} ready. Only the passages they touch are rewritten.</span>
              <button type="button" className="btn btn-primary" onClick={apply} disabled={busy}><Sparkles size={16} aria-hidden="true" />Apply to the document</button>
            </div>
          )}
          {rec.carried?.length > 0 && (
            <details className="dr-note">
              <summary><b>{rec.carried.length}</b> {rec.carried.length === 1 ? "question" : "questions"} from the initial review {rec.carried.length === 1 ? "is" : "are"} still open. They are not repeated here.</summary>
              <ul>{rec.carried.map((q) => <li key={q.id}>{q.title}</li>)}</ul>
              <Link to={`/clients/${cid}/cases/${kid}/review`}>Answer them in the initial review</Link>
            </details>
          )}
          <div className="dr-tabs" role="group" aria-label="Parts of this draft">
            {[["overview", "Adviser notes"], ["document", "Document with comments"], ["notes", "Full notes"]].map(([id, text]) => (
              <button key={id} type="button" aria-pressed={view === id} onClick={() => { setView(id); setEditing(null); }}>{text}</button>
            ))}
          </div>
          {view === "overview" && <Overview issues={rec.issues} onOpen={() => setView("document")} />}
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
