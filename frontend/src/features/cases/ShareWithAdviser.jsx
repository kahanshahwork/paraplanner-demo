import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { stamp } from "../../lib/datetime";
import "./share.css";

/* THE SHARED CASE SPACE. Opening it shares nothing: the adviser sees only what is ticked
 * here. Answers come back onto the case's own query list; files they drop wait below until
 * someone adds them to the documents. */

const EMPTY = { enabled: false, peer: "", queries: [], documents: [], progress: false };

export default function ShareWithAdviser({ clientId, caseId }) {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  const [pick, setPick] = useState(EMPTY);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [toast, setToast] = useState("");
  const [name, setName] = useState("");
  const [store, setStore] = useState("");
  const [code, setCode] = useState("");
  const seen = useRef(null);
  const dirtyRef = useRef(false);
  dirtyRef.current = dirty;

  const take = useCallback((d) => {
    setData(d);
    if (!dirtyRef.current) setPick(d.share);
    // Say what has arrived since this page last looked.
    const latest = d.activity[0];
    if (seen.current !== null && latest && latest.at !== seen.current && / (answered|dropped) /.test(latest.text)) {
      setToast(latest.text);
      if (window.Notification?.permission === "granted") new Notification("ParaIQ", { body: "Something new from your adviser" });
      setTimeout(() => setToast(""), 8000);
    }
    seen.current = latest ? latest.at : "";
  }, []);

  useEffect(() => { api.getShare(clientId, caseId).then(take).catch((e) => setErr(e.message)); }, [clientId, caseId, take]);

  const live = open || data?.share.enabled;
  useEffect(() => {
    if (!live) return undefined;
    let running = false;
    const t = setInterval(async () => {
      if (running) return;
      running = true;
      try { take(await api.syncShare(clientId, caseId)); } catch { /* tried again in a moment */ }
      running = false;
    }, 5000);
    return () => clearInterval(t);
  }, [live, clientId, caseId, take]);

  const run = async (fn) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  if (!data) return err ? <div className="card share-card"><div className="share-err">{err}</div></div> : null;

  const paired = data.advisers.filter((a) => a.status === "paired");
  const who = data.advisers.find((a) => a.id === pick.peer);
  const change = (patch) => { setPick((p) => ({ ...p, ...patch })); setDirty(true); };
  const toggle = (key, id) => change({ [key]: pick[key].includes(id) ? pick[key].filter((x) => x !== id) : [...pick[key], id] });
  const save = (enabled) => run(async () => {
    window.Notification?.requestPermission?.();
    const d = await api.saveShare(clientId, caseId, { ...pick, enabled, peer: pick.peer || paired[0]?.id || "" });
    dirtyRef.current = false; setDirty(false); take(d);
  });
  const refresh = async () => take(await api.getShare(clientId, caseId));

  return (
    <div className="card share-card">
      <div className="share-head">
        <div>
          <h3>Share with adviser</h3>
          <p className="muted">
            {data.share.enabled
              ? `Shared with ${data.advisers.find((a) => a.id === data.share.peer)?.name || "an adviser"}. They see only what is ticked.`
              : "Not shared. Opening it shares nothing until you tick it."}
            {data.waiting_to_send > 0 && " · Waiting to send"}
            {data.share.enabled && data.waiting_to_send === 0 && (data.unconfirmed > 0 ? " · Sent, not yet seen" : " · Up to date")}
          </p>
        </div>
        <div className="spacer" />
        <button className="btn" onClick={() => setOpen((o) => !o)}>{open ? "Close" : "Open"}</button>
      </div>
      {toast && <div className="share-toast">{toast}</div>}
      {err && <div className="share-err">{err}</div>}
      {data.problems?.map((p) => <div className="share-err" key={p}>{p}</div>)}

      {open && !data.available && (
        <p className="share-err">The sharing program isn't installed. Put the paraiq-advisor folder next to this one.</p>
      )}

      {open && data.available && (
        <>
          <section>
            <h4>Adviser</h4>
            {data.advisers.map((a) => (
              <div className="share-row" key={a.id}>
                <label>
                  <input type="radio" name="adviser" disabled={a.status !== "paired"} checked={pick.peer === a.id}
                         onChange={() => change({ peer: a.id })} />
                  <b>{a.name}</b>
                </label>
                {a.status === "invited" && <span className="badge badge-gray">Invite not accepted yet</span>}
                {a.status === "check" && (
                  <>
                    <span>Ask them for their code. It must be</span>
                    <code className="share-code">{a.code}</code>
                    <button className="btn btn-sm btn-primary" disabled={busy}
                            onClick={() => run(async () => { await api.confirmAdviser(a.id); await refresh(); })}>It matches</button>
                  </>
                )}
                {a.status === "paired" && <span className="badge badge-green">Code checked</span>}
                <div className="spacer" />
                <button className="btn btn-sm btn-ghost" disabled={busy}
                        onClick={() => window.confirm(`Remove ${a.name}? They will need a new invite.`) &&
                          run(async () => { await api.removeAdviser(a.id); await refresh(); })}>Remove</button>
              </div>
            ))}
            <div className="share-row">
              <input className="input" placeholder="Adviser's name" value={name} onChange={(e) => setName(e.target.value)} />
              <input className="input" placeholder={data.store_set ? "Storage: same as last time" : "Storage: a folder, or the Azure link"}
                     value={store} onChange={(e) => setStore(e.target.value)} />
              <button className="btn" disabled={busy || !name.trim()}
                      onClick={() => run(async () => {
                        setCode((await api.inviteAdviser({ adviser: name.trim(), store: store.trim() })).invite);
                        setName(""); await refresh();
                      })}>Make invite</button>
            </div>
            {code && (
              <div className="share-invite">
                <p>Send this invite to the adviser. With Azure storage it contains the storage link, so send it only to them.</p>
                <textarea className="input" readOnly rows={3} value={code} onFocus={(e) => e.target.select()} />
                <button className="btn btn-sm" onClick={() => navigator.clipboard.writeText(code)}>Copy invite</button>
              </div>
            )}
          </section>

          {paired.length > 0 && (
            <>
              <section>
                <h4>What they see</h4>
                <label className="share-pick">
                  <input type="checkbox" checked={pick.progress} onChange={() => change({ progress: !pick.progress })} />
                  <span>Case progress</span>
                </label>
              </section>
              <section>
                <h4>Queries ({pick.queries.length} of {data.queries.length} ticked)</h4>
                {!data.queries.length && <p className="muted">No queries on this case yet. Run the initial review first.</p>}
                {data.queries.map((q) => (
                  <label className="share-pick" key={q.id}>
                    <input type="checkbox" checked={pick.queries.includes(q.id)} onChange={() => toggle("queries", q.id)} />
                    <span><b>{q.number}. {q.title}</b><br />{q.ask}
                      {q.answer && <><br /><em className="share-answer">Answer: {q.answer}</em></>}
                    </span>
                  </label>
                ))}
              </section>
              <section>
                <h4>Documents ({pick.documents.length} of {data.documents.length} ticked)</h4>
                {!data.documents.length && <p className="muted">No documents uploaded to this case.</p>}
                {data.documents.map((d) => (
                  <label className="share-pick" key={d.name}>
                    <input type="checkbox" disabled={d.too_large} checked={pick.documents.includes(d.name)}
                           onChange={() => toggle("documents", d.name)} />
                    <span>{d.name}{d.too_large && " (over 100 MB)"}</span>
                  </label>
                ))}
              </section>
              <div className="share-row">
                <button className="btn btn-primary" disabled={busy || (data.share.enabled && !dirty)} onClick={() => save(true)}>
                  {busy ? "Sending…" : data.share.enabled ? "Send changes" : "Share the case"}
                </button>
                {data.share.enabled && (
                  <button className="btn btn-danger" disabled={busy}
                          onClick={() => window.confirm("Stop sharing? Their app removes the case, but what they already saw or saved can't be taken back.") && save(false)}>
                    Stop sharing
                  </button>
                )}
                {dirty && who && <span className="muted">Nothing changes for {who.name} until you press it.</span>}
              </div>
            </>
          )}

          {data.received.length > 0 && (
            <section>
              <h4>Client folder: files from the adviser</h4>
              {data.received.map((f) => (
                <div className="share-row" key={f.id}>
                  <span>{f.name}</span>
                  <span className="muted">{stamp(f.at)}</span>
                  <div className="spacer" />
                  {f.blocked ? <span className="badge badge-amber">A program, not opened</span>
                    : f.added ? <span className="badge badge-green">In documents</span>
                    : <button className="btn btn-sm" disabled={busy}
                              onClick={() => run(async () => { await api.addShared(clientId, caseId, f.id); await refresh(); })}>
                        Add to documents
                      </button>}
                </div>
              ))}
            </section>
          )}
          {data.activity.length > 0 && (
            <section>
              <h4>History</h4>
              {data.activity.slice(0, 8).map((a, i) => (
                <div className="share-row muted" key={i}><span>{stamp(a.at)}</span><span>{a.text}</span></div>
              ))}
            </section>
          )}
        </>
      )}
    </div>
  );
}
