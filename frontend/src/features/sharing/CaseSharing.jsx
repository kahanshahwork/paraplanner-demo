import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { created, stamp } from "../../lib/datetime";
import Expand, { Pill } from "./Expand";

/** What one case sends: who to, then each kind of thing in its own fold, then Send. */
const EMPTY = { peer: "", queries: [], documents: [], drafts: [], ccm: false, progress: null };
const KIND = { soa: "Statement of Advice", roa: "Record of Advice" };

/** A set of questions as small pills, or as the full list. */
function Queries({ rows, ticked, sent, toggle, all, asList }) {
  const ids = rows.map((q) => q.id);
  const every = ids.length > 0 && ids.every((id) => ticked.includes(id));
  return (
    <>
      <div className="share-pills">
        <button type="button" className="share-all" onClick={() => all(ids, !every)}>{every ? "Clear all" : "Select all"}</button>
        {!asList && rows.map((q) => (
          <Pill key={q.id} on={ticked.includes(q.id)} sent={sent.includes(q.id)} title={q.ask} onClick={() => toggle(q.id)}>
            <b>{q.number}</b> {q.title}{q.answer ? " ✓" : ""}
          </Pill>
        ))}
      </div>
      {asList && rows.map((q) => (
        <label className="share-pick" key={q.id}>
          <input type="checkbox" checked={ticked.includes(q.id)} onChange={() => toggle(q.id)} />
          <span><b>{q.number}. {q.title}</b>
            {sent.includes(q.id) && <span className="badge badge-blue share-sent">Sent</span>}
            <br />{q.ask}
            {q.answer && <><br /><em className="share-answer">Answer: {q.answer}</em></>}
          </span>
        </label>
      ))}
    </>
  );
}

export default function CaseSharing({ clientId, caseId }) {
  const [data, setData] = useState(null);
  const [pick, setPick] = useState(EMPTY);
  const [asList, setAsList] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [toast, setToast] = useState("");
  const seen = useRef(null);
  const base = `/clients/${clientId}/cases/${caseId}`;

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
    setData(null); setPick(EMPTY); setErr(""); seen.current = null;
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

  if (!data) return err ? <div className="share-err">{err}</div> : <div className="empty">Loading…</div>;

  const paired = data.advisers.filter((a) => a.status === "paired");
  const change = (patch) => setPick((p) => ({ ...p, ...patch }));
  const toggle = (key) => (id) => setPick((p) => ({ ...p, [key]: p[key].includes(id) ? p[key].filter((x) => x !== id) : [...p[key], id] }));
  const many = (key) => (ids, on) => setPick((p) => ({ ...p, [key]: on ? [...new Set([...p[key], ...ids])] : p[key].filter((x) => !ids.includes(x)) }));
  // What was clicked comes first, then who the case is with; only someone still here counts.
  const peer = [pick.peer, data.share.peer, paired[0]?.id].find((id) => paired.some((a) => a.id === id)) || "";
  const nameOf = (id) => data.advisers.find((a) => a.id === id)?.name || "the adviser";
  const moving = data.share.enabled && peer && peer !== data.share.peer;
  const mayMove = () => !moving || window.confirm(
    `This case is with ${nameOf(data.share.peer)}. Take it back from them and share it with ${nameOf(peer)}?`);

  const review = data.queries.filter((q) => q.from.includes("review"));
  const ofDraft = (id) => data.queries.filter((q) => q.from.includes(id));
  const grouped = new Set([...review, ...data.drafts.flatMap((d) => ofDraft(d.draft_id))].map((q) => q.id));
  const others = data.queries.filter((q) => !grouped.has(q.id));
  const files = data.documents.filter((d) => !d.too_large);

  const progressChanged = pick.progress !== null && pick.progress !== data.share.progress;
  const progressOn = progressChanged ? pick.progress : data.share.progress;
  const count = pick.queries.length + pick.documents.length + pick.drafts.length + (pick.ccm ? 1 : 0) + (progressChanged ? 1 : 0);
  const everything = {
    queries: data.queries.map((q) => q.id), documents: files.map((d) => d.name),
    drafts: data.drafts.map((d) => d.draft_id), ccm: data.ccm_version > 0, progress: true,
  };
  const send = () => mayMove() && run(async () => {
    window.Notification?.requestPermission?.();
    take(await api.sendShare(clientId, caseId, { ...pick, peer, progress: progressOn }));
    setPick((p) => ({ ...EMPTY, peer: p.peer }));
  });
  const auto = (on) => {
    if (on && !mayMove()) return;
    if (on && data.ccm_version > 0 &&
        !window.confirm(`The approved CCM (version ${data.ccm_version}) goes to them now, and each new approval after it. Turn this on?`)) return;
    run(async () => take(await api.autoShare(clientId, caseId, { peer, ccm: on })));
  };
  const refresh = async () => take(await api.getShare(clientId, caseId));

  const chosen = (ids) => `${ids.filter((id) => pick.queries.includes(id)).length}/${ids.length}`;
  const queries = (rows) => (
    <Queries rows={rows} ticked={pick.queries} sent={data.share.queries} toggle={toggle("queries")} all={many("queries")} asList={asList} />
  );
  const views = (link, words) => (
    <div className="share-views">
      <div className="share-switch" role="group" aria-label="How to see the questions">
        <button type="button" aria-pressed={!asList} onClick={() => setAsList(false)}>Pills</button>
        <button type="button" aria-pressed={asList} onClick={() => setAsList(true)}>List</button>
      </div>
      {link && <Link to={link}>{words}</Link>}
    </div>
  );

  if (!data.available) return <p className="share-err">The sharing program isn't installed. Put the paraiq-advisor folder next to this one.</p>;

  return (
    <div className="share-flow">
      <p className="muted share-state">
        {data.share.enabled
          ? `Shared with ${nameOf(data.share.peer)}` + (data.waiting_to_send > 0 ? " · waiting to send" : data.unconfirmed > 0 ? " · sent, not yet collected" : " · collected")
          : "Nothing from this case has been sent."} · <Link to={base}>Open the case</Link>
      </p>
      {toast && <div className="share-toast">{toast}</div>}
      {err && <div className="share-err">{err}</div>}
      {data.problems?.map((p) => <div className="share-err" key={p}>{p}</div>)}

      {!paired.length ? <p className="muted">No adviser is ready yet. Add one under Advisers above.</p> : (
        <>
          <div className="share-pills share-to">
            <span className="share-label">To</span>
            {paired.map((a) => <Pill key={a.id} on={peer === a.id} onClick={() => change({ peer: a.id })}>{a.name}</Pill>)}
            <div className="spacer" />
            <button type="button" className="share-all" onClick={() => change(count ? { ...EMPTY, peer: pick.peer } : everything)}>
              {count ? "Clear everything" : "Select everything"}
            </button>
          </div>

          <Expand title="Client information (CCM)" count={data.ccm_version > 0 ? `v${data.ccm_version}` : "none yet"}>
            {data.ccm_version > 0 ? (
              <div className="share-pills">
                <Pill on={pick.ccm} sent={data.share.ccm_sent === data.ccm_version} onClick={() => change({ ccm: !pick.ccm })}>
                  CCM version {data.ccm_version}
                </Pill>
                <Pill on={data.share.auto_ccm} disabled={busy} onClick={() => auto(!data.share.auto_ccm)}>Send each new approval by itself</Pill>
              </div>
            ) : <p className="muted">Approve the client information at Verify first.</p>}
          </Expand>

          <Expand title="Initial review questions" count={review.length ? chosen(review.map((q) => q.id)) : "none"}>
            {!review.length ? <p className="muted">No questions yet. Run the initial review first.</p> : (
              <>
                {views(`${base}/review`, "See them on the client file")}
                {queries(review)}
                {data.ccm_version > 0 && !data.share.ccm_sent && !pick.ccm &&
                  <p className="muted">Tick the CCM too, so they can read these on the client file.</p>}
              </>
            )}
          </Expand>

          {["soa", "roa"].map((kind) => {
            const list = data.drafts.filter((d) => d.kind === kind);
            const qids = list.flatMap((d) => ofDraft(d.draft_id).map((q) => q.id));
            return (
              <Expand key={kind} title={KIND[kind]} count={list.length ? `${list.filter((d) => pick.drafts.includes(d.draft_id)).length + qids.filter((id) => pick.queries.includes(id)).length}/${list.length + qids.length}` : "none"}>
                {!list.length && <p className="muted">No written {KIND[kind]} on this case yet.</p>}
                {list.map((d) => {
                  const rows = ofDraft(d.draft_id);
                  return (
                    <div className="share-draft" key={d.draft_id}>
                      <div className="share-pills">
                        <Pill on={pick.drafts.includes(d.draft_id)} sent={data.share.drafts.includes(d.draft_id)}
                              onClick={() => toggle("drafts")(d.draft_id)}>
                          {KIND[kind]} · {created(d.at).replace("Created ", "")}
                        </Pill>
                        <Link to={`/drafts/${d.draft_id}`}>Read it here</Link>
                      </div>
                      {rows.length > 0 && <>{views("", "")}{queries(rows)}</>}
                    </div>
                  );
                })}
              </Expand>
            );
          })}

          {others.length > 0 && (
            <Expand title="Other questions" count={chosen(others.map((q) => q.id))}>
              {views("", "")}
              {queries(others)}
            </Expand>
          )}

          <Expand title="Documents" count={data.documents.length ? `${pick.documents.length}/${files.length}` : "none"}>
            {!data.documents.length && <p className="muted">No documents uploaded to this case.</p>}
            <div className="share-pills">
              {files.length > 1 && (
                <button type="button" className="share-all" onClick={() => many("documents")(files.map((d) => d.name), pick.documents.length !== files.length)}>
                  {pick.documents.length === files.length ? "Clear all" : "Select all"}
                </button>
              )}
              {data.documents.map((d) => (
                <Pill key={d.name} on={pick.documents.includes(d.name)} sent={data.share.documents.includes(d.name)}
                      disabled={d.too_large} title={d.too_large ? "Over 100 MB" : d.name} onClick={() => toggle("documents")(d.name)}>
                  {d.name}
                </Pill>
              ))}
            </div>
          </Expand>

          <Expand title="Case progress" count={progressOn ? "on" : "off"}>
            <div className="share-pills">
              <Pill on={progressOn} onClick={() => change({ progress: !progressOn })}>Show them where the case is up to</Pill>
            </div>
          </Expand>

          <div className="share-row share-send">
            <button type="button" className="btn btn-primary share-round" disabled={busy || !count} onClick={send}>
              {busy ? "Sending…" : count ? `Send ${count}` : "Send"}
            </button>
            {data.share.enabled && (
              <button type="button" className="btn btn-danger share-round" disabled={busy}
                      onClick={() => window.confirm("Stop sharing? Their app removes the case, but what they already saw or saved can't be taken back.") &&
                        run(async () => take(await api.stopShare(clientId, caseId)))}>
                Stop sharing
              </button>
            )}
          </div>
        </>
      )}

      {data.received.length > 0 && (
        <Expand title="Files from the adviser" count={data.received.length} start>
          {data.received.map((f) => (
            <div className="share-row" key={f.id}>
              <span>{f.name}</span>
              <span className="muted">{stamp(f.at)}</span>
              <div className="spacer" />
              {f.blocked ? <span className="badge badge-amber">A program, not opened</span>
                : f.added ? <span className="badge badge-green">In documents</span>
                : <button type="button" className="btn btn-sm share-round" disabled={busy}
                          onClick={() => run(async () => { await api.addShared(clientId, caseId, f.id); await refresh(); })}>
                    Add to documents
                  </button>}
            </div>
          ))}
        </Expand>
      )}
      {data.activity.length > 0 && (
        <Expand title="History" count={data.activity.length}>
          {data.activity.slice(0, 8).map((a, i) => (
            <div className="share-row muted" key={i}><span>{stamp(a.at)}</span><span>{a.text}</span></div>
          ))}
        </Expand>
      )}
    </div>
  );
}
