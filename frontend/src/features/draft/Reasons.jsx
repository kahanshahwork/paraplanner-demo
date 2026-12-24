import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import AskOrin, { OrinButton } from "../../components/AskOrin";
import OrinWork from "../../components/OrinWork";

const STATE = { given: "Given by the adviser", documents: "From the documents",
  proposed: "Proposed, for you to confirm", unknown: "Only the adviser knows" };

/** Optional. Finds directions with no reason and offers one. Only a reason you accept, or one
    already given, goes into the draft. */
export default function Reasons({ caseId, kind }) {
  const [rec, setRec] = useState(null);
  const [text, setText] = useState({});
  const [error, setError] = useState("");
  const timer = useRef();

  useEffect(() => {
    let current = true;
    const load = () => api.getReasons(caseId).then((r) => {
      if (!current) return;
      setRec(r);
      if (r.state === "running") timer.current = setTimeout(load, 2000);
    }).catch((e) => setError(String(e.message || e)));
    load();
    return () => { current = false; clearTimeout(timer.current); };
  }, [caseId, rec?.state === "running"]);   // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (fn) => {
    setError("");
    try { await fn(); } catch (e) { setError(String(e.message || e)); }
  };
  const run = () => act(async () => { await api.runReasons(caseId, { kind }); setRec((r) => ({ ...r, state: "running" })); });
  const accept = (d, words) => act(async () => setRec(await api.acceptReason(caseId, d.id, words)));
  const words = (d) => text[d.id] ?? (d.accepted || d.reason);
  // Leaving or reducing a product is accepted one at a time.
  const together = (rec?.directions || []).filter((d) => d.state === "proposed" && !d.accepted && !d.switch);

  return (
    <div className="dr-reasons">
      <h3>Reasons <span className="dr-optional">optional</span></h3>
      <p className="dr-dim">For directions given with no reason. Nothing changes unless you accept.</p>
      <AskOrin>
        <OrinButton small disabled={rec?.state === "running"} onClick={run}>Ask Orin to check reasons</OrinButton>
        {rec?.state === "running" && <OrinWork small label="Orin is checking the reasons" />}
      </AskOrin>
      {rec?.error && <p className="dr-error" role="alert">{rec.error}</p>}
      {error && <p className="dr-error" role="alert">{error}</p>}
      <ul>
        {(rec?.directions || []).map((d) => (
          <li key={d.id}>
            <p><strong>{d.direction}</strong> <em className="dr-pill">{d.accepted ? "Accepted" : STATE[d.state]}</em></p>
            {(d.state === "given" || d.state === "documents") && !d.accepted ? <p className="dr-dim">{d.reason}</p> : (
              <>
                {d.ask && !d.accepted && <p className="dr-dim">{d.ask}</p>}
                <textarea rows={2} maxLength={2000} value={words(d)} aria-label={`Reason for ${d.direction}`}
                          onChange={(e) => setText({ ...text, [d.id]: e.target.value })} />
                <div className="dr-actions">
                  <button type="button" className="btn btn-sm" disabled={!words(d).trim() || words(d) === d.accepted}
                          onClick={() => accept(d, words(d))}>Accept</button>
                  {d.accepted && <button type="button" className="btn btn-sm" onClick={() => accept(d, "")}>Take back</button>}
                </div>
              </>
            )}
          </li>
        ))}
      </ul>
      {together.length > 1 && <button type="button" className="btn btn-sm" onClick={() => together.reduce((p, d) => p.then(() => accept(d, words(d))), Promise.resolve())}>
        Accept all {together.length} proposed (switches are accepted one by one)</button>}
    </div>
  );
}
