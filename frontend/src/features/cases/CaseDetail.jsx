import { useEffect, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import { openWords } from "../fixes/openWords";
import { stamp, whenShort } from "../../lib/datetime";
import RoaCase from "./RoaCase";
import ShareWithAdviser from "./ShareWithAdviser";
import "./casedetail.css";

/* The case pipeline. Each step reports its OWN state from the backend, so the
   page says where the work actually stands rather than listing five links:
     1 Extraction  → documents read into a draft picture
     2 Readiness   → the draft checked against what the advice will require
     3 Verify      → the paraplanner's gate; approving writes a CCM version
     4 CCM         → the saved, versioned record
     5 SoA         → chat with THIS case attached (kit + CCM injected) */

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

  const steps = [
    {
      n: 1,
      title: "Extraction",
      desc: "Upload documents · the comprehension model reads them into a draft picture",
      to: `/clients/${clientId}/cases/${caseId}/extract`,
      state: seq(done.extract, false),
      status: hasDraft ? "Draft picture built" : "Not started",
      when: runsLine(extRuns, "Last extracted"),
    },
    {
      n: 2,
      title: "Initial review",
      desc: "The draft checked against every requirement the advice will need · adviser query pack",
      to: `/clients/${clientId}/cases/${caseId}/review`,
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
      when: runsLine(revRuns, "Last reviewed"),
    },
    {
      n: 3,
      title: "Verify",
      desc: "Your gate · edit values, answer the review's queries, approve the picture",
      to: `/clients/${clientId}/cases/${caseId}/verify`,
      // Verify's ONLY precondition is a draft picture to verify. Initial review
      // informs it; it does not gate it.
      state: seq(done.verify, !hasDraft, hasDraft),
      status: !hasDraft ? "Needs a draft picture first"
        : hasCCM ? `Approved as CCM v${c.ccm_version}` : "Awaiting your approval",
      when: ccmAt ? `Saved ${whenShort(ccmAt)}` : null,
    },
    {
      n: 4,
      title: "Client information (CCM)",
      desc: "The saved, versioned client record the SoA is written from",
      to: `/clients/${clientId}/cases/${caseId}/ccm`,
      state: hasCCM ? "done" : "locked",
      status: hasCCM ? `v${c.ccm_version} saved` : "No approved CCM yet",
      when: ccmAt ? `Saved ${whenShort(ccmAt)}` : null,
    },
    {
      n: 5,
      title: "Write the SoA",
      desc: "Opens the SoA section for this case: pick the chats, set out a strategy flow if you want one, and write it",
      to: `/drafts/new?kind=soa&case=${caseId}`,
      state: !hasCCM ? "locked" : "next",
      status: !hasCCM ? "Needs an approved CCM first"
        : openNeeded > 0 ? `${openNeeded} matter${openNeeded === 1 ? "" : "s"} needed before advice still open` : "Ready to write",
      tone: hasCCM && openNeeded > 0 ? "amber" : null,
    },
    {
      n: 6,
      title: "Or write a Record of Advice",
      desc: "Further advice on an earlier Statement of Advice: add that advice and what the adviser confirmed",
      to: `/drafts/new?kind=roa&case=${caseId}`,
      state: !hasCCM ? "locked" : "next",
      status: !hasCCM ? "Needs an approved CCM first" : "For an existing client",
      tone: null,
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
            {c.year} · {hasCCM ? `CCM v${c.ccm_version}` : "No CCM yet"}
          </p>
        </div>
        <div className="spacer" />
        {hasCCM && (
          <button className="btn btn-primary"
            onClick={() => nav(`/chat?case=${caseId}`)}>
            Open in chat →
          </button>
        )}
        <span className={`badge badge-${c.status === "verified" ? "green" : c.status === "extracted" ? "blue" : "gray"}`}>
          {c.status.replace("_", " ")}
        </span>
      </div>

      <div className="pipe">
        {steps.map((s) => {
          const locked = s.state === "locked";
          return (
            <div key={s.n}
              className={`pipe-step pipe-${s.state}`}
              onClick={() => !locked && nav(s.to)}
              role={locked ? undefined : "button"}
              tabIndex={locked ? -1 : 0}
              onKeyDown={(e) => {
                if (!locked && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); nav(s.to); }
              }}>
              <div className="pipe-marker">
                <span className="pipe-num">{s.state === "done" ? "✓" : s.n}</span>
              </div>
              <div className="pipe-body">
                <div className="pipe-title">{s.title}</div>
                <div className="pipe-desc">{s.desc}</div>
                <div className={`pipe-status${s.tone ? ` tone-${s.tone}` : ""}`}>{s.status}</div>
                {s.when && <div className="pipe-when" title={stamp((s.n === 1 ? lastOf(extRuns) : s.n === 2 ? lastOf(revRuns) : { at: ccmAt })?.at)}>{s.when}</div>}
              </div>
              <div className="pipe-action">
                {locked ? <span className="badge badge-gray">Locked</span>
                  : <span className="badge badge-blue">Open →</span>}
              </div>
            </div>
          );
        })}
      </div>

      <ShareWithAdviser key={`share-${caseId}`} clientId={clientId} caseId={caseId} />

      <RoaCase key={caseId} clientId={clientId} caseId={caseId} info={c} />
    </>
  );
}
