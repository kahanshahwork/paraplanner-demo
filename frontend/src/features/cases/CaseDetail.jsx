import { useEffect, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import { openWords } from "../fixes/openWords";
import { created, stamp, whenShort } from "../../lib/datetime";
import RoaCase from "./RoaCase";
import "./casedetail.css";

/* The case pipeline, one line a step. Each reports its OWN state from the backend, so
   the page says where the work actually stands rather than listing links:
     1 Extraction  → documents read into a draft picture
     2 Readiness   → the draft checked against what the advice will require
     3 Verify      → the paraplanner's gate; approving writes a CCM version, viewed from here
     4 Advice      → an SoA or an RoA written from the CCM */

export default function CaseDetail() {
  const { clientId, caseId } = useParams();
  const [c, setC] = useState(null);
  const [extraction, setExtraction] = useState(null);
  const [review, setReview] = useState(null);
  // WHEN, AND HOW MANY TIMES. Each step shows the date and time of the run the
  // case is using and how many runs there have been, so "was this done before the
  // new documents arrived?" is answered on the pipeline itself.
  const [extRuns, setExtRuns] = useState([]);
  const [revRuns, setRevRuns] = useState([]);
  const [ccmAt, setCcmAt] = useState(null);
  const nav = useNavigate();

  useEffect(() => {
    api.getCase(clientId, caseId).then(setC).catch(() => {});
    api.getExtraction(clientId, caseId).then(setExtraction).catch(() => setExtraction(null));
    api.getReview(clientId, caseId).then((r) => setReview(r.review)).catch(() => {});
    api.listExtractionRuns(clientId, caseId).then((r) => setExtRuns(r.runs || [])).catch(() => {});
    api.listReviewRuns(clientId, caseId).then((r) => setRevRuns(r.runs || [])).catch(() => {});
    api.getCCM(clientId, caseId).then((r) => setCcmAt(r?.ccm?._saved_at || null)).catch(() => {});
  }, [clientId, caseId]);

  if (!c) return <div className="empty">Loading…</div>;

  const hasDraft = !!extraction || c.ccm_version > 0;
  const hasCCM = c.ccm_version > 0;
  const openNeeded = review?.summary?.list?.needed ?? 0;
  // A review of the draft carries version 0. Compare on SOURCE first, or every
  // case reads "the picture has moved on" the instant it is approved, even when
  // the approval changed nothing.
  const staleReview = !!review && (
    review.ccm_source === "ccm"
      ? review.ccm_version !== c.ccm_version
      : hasCCM && c.ccm_version > 1
  );
  // Readiness was skipped if the picture was approved without ever running it.
  const reviewSkipped = hasCCM && !review;

  const done = {
    extract: hasDraft,
    review: !!review && !staleReview,
    verify: hasCCM,
    ccm: hasCCM,
  };

  // ONE step is "next": the first that is not done. Everything after it that is
  // not already done is locked. Computing each step's state independently is why
  // the page could show Verify approved above Readiness "not run yet" — two
  // truths that cannot both sit in a sequence.
  let nextClaimed = false;
  // "next" is EMPHASIS — exactly one step carries it. "locked" is REACHABILITY.
  // Conflating the two is why Verify sat behind a Locked badge whenever Initial
  // review had not been run: review claimed "next" first, so everything after it
  // fell through to locked. That contradicted the pipeline's own design, which
  // states plainly that a picture may be approved without a review ever running
  // ("Never run — the picture was approved without it"). A step that is
  // skippable cannot also be a gate.
  //
  // `reachable` marks a step whose real precondition is met even though an
  // earlier optional step is outstanding. It renders as open and clickable,
  // just without the "next" highlight.
  const seq = (isDone, blocked, reachable = false) => {
    if (isDone) return "done";
    if (blocked) return "locked";
    if (nextClaimed) return reachable ? "open" : "locked";
    nextClaimed = true;
    return "next";
  };

  const lastOf = (runs) => runs.find((r) => r.current) || runs[0];
  const runsLine = (runs, noun) => {
    const cur = lastOf(runs);
    if (!cur) return null;
    return `${noun} ${whenShort(cur.at)}` +
      (runs.length > 1 ? ` · ${runs.length} runs in all` : "");
  };

  // Four short lines. Verifying and the saved CCM are one step with two doors, and the
  // two kinds of advice are one step too.
  const base = `/clients/${clientId}/cases/${caseId}`;
  const steps = [
    {
      n: 1,
      title: "Extraction",
      state: seq(done.extract, false),
      status: hasDraft ? "Draft picture built" : "Upload documents to start",
      when: runsLine(extRuns, "Last extracted"), at: lastOf(extRuns)?.at,
      doors: [["Open", `${base}/extract`]],
    },
    {
      n: 2,
      title: "Initial review",
      state: seq(done.review, !hasDraft),
      status: !hasDraft
        ? "Needs a draft picture first"
        : reviewSkipped
          ? "Never run — the picture was approved without it"
          : !review
            ? "Not run yet"
            : staleReview
              ? `Run against ${review.ccm_source === "draft" ? "the draft" : `CCM v${review.ccm_version}`} — the picture has moved on`
              : `${openWords(review.summary?.list)} · ${openNeeded} needed before advice`,
      tone: !review ? (reviewSkipped ? "amber" : null)
        : openNeeded > 0 ? "red" : staleReview ? "amber" : "green",
      when: runsLine(revRuns, "Last reviewed"), at: lastOf(revRuns)?.at,
      doors: [["Open", `${base}/review`]],
    },
    {
      n: 3,
      title: "Verify and approve",
      // Verify's ONLY precondition is a draft picture to verify. Initial review
      // informs it; it does not gate it.
      state: seq(done.verify, !hasDraft, hasDraft),
      status: !hasDraft ? "Needs a draft picture first"
        : hasCCM ? `Approved as CCM v${c.ccm_version}` : "Awaiting your approval",
      when: ccmAt ? `Saved ${whenShort(ccmAt)}` : null, at: ccmAt,
      doors: [["Open", `${base}/verify`], ...(hasCCM ? [["View CCM", `${base}/ccm`]] : [])],
    },
    {
      n: 4,
      title: "Write the advice",
      state: !hasCCM ? "locked" : "next",
      status: !hasCCM ? "Needs an approved CCM first"
        : openNeeded > 0 ? `${openNeeded} matter${openNeeded === 1 ? "" : "s"} needed before advice still open` : "Ready to write",
      tone: hasCCM && openNeeded > 0 ? "amber" : null,
      doors: [["Write SoA", `/drafts/new?kind=soa&case=${caseId}`], ["Write RoA", `/drafts/new?kind=roa&case=${caseId}`]],
    },
  ];

  return (
    <>
      <div className="crumb">
        <Link to={`/clients/${clientId}`}>← Back to client</Link>
      </div>

      <div className="page-head">
        <div>
          <h2 className="page-title">{c.name}</h2>
          <p className="page-sub">
            {[c.year, hasCCM ? `CCM v${c.ccm_version}` : "No CCM yet", created(c.created_at)].filter(Boolean).join(" · ")}
          </p>
        </div>
        <div className="spacer" />
        {hasCCM && (
          <button className="btn btn-primary"
            onClick={() => nav(`/chat?case=${caseId}`)}>
            Open in chat →
          </button>
        )}
        <button className="btn" onClick={() => nav(`/sharing/${clientId}/${caseId}`)}>Send to adviser</button>
        <span className={`badge badge-${c.status === "verified" ? "green" : c.status === "extracted" ? "blue" : "gray"}`}>
          {c.status.replace("_", " ")}
        </span>
      </div>

      <div className="card steps">
        {steps.map((s) => (
          <div key={s.n} className={`step step-${s.state}`}>
            <span className="step-num">{s.state === "done" ? "✓" : s.n}</span>
            <span className="step-title">{s.title}</span>
            <span className={`step-status${s.tone ? ` tone-${s.tone}` : ""}`}
                  title={s.when ? `${s.when} (${stamp(s.at)})` : undefined}>{s.status}</span>
            <span className="step-doors">
              {s.state !== "locked" && s.doors.map(([label, to], i) => (
                <button key={label} type="button" onClick={() => nav(to)}
                        className={`btn btn-sm${s.state === "next" && i === 0 ? " btn-primary" : ""}`}>{label}</button>
              ))}
            </span>
          </div>
        ))}
      </div>

      <RoaCase key={caseId} clientId={clientId} caseId={caseId} info={c} />
    </>
  );
}
