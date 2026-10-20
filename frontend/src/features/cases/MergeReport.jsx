import { useState } from "react";

/* WHAT ADDING DOCUMENTS DID TO THE PICTURE.
 *
 * Shown after an "Add to the existing picture" run, and again at the top of Verify
 * while those changes are being checked. It reports; it changes nothing. The point
 * is that the paraplanner never has to wonder what the new documents touched, or
 * whether anything they had already settled moved.
 */

const TYPE_LABEL = {
  filled_blank: "Now filled",
  now_conflicting: "Now disagree",
  value_changed: "Value changed",
  status_changed: "Standing changed",
  kept_as_you_left_it: "Kept as you left it",
  restored: "Put back",
  id_repeated: "Renamed",
};
// the ones worth a paraplanner's attention come first
const ORDER = ["now_conflicting", "value_changed", "restored", "kept_as_you_left_it",
               "filled_blank", "status_changed", "id_repeated"];

export default function MergeReport({ report, compact = false }) {
  const [open, setOpen] = useState(false);
  if (!report || !report.counts) return null;
  const c = report.counts;
  const pl = (n, one, many) => (n === 1 ? one : many);
  const chips = [
    [c.added_parameters, pl(c.added_parameters, "new value", "new values")],
    [c.filled_blanks, pl(c.filled_blanks, "blank now filled", "blanks now filled")],
    [c.corroborated, "confirmed by a new document"],
    [c.now_conflicting, pl(c.now_conflicting, "now disagrees", "now disagree")],
    [c.changed, "changed without being flagged"],
    [c.kept_as_you_left_it, pl(c.kept_as_you_left_it, "kept as you left it", "kept as you left them")],
    [c.restored, "put back"],
    [c.added_narratives, pl(c.added_narratives, "new goal/reason", "new goals/reasons")],
    [c.added_observations, pl(c.added_observations, "new observation", "new observations")],
  ].filter(([n]) => n > 0);
  const items = [...(report.items || [])].sort(
    (a, b) => ORDER.indexOf(a.type) - ORDER.indexOf(b.type));

  return (
    <div className={"mr" + (compact ? " mr-compact" : "")}>
      <div className="mr-title">
        {report.added_documents?.length
          ? <>Added <strong>{report.added_documents.join(", ")}</strong> to the picture</>
          : "What the new documents changed"}
      </div>
      <div className="mr-chips">
        {chips.length === 0 && <span className="muted">Nothing in the picture changed.</span>}
        {chips.map(([n, label]) => (
          <span key={label} className="mr-chip"><strong>{n}</strong> {label}</span>
        ))}
      </div>
      {(c.restored > 0 || c.kept_as_you_left_it > 0) && (
        <p className="mr-warn">
          {c.restored > 0 && <>{c.restored === 1 ? "1 thing the update left out was" : `${c.restored} things the update left out were`} put back. </>}
          {c.kept_as_you_left_it > 0 && <>{c.kept_as_you_left_it === 1 ? "1 entry of yours was" : `${c.kept_as_you_left_it} entries of yours were`} kept exactly as you left {c.kept_as_you_left_it === 1 ? "it" : "them"}. </>}
          Worth a look below.
        </p>
      )}
      {items.length > 0 && (
        <>
          <button className="mr-toggle" onClick={() => setOpen((o) => !o)}>
            {open ? "Hide the detail" : `Show the detail (${items.length}${report.items_truncated ? "+" : ""})`}
          </button>
          {open && (
            <table className="mr-table">
              <tbody>
                {items.map((it, i) => (
                  <tr key={i}>
                    <td className="mr-type">{TYPE_LABEL[it.type] || it.type}</td>
                    <td>
                      <strong>{it.label || it.param_id}</strong>
                      {it.area ? <span className="muted"> · {it.area}</span> : null}
                      {(it.was || it.now) ? (
                        <div className="muted">{it.was ? `was ${it.was}` : ""}{it.was && it.now ? " → " : ""}{it.now ? `now ${it.now}` : ""}</div>
                      ) : null}
                      <div className="mr-note">{it.note}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}
