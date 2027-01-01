import OrinWork from "../../../components/OrinWork";
import { OrinButton } from "../../../components/AskOrin";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import { api } from "../../../api/client";
import "./review.css";
import QuestionFile from "./QuestionFile";
import { openWords } from "../../fixes/openWords";
import RunHistory from "../RunHistory";
import RunMessage from "../RunMessage";
import AnswersImport from "./AnswersImport";
import Asks, { FullDetail } from "../../fixes/Asks";
import { asksOf, confirmAsks, headline, isAnswered } from "../../annotate/asks";
import { linkedSays } from "./onFile";
import ReviewOnFile from "./ReviewOnFile";
import Find, { hit } from "../../annotate/Find";
import PracticeAnswers from "../../fixes/PracticeAnswers";
import StrategySection from "./StrategySection";
import { FileUp, Printer } from "lucide-react";
import { RowMenu } from "../../../components/ui";
import { stamp, whenShort } from "../../../lib/datetime";

const GROUPS = [
  { key: "blocking", label: "Blocking", hint: "The SoA cannot be written truthfully until these are answered", tone: "red" },
  { key: "conflicts", label: "Conflicts", hint: "Two things that cannot both be true — both sides shown, neither chosen", tone: "amber" },
  { key: "unclear", label: "Unclear", hint: "Held but not usable without a human answer", tone: "blue" },
];

export default function Review() {
  const { clientId, caseId } = useParams();
  const [review, setReview] = useState(null);
  const [loaded, setLoaded] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [models, setModels] = useState([]);
  const [live, setLive] = useState(null);   // {stage, message, thinkSince, out, tokens_in, ...}
  const [showDismissed, setShowDismissed] = useState(false);
  const [view, setView] = useState("file");   // comments on the client file, or the list
  // every review of this case, newest first; the answers file being previewed
  const [runs, setRuns] = useState([]);
  const [importing, setImporting] = useState(null);     // the preview from the server
  const [importBusy, setImportBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const answersFileRef = useRef();
  // the queries that are open (expanded) on screen; all collapsed to start with
  const [openIds, setOpenIds] = useState(() => new Set());
  const [find, setFind] = useState("");
  const nav = useNavigate();
  const esRef = useRef(null);
  const runIdRef = useRef(null);
  const [stopping, setStopping] = useState(false);

  // Close the stream when this screen goes away.
  //
  // An EventSource left open on unmount does NOT stop: the browser keeps it
  // alive, and when the server's response ends it AUTO-RECONNECTS — re-issuing
  // the GET. That GET is the run. So navigating away mid-review silently starts
  // a second full review, which finishes minutes later and overwrites the first
  // one on disk, with nobody having touched the button. The reconnect is the
  // default behaviour of EventSource, not a failure, which is why it leaves no
  // error anywhere to notice.
  useEffect(() => () => { esRef.current?.close(); esRef.current = null; }, []);
  const [adding, setAdding] = useState(false);
  // The adviser's own note for the NEXT review: sent with it, kept on its record,
  // shown beside it in the history. Emptied once a review completes so the next
  // starts blank; kept if the run failed or was stopped.
  const [message, setMessage] = useState("");

  useEffect(() => {
    api.getReview(clientId, caseId)
      .then((r) => setReview(r.review))
      .catch(() => {})
      .finally(() => setLoaded(true));
    api.listModels().then((m) => {
      setModels(m);
      if (m.length) setModelId(m[0].id);
    }).catch(() => {});
    api.listReviewRuns(clientId, caseId).then((r) => setRuns(r.runs || [])).catch(() => {});
  }, [clientId, caseId]);

  /* The Initial Review averages 577 seconds on this install's own numbers and
     sends ~76k tokens of kit. Closing the EventSource only stops the browser
     listening — the model keeps thinking and the firm keeps paying. */
  const stopRun = async () => {
    if (!runIdRef.current) return;
    setStopping(true);
    try { await api.cancelRun(runIdRef.current); }
    catch { /* already finished; the stream will close itself */ }
  };

  const run = () => {
    setRunning(true); setError("");
    setLive({ stage: "starting", message: "Opening the stream…", thinkSince: null, out: "",
              tokens_in: 0, tokens_out: 0, reasoning_tokens: 0 });

    // EventSource, not fetch: this pass sends ~76k tokens of kit and can think
    // for minutes before its first visible token. A blocking request looked
    // identical to a hang, and the provider answers 504 when a prompt this
    // large is queued — the router's retry for that lives only on the stream.
    // One stream at a time: starting a second while one is open would leave the
    // first running server-side, and both would race to save.
    esRef.current?.close();
    const rid = api.newRunId();
    runIdRef.current = rid;
    // Model and effort are assigned by the supplier, so nothing is passed.
    const es = new EventSource(api.reviewStreamUrl(clientId, caseId, null, null, rid, message));
    esRef.current = es;

    // One place that ends the run, used by every exit below. Closing is what
    // stops the browser re-issuing the GET, and the GET is the run.
    const stop = () => { es.close(); if (esRef.current === es) esRef.current = null; setRunning(false); };

    es.onmessage = (e) => {
      let ev;
      try {
        ev = JSON.parse(e.data);
      } catch {
        // A frame we cannot read used to be dropped silently. The stream then
        // ended with the UI still saying "Reviewing…", and nothing said why.
        setError("The stream sent a frame that could not be read. The review was stopped.");
        setLive((l) => (l ? { ...l, stage: "error", done: true } : null));
        stop();
        return;
      }
      if (ev.type === "cancelled") {
        // A deliberate stop, not a failure. Nothing is saved, and nothing is
        // coloured red — a stop the person asked for is not an error.
        stop();
        setStopping(false);
        setLive(null);
        setError("");
        return;
      }
      if (ev.type === "end") {
        stop();
      } else if (ev.type === "status") {
        setLive((l) => ({ ...l, stage: ev.stage, message: ev.message, sizing: ev.sizing }));
      } else if (ev.type === "reasoning") {
        // A SIGNAL, NO TEXT (0.7.22): THAT the model is reasoning, never what.
        const t = Date.now();
        setLive((l) => ({ ...l, stage: "thinking", thinkSince: l?.thinkSince || t, thinkAt: t }));
      } else if (ev.type === "delta") {
        setLive((l) => ({ ...l, stage: "writing", out: (l?.out || "") + ev.text }));
      } else if (ev.type === "error") {
        let msg = ev.error || "The review failed.";
        if (ev.reason === "bad_json" && ev.raw_head)
          msg += `\n\nThe model replied with: ${ev.raw_head.slice(0, 240)}…`;
        if (ev.reason === "truncated" && ev.raw_tail)
          msg += `\n\nIt stopped here: …${ev.raw_tail.slice(-200)}`;
        setError(msg);
        setLive((l) => ({ ...l, stage: "error", done: true, message: msg }));
        stop();
      } else if (ev.type === "complete") {
        setReview(ev.review);
        setMessage("");
        api.listReviewRuns(clientId, caseId).then((r) => setRuns(r.runs || [])).catch(() => {});
        setLive((l) => ({ ...l, stage: "done", done: true, message: "Review complete.",
                          tokens_in: ev.tokens_in, tokens_out: ev.tokens_out,
                          reasoning_tokens: ev.reasoning_tokens }));
        stop();
      }
    };
    es.onerror = () => {
      // Fires on a genuine drop AND once as a normal consequence of the server
      // closing a finished stream. Only the first is a fault worth reporting.
      const finished = es.readyState === EventSource.CLOSED;
      stop();
      if (!finished) {
        setError("The stream connection dropped.");
        setLive((l) => (l ? { ...l, stage: "error", done: true } : null));
      }
    };
  };

  // ---- the adviser's answers, returned in the Word file ------------------------
  const onAnswersFile = async (e) => {
    const file = e.target.files?.[0];
    if (answersFileRef.current) answersFileRef.current.value = "";
    if (!file) return;
    setImportBusy(true); setError(""); setNotice("");
    try { setImporting(await api.previewAnswers(clientId, caseId, file)); }
    catch (err) { setError(String(err.message || err)); }
    finally { setImportBusy(false); }
  };

  const toggleOpen = (id) => setOpenIds((s) => {
    const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n;
  });

  const patch = useCallback(async (findingId, p) => {
    const r = await api.patchFinding(clientId, caseId, findingId, p);
    setReview(r);
  }, [clientId, caseId]);

  const grouped = useMemo(() => {
    const g = { blocking: [], conflicts: [], unclear: [] };
    for (const f of review?.findings || []) {
      if (f.status === "dismissed" && !showDismissed) continue;
      (g[f.group] || g.unclear).push(f);
    }
    return g;
  }, [review, showDismissed]);

  const counts = review?.summary?.counts || {};
  const openConfirmations = (review?.confirmations || [])
    .filter((c) => showDismissed || c.status === "open");

  return (
    <>
      <div className="crumb no-print">
        <Link to={`/clients/${clientId}/cases/${caseId}`}>← Back to case</Link>
      </div>

      <div className="page-head no-print">
        <div>
          <h2 className="page-title">Initial review</h2>
          {!review && <p className="page-sub">
            Every gap, conflict and confirmation the advice work will need — checked
            against the requirement index, drafted as adviser queries, in one pass.
          </p>}
        </div>
        <div className="spacer" />
        {/* One row: the next step, the file to send, and the rest in the menu. No model
            picker: which model runs a review is set by the supplier. */}
        {!review && (
          <OrinButton onClick={run} disabled={running}>
            {running ? "Reviewing…" : "Ask Orin to review the file"}
          </OrinButton>
        )}
        {/* Beside the title, not hidden in the live panel: a review runs for minutes
            and the person who wants to stop it is looking here. */}
        {running && (
          <button className="btn stream-stop" onClick={stopRun} disabled={stopping}>
            {stopping ? "Stopping…" : "■ Stop"}
          </button>
        )}
        {review && (
          <>
            <input ref={answersFileRef} type="file" accept=".docx" hidden onChange={onAnswersFile} />
            <QuestionFile clientId={clientId} caseId={caseId} importing={false} only="review" />
            <button className="btn btn-primary" onClick={() => nav(`/clients/${clientId}/cases/${caseId}/verify`)}>
              Continue to verify →
            </button>
            <RowMenu label="More for this review" items={[
              { label: importBusy ? "Reading the file…" : "Import answers from Word…", icon: FileUp, onSelect: () => answersFileRef.current?.click() },
              { label: "Print or save as PDF", icon: Printer, onSelect: () => setTimeout(() => window.print(), 50) },
            ]} />
          </>
        )}
      </div>

      {review && !running ? (
        <details className="rv-message rv-again no-print">
          <summary>Run the review again</summary>
          <RunMessage kind="review" value={message} onChange={setMessage} />
          <OrinButton onClick={run}>Ask Orin to review again</OrinButton>
        </details>
      ) : (
        <div className="no-print rv-message">
          <RunMessage kind="review" value={message} onChange={setMessage} disabled={running} />
        </div>
      )}

      {error && <div className="rv-error no-print">{error}</div>}
      {notice && <div className="rv-notice no-print">{notice}</div>}
      {importing && (
        <AnswersImport clientId={clientId} caseId={caseId} preview={importing}
          onClose={() => setImporting(null)}
          onApplied={(r, n) => {
            setReview(r); setImporting(null);
            setNotice(`${n} answer${n === 1 ? "" : "s"} recorded from the returned file.`);
            api.listReviewRuns(clientId, caseId).then((x) => setRuns(x.runs || [])).catch(() => {});
          }} />
      )}

      {live && (
        <div className="rs no-print">
          <div className="rs-head">
            <strong>{live.message}</strong>
            <div className="spacer" />
            {!live.done && <span className="rs-caret">▊</span>}
          </div>

          {running && <OrinWork label={live.thinkSince && !live.out ? "Orin is reasoning" : live.out ? "Orin is writing the queries" : "Orin is working"}
                                since={live.thinkSince || undefined} lastAt={live.out ? undefined : live.thinkAt} />}
        </div>
      )}

      {loaded && !running && <StrategySection caseId={caseId} />}

      {!review && loaded && !running && (
        <div className="card rv-empty no-print">
          <p>{runs.length ? "No review has been run since the latest fresh reading. Earlier reviews are kept below and are not used."
            : "No review has been run for this case yet."}</p>
          <p className="muted">
            The review reads the current draft CCM — including the adviser's
            instructions — and checks it against what every nominated strategy,
            universal obligation and calculation declares it requires. It sees no
            documents, so it can only ask, never invent.
          </p>
        </div>
      )}

      {!review && loaded && !running && <RunHistory kind="review" runs={runs} clientId={clientId} caseId={caseId} />}

      {review && (
        <div className="rv-pack">
          {/* print-only header for the exported query pack */}
          <div className="rv-printhead print-only">
            <h1>Adviser query pack</h1>
            <p>
              Case review of CCM v{review.ccm_version} · generated{" "}
              {stamp(review.generated_at)} · please return
              answers against each numbered item.
            </p>
          </div>

          {/* WHICH RUN THIS IS. A re-run replaces what is shown here, so the screen
              says when this one was made and how it sits among the others. */}
          <div className="rv-runline no-print">
            <strong>Review of {whenShort(review.generated_at)}</strong>
            <span className="muted">
              {" · "}against {review.ccm_source === "draft" ? "the draft picture" : `CCM v${review.ccm_version}`}
              {review.summary?.list ? ` · ${openWords(review.summary.list)}` : ""}
              {runs.length > 1 ? ` · run ${runs.length - runs.findIndex((r) => r.run_id === review.review_id)} of ${runs.length}` : ""}
            </span>
            <div className="spacer" />
            {view === "list" && <><button className="btn btn-sm" onClick={() => setOpenIds(new Set(
              [...(review.findings || []).map((f) => f.finding_id), ...(review.confirmations || []).map((c) => c.confirmation_id)]))}>
              Expand all
            </button>
            <button className="btn btn-sm" onClick={() => setOpenIds(new Set())}>Collapse all</button></>}
          </div>

          {/* summary strip */}
          {view === "list" && (
          <div className="rv-summary no-print">
            <div className="card stat"><span className="stat-label">MATTERS OPEN</span><span className="stat-value tone-blue">{review.summary?.list?.matters ?? 0}</span></div>
            <div className="card stat"><span className="stat-label">QUESTIONS IN THEM</span><span className="stat-value">{review.summary?.list?.questions ?? 0}</span></div>
            <div className="card stat"><span className="stat-label">NEEDED BEFORE ADVICE</span><span className="stat-value tone-red">{review.summary?.list?.needed ?? 0}</span></div>
          </div>
          )}

          {review.incomplete && <p className="field-error rv-error" role="alert">{review.incomplete}</p>}

          {review.summary?.headline && (
            <div className="rv-headline">{review.summary.headline}</div>
          )}

          <div className="rv-views no-print" role="group" aria-label="How to read the review">
            <button type="button" aria-pressed={view === "file"} onClick={() => setView("file")}>On the client file</button>
            <button type="button" aria-pressed={view === "list"} onClick={() => setView("list")}>Query list</button>
          </div>
          {view === "file" && (
            <div className="no-print ported">
              <ReviewOnFile clientId={clientId} caseId={caseId} review={review} onPatch={patch} />
            </div>
          )}
          <div className={view === "file" ? "rv-offscreen" : undefined}>
          {/* nominated strategies audit */}
          {review.nominated_strategies?.length > 0 && (
            <div className="card rv-section">
              <div className="rv-sectionhead">
                <h3>Nominated strategies</h3>
                <span className="muted">bound from the adviser's instructions</span>
              </div>
              {review.nominated_strategies.map((s) => (
                <div key={s.strategy_id} className="rv-nominated">
                  <div>
                    <strong>{s.strategy_id}</strong> — {s.strategy_name}
                  </div>
                  <div className="rv-nominated-stats">
                    <span className={`badge ${s.eligible === "yes" ? "badge-green"
                      : s.eligible === "no" ? "badge-red" : "badge-amber"}`}>
                      eligible: {s.eligible || "—"}
                    </span>
                    <span className={`badge ${s.information === "held" ? "badge-green"
                      : s.information === "absent" ? "badge-red" : "badge-amber"}`}>
                      information: {s.information || "—"}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}

          {view === "list" && (
            <>
              <Find value={find} onChange={setFind} label="Search the queries" />
              {find && ![...grouped.blocking, ...grouped.conflicts, ...grouped.unclear, ...openConfirmations, ...(review.candidates || [])].some((x) => hit(find, x)) &&
                <p className="muted">Nothing matches.</p>}
            </>
          )}
          {/* finding groups */}
          {GROUPS.map((g) => (
            grouped[g.key].some((f) => hit(find, f)) && (
              <div key={g.key} className="card rv-section">
                <div className="rv-sectionhead">
                  <h3><span className={`rv-dot rv-dot-${g.tone}`} />{g.label}
                    <span className="rv-count">{grouped[g.key].filter((f) => hit(find, f)).length}</span></h3>
                  <span className="muted">{g.hint}</span>
                </div>
                {grouped[g.key].filter((f) => hit(find, f)).map((f, idx) => (
                  <FindingRow key={f.finding_id} f={f} n={idx + 1} onPatch={patch} linked={linkedSays(review, f)}
                    open={openIds.has(f.finding_id)} onToggle={() => toggleOpen(f.finding_id)} />
                ))}
              </div>
            )
          ))}

          {/* confirmations */}
          {openConfirmations.some((c) => hit(find, c)) && (
            <div className="card rv-section">
              <div className="rv-sectionhead">
                <h3><span className="rv-dot rv-dot-purple" />Confirmations
                  <span className="rv-count">{openConfirmations.filter((c) => hit(find, c)).length}</span></h3>
                <span className="muted">yes/no judgement calls only the adviser can make</span>
              </div>
              {openConfirmations.filter((c) => hit(find, c)).map((c, idx) => (
                <ConfirmationRow key={c.confirmation_id} c={c} n={idx + 1} onPatch={patch}
                  open={openIds.has(c.confirmation_id)} onToggle={() => toggleOpen(c.confirmation_id)} />
              ))}
            </div>
          )}

          {/* candidates */}
          {review.candidates?.some((x) => hit(find, x)) && (
            <div className="card rv-section no-print">
              <div className="rv-sectionhead">
                <h3><span className="rv-dot rv-dot-gray" />Candidate strategies</h3>
                <span className="muted">
                  triggered by the picture's own facts — data observations only, never
                  recommendations; excluded from the exported pack
                </span>
              </div>
              {review.candidates.filter((x) => hit(find, x)).map((x) => (
                <div key={x.candidate_id} className="rv-candidate">
                  <div>
                    <strong>{x.strategy_id}</strong>{x.strategy_name ? ` — ${x.strategy_name}` : ""}
                    {x.unheld_items?.length > 0 && (
                      <div className="muted rv-candidate-items">
                        Not held: {x.unheld_items.join(" · ")}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          </div>

          {/* footer controls */}
          <div className="rv-footer no-print">
            {view !== "file" && <label className="rv-toggle">
              <input type="checkbox" checked={showDismissed}
                onChange={(e) => setShowDismissed(e.target.checked)} />
              Show dismissed
            </label>}
            <div className="spacer" />
            <button className="btn" onClick={() => setAdding(true)}>+ Add your own query</button>
          </div>

          {adding && (
            <AddQuery
              onCancel={() => setAdding(false)}
              onSave={async (d) => {
                const r = await api.addFinding(clientId, caseId, d);
                setReview(r);
                setAdding(false);
              }}
            />
          )}

          <PracticeAnswers clientId={clientId} />

          <RunHistory kind="review" runs={runs} clientId={clientId} caseId={caseId} />

          <div className="card rv-next no-print">
            <div>
              <strong>Once the adviser has answered</strong>
              <div className="muted">
                Apply their answers to the picture at Verify, then approve it — that
                writes the CCM version the SoA is written from.
              </div>
            </div>
            <div className="spacer" />
            <Link className="btn btn-primary"
              to={`/clients/${clientId}/cases/${caseId}/verify`}>
              Go to Verify &rarr;
            </Link>
          </div>
        </div>
      )}
    </>
  );
}

/* A QUERY IS ONE LINE UNTIL IT IS OPENED. A review can hold dozens, each with the
   picture's contents, the gaps and the question, which made the page one very long
   scroll. The line shows what matters for triage — its number, title, severity and
   whether it has been answered — and the rest opens on a click. The printed query
   pack and the PDF always show everything (see review.css). */
function AnswerBox({ item, onPatch, id }) {
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const text = draft.trim(); if (!text) return;
    setBusy(true);
    try { await onPatch(id, { resolution: text, status: "resolved" }); setDraft(""); }
    finally { setBusy(false); }
  };
  return (
    <div className="rv-answer no-print">
      {item.resolution ? (
        <div className="rv-answered">
          <span className="rv-query-label">Adviser's answer</span>{item.resolution}
          <div className="muted rv-answer-meta">
            {item.answered_at ? `Recorded ${whenShort(item.answered_at)}` : "Recorded"}
            {item.answer_source === "word" ? " · from the returned Word file" : ""}
          </div>
        </div>
      ) : null}
      <textarea className="input" rows={2} value={draft} onChange={(e) => setDraft(e.target.value)}
        placeholder={item.resolution ? "Replace the recorded answer…" : "Record the adviser's answer…"} />
      <div className="rv-queryedit-btns">
        <button className="btn btn-primary btn-sm" disabled={busy || !draft.trim()} onClick={save}>
          {item.resolution ? "Replace answer" : "Record answer"}
        </button>
      </div>
    </div>
  );
}

function FindingRow({ f, n, onPatch, open, onToggle, linked = "" }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(f.query || "");
  const dismissed = f.status === "dismissed";
  const answered = isAnswered(f) || f.status === "resolved";
  const asks = asksOf(f);

  const save = () => { onPatch(f.finding_id, { query: draft }); setEditing(false); };

  return (
    <div className={"rv-finding" + (dismissed ? " rv-dismissed" : "") + (open ? " rv-open" : " rv-shut")}>
      <div className="rv-finding-main">
        <div className="rv-finding-title rv-toggle" onClick={onToggle} role="button" tabIndex={0}
          aria-expanded={open}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onToggle(); } }}>
          <span className="rv-caret no-print">{open ? "▾" : "▸"}</span>
          <span className="rv-num">{f.number ? `Q${f.number}` : n}</span>{!open && headline(asks) ? headline(asks) : f.title}
          {f.authored_by === "paraplanner" && <span className="rv-pptag">yours</span>}
          {answered && <span className="rv-anstag no-print">answered</span>}
        </div>
        <div className="rv-body">
        {asks.length > 0 && !editing && (
          <>
            <Asks asks={asks} saved={f.resolution} parts={f.parts} linked={linked} onSave={dismissed ? null : (parts) => onPatch(f.finding_id, { parts })} />
            {f.resolution && <p className="muted">{f.answered_at ? `Recorded ${whenShort(f.answered_at)}` : "Recorded"}{f.answer_source === "word" ? " from the returned Word file" : ""}</p>}
          </>
        )}
        {!asks.length && linked && <p className="muted rv-answer-meta">{linked}</p>}
        {!asks.length && f.answered_with && <p className="rv-answered">{f.resolution}</p>}
        <Detail closed={asks.length > 0}>
        {asks.length > 0 && !editing && f.why && <div className="rv-finding-detail">{f.why}</div>}
        {asks.length > 0 && !editing && (
          <button type="button" className="btn btn-sm no-print"
            onClick={() => { setDraft(f.query || ""); setEditing(true); }}>Edit the question</button>
        )}
        {f.holds?.length > 0 && (
          <div className="rv-holds">
            <span className="rv-list-label">The picture holds</span>
            <ul>{f.holds.map((h, i) => <li key={i}>{h}</li>)}</ul>
          </div>
        )}
        {f.missing_items?.length > 0 && (
          <div className="rv-missing">
            <span className="rv-list-label">
              Not held ({f.missing_items.length})
            </span>
            <ul>{f.missing_items.map((m, i) => <li key={i}>{m}</li>)}</ul>
          </div>
        )}
        {f.detail && <div className="rv-finding-detail">{f.detail}</div>}

        {editing ? (
          <div className="rv-queryedit no-print">
            <textarea className="input" rows={2} value={draft} autoFocus
              onChange={(e) => setDraft(e.target.value)} />
            <div className="rv-queryedit-btns">
              <button className="btn btn-primary btn-sm" onClick={save}>Save</button>
              <button className="btn btn-sm" onClick={() => setEditing(false)}>Cancel</button>
            </div>
          </div>
        ) : (
          f.query && !asks.length && (
            <div className="rv-query" title="Click to edit this query"
              onClick={() => { setDraft(f.query); setEditing(true); }}>
              <span className="rv-query-label">Query</span>{f.query}
              <span className="rv-editicon no-print">✎</span>
            </div>
          )
        )}

        {(f.about?.id || f.requirement_source?.id) && (
          <div className="rv-source">
            {f.about?.type || f.requirement_source?.type}
            {": "}{f.about?.id || f.requirement_source?.id}
            {f.about?.name ? ` · ${f.about.name}` : ""}
          </div>
        )}
        </Detail>
        {!asks.length && <AnswerBox item={f} id={f.finding_id} onPatch={onPatch} />}
        </div>
      </div>

      <div className="rv-finding-side no-print">
        <span className={`badge ${f.severity === "blocking" ? "badge-red" : "badge-amber"}`}>
          {f.severity}
        </span>
        <span className="badge badge-gray">{f.kind.replace(/_/g, " ")}</span>
        <button className="btn btn-sm"
          onClick={() => onPatch(f.finding_id, { status: dismissed ? "open" : "dismissed" })}>
          {dismissed ? "Restore" : "Dismiss"}
        </button>
      </div>
    </div>
  );
}

/** Behind a question the detail waits closed. A matter without one shows it as before. */
const Detail = ({ closed, children }) => (closed ? <FullDetail>{children}</FullDetail> : <>{children}</>);

function ConfirmationRow({ c, n, onPatch, open, onToggle }) {
  const asks = confirmAsks(c);
  return (
    <div className={"rv-finding" + (c.status !== "open" ? " rv-dismissed" : "") + (open ? " rv-open" : " rv-shut")}>
      <div className="rv-finding-main">
        <div className="rv-finding-title rv-toggle" onClick={onToggle} role="button" tabIndex={0}
          aria-expanded={open}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onToggle(); } }}>
          <span className="rv-caret no-print">{open ? "▾" : "▸"}</span>
          <span className="rv-num">{c.number ? `Q${c.number}` : `C${n}`}</span>{c.asked_as}
          {c.resolution && <span className="rv-anstag no-print">answered</span>}
        </div>
        <div className="rv-body">
          {asks.length ? <Asks asks={asks} titled={asks[0].ask} saved={c.resolution} parts={c.parts} onSave={(parts) => onPatch(c.confirmation_id, { parts })} />
            : <><div className="rv-finding-detail muted">{c.means}</div><AnswerBox item={c} id={c.confirmation_id} onPatch={onPatch} /></>}
        </div>
      </div>
      <div className="rv-finding-side no-print">
        <span className="badge badge-gray">{c.tag}</span>
        <button className="btn btn-sm"
          onClick={() => onPatch(c.confirmation_id, { status: c.status === "open" ? "resolved" : "open" })}>
          {c.status === "open" ? "Mark answered" : "Reopen"}
        </button>
      </div>
    </div>
  );
}

function AddQuery({ onSave, onCancel }) {
  const [title, setTitle] = useState("");
  const [query, setQuery] = useState("");
  const [severity, setSeverity] = useState("attention");
  return (
    <div className="card rv-add no-print">
      <h3>Add your own query</h3>
      <input className="input" placeholder="Title — what the item is"
        value={title} onChange={(e) => setTitle(e.target.value)} />
      <textarea className="input" rows={3}
        placeholder="The question to the adviser — person, item, what's currently held, what would resolve it"
        value={query} onChange={(e) => setQuery(e.target.value)} />
      <div className="rv-add-row">
        <select className="input rv-add-sev" value={severity}
          onChange={(e) => setSeverity(e.target.value)}>
          <option value="attention">Attention</option>
          <option value="blocking">Blocking</option>
        </select>
        <div className="spacer" />
        <button className="btn" onClick={onCancel}>Cancel</button>
        <button className="btn btn-primary" disabled={!title.trim()}
          onClick={() => onSave({
            title: title.trim(), query: query.trim(), severity,
            group: severity === "blocking" ? "blocking" : "unclear",
          })}>
          Add query
        </button>
      </div>
    </div>
  );
}
