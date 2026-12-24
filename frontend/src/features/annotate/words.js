/**
 * The words of a query as a person should read them: no internal names or codes, and as
 * short points. Nothing is left out and no meaning changes. No React, tested on its own.
 */
const UPPER = new Set(["tbc", "tsb", "smsf", "tpd", "abn", "tfn", "sg", "soa", "roa", "lrba", "dob", "cgt", "eft", "apra", "asic", "ato", "afsl"]);
// The words inside quotation marks belong to the document or a file and are never altered.
const QUOTED = /("[^"\n]*"|“[^”\n]*”)/;

function cleanPart(text, titles) {
  return text
    // "(behavior: open_item)" and the like are instructions, not words for a person.
    .replace(/\s*[([](?:behaviou?r|rule|ref|reference id|id|code|flag|status code)\s*:[^)\]]*[)\]]/gi, "")
    // A pointer to another query by its internal number.
    .replace(/\s*\(\s*see\s+[fcx]\d{1,3}\s*\)/gi, (m) => { const t = titles?.[m.match(/[fcx]\d+/i)[0].toLowerCase()]; return t ? ` (see the query “${t}”)` : ""; })
    .replace(/\b(see)\s+([fcx]\d{1,3})\b/gi, (m, see, id) => `${see} ${titles?.[id.toLowerCase()] ? `the query “${titles[id.toLowerCase()]}”` : "the related query"}`)
    // Rule codes such as AB-CDEF-001 or CO-X-12, alone, bracketed or leading a line.
    .replace(/\s*\(\s*(?:[A-Z]{1,6}(?:-[A-Z]{1,10})+-?\d{1,4}(?:\s*[,;]\s*)?)+\)/g, "")
    .replace(/(^|\n)\s*[A-Z]{1,6}(?:-[A-Z]{1,10})+-?\d{1,4}\s*[:–—-]\s*/g, "$1")
    .replace(/\b[A-Z]{1,6}(?:-[A-Z]{1,10})+-?\d{1,4}\b/g, "this requirement")
    // Field names such as cap_or_tbc_position. An email address, a file or a link is left alone.
    .replace(/(^|[^\w@./\\-])([a-z]+(?:_[a-z0-9]+)+)(?![\w@/\\-]|\.\w)/g,
             (m, before, name) => before + name.split("_").map((w) => (UPPER.has(w) ? w.toUpperCase() : w)).join(" "));
}

export function plain(text, titles = null) {
  if (typeof text !== "string" || !text) return text;
  const out = text.split(QUOTED).map((p, i) => (i % 2 ? p : cleanPart(p, titles))).join("").replace(/[ \t]{2,}/g, " ").trim();
  return out ? out[0].toUpperCase() + out.slice(1) : out;
}

/* Fields of a record that are read by a person. Quotes, excerpts, ids and documents are not. */
const READ = new Set(["title", "query", "what", "why", "from", "form", "means", "detail", "asked_as", "question",
                      "finding", "do", "why_included", "note", "line", "action", "reason_shown", "notes"]);
const LISTS = new Set(["missing_items", "holds", "unheld_items", "confirm"]);

/** A record from the server with its readable words made plain. */
export function tidy(value, titles = null, field = "") {
  if (typeof value === "string") return READ.has(field) || LISTS.has(field) ? plain(value, titles) : value;
  if (Array.isArray(value)) return value.map((v) => tidy(v, titles, field));
  if (!value || typeof value !== "object") return value;
  const own = titles || titlesIn(value);
  return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, tidy(v, own, k)]));
}
function titlesIn(value) {
  const review = value.review || value;
  if (!Array.isArray(review.findings)) return null;
  return Object.fromEntries(review.findings.filter((f) => f.finding_id && f.title).map((f) => [String(f.finding_id).toLowerCase(), plain(f.title)]));
}

const ABBR = /(?:\b(?:e\.g|i\.e|etc|approx|vs|Mr|Mrs|Ms|Dr|No|St|Rd|Pty|Ltd|Inc|p\.a|p\.m|a\.m|incl|excl|s|ss|reg|cl|para)\.|\b[A-Z]\.)$/i;

/** One point for each line or bullet already there, else one for each sentence. */
export function points(text) {
  const out = [];
  const MONTH = /\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.$/;   // "12 Feb. 2024" is one date
  for (const line of String(text || "").split("\n")) {
    const l = line.replace(/^\s*(?:[-•*]|\d{1,2}[.)])\s+/, "").trim();
    if (!l) continue;
    let held = "";
    const bits = l.split(/(?<=[.?!])\s+(?=[A-Z$“"(\d])/);
    bits.forEach((bit, n) => {
      held = held ? `${held} ${bit}` : bit;
      if (!ABBR.test(held) && !(MONTH.test(held) && /^\d/.test(bits[n + 1] || ""))) { out.push(held); held = ""; }
    });
    if (held) out.push(held);
  }
  return out;
}

const same = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

/** The points not already said on this card. `seen` remembers them. */
export function fresh(list, seen) {
  return list.filter((p) => { const k = same(p); if (!k || seen.has(k)) return false; seen.add(k); return true; });
}
