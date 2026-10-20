// ONE way to show a date and time, everywhere in the app.
//
// Every screen used to format (or not format) its own, so the same moment read
// differently on the Backups page, the Review page and the topbar — and the
// extraction, the review and the chat messages showed no time at all. They all
// come through here now.
//
// The server stores UTC. This shows the browser's own clock, because someone
// asking "did I run this before lunch?" should not have to convert anything.
// A timestamp with no zone on it is treated as UTC, which is what the server
// writes, rather than being silently read as local time and shifted.

const LOCALE = "en-GB";

export function parse(iso) {
  if (!iso) return null;
  if (iso instanceof Date) return isNaN(iso) ? null : iso;
  let s = String(iso).trim();
  if (/^\d{4}-\d{2}-\d{2}T[\d:.]+$/.test(s)) s += "Z";        // no zone → UTC
  const d = new Date(s);
  return isNaN(d.getTime()) ? null : d;
}

const pad = (n) => String(n).padStart(2, "0");

/** Local calendar day as YYYY-MM-DD — the key chats and runs are grouped on. */
export function dayKey(iso) {
  const d = parse(iso);
  return d ? `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` : "";
}

/** "14:32" */
export function timeOf(iso) {
  const d = parse(iso);
  return d ? d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", hour12: false }) : "";
}

/** "15 Oct 2026" */
export function dateOf(iso) {
  const d = parse(iso);
  return d ? d.toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" }) : "";
}

/** "15 Oct 2026, 14:32" — the full stamp, for a run or a review. */
export function stamp(iso) {
  const d = parse(iso);
  return d ? `${dateOf(d)}, ${timeOf(d)}` : "";
}

/** Today / Yesterday / "Monday 12 Oct" / "3 Mar 2025" — the label for a day heading. */
export function dayLabel(iso, now = new Date()) {
  const d = parse(iso);
  if (!d) return "Undated";
  const key = dayKey(d);
  if (key === dayKey(now)) return "Today";
  const y = new Date(now); y.setDate(y.getDate() - 1);
  if (key === dayKey(y)) return "Yesterday";
  const ageDays = (now - d) / 86400000;
  if (ageDays < 7 && ageDays > 0) {
    return d.toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "short" });
  }
  return d.toLocaleDateString(LOCALE, {
    day: "numeric", month: "short", ...(d.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}),
  });
}

/** "Today, 14:32" / "Yesterday, 09:05" / "12 Oct 2026, 16:40" — one line, anywhere. */
export function whenShort(iso, now = new Date()) {
  const d = parse(iso);
  if (!d) return "";
  const k = dayKey(d);
  if (k === dayKey(now) || k === dayKey(new Date(now.getTime() - 86400000))) {
    return `${dayLabel(d, now)}, ${timeOf(d)}`;
  }
  return stamp(d);
}

/** Group items (anything with a timestamp) under day headings, newest day first.
 *  → [{ key, label, items: [...] }]. Items keep the order they came in within a day. */
export function groupByDay(items, getIso, now = new Date()) {
  const map = new Map();
  for (const it of items) {
    const k = dayKey(getIso(it)) || "undated";
    if (!map.has(k)) map.set(k, { key: k, label: dayLabel(getIso(it), now), items: [] });
    map.get(k).items.push(it);
  }
  return [...map.values()].sort((a, b) => (a.key < b.key ? 1 : -1));
}
