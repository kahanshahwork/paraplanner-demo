import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import AskOrin, { OrinButton } from "../../components/AskOrin";
import OrinWork from "../../components/OrinWork";
import Annotated from "../annotate/Annotated";
import RichMessage from "../rich/RichMessage";
import Confirm from "./Confirm";
import Points from "../annotate/Points";
import FixBox, { CopyAll, Wording } from "../fixes/FixBox";
import Asks, { FullDetail } from "../fixes/Asks";
import SuggestionChoice from "./Suggestion";
import { asksOf, headline } from "../annotate/asks";
import { decisionRequest, openRequests, readyForAll, requestText, waitingInputs } from "../fixes/fixes";
import { WHO_DEFAULT } from "../annotate/queries";
import { complianceItems, matterFor } from "./onDocument";
import { steps } from "./compliance";

const NAMES = { must: "Mandatory", figure: "Figures to check", good: "Good to have", best: "Best practice" };
const SUGGESTED = ["good", "best"];

function Body({ item, fixBox, asking, onAck, onWithdraw, prepared }) {
  const e = item.entry;
  const how = e ? steps(e) : [];
  const detail = (
    <>
      {e?.source_reference && <><h4>What the rule asks</h4><p>{e.title}. {e.source_reference}</p></>}
      {item.line && <><h4>{item.source === "practice" ? "What it would add" : "What we found"}</h4><Points text={item.line} /></>}
      <Confirm items={e?.confirm} />
      {item.put && <p className="muted">{item.put}</p>}
      {item.earlier && <p><strong>Already in the draft's notes:</strong> {item.earlier.title} ({item.earlier.status}).</p>}
      {item.figures?.length > 0 && item.source !== "sum" && (
        <><h4>Figures with no clear source</h4>
          <ul>{item.figures.map((f, i) => <li key={i}>{f.what}: {f.value}{f.needed && `. ${f.needed}`}</li>)}</ul></>
      )}
      {(asking || !prepared) && how.length > 0 && <><h4>What we need</h4><ol>{how.map((s, i) => <li key={i}>{s.action && <strong>{s.action}: </strong>}{s.what}{s.who && ` (${s.who})`}</li>)}</ol></>}
    </>
  );
  return (
    <>
      {/* A question leads and the detail waits below. A suggestion is shown in full. */}
      {asking ? <>{fixBox}<FullDetail>{detail}</FullDetail></> : <>{detail}{fixBox}</>}
      {e && (
        <div className="an-actions">
          {e.ack ? <button type="button" className="btn btn-sm" onClick={() => onWithdraw(e.ack)}>Withdraw acknowledgement</button>
            : <button type="button" className="btn btn-sm" onClick={() => onAck(e)}>Not needed</button>}
        </div>
      )}
    </>
  );
}

/** The advice itself with every comment on it, filtered by the three standards. Where the
    advice is a draft made here, each comment carries its ready wording or its request. */
export default function ReportOnDocument({ rec, onAck, onWithdraw, onChoose, onAnswered }) {
  const [doc, setDoc] = useState(undefined);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const draftId = rec.draft_id;
  useEffect(() => { api.getComplianceDocument(rec.review_id).then(setDoc).catch(() => setDoc(null)); }, [rec.review_id]);
  const load = useCallback(() => (draftId ? api.getDraft(draftId).then(setDraft).catch(() => {}) : null), [draftId]);
  useEffect(() => { setDraft(null); load(); }, [load]);
  const moving = Boolean(draft?.progress);
  useEffect(() => { if (!moving) return undefined; const t = setInterval(load, 1500); return () => clearInterval(t); }, [moving, load]);

  const base = useMemo(() => complianceItems(rec.result, rec.documents, rec.acknowledgements, rec.review_id, draft?.issues || []),
    [rec, draft]);
  // The draft keeps what was prepared under the review's own mark, so two reviews never share one.
  const keyOf = useCallback((id) => `c${rec.review_id.slice(-6)}-${id}`.slice(0, 40), [rec.review_id]);
  const matter = useCallback((item, answer = "") => ({ ...matterFor(item, answer), id: keyOf(item.id), group: NAMES[item.level] || "" }), [keyOf]);

  // Run only on a press. The adviser's inputs are saved as they are typed, with no run.
  const prepare = useCallback(async (matters, apply = false) => {
    setError("");
    try { await api.prepareDraftFixes(draftId, matters, apply); }
    catch (e) { setError(String(e.message || e)); }
    await load();
  }, [draftId, load]);
  const save = async (key, answer, parts) => {
    try { await api.patchDraftIssue(draftId, key, { answer, ...(parts ? { parts } : {}) }); await load(); }
    catch (e) { setError(String(e.message || e)); }
  };
  const answers = draft?.inputs || {};
  // A review of an uploaded document has no draft, so its answers are kept with the report.
  const answer = async (key, parts) => {
    try { await api.answerCompliance(rec.review_id, key, parts); await onAnswered(); }
    catch (e) { setError(String(e.message || e)); }
  };

  const apply = async (ids) => {
    setBusy(true); setError("");
    try { setDraft(await api.applyDraftFixes(draftId, ids)); await load(); }
    catch (e) { setError(String(e.message || e)); }
    setBusy(false);
  };

  const fixes = draft?.fixes || {};
  const preparing = (draft?.progress && draft.preparing) || [];
  const chosen = rec.suggestions || {};
  // The choice is kept with the review. Where the advice is a draft made here, it also
  // goes to the draft: ready wording is put in, anything else waits as an input.
  const choose = async (item, choice, text) => {
    const key = keyOf(item.id);
    if (await onChoose(item.title, choice, text) === false) return false;
    if (!draft) return true;
    if (choice === "accepted" && fixes[key]?.state === "ready") await apply([key]);
    else await save(key, choice === "accepted" ? "Accepted" : choice === "changed" ? text : "");
    return true;
  };
  const items = base.map((i) => {
    const key = keyOf(i.id), fix = fixes[key];
    const suggestion = SUGGESTED.includes(i.level);
    const held = suggestion ? chosen[i.title] : null;
    const applied = fix?.state === "applied";
    const waits = !fix || fix.state === "need" || fix.state === "decide";
    const asks = suggestion || i.done || !waits ? [] : (asksOf(fix).length ? asksOf(fix) : i.asks || []);
    const box = (full) => {
      if (suggestion) {
        return (
          <>
            {fix?.state === "ready" && !held && <div className="fx"><Wording changes={fix.changes} full={full} /></div>}
            {applied ? <p className="fx-done">Applied to the document</p>
              : <SuggestionChoice held={held} busy={busy || moving} onChoose={(c, t) => choose(i, c, t)} />}
          </>
        );
      }
      if (i.done) return null;
      if (!draft) return asks.length ? <Asks asks={asks} saved={rec.answers?.[i.id]?.text || ""} parts={rec.answers?.[i.id]?.parts}
                                        onSave={(parts) => answer(i.id, parts)} /> : null;
      return <FixBox fix={fix} asks={asks} preparing={preparing.includes(key)} busy={busy || moving} full={full}
                     answer={answers[key] || ""} onApply={() => apply([key])} onAnswer={(a) => save(key, a)} onPrepare={() => prepare([matter(i)])}
                     parts={draft.input_parts?.[key]} onParts={(parts, words) => save(key, words, parts)} />;
    };
    const first = i.entry ? steps(i.entry)[0] : null;
    const asked = asks.length ? requestText({ asks, why: fix?.why || i.entry?.finding, from: fix?.from || first?.who })
      : fix?.state === "need" ? requestText(fix) : fix?.state === "decide" ? requestText(decisionRequest(fix)) : "";
    return { ...i, number: rec.numbers?.[i.id], done: i.done || applied || held?.choice === "rejected",
             tag: applied ? "Applied" : held ? { accepted: "Accepted", changed: "Changed", rejected: "Rejected" }[held.choice] : i.tag,
             answered: !!held || !!answers[key], who: WHO_DEFAULT, question: headline(asks),
             ask: asked || [i.title, i.line, i.how].filter(Boolean).join("\n"), noCopy: (!asks.length && !!asked) || fix?.state === "ready",
             about: i.how || "", body: <Body item={i} fixBox={box(true)} asking={asks.length > 0} prepared={!!fix} onAck={onAck} onWithdraw={onWithdraw} /> };
  });
  const matters = items.map((i) => ({ id: keyOf(i.id), suggestion: SUGGESTED.includes(i.level), done: i.done && fixes[keyOf(i.id)]?.state !== "applied" }));
  const ready = readyForAll(matters, fixes);
  const requests = openRequests(matters, fixes);
  const inputs = waitingInputs(matters, fixes, answers);
  const asMatters = (keys) => base.filter((i) => keys.includes(keyOf(i.id))).map((i) => matter(i, answers[keyOf(i.id)]));
  const applied = matters.filter((m) => fixes[m.id]?.state === "applied").length;

  if (doc === undefined) return <p className="muted">Opening the document…</p>;
  if (!doc?.text) return <p className="muted">The words of this document are not held, so the findings are listed in the other tabs.</p>;
  return (
    <>
      {error && <p className="muted" role="alert">{error}</p>}
      {draft?.prepare_error && <p className="muted" role="alert">{draft.prepare_error}</p>}
      {moving && <AskOrin><OrinWork label="Orin is updating the draft" /></AskOrin>}
      {applied > 0 && <p className="muted">{applied} applied to the draft. This page shows the words as they were checked. <Link to={`/drafts/${draftId}`}>Open the draft</Link> to check compliance again.</p>}
      <Annotated items={items} names={NAMES} version={rec.review_id} noun="findings"
                 actions={!moving && inputs.length > 0 && (
                   <AskOrin>
                     <OrinButton disabled={busy} onClick={() => prepare(asMatters(inputs), true)}>Ask Orin to add my {inputs.length === 1 ? "answer" : `${inputs.length} answers`} to the draft</OrinButton>
                   </AskOrin>
                 )}
                 extra={(ready.length > 0 || requests.length > 0) && (
        <>
          <CopyAll requests={requests} />
          {ready.length > 0 && <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => apply(ready)}>Apply all {ready.length}</button>}
        </>
      )}>
        {doc.markdown || doc.text.includes("|---") ? <div className="markdown"><RichMessage text={doc.text} /></div> : <div className="od-plain">{doc.text}</div>}
      </Annotated>
    </>
  );
}
