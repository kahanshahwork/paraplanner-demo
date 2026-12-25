/**
 * Finding where a comment belongs in what is on screen. No React here, so it is tested
 * on its own.
 *
 * Words are compared with everything but letters and digits removed, so a quotation
 * copied from the written source (with its **marks** and table bars) is still found in
 * the drawn page.
 */
const KEEP = /[\p{L}\p{N}]/u;

export function squash(text) {
  let out = "";
  for (const ch of String(text || "")) if (KEEP.test(ch)) out += ch.toLowerCase();
  return out;
}

/** The words of the screen as one squashed string, each letter knowing where it sits. */
export function indexText(root) {
  const doc = root.ownerDocument;
  const walker = doc.createTreeWalker(root, 4 /* text nodes */);
  let text = "";
  const at = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.parentElement?.closest("svg, button, [data-no-anchor]")) continue;
    const value = node.nodeValue;
    for (let i = 0; i < value.length; i++) {
      if (!KEEP.test(value[i])) continue;
      for (const low of value[i].toLowerCase()) { text += low; at.push([node, i]); }
    }
  }
  return { text, at };
}

export function rangeFor(index, quote, doc, before = "") {
  const want = squash(quote);
  if (want.length < 3) return null;
  // Words that occur more than once are told apart by the words just before them.
  const lead = squash(before);
  const led = lead ? index.text.indexOf(lead + want) : -1;
  const from = led >= 0 ? led + lead.length : index.text.indexOf(want);
  if (from < 0) return null;
  const [startNode, startAt] = index.at[from];
  const [endNode, endAt] = index.at[from + want.length - 1];
  const range = doc.createRange();
  range.setStart(startNode, startAt);
  range.setEnd(endNode, endAt + 1);
  return range;
}

/* Words that pin a matter to one passage: a date, an amount or a percentage. */
const PINS = /\b\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4}\b|\$\d[\d,]*(?:\.\d+)?|\b\d+(?:\.\d+)?%/g;

/** A matter filed under a heading often names a date or an amount that stands in one place
    under it. It is tied to that place, not to the heading. */
function within(root, heading, item) {
  const pins = [...new Set(`${item.title || ""} ${item.line || ""}`.match(PINS) || [])];
  if (!pins.length) return null;
  const all = [...root.querySelectorAll("h1, h2, h3, h4, h5, p, li, td, th")];
  const level = Number(heading.tagName.slice(1));
  let best = null, score = 0;
  for (let i = all.indexOf(heading) + 1; i > 0 && i < all.length; i++) {
    const el = all[i];
    if (/^H[1-5]$/.test(el.tagName) && Number(el.tagName.slice(1)) <= level) break;
    const index = indexText(el);
    const found = pins.filter((p) => index.text.includes(squash(p)));
    if (found.length > score) { score = found.length; best = rangeFor(index, found[0], root.ownerDocument); }
  }
  return best;
}

/* Figures and dates that can tie a query to a place when its quoted words cannot. */
const FIGURES = /\b\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4}\b|\$\d[\d,]*(?:\.\d+)?|\b\d+(?:\.\d+)?%/g;
const SMALL = new Set(["about", "that", "this", "with", "from", "have", "held", "does", "which", "what", "your", "their", "there", "been", "into", "only", "will", "would", "should", "needs", "need", "missing", "confirmed", "stated", "shown", "document", "advice", "client", "adviser"]);
const wordsOf = (t) => new Set((String(t || "").toLowerCase().match(/\p{L}{4,}/gu) || []).filter((w) => !SMALL.has(w)));
const textOf = (item) => `${item.title || ""} ${item.line || ""} ${item.about || ""}`;

/** The longest run of the quoted words that the page does hold, four words or more, or a
    whole cell of a quoted row. */
function partly(index, quote, doc) {
  for (const cell of String(quote).split("|").sort((a, b) => b.length - a.length)) {
    const words = cell.trim().split(/\s+/).filter(Boolean);
    for (let size = words.length; size >= 4; size--) {
      for (let i = 0; i + size <= words.length; i++) {
        const r = rangeFor(index, words.slice(i, i + size).join(" "), doc);
        if (r) return r;
      }
    }
    if (words.length < words.join("").length && squash(cell).length >= 12) {
      const r = rangeFor(index, cell, doc);
      if (r) return r;
    }
  }
  return null;
}

/** The one place on the page a query is plainly about: the row or line whose own label it
    names, or the one holding its figures. Nothing is chosen on a weak likeness. */
function byContent(root, item) {
  const title = squash(item.title), said = textOf(item), figures = [...new Set(said.match(FIGURES) || [])];
  const about = wordsOf(said), named = wordsOf(item.title);
  let best = null, score = 0;
  for (const el of root.querySelectorAll("tr, li, p, dt, h1, h2, h3, h4, h5")) {
    if (el.closest("thead")) continue;
    const text = squash(el.textContent);
    if (!text) continue;
    const label = squash(el.tagName === "TR" ? el.cells[0]?.textContent : /^(H\d|DT)$/.test(el.tagName) ? el.textContent : el.querySelector("strong, b")?.textContent);
    let s = 0;
    if (label.length >= 4 && (title === label || title.includes(label))) s += 12 + Math.min(label.length, 30) / 10;
    else if (label.length >= 4 && squash(said).includes(label)) s += 4;
    s += 6 * figures.filter((f) => text.includes(squash(f))).length;
    const here = wordsOf(el.textContent);
    const shared = [...named].filter((w) => here.has(w)).length;
    if (named.size >= 2 && shared === named.size) s += 5;
    else s += Math.min([...about].filter((w) => here.has(w)).length, 3);
    if (s > score || (s === score && best && best.textContent.length > el.textContent.length)) { score = s; best = el; }
  }
  return score >= 6 ? best : null;
}

/** Of the facts a query names, the one its words are mostly about. */
function keyed(root, item) {
  const all = [...root.querySelectorAll("[data-anchor]")];
  const about = wordsOf(textOf(item)), named = wordsOf(item.title);
  let best = null, score = -1;
  for (const key of item.keys || []) {
    const el = all.find((x) => x.getAttribute("data-anchor") === key);
    if (!el) continue;
    const here = wordsOf(el.cells ? el.cells[0]?.textContent : el.textContent);
    const s = 3 * [...here].filter((w) => named.has(w)).length + [...here].filter((w) => about.has(w)).length;
    if (s > score) { score = s; best = el; }
  }
  return best;
}

/** Where one item points: its quoted words, else the fact it names, else its heading
    (or the passage under it that holds the date or amount it names), else the row, line or
    figure it is plainly about. Returns a Range, an Element, or null (it concerns the
    document as a whole). */
export function locate(root, index, item) {
  const doc = root.ownerDocument;
  if (item.quote) {
    const r = rangeFor(index, item.quote, doc, item.before) || partly(index, item.quote, doc);
    if (r) return r;
  }
  const fact = keyed(root, item);
  if (fact) return fact;
  if (item.heading) {
    const want = squash(item.heading);
    // The opening heading is the document's title: a matter pointed at it is about the
    // whole, unless its words name a place inside it.
    if (want !== "statementofadvice" && want !== "recordofadvice") {
      const hs = [...root.querySelectorAll("h1, h2, h3, h4, h5")].filter((h, i) => i > 0 || h.tagName !== "H1");
      const hit = hs.find((h) => squash(h.textContent) === want) || hs.find((h) => want && squash(h.textContent).includes(want));
      if (hit) return within(root, hit, item) || hit;
    }
  }
  return item.whole ? null : byContent(root, item);
}

/** Cards sit level with what they are about, pushed down just enough not to overlap. */
export function stack(cards, gap = 10) {
  let floor = 0;
  const out = {};
  for (const c of [...cards].sort((a, b) => a.want - b.want)) {
    const top = Math.max(c.want, floor);
    out[c.id] = top;
    floor = top + c.height + gap;
  }
  return { tops: out, height: floor };
}
