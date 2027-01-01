import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../../api/client";
import { stamp } from "../../lib/datetime";
import { PageHead } from "../../components/ui";
import "../cases/share.css";

/** What one case has shared: pick the adviser, tick what goes, press Send. */
const EMPTY = { peer: "", queries: [], documents: [], progress: null };

export default function CaseSharing() {
  const { clientId, caseId } = useParams();
  const [data, setData] = useState(null);
  const [info, setInfo] = useState(null);
  const [pick, setPick] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [toast, setToast] = useState("");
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

  useEffect(() => {
    let running = false;
    setPick(EMPTY); seen.current = null;
    api.getCase(clientId, caseId).then(setInfo).catch(() => {});
    api.getShare(clientId, caseId).then(take).catch((e) => setErr(e.message));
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
  }, [clientId, caseId, take]);

  const run = async (fn) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  const head = (sub) => (
    <>
      <div className="crumb">
        <Link to="/sharing">← Sharing</Link> · <Link to={`/clients/${clientId}/cases/${caseId}`}>Open the case</Link>
      </div>
      <PageHead title={info ? `Share: ${info.name}` : "Share this case"} sub={sub} />
    </>
  );
  if (!data) return <>{head("")}{err ? <div className="share-err">{err}</div> : <div className="empty">Loading…</div>}</>;

  const paired = data.advisers.filter((a) => a.status === "paired");
  const change = (patch) => setPick((p) => ({ ...p, ...patch }));
  const toggle = (key, id) => change({ [key]: pick[key].includes(id) ? pick[key].filter((x) => x !== id) : [...pick[key], id] });
  // What was clicked comes first, then who the case is with; only someone still here counts.
  const peer = [pick.peer, data.share.peer, paired[0]?.id].find((id) => paired.some((a) => a.id === id)) || "";
  const nameOf = (id) => data.advisers.find((a) => a.id === id)?.name || "the adviser";
  const moving = data.share.enabled && peer && peer !== data.share.peer;
  const mayMove = () => !moving || window.confirm(
    `This case is with ${nameOf(data.share.peer)}. Take it back from them and share it with ${nameOf(peer)}?`);
  const picked = pick.queries.length + pick.documents.length;
  const progressChanged = pick.progress !== null && pick.progress !== data.share.progress;
  const progressOn = progressChanged ? pick.progress : data.share.progress;
  const send = () => mayMove() && run(async () => {
    window.Notification?.requestPermission?.();
    take(await api.sendShare(clientId, caseId, { peer, queries: pick.queries, documents: pick.documents, progress: progressOn }));
    setPick((p) => ({ ...EMPTY, peer: p.peer }));
  });
  const auto = (on) => {
    if (on && !mayMove()) return;
    if (on && data.ccm_version > 0 &&
        !window.confirm(`The approved CCM (version ${data.ccm_version}) goes to them now, and each new approval after it. Turn this on?`)) return;
    run(async () => take(await api.autoShare(clientId, caseId, { peer, ccm: on })));
  };
  const refresh = async () => take(await api.getShare(clientId, caseId));

  return (
    <>
      {head(data.share.enabled
        ? `Shared with ${nameOf(data.share.peer)}${data.share.auto_ccm ? " · each approved CCM goes by itself" : ""}` +
          (data.waiting_to_send > 0 ? " · waiting to send" : data.unconfirmed > 0 ? " · sent, not yet collected" : " · collected")
        : "Nothing from this case has been sent.")}
      {toast && <div className="share-toast">{toast}</div>}
      {err && <div className="share-err">{err}</div>}
      {data.problems?.map((p) => <div className="share-err" key={p}>{p}</div>)}
      {!data.available && <p className="share-err">The sharing program isn't installed. Put the paraiq-advisor folder next to this one.</p>}

      {data.available && (
        <div className="card share-card share-flow">
          <section>
            <h4>Adviser</h4>
            {!paired.length && <p className="muted">No adviser is ready yet. <Link to="/sharing">Add one on the Sharing page</Link>.</p>}
            {paired.map((a) => (
              <label className="share-pick" key={a.id}>
                <input type="radio" name="adviser" checked={peer === a.id} onChange={() => change({ peer: a.id })} />
                <span><b>{a.name}</b></span>
              </label>
            ))}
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
        </div>
      )}
    </>
  );
}
