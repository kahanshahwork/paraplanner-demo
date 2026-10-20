// Showing a stored value as money WITHOUT ever turning a non-number into "NaN".
//
// A parameter typed AUD is meant to carry a number, but a model sometimes puts
// text there (a run once stored a pasted block of `IV2: 10000; 1_14: 10000 …`
// against an AUD parameter). `$${Number(v).toLocaleString()}` turned that into
// "$NaN" — a figure that looks like a result and says nothing about what the
// model actually wrote. Here a non-number is shown exactly as stored, so the
// reader sees the text and can judge it; nothing is hidden and nothing is made
// up. The server-side check (extraction.check_ccm) is what flags such a row.

export function asNumber(v) {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v !== "string") return null;            // booleans, objects, null
  const t = v.replace(/[$,%\s]/g, "");
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

export function money(v) {
  const n = asNumber(v);
  return n === null ? String(v) : `$${n.toLocaleString()}`;
}
