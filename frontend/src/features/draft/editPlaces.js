/**
 * Which words on the drawn page can be typed over, and which stretch of the source each
 * one is. Matched by the words themselves, in order; anything that cannot be matched
 * (a chart, a diagram, a layout mark) is left as drawn.
 */
import { marked } from "marked";

const bare = (text) => String(text || "").replace(/\s+/g, "");

/** The words a stretch of source shows once drawn. */
function shown(doc, text) {
  const d = doc.createElement("div");
  d.innerHTML = marked.parseInline(text || "");
  return bare(d.textContent);
}

export function editablePlaces(root, parts) {
  if (!root) return [];
  const doc = root.ownerDocument;
  const segs = [];
  for (const block of parts) {
    if (block.seg) segs.push({ block, seg: block.seg });
    else if (block.type === "table") for (const row of block.rows) for (const seg of row) segs.push({ block, seg });
  }
  for (const s of segs) s.words = shown(doc, s.seg.text);

  const out = [];
  let next = 0;
  for (const found of root.querySelectorAll("h1, h2, h3, h4, h5, h6, p, li, td, th")) {
    if (found.closest("figure, .fig, pre, button, svg") || found.querySelector("p")) continue;
    let el = found;
    // A list item holding a list of its own: only its own words are one stretch.
    const inner = [...found.children].find((c) => c.tagName === "UL" || c.tagName === "OL");
    const words = inner ? bare([...found.childNodes].filter((n) => n !== inner && !["UL", "OL"].includes(n.tagName)).map((n) => n.textContent).join("")) : bare(found.textContent);
    const at = segs.findIndex((s, i) => i >= next && s.words === words);
    if (at < 0) continue;
    next = at + 1;
    if (inner) {
      el = doc.createElement("span");
      while (found.firstChild && !["UL", "OL"].includes(found.firstChild.tagName)) el.appendChild(found.firstChild);
      found.insertBefore(el, found.firstChild);
    }
    out.push({ el, block: segs[at].block, seg: segs[at].seg });
  }
  return out;
}
