import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { stamp } from "../../lib/datetime";
import "./share.css";

/* SENDING TO AN ADVISER. Nothing goes until Send is pressed (here, or "Send to adviser" on a
 * queries page). The one automatic send is each approved CCM, and its switch starts off.
 * Answers come back onto the case's own query list; files they drop wait below until someone
 * adds them to the documents. */

const EMPTY = { peer: "", queries: [], documents: [], progress: null };

const NO_CLOUD = { endpoint: "", bucket: "", key_id: "", secret: "" };
const CLOUD_BOXES = [["endpoint", "Endpoint (…r2.cloudflarestorage.com)"], ["bucket", "Bucket name"],
  ["key_id", "Access Key ID"], ["secret", "Secret Access Key"]];

export default function ShareWithAdviser({ clientId, caseId }) {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  const [pick, setPick] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [toast, setToast] = useState("");
  const [name, setName] = useState("");
  const [store, setStore] = useState("");
  const [where, setWhere] = useState("r2");
  const [cloud, setCloud] = useState(NO_CLOUD);
  const [code, setCode] = useState("");
  const seen = useRef(null);

  const take = useCallback((d) => {
    setData(d);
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
    // Once as it opens, then once a minute: each look at the cloud storage costs a little.
    const look = async () => {
      if (running) return;
      running = true;
      try { take(await api.syncShare(clientId, caseId)); } catch { /* tried again in a minute */ }
      running = false;
    };
    look();
    const t = setInterval(look, 60_000);
    return () => clearInterval(t);
  }, [live, clientId, caseId, take]);

  const run = async (fn) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  if (!data) return err ? <div className="card share-card"><div className="share-err">{err}</div></div> : null;

  const paired = data.advisers.filter((a) => a.status === "paired");
  const change = (patch) => setPick((p) => ({ ...p, ...patch }));
  const toggle = (key, id) => change({ [key]: pick[key].includes(id) ? pick[key].filter((x) => x !== id) : [...pick[key], id] });
  const peer = data.share.peer || pick.peer || paired[0]?.id || "";
  const picked = pick.queries.length + pick.documents.length;
  const progressChanged = pick.progress !== null && pick.progress !== data.share.progress;
  const progressOn = progressChanged ? pick.progress : data.share.progress;
  const send = () => run(async () => {
    window.Notification?.requestPermission?.();
    take(await api.sendShare(clientId, caseId, { peer, queries: pick.queries, documents: pick.documents, progress: progressOn }));
    setPick((p) => ({ ...EMPTY, peer: p.peer }));
  });
  const auto = (on) => {
    if (on && data.ccm_version > 0 &&
        !window.confirm(`The approved CCM (version ${data.ccm_version}) goes to them now, and each new approval after it. Turn this on?`)) return;
    run(async () => take(await api.autoShare(clientId, caseId, { peer, ccm: on })));
  };
  const refresh = async () => take(await api.getShare(clientId, caseId));

  return (
    <div className="card share-card">
      <div className="share-head">
        <div>
          <h3>Send to adviser</h3>
          <p className="muted">
            {data.share.enabled
              ? `Connected to ${data.advisers.find((a) => a.id === data.share.peer)?.name || "an adviser"}. They get only what is sent.`
              : "Nothing from this case has been sent."}
            {data.share.auto_ccm && " · Each approved CCM goes by itself"}
            {data.waiting_to_send > 0 && " · Waiting to send"}
            {data.share.enabled && data.waiting_to_send === 0 && (data.unconfirmed > 0 ? " · Sent, not yet collected" : " · Collected")}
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
                  <input type="radio" name="adviser" disabled={a.status !== "paired"} checked={peer === a.id}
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
              <select className="input" value={where} onChange={(e) => setWhere(e.target.value)}>
                <option value="r2">Through Cloudflare R2</option>
                <option value="folder">Through a folder on this PC (testing)</option>
              </select>
              {where === "folder" && (
                <input className="input" placeholder={data.store_set ? "Folder: same as last time" : "Folder"}
                       value={store} onChange={(e) => setStore(e.target.value)} />
              )}
              {where === "r2" && CLOUD_BOXES.map(([key, label]) => (
                <input key={key} className="input" placeholder={label} aria-label={label} autoComplete="new-password"
                       type={key === "secret" ? "password" : "text"} value={cloud[key]}
                       onChange={(e) => setCloud({ ...cloud, [key]: e.target.value })} />
              ))}
              <button className="btn" disabled={busy || !name.trim() || (where === "r2" && Object.values(cloud).some((v) => !v.trim()))}
                      onClick={() => run(async () => {
                        const place = where === "r2" ? cloud : { store: store.trim() };
                        setCode((await api.inviteAdviser({ adviser: name.trim(), ...place })).invite);
                        setName(""); setCloud(NO_CLOUD); await refresh();
                      })}>Make invite</button>
            </div>
            {code && (
              <div className="share-invite">
                <p>Send this invite to the adviser. With Cloudflare it contains the access key, so send it only to them. Give each adviser their own bucket and key, and delete the key in Cloudflare if you remove them.</p>
                <textarea className="input" readOnly rows={3} value={code} onFocus={(e) => e.target.select()} />
                <button className="btn btn-sm" onClick={() => navigator.clipboard.writeText(code)}>Copy invite</button>
              </div>
            )}
          </section>

          {paired.length > 0 && (
            <>
              <section>
                <h4>Sends by itself</h4>
                <label className="share-pick">
                  <input type="checkbox" disabled={busy} checked={data.share.auto_ccm} onChange={() => auto(!data.share.auto_ccm)} />
                  <span>Each approved CCM<br />
                    <span className="muted">A newer one replaces the older one they see.
                      {data.share.ccm_sent > 0 && ` Last sent: version ${data.share.ccm_sent}.`}</span></span>
                </label>
              </section>
              <section>
                <h4>Queries</h4>
                {!data.queries.length && <p className="muted">No queries on this case yet. Run the initial review first.</p>}
                {data.queries.map((q) => (
                  <label className="share-pick" key={q.id}>
                    <input type="checkbox" checked={pick.queries.includes(q.id)} onChange={() => toggle("queries", q.id)} />
                    <span><b>{q.number}. {q.title}</b>
                      {data.share.queries.includes(q.id) && <span className="badge badge-blue share-sent">Sent</span>}
                      <br />{q.ask}
                      {q.answer && <><br /><em className="share-answer">Answer: {q.answer}</em></>}
                    </span>
                  </label>
                ))}
              </section>
              <section>
                <h4>Documents</h4>
                {!data.documents.length && <p className="muted">No documents uploaded to this case.</p>}
                {data.documents.map((d) => (
                  <label className="share-pick" key={d.name}>
                    <input type="checkbox" disabled={d.too_large} checked={pick.documents.includes(d.name)}
                           onChange={() => toggle("documents", d.name)} />
                    <span>{d.name}{d.too_large && " (over 100 MB)"}
                      {data.share.documents.includes(d.name) && <span className="badge badge-blue share-sent">Sent</span>}</span>
                  </label>
                ))}
                <label className="share-pick">
                  <input type="checkbox" checked={progressOn} onChange={() => change({ progress: !progressOn })} />
                  <span>Include case progress</span>
                </label>
              </section>
              <div className="share-row">
                <button className="btn btn-primary" disabled={busy || (!picked && !progressChanged)} onClick={send}>
                  {busy ? "Sending…" : "Send ticked"}
                </button>
                {data.share.enabled && (
                  <button className="btn btn-danger" disabled={busy}
                          onClick={() => window.confirm("Stop sharing? Their app removes the case, but what they already saw or saved can't be taken back.") &&
                            run(async () => take(await api.stopShare(clientId, caseId)))}>
                    Stop sharing
                  </button>
                )}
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
