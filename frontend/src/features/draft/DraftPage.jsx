import { RowMenu } from "../../components/ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { FileDown, Pencil, ShieldCheck, Trash2, Undo2 } from "lucide-react";
import { api } from "../../api/client";
import { ask, tell } from "../../lib/ask";
import BackLink from "../../components/BackLink";
import OrinWork from "../../components/OrinWork";
import AskOrin, { OrinButton } from "../../components/AskOrin";
import Annotated from "../annotate/Annotated";
import Points from "../annotate/Points";
import { fresh, points } from "../annotate/words";
import RichMessage from "../rich/RichMessage";
import { exportToWord, safeFilename } from "../rich/exportWord";
import FixBox, { CopyAll } from "../fixes/FixBox";
import { decisionRequest, openRequests, readyForAll, requestText, waitingInputs } from "../fixes/fixes";
import { Answer } from "../fixes/FixBox";
import { WHO_DEFAULT } from "../annotate/queries";
import { asksOf, headline } from "../annotate/asks";
import { FullDetail } from "../fixes/Asks";
import { KIND, STATUS, WHOLE, commentMatter, isDone, matterOf } from "./drafting";
import DraftEditor from "./DraftEditor";
import Figures from "./Figures";
import { useAuth } from "../auth/AuthContext";
import { withAuthority } from "./authority";
import QuestionFile from "../cases/review/QuestionFile";
import "./draft.css";

const NAMES = { must: "Before issue", good: "Worth checking", idea: "Suggestion" };

/** The next step for one matter of the adviser notes. */
function Step({ i, step, full, fix = step.fixes[i.id], said, asks }) {
  if (i.status === "dismissed") return null;
  return (
    <FixBox fix={fix} suggestion={i.kind === "suggestion"} answer={i.answer || ""} full={full} said={said} asks={asks}
            preparing={step.preparing.includes(i.id)} busy={step.busy}
            parts={i.parts} onApply={() => step.apply([i.id])} onAnswer={(answer) => step.save(i, { answer })}
            onParts={(parts) => step.save(i, { parts })}
            onPrepare={isDone(i) ? null : () => step.prepare([matterOf(i)])} />
  );
}

/** Set aside asks why, so that whoever meets it later knows. */
async function setAside(i, step) {
  const reason = await ask({ title: "Set this query aside?", action: "Set aside", field: { label: "Why is it set aside?" },
    body: "It stays in the Set aside list on this case. Later runs are told not to raise it unless the facts change." });
  if (reason) await step.save(i, { status: "dismissed", reason: String(reason).trim() });
}

/** What a matter still asks the adviser. Wording that is ready, or applied, asks nothing. */
function asking(i, fix) {
  if (i.kind === "suggestion" || i.status === "dismissed") return [];
  if (fix && fix.state !== "need" && fix.state !== "decide") return [];
  const later = asksOf(fix);
  return later.length ? later : asksOf(i);
}

/** One matter, opened: what was found, what is needed, and the next step. Each thing is
    said once, in points. */
function Matter({ i, step, under = "" }) {
  const fix = step.fixes[i.id], seen = new Set();
  const say = (text) => fresh(points(text), seen);
  const asks = asking(i, fix);
  const reopen = <div className="an-actions">{!isDone(i) && <button type="button" className="btn btn-sm" onClick={() => setAside(i, step)}>Set aside</button>}</div>;
  if (asks.length) {
    return (
      <>
        <Step i={i} step={step} asks={asks} />
        <FullDetail>
          <h4>What we found</h4><Points list={say(i.what)} />
          {(i.why || fix?.why) && <><h4>Why it matters</h4><Points list={say([i.why, fix?.why].filter(Boolean).join("\n"))} /></>}
          {fix?.from && <><h4>Held by</h4><p>{fix.from}</p></>}
          {i.quote && <><h4>In the document</h4><p>“{i.quote}”</p></>}
        </FullDetail>
        {reopen}
      </>
    );
  }
  const found = say(i.what);
  const need = !fix && !isDone(i) ? say(i.do) : [];
  // A request or a choice brings its own reason; both reasons are told under one heading.
  const both = [i.why, fix?.why].filter(Boolean).join("\n");
  const why = fix?.state === "need" || fix?.state === "decide" ? [] : say(i.why);
  return (
    <>
      {under && <p className="muted">Answered with the question under: {under}.</p>}
      <h4>What we found</h4><Points list={found} />
      {need.length > 0 && <><h4>What we need</h4><Points list={need} /></>}
      {why.length > 0 && <><h4>Why it matters</h4><Points list={why} /></>}
      {i.status === "dismissed" && i.set_aside_reason && <><h4>Set aside because</h4><p>{i.set_aside_reason}</p></>}
      <Step i={i} step={step} full said={[...seen]} fix={fix && (fix.state === "need" || fix.state === "decide") ? { ...fix, why: both } : fix} />
      <div className="an-actions">
        {!isDone(i) ? <button type="button" className="btn btn-sm" onClick={() => setAside(i, step)}>Set aside</button>
          : i.status === "dismissed" && <button type="button" className="btn btn-sm" onClick={() => step.save(i, { status: i.answer ? "answered" : "open" })}>Reopen</button>}
      </div>
    </>
  );
}

/** The words copied from a matter, and its line in a list. */
function sendTo(i, fix) {
  const asks = asking(i, fix);
  const who = WHO_DEFAULT;
  if (asks.length) return { who, question: headline(asks), ask: requestText({ asks, why: fix?.why || i.why, from: fix?.from }) };
  if (fix?.state === "need") return { who, ask: requestText(fix), noCopy: true };
  if (fix?.state === "decide") return { who, ask: requestText(decisionRequest(fix)), noCopy: true };
  return { who, ask: [i.title, i.what, i.why && `Why it matters: ${i.why}`, i.quote && `In the document: “${i.quote}”`, i.do].filter(Boolean).join("\n") };
}

/** The adviser's own comment: its words, what became of it, and the next step. */
function Comment({ c, fix, step, onChange }) {
  const state = fix?.state;
  return (
    <>
      <p className="fx-done">{c.text}</p>
      {state === "applied" && <p className="dr-dim">Put into the document.</p>}
      {state === "missed" && <p className="dr-dim">This could not be done as written. Put it another way.</p>}
      {state && !["applied", "missed"].includes(state) && <FixBox fix={fix} full busy={step.busy} answer="" preparing={false}
          onApply={() => step.apply([c.id])} onAnswer={(a) => onChange(c, `${c.text}\n${a}`)} onPrepare={null} />}
      {state !== "applied" && <details><summary>Change the comment</summary><Answer value={c.text} label="Save comment" placeholder="Your comment" onSave={(t) => onChange(c, t)} /></details>}
      <div className="an-actions"><button type="button" className="btn btn-sm" onClick={() => onChange(c, "")}>Remove comment</button></div>
    </>
  );
}

/** Optional instructions for the whole document. Saved only: they go with the one press. */
function Instructions({ held, fix, step, onSave }) {
  const [text, setText] = useState(held?.text || "");
  useEffect(() => { setText(held?.text || ""); }, [held?.text]);
  return (
    <section className="dr-card">
      <h3>Custom instructions <span className="dr-optional">optional</span></h3>
      <textarea rows={3} value={text} maxLength={4000} onChange={(e) => setText(e.target.value)} aria-label="Custom instructions"
                placeholder="Anything to change across the document." />
      <div className="dr-actions">
        <button type="button" className="btn btn-sm" disabled={text.trim() === (held?.text || "")} onClick={() => onSave(text)}>Save instructions</button>
        {fix?.state === "applied" && <span className="dr-dim">Put into the document.</span>}
        {fix?.state === "missed" && <span className="dr-dim">This could not be done as written. Put it another way.</span>}
      </div>
      {fix && !["applied", "missed"].includes(fix.state) && <FixBox fix={fix} full busy={step.busy} answer="" preparing={false}
          onApply={() => step.apply([WHOLE])} onAnswer={(a) => onSave(`${held.text}\n${a}`)} onPrepare={null} />}
    </section>
  );
}

export default function DraftPage() {
  const { draftId } = useParams();
  const { firm } = useAuth();
  const nav = useNavigate();
  const [rec, setRec] = useState(null);
  const [names, setNames] = useState({ client: "", kase: "" });
  const [view, setView] = useState("document");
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
  useEffect(() => { setRec(null); setView("document"); setEditing(null); load(); }, [load]);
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
        if (patch.answer !== undefined || (patch.parts && updated.status === "answered")) delete fixes[i.id];
        return { ...r, fixes, prepare_error: null, issues: r.issues.map((x) => (x.id === i.id ? updated : x)) };
      });
      if (patch.status !== undefined) await load();          // the set-aside list changed with it
    } catch (e) { setError(String(e.message || e)); }
  }, [draftId]);

  // Nothing here runs by itself: wording that did not come with the draft, and the adviser's
  // inputs, are each sent only when the button is pressed.
  const prepare = useCallback(async (list, apply = false) => {
    setError("");
    try { await api.prepareDraftFixes(draftId, list, apply); }
    catch (e) { setError(String(e.message || e)); }
    await load();
  }, [draftId, load]);
  const step = {
    fixes: rec?.fixes || {}, preparing: (rec?.progress && rec.preparing) || [], busy,
    save: saveIssue, prepare,
    apply: (ids) => act(() => api.applyDraftFixes(draftId, ids)),
  };
  const comments = rec?.comments || [];
  const addComment = async (body) => {
    try { setRec(await api.addDraftComment(draftId, body)); setError(""); return true; }
    catch (e) { setError(String(e.message || e)); return false; }
  };
  const changeComment = (c, text) => act(() => api.changeDraftComment(draftId, c.id, text));
  const whole = comments.find((c) => c.id === WHOLE);
  const mine = comments.filter((c) => c.id !== WHOLE).map((c) => ({
    id: c.id, level: "mine", title: c.text, line: "", quote: c.quote, before: c.before,
    done: step.fixes[c.id]?.state === "applied", tag: step.fixes[c.id]?.state === "applied" ? "Done" : "",
    body: <Comment c={c} fix={step.fixes[c.id]} step={step} onChange={changeComment} />,
  }));
  const items = (rec?.issues || []).map((i) => ({
    id: i.id, level: i.kind === "suggestion" ? "idea" : i.level, title: i.title, line: i.what,
    quote: i.quote, heading: i.heading, done: isDone(i), tag: i.status === "open" ? "" : STATUS[i.status],
    answered: i.status === "answered", ...sendTo(i, step.fixes[i.id]), body: <Matter i={i} step={step} under={(rec.issues || []).filter((x) => i.asked_in?.includes(x.id)).map((x) => x.title).join("; ")} />,
    aside: i.status === "dismissed", about: [i.do, i.why, step.fixes[i.id]?.what, step.fixes[i.id]?.question].filter(Boolean).join(" "),
  })).concat(mine);

  if (!rec) return error ? <p className="dr-error" role="alert">This draft could not be opened. {error}</p> : <p className="dr-dim">Opening…</p>;
  const matters = rec.issues.map((i) => ({ id: i.id, suggestion: i.kind === "suggestion", done: isDone(i) }))
    .concat(comments.map((c) => ({ id: c.id, suggestion: false, done: step.fixes[c.id]?.state === "applied" })));
  const ready = readyForAll(matters, step.fixes);
  const requests = openRequests(matters, step.fixes);
  // The same count the queries on the document show, so the two can never disagree.
  const openItems = items.filter((i) => !i.done && !i.answered);
  const openHere = openItems.length, ideas = openItems.filter((i) => i.level === "idea").length;
  const carried = rec.carried?.length || 0;
  const inputs = waitingInputs(matters, step.fixes, Object.fromEntries(
    [...rec.issues.map((i) => [i.id, i.answer]), ...comments.map((c) => [c.id, c.text])]));
  // Answers and comments go in one call, with the document as it stands now.
  const putIn = () => prepare([...rec.issues.filter((i) => inputs.includes(i.id)).map(matterOf),
                               ...comments.filter((c) => inputs.includes(c.id)).map(commentMatter)], true);
  const done = rec.state === "done";
  const answered = inputs.filter((id) => rec.issues.some((i) => i.id === id)).length, noted = inputs.length - answered;
  const count = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
  const addWords = [answered && `my ${count(answered, "answer")}`, noted && `${answered ? "" : "my "}${count(noted, "comment")}`].filter(Boolean).join(" and ");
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
  const issue = async () => {
    const dated = await ask({ title: "Record this draft as issued", action: "Record",
      body: "Do this only if the client was given this text as it stands. If it was changed in Word, add the signed copy on the case page instead.",
      field: { label: "Date on the document", type: "date" } });
    if (!dated) return;
    try {
      await api.markIssued(draftId, dated);
      await tell({ title: "Recorded", body: "A record of advice case made from this one will start from it." });
    } catch (e) { setError(String(e.message || e)); }
  };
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
          {done && <button type="button" className="btn" disabled={busy || moving} onClick={() => { setView("document"); setEditing(rec.document); }}><Pencil size={16} aria-hidden="true" />Edit text</button>}
          {done && <button type="button" className="btn" onClick={word} disabled={busy}><FileDown size={16} aria-hidden="true" />Word</button>}
          {done && !rec.earlier_round && <QuestionFile clientId={cid} caseId={kid} onApplied={() => load()} />}
          {done && rec.can_undo && <button type="button" className="btn" onClick={() => act(() => api.undoDraft(draftId))} disabled={busy || moving}><Undo2 size={16} aria-hidden="true" />Undo</button>}
          {done && rec.compliance_review_id && !rec.compliance_stale && <Link className="btn" to={`/compliance/${rec.compliance_review_id}`}><ShieldCheck size={16} aria-hidden="true" />Compliance findings</Link>}
          {done && (!rec.compliance_review_id || rec.compliance_stale) && <OrinButton secondary onClick={check} disabled={busy || moving}>{rec.compliance_review_id ? "Ask Orin to check compliance again" : "Ask Orin to check compliance"}</OrinButton>}
          {done && !moving && <button type="button" className="btn" onClick={issue} disabled={busy}>Record as issued</button>}
          {!moving && <RowMenu label="More for this draft" items={[
            { label: "Delete draft", icon: Trash2, danger: true, onSelect: remove },
          ]} />}
        </div>
      </header>
      {error && <p className="dr-error" role="alert">{error}</p>}
      {rec.earlier_round && <p className="dr-dim" role="note">From before the latest fresh reading. It is kept for reference, and nothing in it is used in new work.</p>}

      {rec.state === "running" && (
        <section className="dr-card dr-run">
          <div className="dr-runhead">
            <h2>{rec.progress?.stage === "notes" ? "The document is written. Now listing the matters to settle." : "Writing the draft"}</h2>
            <OrinWork label={think.current.since ? "Orin is reasoning" : "Orin is working"} lastAt={think.current.at || undefined} />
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
          <OrinButton disabled={busy} onClick={() => act(() => api.rewriteDraft(draftId))}>Ask Orin to write it again</OrinButton>
        </section>
      )}

      {done && (
        <>
          {rec.cut_off && <p className="dr-error">This draft reached the length limit before it finished. Check the end of it, and make a new draft if something is missing.</p>}
          {rec.compliance_stale && <p className="dr-note">The document has changed since it was checked for compliance.</p>}
          {rec.prepare_error && <p className="dr-error" role="alert">{rec.prepare_error}</p>}
          {(openHere > 0 || carried > 0) && (
            <div className="dr-total">
              <p><b>{openHere + carried}</b> {openHere + carried === 1 ? "query" : "queries"} open</p>
              <ul>
                <li><b>{openHere}</b> on this draft{ideas > 0 && `, ${ideas} of them ${ideas === 1 ? "a suggestion" : "suggestions"}`}</li>
                {carried > 0 && <li><Link to={`/clients/${cid}/cases/${kid}/review`}><b>{carried}</b> from the initial review, not answered yet</Link></li>}
              </ul>
            </div>
          )}
          {rec.progress && (
            <AskOrin>
              <OrinWork label="Orin is updating the document" />
              <button type="button" className="btn btn-sm" onClick={() => act(() => api.stopDraft(draftId))}>Stop</button>
            </AskOrin>
          )}
          <div className="dr-tabs" role="group" aria-label="Parts of this draft">
            {[["document", "The document"], ["notes", "Full notes"],
              ...(rec.calculations?.length ? [["figures", "Figures worked out"]] : [])].map(([id, text]) => (
              <button key={id} type="button" aria-pressed={view === id} onClick={() => { setView(id); setEditing(null); }}>{text}</button>
            ))}
          </div>
          {view === "document" && (editing === null
            ? <Annotated items={items} version={rec.document} names={NAMES} aside={rec.set_aside}
                         onRaise={(title, id) => {
                           const issue = rec.issues.find((i) => i.id === id);
                           return issue ? saveIssue(issue, { status: issue.answer ? "answered" : "open" })
                             : act(async () => { await api.restoreSetAside(kid, title); await load(); return null; });
                         }} onComment={addComment}
                         extra={!rec.progress && (
                           <>
                             <CopyAll requests={requests} />
                             {ready.length > 0 && <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => step.apply(ready)}>Apply all {ready.length}</button>}
                           </>
                         )}
                         actions={!rec.progress && inputs.length > 0 && (
                           <AskOrin>
                             <OrinButton disabled={busy} onClick={putIn}>Ask Orin to add {addWords} to the document</OrinButton>
                             <span className="dr-dim">Orin changes only the parts they affect. You can undo it.</span>
                           </AskOrin>
                         )}><div className="markdown"><RichMessage text={rec.document} /></div></Annotated>
            : <DraftEditor source={editing} onCancel={() => setEditing(null)}
                           onSave={(text) => act(async () => { const r = await api.editDraft(draftId, text); setEditing(null); return r; })} />)}
          {view === "document" && editing === null
            && <Instructions held={whole} fix={step.fixes[WHOLE]} step={step} onSave={(text) => changeComment({ id: WHOLE }, text)} />}
          {view === "figures" && <Figures calculations={rec.calculations || []} />}
          {view === "notes" && <section className="dr-card markdown"><RichMessage text={rec.notes || "No notes came with this draft."} /></section>}
        </>
      )}
    </div>
  );
}
