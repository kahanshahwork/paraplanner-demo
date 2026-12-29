import { useMemo, useState } from "react";
import "./tables.css";

// "A1:H1" -> {r1, c1, r2, c2} (Excel's own 1-based rows and columns)
function parseRange(ref) {
  const m = /^([A-Z]+)(\d+):([A-Z]+)(\d+)$/.exec(ref || "");
  if (!m) return null;
  const col = (s) => [...s].reduce((n, ch) => n * 26 + (ch.charCodeAt(0) - 64), 0);
  return { c1: col(m[1]), r1: Number(m[2]), c2: col(m[3]), r2: Number(m[4]) };
}

const TAG = /\s?\[merged [A-Z]+\d+:[A-Z]+\d+\]$/;
const FIRST = 200;

/**
 * One sheet of a workbook, as it is in Excel: column letters, row numbers, merged
 * cells drawn as merged cells, each cell the text Excel shows. Read-only. It draws
 * the stored grid — the same cells, cell for cell, as the Markdown the models read.
 */
function Grid({ sheet }) {
  const [all, setAll] = useState(false);
  const { skip, anchors } = useMemo(() => {
    const skip = new Set(), anchors = {};
    (sheet.merges || []).forEach((ref) => {
      const g = parseRange(ref);
      if (!g) return;
      anchors[`${g.r1}:${g.c1}`] = { rs: g.r2 - g.r1 + 1, cs: g.c2 - g.c1 + 1 };
      for (let r = g.r1; r <= g.r2; r++)
        for (let c = g.c1; c <= g.c2; c++)
          if (!(r === g.r1 && c === g.c1)) skip.add(`${r}:${c}`);
    });
    return { skip, anchors };
  }, [sheet]);

  const rows = all ? sheet.rows : sheet.rows.slice(0, FIRST);
  return (
    <>
      <div className="shgrid-scroll">
        <table className="shgrid">
          <thead>
            <tr><th />{sheet.col_letters.map((l) => <th key={l}>{l}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.row}>
                <th>{r.row}</th>
                {r.cells.map((c, i) => {
                  const key = `${r.row}:${i + 1}`;
                  if (skip.has(key)) return null;
                  const a = anchors[key];
                  return (
                    <td key={i} rowSpan={a?.rs > 1 ? a.rs : undefined} colSpan={a?.cs > 1 ? a.cs : undefined}
                      className={a ? "shmerged" : undefined}>
                      {a ? c.replace(TAG, "") : c}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!all && sheet.rows.length > FIRST && (
        <button className="btn btn-sm shmore" onClick={() => setAll(true)}>
          Show all {sheet.rows.length} rows
        </button>
      )}
    </>
  );
}

export default function SheetTable({ grid }) {
  const [tab, setTab] = useState(0);
  if (!grid?.sheets?.length) return <p className="muted shempty">The table is not available.</p>;
  const sheet = grid.sheets[Math.min(tab, grid.sheets.length - 1)];
  return (
    <div className="shwrap">
      {grid.sheets.length > 1 && (
        <div className="shtabs">
          {grid.sheets.map((s, i) => (
            <button key={s.name} type="button" className={`shtab ${i === tab ? "on" : ""}`}
              onClick={() => setTab(i)}>{s.name}{s.hidden ? " (hidden)" : ""}</button>
          ))}
        </div>
      )}
      <div className="shmeta muted">{sheet.name} · {sheet.n_rows} rows × {sheet.n_cols} columns</div>
      <Grid sheet={sheet} />
    </div>
  );
}
