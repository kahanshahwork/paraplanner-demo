import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../../api/client";
import Annotated from "../../annotate/Annotated";
import { CopyAll, CopyButton } from "../../fixes/FixBox";
import { requestText, reviewRequest } from "../../fixes/fixes";
import { byOwner, docName, narrativeKind, narrativeText, scopeNames, showValue, sourceText, statusOf, subjectName } from "../record";
import { reviewItems } from "./onFile";
import "./onFile.css";
import "../../fixes/fixes.css";

const NAMES = { must: "Blocking", good: "Check", idea: "Strategy the facts point to" };

function Answer({ item, onPatch }) {
  const raw = item.raw;
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (patch) => {
    setBusy(true);
    try { await onPatch(item.id, patch); setText(""); }
    finally { setBusy(false); }
  };
  return (
    <>
      {raw.resolution && <><h4>Adviser's answer</h4><p>{raw.resolution}</p></>}
      <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} aria-label="Answer"
                placeholder={raw.resolution ? "Replace the answer" : "Type the adviser's answer"} />
      <div className="an-actions">
        <button type="button" className="btn btn-sm btn-primary" disabled={busy || !text.trim()}
                onClick={() => send({ resolution: text.trim(), status: "resolved" })}>Record answer</button>
        {item.source === "finding" && (
          <button type="button" className="btn btn-sm" disabled={busy}
                  onClick={() => send({ status: raw.status === "dismissed" ? "open" : "dismissed" })}>
            {raw.status === "dismissed" ? "Restore" : "Set aside"}
          </button>
        )}
      </div>
    </>
  );
}

/** One press puts the strategy on the case's list to be compared when options are assessed. */
function AddStrategy({ name, caseId }) {
  const [state, setState] = useState("");
  const add = async () => {
    setState("busy");
    try {
      const plan = (await api.draftSetup(caseId)).plan || {};
      const considered = plan.considered || [];
      if (!considered.includes(name)) await api.savePlan(caseId, { ...plan, considered: [...considered, name] });
      setState("added");
    } catch { setState("failed"); }
  };
  if (state === "added") return <p className="fx-done">Added to the strategies to compare.</p>;
  return (
    <>
      <button type="button" className="btn btn-sm btn-primary" disabled={state === "busy"} onClick={add}>Add to strategy options</button>
      {state === "failed" && <p role="alert">That could not be added. Try again.</p>}
    </>
  );
}

/** What to ask for, from whom and why, ready to send. */
function Request({ f }) {
  const r = reviewRequest(f);
  return (
    <div className="fx">
      <dl className="fx-need">
        <dt>Needed</dt><dd>{r.what}</dd>
        {r.from && <><dt>From</dt><dd>{r.from}</dd></>}
        {r.why && <><dt>Why</dt><dd>{r.why}</dd></>}
        {r.form && <><dt>As</dt><dd>{r.form}</dd></>}
      </dl>
      <CopyButton text={requestText(r)} />
    </div>
  );
}

const waiting = (i) => i.source === "finding" && !i.done && i.raw.query;

function body(item, onPatch, caseId) {
  const r = item.raw;
  if (item.source === "candidate") {
    return (
      <>
        <p>An observation from the client's own facts, not a recommendation.</p>
        {r.unheld_items?.length > 0 && <><h4>Not held</h4><ul>{r.unheld_items.map((m, i) => <li key={i}>{m}</li>)}</ul></>}
        <div className="an-actions">
          <AddStrategy name={item.title} caseId={caseId} />
          <Link className="btn btn-sm" to={`/drafts/new?kind=soa&case=${caseId}`}>Compare now</Link>
        </div>
      </>
    );
  }
  return (
    <>
      {r.query && !item.done && <Request f={r} />}
      {(r.missing_items?.length > 0 || r.detail || r.means) && <h4>What is not held</h4>}
      {r.missing_items?.length > 0 && <ul>{r.missing_items.map((m, i) => <li key={i}>{m}</li>)}</ul>}
      {(r.detail || r.means) && <p>{r.detail || r.means}</p>}
      {r.holds?.length > 0 && <><h4>What the file holds</h4><ul>{r.holds.map((h, i) => <li key={i}>{h}</li>)}</ul></>}
      <Answer item={item} onPatch={onPatch} />
    </>
  );
}

/** The client file as tables. Every row that a matter can point at carries its id. */
function ClientFile({ ccm }) {
  const subjects = ccm.subjects || [], narratives = ccm.narratives || [];
  return (
    <div className="cf">
      <h1>Client file</h1>
      {subjects.length > 0 && (
        <section>
          <h2>People</h2>
          <table><thead><tr><th>Name</th><th>Role</th><th>Born</th></tr></thead>
            <tbody>{subjects.map((s) => (
              <tr key={s.subject_id} data-anchor={s.subject_id}><td>{subjectName(s) || "Name not recorded"}</td><td>{s.role || ""}</td><td>{s.date_of_birth || ""}</td></tr>
            ))}</tbody></table>
        </section>
      )}
      {narratives.length > 0 && (
        <section>
          <h2>Goals, reasons and instructions</h2>
          <table><thead><tr><th className="cf-k">Kind</th><th>In the words used</th><th className="cf-w">Who</th></tr></thead>
            <tbody>{narratives.map((n) => (
              <tr key={n.narrative_id} data-anchor={n.narrative_id}>
                <td>{narrativeKind(n)}</td><td>{narrativeText(n)}</td>
                <td>{n.subject_scope ? scopeNames(ccm, n.subject_scope) : ""}</td>
              </tr>
            ))}</tbody></table>
        </section>
      )}
      {(ccm.areas || []).filter((a) => a.parameters?.length).map((a) => (
        <section key={a.area_id}>
          <h2>{a.label || a.area_id}</h2>
          <table><thead><tr><th>Item</th><th className="cf-w">Whose</th><th className="cf-v">Value</th><th className="cf-s">Where it comes from</th></tr></thead>
            <tbody>{byOwner(ccm, a.parameters).flatMap((g) => g.rows.map((p) => {
              const st = statusOf(p), value = showValue(p.value, p.unit);
              return (
                <tr key={p.param_id} data-anchor={p.param_id}>
                  <td>{p.label}</td><td>{g.name}</td>
                  <td>{value || <span className="cf-none">{st.label}</span>}
                    {value && p.status !== "established" && <span className={`badge badge-${st.tone}`}>{st.label}</span>}
                    {p.conflict && <div className="cf-conflict">{(p.conflict.values || []).map((v, i) => (
                      <div key={i}>{showValue(v.value, v.unit || p.unit)} in {docName(ccm, v.doc_id)}</div>))}</div>}
                  </td>
                  <td className="cf-src">{(p.provenance || []).map((s) => sourceText(ccm, s)).join("; ")}</td>
                </tr>
              );
            }))}</tbody></table>
        </section>
      ))}
    </div>
  );
}

export default function ReviewOnFile({ clientId, caseId, review, onPatch, showDismissed }) {
  const [ccm, setCcm] = useState(undefined);
  useEffect(() => {
    setCcm(undefined);
    api.getVerifySource(clientId, caseId, review.ccm_source === "draft" ? "draft" : undefined)
      .then((r) => setCcm(r.ccm)).catch(() => setCcm(null));
  }, [clientId, caseId, review.review_id, review.ccm_source]);
  const items = useMemo(() => reviewItems(review, { showDismissed }).map((i) => ({
    ...i, body: body(i, onPatch, caseId),
    quick: waiting(i) ? <Request f={i.raw} />
      : i.source === "candidate" ? <AddStrategy name={i.title} caseId={caseId} /> : null,
  })), [review, showDismissed, onPatch, caseId]);
  const requests = reviewItems(review).filter(waiting).map((i) => reviewRequest(i.raw));
  if (ccm === undefined) return <p className="muted">Opening the client file…</p>;
  if (!ccm) return <p className="muted">The client file could not be opened. Use the list view.</p>;
  return (
    <Annotated items={items} names={NAMES} version={review.review_id} extra={<CopyAll requests={requests} />}>
      <ClientFile ccm={ccm} />
    </Annotated>
  );
}
