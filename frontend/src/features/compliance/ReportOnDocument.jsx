import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import Annotated from "../annotate/Annotated";
import RichMessage from "../rich/RichMessage";
import { tell } from "../../lib/ask";
import { complianceItems, matterFor } from "./onDocument";
import { steps } from "./compliance";

const NAMES = { must: "Mandatory", figure: "Figures and sums", good: "Good to have", best: "Best practice" };

function Body({ item, inDraft, pick, onPick, onAck, onWithdraw }) {
  const e = item.entry;
  const how = e ? steps(e) : [];
  const chosen = pick !== undefined;
  return (
    <>
      {item.line && <><h4>{item.source === "practice" ? "What it would add" : "What was found"}</h4><p>{item.line}</p></>}
      {item.earlier && <p><strong>Already in the draft's notes:</strong> {item.earlier.title} ({item.earlier.status}).</p>}
      {item.figures?.length > 0 && item.source !== "sum" && (
        <><h4>Figures with no clear source</h4>
          <ul>{item.figures.map((f, i) => <li key={i}>{f.what}: {f.value}{f.needed && `. ${f.needed}`}</li>)}</ul></>
      )}
      {how.length > 0 && <><h4>How to fix it</h4><ol>{how.map((s, i) => <li key={i}>{s.action && <strong>{s.action}: </strong>}{s.what}{s.who && ` (${s.who})`}</li>)}</ol></>}
      {inDraft && item.fixable && !item.done && (
        <>
          <label className="od-pick"><input type="checkbox" checked={chosen} onChange={(ev) => onPick(item.id, ev.target.checked ? "" : undefined)} />Change the draft for this</label>
          {chosen && <textarea rows={2} value={pick} aria-label="Your direction" placeholder="Anything to add or decide (optional)"
                               onChange={(ev) => onPick(item.id, ev.target.value)} />}
        </>
      )}
      {inDraft && !item.fixable && !item.done && <p className="muted">This one needs you: the words of the draft cannot settle it on their own.</p>}
      {e && (
        <div className="an-actions">
          {e.ack ? <button type="button" className="btn btn-sm" onClick={() => onWithdraw(e.ack)}>Withdraw acknowledgement</button>
            : <button type="button" className="btn btn-sm" onClick={() => onAck(e)}>Acknowledge</button>}
        </div>
      )}
    </>
  );
}

/** The advice itself with every comment on it, filtered by the three standards. */
export default function ReportOnDocument({ rec, onAck, onWithdraw }) {
  const nav = useNavigate();
  const [doc, setDoc] = useState(undefined);
  const [draft, setDraft] = useState(null);
  const [picks, setPicks] = useState({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.getComplianceDocument(rec.review_id).then(setDoc).catch(() => setDoc(null)); }, [rec.review_id]);
  useEffect(() => {
    setDraft(null);
    if (rec.draft_id) api.getDraft(rec.draft_id).then(setDraft).catch(() => {});
  }, [rec.draft_id]);

  const base = useMemo(() => complianceItems(rec.result, rec.documents, rec.acknowledgements, rec.review_id, draft?.issues || []),
    [rec, draft]);
  const onPick = (id, value) => setPicks((p) => { const n = { ...p }; if (value === undefined) delete n[id]; else n[id] = value; return n; });
  const items = base.map((i) => ({ ...i, body: <Body item={i} inDraft={!!draft} pick={picks[i.id]} onPick={onPick} onAck={onAck} onWithdraw={onWithdraw} /> }));
  const chosen = base.filter((i) => picks[i.id] !== undefined);

  const change = async () => {
    setBusy(true);
    try {
      await api.reviseDraft(rec.draft_id, chosen.map((i) => matterFor(i, picks[i.id])));
      nav(`/drafts/${rec.draft_id}`);
    } catch (e) { setBusy(false); tell({ title: "That did not work", body: String(e.message || e) }); }
  };

  if (doc === undefined) return <p className="muted">Opening the document…</p>;
  if (!doc?.text) return <p className="muted">The words of this document are not held, so the findings are listed in the other tabs.</p>;
  return (
    <Annotated items={items} names={NAMES} version={rec.review_id}
               extra={chosen.length > 0 && <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={change}>Change the draft ({chosen.length})</button>}>
      {doc.markdown || doc.text.includes("|---") ? <div className="markdown"><RichMessage text={doc.text} /></div> : <div className="od-plain">{doc.text}</div>}
    </Annotated>
  );
}
