import { Search, X } from "lucide-react";

const text = (v) => (v == null ? "" : typeof v === "object" ? Object.values(v).map(text).join(" ") : String(v));

/** Whether every word typed is somewhere in what the thing says. */
export function hit(query, thing) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const said = text(thing).toLowerCase();
  return words.every((w) => said.includes(w));
}

export default function Find({ value, onChange, label }) {
  return (
    <label className="find no-print">
      <Search size={15} aria-hidden="true" />
      <input type="text" value={value} placeholder={label} aria-label={label}
             onChange={(e) => onChange(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") onChange(""); }} />
      {value && <button type="button" aria-label="Clear the search" onClick={() => onChange("")}><X size={14} /></button>}
    </label>
  );
}
