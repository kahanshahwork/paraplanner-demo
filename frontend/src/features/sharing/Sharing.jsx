import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { created, stamp } from "../../lib/datetime";
import { PageHead } from "../../components/ui";
import Advisers from "./Advisers";
import "../cases/share.css";

/** Everything to do with advisers: who they are, and what each case has shared. */
export default function Sharing() {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [find, setFind] = useState("");

  const refresh = useCallback(async () => setData(await api.getSharing()), []);
  const run = async (fn) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  useEffect(() => {
    let running = false;
    api.getSharing().then(setData).catch((e) => setErr(e.message));
    // Once as it opens, then once a minute: each look at the cloud storage costs a little.
    const look = async () => {
      if (running) return;
      running = true;
      try { setData(await api.syncSharing()); } catch { /* tried again in a minute */ }
      running = false;
    };
    look();
    const t = setInterval(look, 60_000);
    return () => clearInterval(t);
  }, []);

  const wanted = find.trim().toLowerCase();
  const cases = (data?.cases || []).filter((c) => !wanted || `${c.client} ${c.title}`.toLowerCase().includes(wanted));

  return (
    <>
      <PageHead title="Sharing" sub="Your advisers, and what each case has sent to them. They only get what you send." />
      {err && <div className="share-err">{err}</div>}
      {data?.problems?.map((p) => <div className="share-err" key={p}>{p}</div>)}
      {data && !data.available && <p className="share-err">The sharing program isn't installed. Put the paraiq-advisor folder next to this one.</p>}
      {data?.available && (
        <>
          <Advisers advisers={data.advisers} storeSet={data.store_set} busy={busy} run={run} refresh={refresh} />
          <section className="card share-card">
            <div className="share-head">
              <h3>Cases</h3>
              <div className="spacer" />
              <input className="input share-find" aria-label="Find a client or case" placeholder="Find a client or case"
                     value={find} onChange={(e) => setFind(e.target.value)} />
            </div>
            {!cases.length && <p className="muted">{data.cases.length ? "Nothing matches." : "No cases yet."}</p>}
            {cases.map((c) => (
              <Link className="share-case" key={c.case_id} to={`/sharing/${c.client_id}/${c.case_id}`}>
                <span className="share-case-name"><b>{c.client}</b><span className="muted">{[c.title, created(c.created_at)].filter(Boolean).join(" · ")}</span></span>
                {c.waiting > 0 && <span className="badge badge-amber">{c.waiting} file{c.waiting > 1 ? "s" : ""} to look at</span>}
                {c.latest && <span className="muted share-case-latest">{c.latest.text} · {stamp(c.latest.at)}</span>}
                <span className={`badge badge-${c.adviser ? "green" : "gray"}`}>{c.adviser ? `Shared with ${c.adviser}` : "Not shared"}</span>
              </Link>
            ))}
          </section>
        </>
      )}
    </>
  );
}
