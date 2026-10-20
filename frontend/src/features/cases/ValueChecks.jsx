import { useState } from "react";

/* THE "VALUES TO CHECK" LIST AFTER AN EXTRACTION, WITH WHERE EACH CAME FROM.
 *
 * Each entry used to say only "this was read in a way that does not fit" — and
 * nothing about where in the client's papers it was read. So the paraplanner could
 * not check it without hunting. Every entry now names its source: the document,
 * the page and the line quoted from it, read from the provenance the picture
 * already carries. A value the picture records no source for says so, because
 * that is itself worth knowing.
 */
export default function ValueChecks({ checks }) {
  const [all, setAll] = useState(false);
  if (!checks || checks.length === 0) return null;
  const shown = all ? checks : checks.slice(0, 12);
  return (
    <div className="ext-checks">
      <strong>{checks.length} value{checks.length === 1 ? "" : "s"} to check</strong>
      <span className="muted"> — these were read in a way that does not fit the expected format.</span>
      <ul className="vc-list">
        {shown.map((c) => (
          <li key={c.param_id || c.label} className="vc-item">
            <div>
              <b>{c.label || c.param_id}</b>
              {c.area ? <span className="muted"> · {c.area}</span> : null} — {c.detail}
            </div>
            {c.value !== undefined && c.value !== null && (
              <div className="vc-value">Read as: <code>{String(c.value)}</code></div>
            )}
            {Array.isArray(c.sources) && c.sources.length > 0 ? (
              <ul className="vc-sources">
                {c.sources.map((s, i) => (
                  <li key={i}>
                    <span className="vc-doc">{s.document}{s.page ? `, page ${s.page}` : ""}</span>
                    {s.excerpt ? <span className="vc-quote"> — “{s.excerpt}”</span> : null}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="vc-nosource">
                No source recorded for this value — find it in the documents before relying on it.
              </div>
            )}
          </li>
        ))}
      </ul>
      {checks.length > 12 && (
        <button className="mr-toggle" onClick={() => setAll((a) => !a)}>
          {all ? "Show fewer" : `Show all ${checks.length}`}
        </button>
      )}
    </div>
  );
}
