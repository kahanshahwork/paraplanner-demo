import { useState } from "react";
import { createPortal } from "react-dom";
import { Send } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import "./share.css";

/* "Send to adviser" on a queries page: that screen's open questions go to ParaIQ Advisor,
 * all ticked, and anything can be unticked before it goes. */
export default function SendToAdviser({ clientId, caseId, only = "" }) {
  const [data, setData] = useState(null);
  const [ticked, setTicked] = useState([]);
  const [peer, setPeer] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [sent, setSent] = useState("");

  const run = async (fn) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const open = () => run(async () => {
    setSent("");
    const d = await api.getShare(clientId, caseId, only);
    setData(d);
    setTicked(d.queries.map((q) => q.id));
    setPeer(d.share.peer || d.advisers.find((a) => a.status === "paired")?.id || "");
  });
  const send = () => run(async () => {
    await api.sendShare(clientId, caseId, { peer, queries: ticked });
    const who = data.advisers.find((a) => a.id === peer)?.name || "the adviser";
    setSent(`Sent ${ticked.length} to ${who}. Their answers will land on these questions.`);
  });
  const close = () => { setData(null); setErr(""); };
  const paired = data?.advisers.filter((a) => a.status === "paired") || [];

  return (
    <>
      <button type="button" className="btn" onClick={open} disabled={busy}>
        <Send size={16} aria-hidden="true" />Send to adviser
      </button>
      {(data || err) && createPortal(
        <div className="share-over" role="dialog" aria-modal="true" aria-label="Send to adviser">
          <div className="card share-dialog">
            <h3>Send to adviser</h3>
            {err && <div className="share-err">{err}</div>}
            {sent ? <p>{sent}</p> : data && !data.available ? (
              <p>The sharing program isn't installed. Put the paraiq-advisor folder next to this one.</p>
            ) : data && !paired.length ? (
              <p>No adviser is connected yet. <Link to={`/clients/${clientId}/cases/${caseId}`} onClick={close}>Connect one on the case page</Link>.</p>
            ) : data && !data.queries.length ? (
              <p>Nothing is open here, so there is nothing to ask.</p>
            ) : data && (
              <>
                {paired.length > 1 && (
                  <select className="input" value={peer} onChange={(e) => setPeer(e.target.value)}>
                    {paired.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                  </select>
                )}
                {data.queries.map((q) => (
                  <label className="share-pick" key={q.id}>
                    <input type="checkbox" checked={ticked.includes(q.id)}
                           onChange={() => setTicked((t) => (t.includes(q.id) ? t.filter((x) => x !== q.id) : [...t, q.id]))} />
                    <span><b>{q.number}. {q.title}</b>
                      {data.share.queries.includes(q.id) && <span className="badge badge-blue share-sent">Sent before</span>}
                      <br />{q.ask}</span>
                  </label>
                ))}
              </>
            )}
            <div className="share-row">
              {!sent && data?.available && paired.length > 0 && data.queries.length > 0 && (
                <button type="button" className="btn btn-primary" disabled={busy || !ticked.length} onClick={send}>
                  {busy ? "Sending…" : `Send ${ticked.length}`}
                </button>
              )}
              <button type="button" className="btn btn-ghost" onClick={close}>{sent ? "Done" : "Cancel"}</button>
            </div>
          </div>
        </div>, document.body)}
    </>
  );
}
