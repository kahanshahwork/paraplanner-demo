import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../../api/client";
import { created } from "../../lib/datetime";
import { PageHead } from "../../components/ui";
import Advisers from "./Advisers";
import CaseSharing from "./CaseSharing";
import Expand, { Pill } from "./Expand";
import "../cases/share.css";

/** Everything to do with advisers. Pick a client, then their case, then what to send. */
export default function Sharing() {
  const { clientId, caseId } = useParams();
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [find, setFind] = useState("");
  const [client, setClient] = useState(clientId || "");

  const refresh = useCallback(async () => setData(await api.getSharing()), []);
  const run = async (fn) => {
    setBusy(true); setErr("");
    try { await fn(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };

  useEffect(() => { api.getSharing().then(setData).catch((e) => setErr(e.message)); }, [caseId]);
  useEffect(() => { if (clientId) setClient(clientId); }, [clientId]);

  const cases = data?.cases || [];
  const clients = [...new Map(cases.map((c) => [c.client_id, c.client])).entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const wanted = find.trim().toLowerCase();
  const shown = clients.filter(([id, name]) => id === client || !wanted || name.toLowerCase().includes(wanted));
  const theirs = cases.filter((c) => c.client_id === client);
  const here = cases.find((c) => c.case_id === caseId);
  const withShare = (id) => cases.some((c) => c.client_id === id && c.adviser);
  const waiting = cases.reduce((n, c) => n + c.waiting, 0);

  return (
    <>
      <PageHead title="Sharing" sub="Your advisers only get what you send." />
      {err && <div className="share-err">{err}</div>}
      {data && !data.available && <p className="share-err">The sharing program isn't installed. Put the paraiq-advisor folder next to this one.</p>}
      {data?.available && (
        <>
          <Expand title="Advisers" count={data.advisers.length} start={!data.advisers.length}>
            <Advisers advisers={data.advisers} storeSet={data.store_set} busy={busy} run={run} refresh={refresh} />
          </Expand>

          <div className="share-step">
            <span className="share-label">Client</span>
            {clients.length > 8 && (
              <input className="input share-find" aria-label="Find a client" placeholder="Find a client"
                     value={find} onChange={(e) => setFind(e.target.value)} />
            )}
            <div className="share-pills">
              {shown.map(([id, name]) => (
                <Pill key={id} on={client === id} onClick={() => { setClient(id); if (clientId && id !== clientId) nav("/sharing"); }}>
                  {name}{withShare(id) ? " •" : ""}
                </Pill>
              ))}
              {!clients.length && <p className="muted">No cases yet.</p>}
            </div>
          </div>

          {theirs.length > 0 && (
            <div className="share-step">
              <span className="share-label">Case</span>
              <div className="share-pills">
                {theirs.map((c) => (
                  <Pill key={c.case_id} on={c.case_id === caseId} sent={Boolean(c.adviser)}
                        title={[created(c.created_at), c.adviser && `Shared with ${c.adviser}`].filter(Boolean).join(" · ")}
                        onClick={() => nav(`/sharing/${c.client_id}/${c.case_id}`)}>
                    {c.title}{c.waiting > 0 ? ` · ${c.waiting} new file${c.waiting > 1 ? "s" : ""}` : ""}
                  </Pill>
                ))}
              </div>
            </div>
          )}
          {!client && waiting > 0 && <p className="muted">{waiting} file{waiting > 1 ? "s" : ""} from advisers to look at.</p>}

          {here && (
            <>
              <h2 className="share-title">{here.client}: {here.title}<span className="muted"> {created(here.created_at)}</span></h2>
              <CaseSharing key={caseId} clientId={clientId} caseId={caseId} />
            </>
          )}
        </>
      )}
    </>
  );
}
