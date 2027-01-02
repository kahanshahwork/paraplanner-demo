// ONE way to show a date and time, everywhere in the app.
//
// Every screen used to format (or not format) its own, so the same moment read
// differently on the Backups page, the Review page and the topbar — and the
// extraction, the review and the chat messages showed no time at all. They all
// come through here now.
//
// EVERY TIME THIS APP SHOWS IS INDIAN STANDARD TIME (IST, UTC+05:30), whatever
// zone the PC it runs on is actually set to. This used to show "the browser's
// own clock" on the theory that nobody should have to convert a time they are
// about to act on — but a firm's office PC with its clock quietly wrong (or
// just not set to its own country) then showed every run, every chat message
// and every backup at the wrong hour, with nothing to say so. Indian Standard
// Time is also what the admin panel and the control plane both use, so a run
// a firm sees at 14:32 and a run the supplier sees at 14:32 are the same run.
// The server stores UTC either way; only the display is converted, here, in
// one place. Do not format a time anywhere else.
const TZ_IST = "Asia/Kolkata";
const LOCALE = "en-GB";

// The IST calendar day (YYYY-MM-DD) as its own Intl formatter — en-CA's output
// order happens to BE that shape, which is why it is used here rather than
// building the string by hand out of formatToParts.
const _istDay = new Intl.DateTimeFormat("en-CA", { timeZone: TZ_IST,
  year: "numeric", month: "2-digit", day: "2-digit" });

export function parse(iso) {
  if (!iso) return null;
  if (iso instanceof Date) return isNaN(iso) ? null : iso;
  let s = String(iso).trim();
  if (/^\d{4}-\d{2}-\d{2}T[\d:.]+$/.test(s)) s += "Z";        // no zone → UTC
  const d = new Date(s);
  return isNaN(d.getTime()) ? null : d;
}

/** The IST calendar day (YYYY-MM-DD) a moment falls on — the key chats and
 *  runs are grouped on. Worked out in IST itself, not this device's own zone,
 *  so grouping can never disagree with the time printed next to it. */
export function dayKey(iso) {
  const d = parse(iso);
  return d ? _istDay.format(d) : "";
}

/** "14:32" — Indian Standard Time, whatever clock this device thinks it is. */
export function timeOf(iso) {
  const d = parse(iso);
  return d ? d.toLocaleTimeString(LOCALE, { timeZone: TZ_IST, hour: "2-digit", minute: "2-digit", hour12: false }) : "";
}

/** "15 Oct 2026" — Indian Standard Time. */
export function dateOf(iso) {
  const d = parse(iso);
  return d ? d.toLocaleDateString(LOCALE, { timeZone: TZ_IST, day: "numeric", month: "short", year: "numeric" }) : "";
}

/** "Wednesday, 21 October 2026" — the long form, for the topbar's own clock. */
export function longDateOf(iso) {
  const d = parse(iso);
  return d ? d.toLocaleDateString(LOCALE, { timeZone: TZ_IST, weekday: "long", day: "numeric", month: "long", year: "numeric" }) : "";
}

/** The hour of the day (0–23) THIS MOMENT IS in IST — for anything that reacts
 *  to the time of day (a greeting, a sleepy/awake mood) rather than showing a
 *  stamp. Reads the hour back out of the same IST formatter everything else
 *  here uses, rather than Date#getHours, which would answer in this device's
 *  own zone. */
const _istHour = new Intl.DateTimeFormat("en-GB", { timeZone: TZ_IST, hour: "2-digit", hour12: false });
export function hourOf(iso = new Date()) {
  const d = parse(iso) || new Date();
  // "24" at exact midnight on some engines/locales — fold it to 0.
  return Number(_istHour.format(d)) % 24;
}

/** "15 Oct 2026, 14:32" — the full stamp, for a run or a review. */
export function stamp(iso) {
  const d = parse(iso);
  return d ? `${dateOf(d)}, ${timeOf(d)}` : "";
}

/** "Created 3 Mar 2025, 14:32", or nothing where no time was recorded. */
export function created(iso) {
  const when = stamp(iso);
  return when ? `Created ${when}` : "";
}

/** "14:32:05" — like timeOf, but to the second. For the few places (backups)
 *  where two events close together need telling apart. */
export function timeOfSec(iso) {
  const d = parse(iso);
  return d ? d.toLocaleTimeString(LOCALE, { timeZone: TZ_IST, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "";
}

/** "15 Oct 2026, 14:32:05" — stamp(), with seconds. */
export function stampWithSeconds(iso) {
  const d = parse(iso);
  return d ? `${dateOf(d)}, ${timeOfSec(d)}` : "";
}

/** Today / Yesterday / "Monday 12 Oct" / "3 Mar 2025" — the label for a day heading.
 *  "Today" and "Yesterday" are IST's today and yesterday, not this device's. */
export function dayLabel(iso, now = new Date()) {
  const d = parse(iso);
  if (!d) return "Undated";
  const key = dayKey(d);
  if (key === dayKey(now)) return "Today";
  if (key === dayKey(new Date(now.getTime() - 86400000))) return "Yesterday";
  const ageDays = (now - d) / 86400000;
  if (ageDays < 7 && ageDays > 0) {
    return d.toLocaleDateString(LOCALE, { timeZone: TZ_IST, weekday: "long", day: "numeric", month: "short" });
  }
  return d.toLocaleDateString(LOCALE, {
    timeZone: TZ_IST, day: "numeric", month: "short",
    ...(dayKey(d).slice(0, 4) !== dayKey(now).slice(0, 4) ? { year: "numeric" } : {}),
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
