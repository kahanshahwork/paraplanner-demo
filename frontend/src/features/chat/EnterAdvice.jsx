import { useState } from "react";

const BOXES = [
  ["given_by", "Who gave it (adviser and licensee)", 1],
  ["circumstances", "The client's circumstances it set out", 3],
  ["recommended", "What was recommended", 3],
  ["why", "Why it was recommended", 3],
  ["source", "Where you checked these details", 1],
];
const EMPTY = { dated: "", given_by: "", circumstances: "", recommended: "", why: "", source: "", own_soa: false };

/** For when no copy of the earlier advice can be read: type in its particulars. */
export default function EnterAdvice({ busy, onSave }) {
  const [v, setV] = useState(EMPTY);
  const set = (k, x) => setV((o) => ({ ...o, [k]: x }));
  return (
    <details>
      <summary>No copy to add? Type in the earlier advice</summary>
      <form onSubmit={(e) => { e.preventDefault(); onSave(v); }}>
        <label>Date of the advice
          <input type="date" required value={v.dated} max={new Date().toLocaleDateString("en-CA")} onChange={(e) => set("dated", e.target.value)} />
        </label>
        {BOXES.map(([k, label, rows]) => (
          <label key={k}>{label}
            <textarea rows={rows} required value={v[k]} onChange={(e) => set(k, e.target.value)} />
          </label>
        ))}
        <label className="roapanel-tick">
          <input type="checkbox" required checked={v.own_soa} onChange={(e) => set("own_soa", e.target.checked)} />
          It was a Statement of Advice from this practice that set out the client's circumstances
        </label>
        <button type="submit" className="btn btn-sm btn-primary" disabled={busy}>Add these details</button>
      </form>
    </details>
  );
}
