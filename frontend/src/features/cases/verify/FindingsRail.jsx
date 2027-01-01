import { hit } from "../../annotate/Find";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../../api/client";

/* The readiness findings, shown BESIDE the picture they are about.

   Answers are recorded on the finding and never written into the CCM by this
   component. The readiness pass is blind to the source documents, so nothing it
   produces may edit the picture on its own — the paraplanner reads the answer
   here and types the value into the field on the left, which is the only place
   an edit is allowed to originate. Findings carry `refers_to.parameters`, so a
   future version can jump to the bound field; today that array is usually empty,
   which is exactly why this stays manual. */

const TONE = { blocking: "red", conflicts: "amber", unclear: "blue" };

export default function FindingsRail({ clientId, caseId, find = "" }) {
  const [review, setReview] = useState(null);
  const [loaded, setLoaded] = useState(false);
  const [open, setOpen] = useState(true);
  // Each query is one line until opened; the page used to be a long scroll of
  // every query in full. Opening one shows the detail and the answer box.
  const [shown, setShown] = useState(() => new Set());
  const flip = (id) => setShown((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const [drafts, setDrafts] = useState({});
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    api.getReview(clientId, caseId)
      .then((r) => setReview(r.review))
      .catch(() => {})
      .finally(() => setLoaded(true));
  }, [clientId, caseId]);

  const patch = async (id, body) => {
    setBusy(id); setErr("");
    try {
      setReview(await api.patchFinding(clientId, caseId, id, body));
    } catch (e) {
      setErr(String(e.message || e));
    } finally { setBusy(""); }
  };

  const answer = (f) => {
    const text = (drafts[f.finding_id] ?? "").trim();
    if (!text) return;
    patch(f.finding_id, { resolution: text, status: "resolved" });
    setDrafts((d) => ({ ...d, [f.finding_id]: "" }));
  };

  if (!loaded) return null;

  if (!review) {
    return (
      <div className="card fr-empty">
        <strong>No initial review yet</strong>
        <p className="muted">
          The review checks this picture against everything the advice will
          require, and drafts the adviser queries. Running it before you approve
          means you answer the gaps once, here, rather than after the SoA is written.
        </p>
        <Link className="btn btn-sm" to={`/clients/${clientId}/cases/${caseId}/review`}>
          Run initial review →
        </Link>
      </div>
    );
  }

  const findings = (review.findings || []).filter((f) => hit(find, f));
  const openList = findings.filter((f) => f.status === "open");
  const closed = findings.filter((f) => f.status !== "open");

  return (
    <div className="card fr">
      <div className="fr-head" onClick={() => setOpen(!open)}>
        <span className="fr-caret">{open ? "▾" : "▸"}</span>
        <strong>Initial review queries</strong>
        <span className={`badge badge-${openList.length ? "amber" : "green"}`}>
          {openList.length} open
        </span>
        <div className="spacer" />
        <span className="muted fr-src">
          reviewed {review.ccm_source === "draft" ? "the draft" : `CCM v${review.ccm_version}`}
        </span>
      </div>

      {err && <div className="fr-err">{err}</div>}

      {open && (
        <div className="fr-body">
          {openList.length > 1 && (
            <div className="fr-expand">
              <button className="btn btn-sm" onClick={() => setShown(new Set(openList.map((x) => x.finding_id)))}>Expand all</button>
              <button className="btn btn-sm" onClick={() => setShown(new Set())}>Collapse all</button>
            </div>
          )}
          {openList.length === 0 && (
            <p className="muted">Every query has been answered or dismissed.</p>
          )}

          {openList.map((f) => (
            <div key={f.finding_id} className={`fr-item fr-${TONE[f.group] || "blue"}`}>
              <div className="fr-title fr-flip" role="button" tabIndex={0} aria-expanded={shown.has(f.finding_id)}
                onClick={() => flip(f.finding_id)}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(f.finding_id); } }}>
                <span className="fr-caret">{shown.has(f.finding_id) ? "▾" : "▸"}</span>{f.title}
              </div>
              {shown.has(f.finding_id) && <>
              {f.holds?.length > 0 && (
                <ul className="fr-list">{f.holds.map((h, i) => <li key={i}>{h}</li>)}</ul>
              )}
              {f.missing_items?.length > 0 && (
                <div className="fr-detail">
                  Not held: {f.missing_items.join(" · ")}
                </div>
              )}
              {f.detail && <div className="fr-detail">{f.detail}</div>}
              {f.query && <div className="fr-query">“{f.query}”</div>}

              <textarea
                className="input fr-input"
                rows={2}
                placeholder="Record the adviser's answer…"
                value={drafts[f.finding_id] ?? ""}
                onChange={(e) => setDrafts((d) => ({ ...d, [f.finding_id]: e.target.value }))}
              />
              <div className="fr-actions">
                <button className="btn btn-sm btn-primary"
                  disabled={busy === f.finding_id || !(drafts[f.finding_id] ?? "").trim()}
                  onClick={() => answer(f)}>
                  Record answer
                </button>
                <button className="btn btn-sm" disabled={busy === f.finding_id}
                  onClick={() => patch(f.finding_id, { status: "dismissed" })}>
                  Not applicable
                </button>
              </div>
              <p className="fr-note muted">
                Recording an answer does not change the picture — enter the value
                in the field on the left.
              </p>
              </>}
            </div>
          ))}

          {closed.length > 0 && (
            <details className="fr-closed">
              <summary>{closed.length} answered or dismissed</summary>
              {closed.map((f) => (
                <div key={f.finding_id} className="fr-item fr-done">
                  <div className="fr-title">{f.title}{f.answer_source === "word" ? <small className="muted"> · from Word</small> : null}</div>
                  {f.resolution && <div className="fr-answer">{f.resolution}</div>}
                  <button className="btn btn-sm"
                    onClick={() => patch(f.finding_id, { status: "open" })}>Reopen</button>
                </div>
              ))}
            </details>
          )}
        </div>
      )}
    </div>
  );
}
