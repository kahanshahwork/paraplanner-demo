import { useEffect, useRef, useState } from "react";
import SheetTable from "./SheetTable";
import { paramsOfTable, tablesOf, tableAttention } from "./tables";
import { stamp } from "../../lib/datetime";
import "./tables.css";

const CHIPS = 12;

/**
 * The spreadsheets attached to a picture, each shown as it is in Excel. The full
 * workbook is kept beside the parameters the model took from it, so the review
 * and the SoA can read all of it. Read-only: an exact copy cannot be edited.
 * `onRemove` (Verify only) takes a table off the picture.
 */
export default function TablesPanel({ ccm, meta, onRemove, focusId, onOpenParam }) {
  const tables = tablesOf(ccm);
  const att = tableAttention(ccm, meta);
  const [open, setOpen] = useState(() => new Set(tables.length === 1 ? [tables[0].table_id] : []));
  const [allChips, setAllChips] = useState(() => new Set());
  const refs = useRef({});

  useEffect(() => {
    if (!focusId) return;
    setOpen((s) => new Set(s).add(focusId));
    setTimeout(() => refs.current[focusId]?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  }, [focusId]);

  const flip = (set, id) => { const n = new Set(set); n.has(id) ? n.delete(id) : n.add(id); return n; };

  if (!tables.length) {
    return <div className="card"><p className="muted tbl-note" style={{ margin: 0 }}>
      No spreadsheets are attached to this picture. When a workbook is read, the whole of it is kept here.</p></div>;
  }

  return (
    <div>
      <p className="muted tbl-note">
        Each spreadsheet that was read is kept here whole, cell for cell. The values above were taken from them by
        the model; the review and the SoA are given the full table as well, with the list of values taken from it.
        A table is an exact copy, so it is read-only.
      </p>

      {att.omitted.length > 0 && (
        <div className="tbl-warn">
          <strong>Too large to send in full</strong>
          The review and the SoA are not sent: {att.omitted.map((o) => o.name || o.table_id).join(", ")}. Together the
          attached tables are about {meta.budget.total.toLocaleString()} tokens and the limit is {meta.budget.limit.toLocaleString()}.
          {onRemove ? " Remove a table you do not need and save." : " Remove a table at Verify to bring the rest within the limit."}
        </div>
      )}

      {tables.map((t) => {
        const st = meta?.state?.[t.table_id]?.state;
        const params = paramsOfTable(ccm, t);
        const isOpen = open.has(t.table_id);
        const chips = allChips.has(t.table_id) ? params : params.slice(0, CHIPS);
        const omitted = (meta?.budget?.omitted || []).some((o) => o.table_id === t.table_id);
        return (
          <div className="tbl-card" key={t.table_id} ref={(el) => { refs.current[t.table_id] = el; }}>
            <div className="tbl-head">
              <span className="tbl-title">▦ {t.name}</span>
              <span className="muted tbl-when">read {stamp(t.attached_at)}</span>
              {st === "updated" && (
                <span className="tbl-badge warn" title="The workbook in this case has changed since this table was attached">
                  Updated since — read it again to refresh</span>
              )}
              {st === "removed" && (
                <span className="tbl-badge bad" title="The workbook is no longer among the case's documents">
                  No longer in the case</span>
              )}
              {omitted && <span className="tbl-badge warn">Not sent: too large</span>}
              <button className="btn btn-sm tbl-toggle" onClick={() => setOpen((s) => flip(s, t.table_id))}>
                {isOpen ? "Hide table" : "Show table"}
              </button>
              {onRemove && (
                <button className="btn btn-danger btn-sm" onClick={() => {
                  if (confirm(`Remove "${t.name}" from this picture?\n\nThe values already taken from it stay. The review and the SoA will no longer be given the table. Your original file is not touched.`))
                    onRemove(t.table_id);
                }}>Remove</button>
              )}
            </div>

            <div className="tbl-params">
              {params.length ? (
                <>
                  <span className="muted">Values taken from this workbook ({params.length}): </span>
                  {chips.map((p) => (
                    <button key={p.param_id} className="tbl-chip" disabled={!onOpenParam}
                      title={`${p.area}${p.owner ? " · " + p.owner : ""}`}
                      onClick={() => onOpenParam?.(p)}>{p.label}</button>
                  ))}
                  {params.length > CHIPS && !allChips.has(t.table_id) && (
                    <button className="tbl-chip" onClick={() => setAllChips((s) => flip(s, t.table_id))}>
                      +{params.length - CHIPS} more</button>
                  )}
                </>
              ) : (
                <span className="muted">The picture holds no value traced to this workbook; the table is kept so
                  its content is not lost.</span>
              )}
            </div>

            {isOpen && <div className="tbl-body"><SheetTable grid={t.grid} /></div>}
          </div>
        );
      })}
    </div>
  );
}
