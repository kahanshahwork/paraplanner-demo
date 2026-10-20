import { useMemo, useState } from "react";
import Modal from "../../../components/Modal";
import { api } from "../../../api/client";
import { stamp } from "../../../lib/datetime";

/* THE ADVISER'S ANSWERS, READ BACK FROM THE WORD FILE.
 *
 * The queries go out as a Word document; the adviser types an answer beside each
 * one and returns the file. This reads the answers out of it and shows, before
 * anything is recorded, which query each one will attach to — the person ticks
 * what to keep. Nothing is written until they press the button.
 *
 * Answers are recorded exactly as typed, on the query, the same as typing them in
 * the app. They do not change the client picture; that remains the paraplanner's
 * job in Verify.
 */
export default function AnswersImport({ clientId, caseId, preview, onClose, onApplied }) {
  const [picked, setPicked] = useState(() => new Set(preview.matches.map((m) => m.id)));
  const [ack, setAck] = useState(false);          // "I understand" for an earlier review's file
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const wrongReview = preview.file_has_reference && !preview.same_review;
  const noRef = !preview.file_has_reference;
  const chosen = useMemo(() => preview.matches.filter((m) => picked.has(m.id)), [preview, picked]);
  const replaces = chosen.filter((m) => m.will_replace).length;

  const toggle = (id) => setPicked((s) => {
    const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n;
  });

  const apply = async () => {
    setBusy(true); setErr("");
    try {
      const res = await api.applyAnswers(clientId, caseId, {
        items: chosen.map((m) => ({ id: m.id, answer: m.answer })),
        file_review_id: preview.file_review_id || null,
        force: wrongReview && ack,
      });
      onApplied(res.review, res.applied);
    } catch (e) { setErr(String(e.message || e)); setBusy(false); }
  };

  return (
    <Modal title="Answers from the returned file" onClose={onClose}>
      <div className="ai">
        <p className="muted ai-sum">
          Found <strong>{preview.matches.length}</strong> answer{preview.matches.length === 1 ? "" : "s"} that match
          {" "}this review{preview.blank > 0 ? <> · {preview.blank} quer{preview.blank === 1 ? "y was" : "ies were"} left blank</> : null}
          {preview.unmatched.length > 0 ? <> · {preview.unmatched.length} could not be matched</> : null}.
        </p>

        {wrongReview && (
          <div className="ai-warn">
            <strong>This file was made from an earlier review</strong>
            {preview.file_review_at ? <> ({stamp(preview.file_review_at)})</> : null}, not the current one.
            The references (f1, f2…) may point at different queries now, so check every line below.
            <label className="ai-ack">
              <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
              I have checked — record these against the current review
            </label>
          </div>
        )}
        {noRef && (
          <div className="ai-warn">
            This file carries no review reference, so I cannot tell which review it came from.
            The answers were matched by each query's own reference; check every line below.
          </div>
        )}

        {preview.matches.length > 0 && (
          <table className="ai-table">
            <thead><tr><th /><th>Query</th><th>Adviser's answer</th></tr></thead>
            <tbody>
              {preview.matches.map((m) => (
                <tr key={m.id}>
                  <td><input type="checkbox" checked={picked.has(m.id)} onChange={() => toggle(m.id)}
                        aria-label={`Record the answer to ${m.id}`} /></td>
                  <td>
                    <span className="ai-ref">{m.id}</span> <strong>{m.title}</strong>
                    {m.query && m.query !== m.title ? <div className="muted ai-q">{m.query}</div> : null}
                  </td>
                  <td>
                    <div className="ai-ans">{m.answer}</div>
                    {m.will_replace && (
                      <div className="ai-replace">Replaces the answer already recorded: “{m.existing_answer}”</div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {preview.unmatched.length > 0 && (
          <details className="ai-unmatched">
            <summary>{preview.unmatched.length} answer{preview.unmatched.length === 1 ? "" : "s"} could not be matched to a query</summary>
            <ul>{preview.unmatched.map((u, i) => <li key={i}><span className="ai-ref">{u.ref}</span> {u.answer}</li>)}</ul>
            <p className="muted">They are not recorded. Enter them by hand if they matter.</p>
          </details>
        )}

        {preview.matches.length === 0 && (
          <p className="muted">There is nothing to record from this file.</p>
        )}
        {err && <div className="ai-err">{err}</div>}
      </div>

      <div className="confirm-actions">
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn btn-primary" onClick={apply}
          disabled={busy || chosen.length === 0 || (wrongReview && !ack)}>
          {busy ? "Recording…" : `Record ${chosen.length} answer${chosen.length === 1 ? "" : "s"}${replaces ? ` (replaces ${replaces})` : ""}`}
        </button>
      </div>
    </Modal>
  );
}
