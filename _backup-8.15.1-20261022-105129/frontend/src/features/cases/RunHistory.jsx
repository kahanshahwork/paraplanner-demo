import { useState } from "react";
import Modal from "../../components/Modal";
import { api } from "../../api/client";
import { groupByDay, timeOf, stamp } from "../../lib/datetime";
import "./runhistory.css";

/* HOW MANY TIMES, AND WHEN.
 *
 * An extraction or a review that is run again replaces what the screen shows, so
 * until now nobody could say a case had been extracted three times, or which day
 * the current one was made. This lists every run, newest first, grouped by day,
 * with the one the screens are using marked Current and the rest Earlier. An
 * earlier run opens read-only, exactly as it was; nothing here can change it.
 *
 * `kind` is "extraction" or "review". `runs` is what the server lists. The same
 * component serves both screens so they read the same way.
 */

const MODE_LABEL = { fresh: "Fresh picture", add: "Added documents" };

/* THE ADVISER'S MESSAGE SENT WITH A RUN, shown with that run. Each run carries its
 * own, so two runs with different messages read differently here; a run with none
 * shows nothing in its row (it would only be clutter) and says so in the viewer.
 * Long messages are shortened in the row and open in place — never cut in the
 * record itself. */
const PREVIEW_CHARS = 180;

function RunMessageLine({ text }) {
  const [all, setAll] = useState(false);
  if (!text) return null;
  const long = text.length > PREVIEW_CHARS;
  return (
    <div className="rh-msg">
      <span className="rh-msg-label">Message sent with this run</span>
      {long && !all ? text.slice(0, PREVIEW_CHARS).trimEnd() + "…" : text}
      {long && (
        <button className="rh-msg-more" onClick={() => setAll((a) => !a)}>
          {all ? "Show less" : "Show all"}
        </button>
      )}
    </div>
  );
}

function RecordMessage({ text }) {
  return (
    <>
      <h4>Message sent with this run</h4>
      {text
        ? <div className="rh-msg" style={{ marginTop: 0 }}>{text}</div>
        : <p className="muted rh-msg-none">No message was sent with this run.</p>}
    </>
  );
}

function RunLine({ run, kind, onOpen }) {
  // A run the adviser stopped themselves is not a failure — see cancel.py.
  // It is still recorded with ok:false (the tokens were spent either way),
  // so this is the one place that has to tell the two apart before a badge.
  const stopped = !run.ok && run.error === "cancelled";
  const status = stopped ? "Stopped" : !run.ok ? "Failed" : run.current ? "Current" : "Earlier";
  const cls = stopped ? "badge-gray" : !run.ok ? "badge-amber" : run.current ? "badge-green" : "badge-gray";
  return (
    <li className={"rh-row" + (run.current ? " rh-current" : "")}>
      <span className="rh-time">{timeOf(run.at)}</span>
      <span className="rh-main">
        {kind === "extraction" ? (
          <>
            <strong>{MODE_LABEL[run.mode] || "Fresh picture"}</strong>
            <span className="muted">
              {" · "}{run.files_read?.length || 0} document{(run.files_read?.length || 0) === 1 ? "" : "s"} read
              {run.ok && run.parameters ? ` · ${run.parameters} value${run.parameters === 1 ? "" : "s"}` : ""}
              {run.ok && run.mode === "add" && typeof run.added === "number" ? ` · ${run.added} new` : ""}
            </span>
            {!run.ok && run.error && !stopped && <div className="rh-err">{run.error}</div>}
            <RunMessageLine text={run.instruction} />
          </>
        ) : (
          <>
            <strong>Initial review</strong>
            <span className="muted">
              {" · "}{run.findings} quer{run.findings === 1 ? "y" : "ies"}
              {run.answered ? ` · ${run.answered} answered` : ""}
              {run.open ? ` · ${run.open} open` : ""}
              {run.ccm_version ? ` · picture v${run.ccm_version}` : ""}
            </span>
            <RunMessageLine text={run.instruction} />
          </>
        )}
      </span>
      <span className={`badge ${cls}`}>{status}</span>
      {!run.current && run.ok && (
        <button className="btn btn-sm" onClick={() => onOpen(run)}>View</button>
      )}
    </li>
  );
}

export default function RunHistory({ kind, runs, clientId, caseId }) {
  const [open, setOpen] = useState(false);
  const [viewing, setViewing] = useState(null);     // {run, record} | {run, error}

  if (!runs || runs.length === 0) return null;
  const days = groupByDay(runs, (r) => r.at);
  const noun = kind === "extraction" ? "extraction" : "review";
  const current = runs.find((r) => r.current);

  const view = async (run) => {
    setViewing({ run, loading: true });
    try {
      const rec = kind === "extraction"
        ? await api.getExtractionRun(clientId, caseId, run.run_id)
        : (await api.getReviewRun(clientId, caseId, run.run_id)).review;
      setViewing({ run, record: rec });
    } catch (e) {
      setViewing({ run, error: String(e.message || e) });
    }
  };

  return (
    <div className="card rh">
      <button className="rh-head" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="rh-caret">{open ? "▾" : "▸"}</span>
        <strong>{runs.length === 1 ? `1 ${noun}` : `${runs.length} ${noun}s`} on this case</strong>
        {current && <span className="muted"> · current: {stamp(current.at)}</span>}
      </button>
      {open && (
        <div className="rh-body">
          {days.map((d) => (
            <div key={d.key} className="rh-day">
              <div className="rh-daylabel">
                {d.label} <span className="muted">· {d.items.length} {d.items.length === 1 ? "run" : "runs"}</span>
              </div>
              <ul className="rh-list">
                {d.items.map((r) => <RunLine key={r.run_id} run={r} kind={kind} onOpen={view} />)}
              </ul>
            </div>
          ))}
          <p className="muted rh-note">
            Earlier runs are kept as they were and open for reading only. The screens use the current one.
          </p>
        </div>
      )}

      {viewing && (
        <Modal title={`${kind === "extraction" ? "Extraction" : "Initial review"} · ${stamp(viewing.run.at)}`}
               onClose={() => setViewing(null)}>
          <div className="rh-viewer">
            {viewing.loading && <p className="muted">Loading…</p>}
            {viewing.error && <p className="rh-err">{viewing.error}</p>}
            {viewing.record && kind === "extraction" && <ExtractionRecord rec={viewing.record} />}
            {viewing.record && kind === "review" && <ReviewRecord rec={viewing.record} />}
          </div>
          <div className="confirm-actions">
            <button className="btn" onClick={() => setViewing(null)}>Close</button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function ExtractionRecord({ rec }) {
  const areas = rec.draft_ccm?.areas || [];
  const counts = rec.merge_report?.counts;
  return (
    <>
      <p className="muted rh-meta">
        {MODE_LABEL[rec.mode] || "Fresh picture"} · in {Number(rec.tokens_in || 0).toLocaleString()} · out {Number(rec.tokens_out || 0).toLocaleString()} tokens
      </p>
      <RecordMessage text={rec.instruction} />
      <h4>Documents read</h4>
      <ul className="rh-plain">{(rec.files_read || []).map((f) => <li key={f}>{f}</li>)}</ul>
      {counts && (
        <>
          <h4>What this run changed</h4>
          <p className="muted">
            {counts.added_parameters} new · {counts.filled_blanks} blanks now filled · {counts.corroborated} confirmed by a second document · {counts.now_conflicting} now disagree
          </p>
        </>
      )}
      <h4>The picture it produced</h4>
      <ul className="rh-plain">
        {areas.map((a) => (
          <li key={a.area_id || a.label}>{a.label} <span className="muted">· {(a.parameters || []).length} value{(a.parameters || []).length === 1 ? "" : "s"}</span></li>
        ))}
      </ul>
    </>
  );
}

function ReviewRecord({ rec }) {
  const findings = rec.findings || [];
  return (
    <>
      <p className="muted rh-meta">
        {findings.length} queries · picture v{rec.ccm_version ?? "?"}
      </p>
      <RecordMessage text={rec.instruction} />
      <h4>Queries raised</h4>
      <ul className="rh-plain">
        {findings.map((f) => (
          <li key={f.finding_id}>
            <strong>{f.title}</strong>
            {f.query ? <div className="muted">{f.query}</div> : null}
            {f.resolution ? <div className="rh-answer"><b>Answer:</b> {f.resolution}</div> : null}
          </li>
        ))}
      </ul>
    </>
  );
}
