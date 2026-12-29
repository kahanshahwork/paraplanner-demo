import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../../api/client";
import Annotated from "../../annotate/Annotated";
import Points from "../../annotate/Points";
import { fresh, points } from "../../annotate/words";
import { ask } from "../../../lib/ask";
import { CopyAll } from "../../fixes/FixBox";
import { WHO_DEFAULT } from "../../annotate/queries";
import { asksOf, confirmAsks, headline } from "../../annotate/asks";
import Asks, { FullDetail } from "../../fixes/Asks";
import { requestText, reviewRequest } from "../../fixes/fixes";
import { byOwner, docName, narrativeKind, narrativeText, scopeNames, showValue, sourceText, statusOf, subjectName } from "../record";
import { reviewItems } from "./onFile";
import "./onFile.css";
import "../../fixes/fixes.css";
import { matterGroups, isGroup } from "../matters";
import "../matters.css";

const NAMES = { must: "Blocking", good: "Check", idea: "Strategy the facts point to" };

function Answer({ item, onPatch, typing = true }) {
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
      {typing && raw.resolution && <><h4>Adviser's answer</h4><p>{raw.resolution}</p></>}
      {typing && <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} aria-label="Answer"
                           placeholder={raw.resolution ? "Replace the answer" : "Type the adviser's answer"} />}
      <div className="an-actions">
        {typing && <button type="button" className="btn btn-sm btn-primary" disabled={busy || !text.trim()}
                           onClick={() => send({ resolution: text.trim(), status: "resolved" })}>Record answer</button>}
        {item.source === "finding" && (
          <button type="button" className="btn btn-sm" disabled={busy}
                  onClick={async () => {
                    if (raw.status === "dismissed") return send({ status: "open" });
                    const reason = await ask({ title: "Set this query aside?", action: "Set aside", field: { label: "Why is it set aside?" },
                      body: "It stays in the Set aside list on this case. Later runs are told not to raise it unless the facts change." });
                    if (reason) await send({ status: "dismissed", reason: String(reason).trim() });
                  }}>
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
        <dt>What we need</dt><dd><Points text={r.what} /></dd>
        {r.from && <><dt>Who from</dt><dd>{r.from}</dd></>}
        {r.why && <><dt>Why it matters</dt><dd><Points text={r.why} /></dd></>}
        {r.form && <><dt>Send as</dt><dd>{r.form}</dd></>}
      </dl>
    </div>
  );
}

/** What a matter of the review asks. */
const askedBy = (item) => (item.source === "finding" ? asksOf(item.raw) : item.source === "confirmation" ? confirmAsks(item.raw) : []);

const waiting = (i) => i.source === "finding" && !i.done && i.raw.query;

function body(item, onPatch, caseId) {
  const r = item.raw;
  if (item.source === "candidate") {
    return (
      <>
        <p>An observation from the client's own facts, not a recommendation.</p>
        {r.unheld_items?.length > 0 && <><h4>Not held</h4><Points list={r.unheld_items} /></>}
        <div className="an-actions">
          <AddStrategy name={item.title} caseId={caseId} />
          <Link className="btn btn-sm" to={`/drafts/new?kind=soa&case=${caseId}`}>Compare now</Link>
        </div>
      </>
    );
  }
  const seen = new Set();
  const say = (list) => fresh((list || []).flatMap(points), seen);
  const found = say([...(r.missing_items || []), r.detail || r.means]), holds = say(r.holds);
  const asks = askedBy(item);
  if (asks.length) {
    const dismissed = r.status === "dismissed";
    return (
      <>
        {dismissed && r.set_aside_reason && <><h4>Set aside because</h4><p>{r.set_aside_reason}</p></>}
        <Asks asks={asks} titled={item.source === "confirmation" ? asks[0].ask : ""} saved={r.resolution} parts={r.parts} onSave={dismissed ? null : (parts) => onPatch(item.id, { parts })} />
        <FullDetail>
          {found.length > 0 && <><h4>What we found</h4><Points list={found} /></>}
          {holds.length > 0 && <><h4>What the file holds</h4><Points list={holds} /></>}
          {r.why && <><h4>Why it matters</h4><Points text={r.why} /></>}
          {r.from && <><h4>Held by</h4><p>{r.from}</p></>}
          {r.form && <><h4>Send as</h4><p>{r.form}</p></>}
        </FullDetail>
        {item.source === "finding" && <Answer item={item} onPatch={onPatch} typing={false} />}
      </>
    );
  }
  return (
    <>
      {found.length > 0 && <><h4>What we found</h4><Points list={found} /></>}
      {holds.length > 0 && <><h4>What the file holds</h4><Points list={holds} /></>}
      {r.status === "dismissed" && r.set_aside_reason && <><h4>Set aside because</h4><p>{r.set_aside_reason}</p></>}
      {r.query && !item.done && <Request f={r} />}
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
            {matterGroups(narratives, ccm.matters).map((g) => (
              <tbody key={g.id}>
                {isGroup(g) && (
                  <tr className="cf-matter"><th colSpan={3}>{g.title || "Same matter"}
                    {g.differs && <div className="cf-conflict">{g.differs}</div>}</th></tr>
                )}
                {g.items.map((n) => (
                  <tr key={n.narrative_id} data-anchor={n.narrative_id}>
                    <td>{narrativeKind(n)}</td><td>{narrativeText(n)}</td>
                    <td>{n.subject_scope ? scopeNames(ccm, n.subject_scope) : ""}</td>
                  </tr>
                ))}
              </tbody>
            ))}</table>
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

export default function ReviewOnFile({ clientId, caseId, review, onPatch }) {
  const [ccm, setCcm] = useState(undefined);
  const [aside, setAsideRows] = useState([]);
  useEffect(() => {
    api.getReview(clientId, caseId).then((r) => setAsideRows(r.set_aside || [])).catch(() => {});
  }, [clientId, caseId, review]);
  useEffect(() => {
    setCcm(undefined);
    api.getVerifySource(clientId, caseId, review.ccm_source === "draft" ? "draft" : undefined)
      .then((r) => setCcm(r.ccm)).catch(() => setCcm(null));
  }, [clientId, caseId, review.review_id, review.ccm_source]);
  const items = useMemo(() => reviewItems(review, { showDismissed: true }).map((i) => ({
    ...i, body: body(i, onPatch, caseId), who: WHO_DEFAULT, question: headline(askedBy(i)),
    aside: i.raw.status === "dismissed", about: [...(i.raw.missing_items || []), ...(i.raw.holds || []), i.raw.why].filter(Boolean).join(" "),
    ask: waiting(i) ? requestText(reviewRequest(i.raw)) : "",
  })), [review, ccm, onPatch, caseId]);
  const requests = reviewItems(review).filter(waiting).map((i) => reviewRequest(i.raw));
  if (ccm === undefined) return <p className="muted">Opening the client file…</p>;
  if (!ccm) return <p className="muted">The client file could not be opened. Use the list view.</p>;
  return (
    <Annotated items={items} names={NAMES} version={review.review_id} aside={aside}
              onRaise={(title, id) => (id ? onPatch(id, { status: "open" })
                : api.restoreSetAside(caseId, title).then((r) => setAsideRows(r.set_aside)))} extra={<CopyAll requests={requests} />}>
      <ClientFile ccm={ccm} />
    </Annotated>
  );
}
