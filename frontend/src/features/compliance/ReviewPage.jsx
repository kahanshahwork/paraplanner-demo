import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ChevronRight, Download, FileText, Quote, Trash2 } from "lucide-react";
import { api } from "../../api/client";
import { ask, tell } from "../../lib/ask";
import { dateOf, stamp, whenShort } from "../../lib/datetime";
import { useCrumbs } from "../../components/crumbs";
import Modal from "../../components/Modal";
import Working from "../../components/Working";
import AskOrin, { OrinButton } from "../../components/AskOrin";
import Confirm from "./Confirm";
import Asks from "../fixes/Asks";
import PracticeAnswers from "../fixes/PracticeAnswers";
import SuggestionChoice from "./Suggestion";
import { asksOf, headline as askLine } from "../annotate/asks";
import { Empty, Notice, PageHead, RowMenu, Skeleton } from "../../components/ui";
import BackLink from "../../components/BackLink";
import { useAuth } from "../auth/AuthContext";
import { count } from "../clients/status";
import { exportToWord, safeFilename } from "../rich/exportWord";
import ReportOnDocument from "./ReportOnDocument";
import { complianceItems } from "./onDocument";
import { NOTE, OUTCOME, UNMATCHED, cite, headline, isOpen, putBefore, reportToMarkdown, settled, sortLedger, statusOf, steps, suppliedText, tests } from "./compliance";
import QuestionFile from "../cases/review/QuestionFile";
import { openWords } from "../fixes/openWords";
import "./compliance.css";

/* ------------------------------------------------------------- one finding --- */
function Evidence({ items, documents }) {
  const shown = (items || []).filter((x) => x && (x.quote || x.location));
  if (!shown.length) return null;
  return (
    <ul className="cp-evidence">
      {shown.map((x, i) => (
        <li key={i}><Quote size={14} aria-hidden="true" /><span>{x.quote && <q>{x.quote}</q>}<span className="muted">{cite(x, documents)}</span>
          {x.unmatched && <span className="cp-check">{UNMATCHED}</span>}</span></li>
      ))}
    </ul>
  );
}

function Finding({ e, documents, onAck, onWithdraw, answers, onAnswer, result }) {
  const st = statusOf(e), todo = steps(e), why = tests(e);
  const asks = isOpen(e) ? asksOf(e) : [];
  return (
    <details className="cp-item">
      <summary>
        <ChevronRight size={17} aria-hidden="true" />
        <span className="cp-title"><strong>{e.title}</strong><span className="cp-line">{askLine(asks) || e.finding}</span></span>
        <span className={`badge badge-${st.tone}`}>{st.label}</span>
      </summary>
      <div className="cp-body">
        {asks.length > 0 && <Asks asks={asks} saved={answers?.[e.entry_id]?.text || ""} parts={answers?.[e.entry_id]?.parts}
                                  onSave={onAnswer ? (parts) => onAnswer(e.entry_id, parts) : null} />}
        {result && putBefore(result, e) && <p className="muted cp-small">{putBefore(result, e)}</p>}
        <p>{e.finding}</p>
        <Confirm items={e.confirm} />
        <Evidence items={e.evidence} documents={documents} />
        {e.searched.length > 0 && <p className="muted cp-small">Looked in: {e.searched.map((x) => documents.find((d) => d.doc_id === x)?.name || x).join(", ")}</p>}
        {todo.length > 0 && (
          <div className="cp-fix">
            <h4>How to fix it</h4>
            <ol>{todo.map((s, i) => <li key={i}>{s.action && <strong>{s.action}: </strong>}{s.what}{s.who && ` (${s.who})`}</li>)}</ol>
            {e.how_to_close?.cannot_close_from_register && <p className="muted cp-small">{e.how_to_close.cannot_close_from_register}</p>}
          </div>
        )}
        {why.length > 0 && (
          <div>
            <h4>How the reasoning reads</h4>
            <ul className="cp-tests">{why.map((t, i) => <li key={i}><span>{t.label}</span><strong>{t.result}</strong><p>{t.reasons}</p></li>)}</ul>
            {e.assessment.room_for_judgment && <p className="muted cp-small">Left to your judgement: {e.assessment.room_for_judgment}</p>}
          </div>
        )}
        {e.working && <p className="cp-small cp-working">{e.working}</p>}
        <div className="cp-foot">
          <span className="muted">{[e.source_reference, e.law_kind === "regulator_guidance" && "regulator guidance"].filter(Boolean).join(", ")}</span>
          {e.ack ? (
            <span>Acknowledged by {e.ack.by}, {dateOf(e.ack.at)}. {e.ack.reason} <button type="button" className="link" onClick={() => onWithdraw(e.ack)}>Withdraw</button></span>
          ) : onAck && isOpen(e) && <button type="button" className="btn btn-sm" onClick={() => onAck(e)}>Acknowledge</button>}
        </div>
      </div>
    </details>
  );
}

function Group({ title, about, items, tone, ...rest }) {
  if (!items.length) return null;
  return (
    <section className="cp-group">
      <h3 className={tone ? `tone-${tone}` : undefined}>{title} <span className="num">{items.length}</span></h3>
      {about && <p className="muted">{about}</p>}
      <div className="cp-list">{items.map((e) => <Finding key={e.entry_id} e={e} {...rest} />)}</div>
    </section>
  );
}

function AckDialog({ entry, reviewId, onClose, onSaved }) {
  const { user } = useAuth();
  const [who, setWho] = useState(user?.display_name || "");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (ev) => {
    ev.preventDefault(); setBusy(true);
    try { onSaved((await api.acknowledgeFinding(reviewId, { entry_id: entry.entry_id, who, reason })).acknowledgements); }
    catch (e) { setError(String(e.message || e)); setBusy(false); }
  };
  return (
    <Modal title="Acknowledge this finding" onClose={onClose}>
      <form onSubmit={save}>
        <p>{entry.title}</p>
        <div className="field"><label className="label" htmlFor="ack-who">Who is acknowledging it?</label>
          <input id="ack-who" className="input" maxLength={120} value={who} onChange={(e) => setWho(e.target.value)} /></div>
        <div className="field"><label className="label" htmlFor="ack-why">Why?</label>
          <textarea id="ack-why" className="input" rows={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
        <p className="field-hint">The finding stays in the report with its severity. It is raised again if the facts or the law change.</p>
        {error && <p className="field-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy || !who.trim() || !reason.trim()}>Acknowledge</button>
        </div>
      </form>
    </Modal>
  );
}

/* -------------------------------------------------------------- the report --- */
function Figures({ result, documents }) {
  const row = (t) => (
    <details className="cp-item" key={t.trace_id}>
      <summary>
        <ChevronRight size={17} aria-hidden="true" />
        <span className="cp-title"><strong>{t.item}</strong><span className="cp-line">{t.document_value}</span></span>
        <span className={`badge badge-${OUTCOME[t.outcome].tone}`}>{OUTCOME[t.outcome].label}</span>
      </summary>
      <div className="cp-body">
        <p>In the document: <strong>{t.document_value}</strong>{t.document_locations?.length > 0 && <span className="muted">, {t.document_locations.join(", ")}</span>}</p>
        <Evidence items={Array.isArray(t.source) ? t.source : []} documents={documents} />
        {t.working && <p className="cp-small cp-working">{t.working}</p>}
        {t.source_needed && <p><strong>What would settle it:</strong> {t.source_needed}</p>}
      </div>
    </details>
  );
  const loose = result.source_trace.filter((t) => !settled(t)), fine = result.source_trace.filter(settled);
  const off = result.cross_checks.filter((x) => x.agrees === false);
  if (!result.source_trace.length && !off.length) return <Empty icon={FileText} title="No figures were listed">The review did not list any figure or fact to trace.</Empty>;
  return (
    <>
      {loose.length > 0 && <section className="cp-group"><h3>Without a clear source <span className="num">{loose.length}</span></h3>
        <p className="muted">The advice uses these, and nothing in the file supports them as they stand.</p><div className="cp-list">{loose.map(row)}</div></section>}
      {off.length > 0 && <section className="cp-group"><h3>Sums that do not agree <span className="num">{off.length}</span></h3>
        <ul className="cp-plain">{off.map((x, i) => <li key={i}><strong>{x.what}</strong><p>The document says {x.document_value}. Worked out again, it is {x.recomputed_value}.</p><p className="muted cp-small">{x.working}</p></li>)}</ul></section>}
      {fine.length > 0 && <section className="cp-group"><h3>Supported <span className="num">{fine.length}</span></h3><div className="cp-list">{fine.map(row)}</div></section>}
    </>
  );
}

const WEIGHT = { high: 0, medium: 1, low: 2 };
function Practices({ items, title, about, chosen, onChoose }) {
  if (!items.length) return <Empty icon={FileText} title={`No ${title.toLowerCase()} suggestions`}>Nothing was suggested for this file.</Empty>;
  return (
    <>
      <p className="muted cp-about">{about}</p>
      <ul className="cp-plain">
        {[...items].sort((a, b) => (WEIGHT[a.weight] ?? 3) - (WEIGHT[b.weight] ?? 3)).map((p, i) => (
          <li key={i}><strong>{p.practice}</strong><p>{p.what_it_would_add}</p><p className="muted cp-small">{[p.area, p.source].filter(Boolean).join(", ")}</p>
            <SuggestionChoice held={chosen[p.practice]} onChoose={(c, t) => onChoose(p.practice, c, t)} /></li>
        ))}
      </ul>
    </>
  );
}

function Everything({ result, sorted, documents }) {
  return (
    <>
      {result.inputs_not_seen.length > 0 && <section className="cp-group"><h3>Needed, and not supplied</h3><ul className="cp-bullets">{result.inputs_not_seen.map((x, i) => <li key={i}>{x}</li>)}</ul></section>}
      {result.beyond_the_list.length > 0 && (
        <section className="cp-group"><h3>Also noticed <span className="num">{result.beyond_the_list.length}</span></h3>
          <p className="muted">Outside the list of requirements, so not a finding.</p>
          <ul className="cp-plain">{result.beyond_the_list.map((x, i) => <li key={i}><p>{x.observation}</p><Evidence items={x.evidence} documents={documents} />{x.what_would_check_it && <p className="muted cp-small">To check it: {x.what_would_check_it}</p>}</li>)}</ul></section>
      )}
      <Group title="Met" items={sorted.met} documents={documents} />
      {sorted.notApplicable.length > 0 && (
        <section className="cp-group"><h3>Does not apply here <span className="num">{sorted.notApplicable.length}</span></h3>
          <ul className="cp-bullets">{sorted.notApplicable.map((e) => <li key={e.entry_id}><strong>{e.title}</strong>{e.not_applicable_reason && <span className="muted">. {e.not_applicable_reason}</span>}</li>)}</ul></section>
      )}
    </>
  );
}

function Report({ rec, setAcks, setChosen, onAnswered }) {
  const { result, documents, acknowledgements } = rec;
  const [view, setView] = useState("document");
  const [ackFor, setAckFor] = useState(null);
  const sorted = useMemo(() => sortLedger(result.ledger, acknowledgements, rec.review_id), [result, acknowledgements, rec.review_id]);
  const c = result.coverage;
  const views = [
    ["document", "On the document", complianceItems(result, documents, acknowledgements, rec.review_id).filter((i) => !i.done).length],
    ["mandatory", "Mandatory", sorted.fixCount + sorted.confirm.length + sorted.unchecked.length + sorted.acknowledged.length],
    ["figures", "Figures", result.source_trace.length], ["good", "Good to have", result.good_to_have.length],
    ["best", "Best practice", result.best_practice.length], ["all", "Everything else", sorted.met.length + sorted.notApplicable.length],
  ];
  const withdraw = async (ack) => {
    if (!(await ask({ title: "Withdraw this acknowledgement?", body: "The finding goes back to the open list.", action: "Withdraw" }))) return;
    try { setAcks((await api.withdrawAcknowledgement(rec.review_id, ack.ack_id)).acknowledgements); }
    catch (e) { tell({ title: "That did not work", body: String(e.message || e) }); }
  };
  const onAnswer = async (key, parts) => {
    try { await api.answerCompliance(rec.review_id, key, parts); await onAnswered(); }
    catch (e) { tell({ title: "That did not work", body: String(e.message || e) }); }
  };
  const shared = { documents, onAck: setAckFor, onWithdraw: withdraw, answers: rec.answers, onAnswer, result };
  const choose = async (title, choice, text) => {
    try { setChosen((await api.chooseSuggestion(rec.review_id, { title, choice, text })).suggestions); return true; }
    catch (e) { tell({ title: "That did not work", body: String(e.message || e) }); return false; }
  };
  const picking = { chosen: rec.suggestions || {}, onChoose: choose };
  const tone = { critical: "red", material: "amber" };
  return (
    <>
      <section className="cp-top">
        {result.incomplete && <Notice tone="warn">{result.incomplete}</Notice>}
        <p className="cp-headline">{headline(result, sorted)}</p>
        <p className="muted cp-small">{NOTE}</p>
        <details className="cp-about"><summary>What was checked</summary><p className="muted cp-small">{c.statement || `${count(c.obligations_considered, "requirement")} considered against ${suppliedText[c.file_supplied]}, ${c.not_applicable} of which did not apply.`}</p></details>
        {c.licensee_note && <Notice tone="warn">{c.licensee_note}</Notice>}
      </section>
      {rec.document_changed && <p className="muted" role="note">The draft has changed since this check. Run the check again before relying on it.</p>}
      {!rec.earlier_round && rec.list && <p className="muted">{openWords(rec.list)} from this review.</p>}
      {rec.earlier_round && <p className="muted" role="note">From before the latest fresh reading. It is kept for reference, and nothing in it is used in new work.</p>}
      <div className="tabs cp-tabs" role="group" aria-label="How to read the report">
        <button type="button" aria-pressed={view === "document"} onClick={() => setView("document")}>On the document <span className="num">{views[0][2]}</span></button>
        <button type="button" aria-pressed={view !== "document"} onClick={() => setView("mandatory")}>As a list</button>
      </div>
      {view !== "document" && (
        <div className="tabs cp-tabs cp-sub" role="group" aria-label="Parts of the list">
          {views.slice(1).map(([id, label, n]) => <button key={id} type="button" aria-pressed={view === id} onClick={() => setView(id)}>{label} <span className="num">{n}</span></button>)}
        </div>
      )}
      <div key={view} className={`cp-view${view === "document" ? " wide" : ""}`}>
        {view === "document" && <ReportOnDocument rec={rec} onAck={setAckFor} onWithdraw={withdraw} onChoose={choose} onAnswered={onAnswered} />}
        {view === "mandatory" && (
          <>
            {views[1][2] === 0 && <Empty icon={FileText} title="No open requirements">Every requirement that applies was found in the file. Look at the figures too.</Empty>}
            {sorted.fix.map((g) => <Group key={g.id} title={g.label} about={g.about} tone={tone[g.id]} items={g.items} {...shared} />)}
            <Group title="For the adviser to confirm" about="Only the adviser can know these. The file cannot show them." items={sorted.confirm} {...shared} />
            <Group title="Could not be checked" about="Each one names the document or fact that was missing." items={sorted.unchecked} {...shared} />
            <Group title="Acknowledged" about="The practice has accepted these, with a reason. They keep their severity." items={sorted.acknowledged} {...shared} />
          </>
        )}
        {view === "figures" && <Figures result={result} documents={documents} />}
        {view === "good" && <Practices {...picking} title="Good to have" items={result.good_to_have} about="Not required. Things that would make this file stronger if anyone looks at it later." />}
        {view === "best" && <Practices {...picking} title="Best practice" items={result.best_practice} about="Not required. How the strongest files handle the same thing." />}
        {view === "all" && <Everything result={result} sorted={sorted} documents={documents} />}
      </div>
      {ackFor && <AckDialog entry={ackFor} reviewId={rec.review_id} onClose={() => setAckFor(null)} onSaved={(a) => { setAcks(a); setAckFor(null); }} />}
    </>
  );
}

/* ----------------------------------------------------------------- the page --- */
const STAGE = { preparing: "Getting the documents ready", reading: "Reading the documents", thinking: "Working through the requirements",
                writing: "Writing the report", stopping: "Stopping" };

export default function ReviewPage() {
  const { reviewId } = useParams();
  const nav = useNavigate();
  const [rec, setRec] = useState(null);
  const [names, setNames] = useState({ client: "", kase: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useCrumbs([{ to: "/compliance", label: "Compliance" }]);

  const load = useCallback(() => api.getComplianceReview(reviewId).then((r) => { setRec(r); setError(""); return r; })
    .catch((e) => setError(String(e.message || e))), [reviewId]);
  useEffect(() => { setRec(null); load(); }, [load]);
  const running = rec?.state === "running";
  // It runs on its own, so the page only asks how far it is.
  useEffect(() => { if (!running) return undefined; const t = setInterval(load, 2000); return () => clearInterval(t); }, [running, load]);
  const { client_id: cid, case_id: kid } = rec || {};
  useEffect(() => {
    if (!cid) return;
    Promise.all([api.getClient(cid), api.getCase(cid, kid)]).then(([a, b]) => setNames({ client: a.display_name, kase: b.name })).catch(() => {});
  }, [cid, kid]);

  if (!rec) return error ? <p className="field-error" role="alert">This review could not be opened. {error}</p> : <Skeleton rows={6} />;
  const act = async (call) => { setBusy(true); try { await call; await load(); } catch (e) { setError(String(e.message || e)); } setBusy(false); };
  const done = rec.state === "done";
  const word = async () => {
    setBusy(true);
    try {
      await exportToWord(reportToMarkdown({ rec, clientName: names.client, caseName: names.kase, when: stamp(rec.finished_at) }),
        `${safeFilename(`Compliance review - ${rec.documents[0].name.replace(/\.[^.]+$/, "")}`)}.docx`, { footerLeft: "Compliance review" });
    } catch (e) { setError(`The Word file could not be made: ${e.message || e}`); }
    setBusy(false);
  };
  const remove = async () => {
    if (!(await ask({ title: "Delete this review?", body: "The report and its copy of the documents are deleted. The client's own documents stay in the case.", action: "Delete", danger: true }))) return;
    try { await api.deleteComplianceReview(reviewId); nav("/compliance", { replace: true }); } catch (e) { setError(String(e.message || e)); }
  };

  return (
    <div className="cp-page">
      <BackLink to="/compliance" label="Compliance" />
      <PageHead title={rec.documents[0].name.replace(/\.(md|docx|pdf|txt|xlsx|csv)$/i, "")}
                sub={<><Link className="link" to={`/clients/${cid}/cases/${kid}`}>{names.kase || "The advice"}</Link>, {names.client}. {done ? "Reviewed" : "Added"} {whenShort(rec.finished_at || rec.created_at)} by {rec.by}.</>}>
        {done && !rec.earlier_round && <QuestionFile clientId={rec.client_id} caseId={rec.case_id} only={`compliance:${rec.review_id}`} onApplied={() => load()} />}
        {done && <button type="button" className="btn btn-primary" disabled={busy} onClick={word}><Download size={16} aria-hidden="true" />Report in Word</button>}
        {!running && <RowMenu label="More for this review" items={[{ label: "Delete review", icon: Trash2, danger: true, onSelect: remove }]} />}
      </PageHead>
      {error && <p className="field-error" role="alert">{error}</p>}

      {running && (
        <section className="card cp-run">
          <h2>{STAGE[rec.progress.stage] || "Working"}</h2>
          <Working label={rec.progress.stage === "thinking" ? "Orin is reasoning" : "Orin is checking the advice"} />
          <p className="muted">{rec.progress.entries > 0 ? `${count(rec.progress.entries, "requirement")} written so far. ` : ""}Started {whenShort(rec.progress.started)}. You can leave this page; it carries on.</p>
          <button type="button" className="btn" disabled={busy || rec.progress.stage === "stopping"} onClick={() => act(api.stopComplianceReview(reviewId))}>Stop</button>
        </section>
      )}
      {!running && !done && rec.needs_picture && !rec.picture_ready && (
        <section className="card cp-run">
          <h2>First, read the client documents</h2>
          <p>Open the case, read the documents, check the client information and approve it. Then come back here and start the review.</p>
          <div>
            <Link className="btn btn-primary" to={`/clients/${cid}/cases/${kid}`}>Open the case</Link>
          </div>
        </section>
      )}
      {!running && !done && !(rec.needs_picture && !rec.picture_ready) && (
        <section className="card cp-run">
          <h2>{rec.state === "ready" ? "Ready to start" : rec.state === "stopped" ? "Stopped" : "This review did not finish"}</h2>
          <p>{rec.error || "The documents are read and waiting."}</p>
          <AskOrin>
            <OrinButton disabled={busy} onClick={() => act(api.runComplianceReview(reviewId))}>{rec.state === "ready" ? "Ask Orin to check compliance" : "Ask Orin to check it again"}</OrinButton>
          </AskOrin>
        </section>
      )}
      {done && <Report rec={rec} setAcks={(a) => setRec((r) => ({ ...r, acknowledgements: a }))}
                       setChosen={(s) => setRec((r) => ({ ...r, suggestions: s }))} onAnswered={load} />}
      {done && <PracticeAnswers clientId={rec.client_id} />}

      <section className="cp-given">
        <h2>What was reviewed</h2>
        <ul>
          {rec.documents.map((d, i) => (
            <li key={d.doc_id}><FileText size={16} aria-hidden="true" />
              <a href={api.complianceFileUrl(reviewId, d.doc_id)}>{d.name}</a>
              <span className="muted">{[i === 0 && "the document checked", d.pages && count(d.pages, "page"), d.scanned.length > 0 && `${count(d.scanned.length, "page")} read as an image`].filter(Boolean).join(", ")}</span></li>
          ))}
        </ul>
        <p className="muted cp-small">
          {rec.picture_version ? `Approved client information, version ${rec.picture_version}, was included. ` : ""}
          {rec.res_version ? `Checked against the law held in version ${rec.res_version}, as at ${dateOf(`${rec.as_at}T00:00:00`)}.` : ""}
        </p>
      </section>
    </div>
  );
}
