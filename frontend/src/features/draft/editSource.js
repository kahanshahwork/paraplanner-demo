/**
 * Editing a draft in place. The document stays the markdown it was written in: each stretch of
 * words that can be typed over knows where it sits, and only the stretches that were changed
 * are written back, so everything else stays character for character as it was.
 * No React and no network, so it is tested on its own.
 */
const FENCE = /^\s*(```|~~~)/;
const HEADING = /^(\s{0,3}#{1,6}\s+)(.*)$/;
const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const ITEM = /^(\s*(?:[-*+]|\d+[.)])\s+)(.*)$/;
const QUOTE = /^(\s*(?:>\s?)+)(.*)$/;
const DIVIDER = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const BREAK = "\u0001";

const starts = (line) => FENCE.test(line) || HEADING.test(line) || RULE.test(line) || ITEM.test(line)
  || QUOTE.test(line) || /^\s*</.test(line) || /^\s*\|/.test(line);

/** The cells of one table row, each with where its words start and end in the line. */
function cells(line) {
  const bars = [];
  for (let i = 0; i < line.length; i++) if (line[i] === "|" && line[i - 1] !== "\\") bars.push(i);
  const edges = [...bars];
  if (!/^\s*\|/.test(line)) edges.unshift(-1);
  if (!/\|\s*$/.test(line)) edges.push(line.length);
  const out = [];
  for (let n = 0; n + 1 < edges.length; n++) {
    const raw = line.slice(edges[n] + 1, edges[n + 1]);
    const lead = raw.length - raw.trimStart().length;
    const from = edges[n] + 1 + (raw.trim() ? lead : Math.min(1, raw.length));
    out.push([from, from + raw.trim().length]);
  }
  return out;
}

export function blocks(source) {
  const lines = [];
  let at = 0;
  for (const raw of String(source || "").split("\n")) {
    lines.push({ text: raw.replace(/\r$/, ""), at, next: at + raw.length + 1 });
    at += raw.length + 1;
  }
  const out = [];
  const seg = (start, end, extra) => ({ start, end, text: source.slice(start, end), ...extra });
  for (let i = 0; i < lines.length; i++) {
    const { text, at: from } = lines[i];
    let m;
    if (!text.trim()) continue;
    if (FENCE.test(text)) {
      const mark = text.match(FENCE)[1];
      let j = i + 1;
      while (j < lines.length && !lines[j].text.trim().startsWith(mark)) j++;
      out.push({ type: "fixed", note: "Chart, diagram or block. It is kept as it is." });
      i = j;
    } else if ((m = text.match(HEADING))) {
      out.push({ type: "h", level: m[1].trim().length, seg: seg(from + m[1].length, from + text.length, { from, to: lines[i].next }) });
    } else if (RULE.test(text)) {
      out.push({ type: "rule" });
    } else if (text.includes("|") && lines[i + 1] && DIVIDER.test(lines[i + 1].text) && lines[i + 1].text.includes("-")) {
      const rows = [];
      let j = i;
      for (; j < lines.length && lines[j].text.includes("|"); j++) {
        if (j === i + 1) continue;                                   // the divider under the headings
        rows.push(cells(lines[j].text).map(([a, b]) => seg(lines[j].at + a, lines[j].at + b, { cell: true })));
      }
      out.push({ type: "table", rows });
      i = j - 1;
    } else if (/^\s*</.test(text)) {
      out.push({ type: "fixed", note: "Layout mark. It is kept as it is." });
    } else {
      const item = text.match(ITEM), quote = item ? null : text.match(QUOTE);
      const marker = (item || quote)?.[1] || "";
      let j = i;
      if (!quote) while (lines[j + 1] && lines[j + 1].text.trim() && !starts(lines[j + 1].text)) j++;
      out.push({ type: item ? "li" : quote ? "quote" : "p", marker,
                 seg: seg(from + marker.length, lines[j].at + lines[j].text.length, { from, to: lines[j].next }) });
      i = j;
    }
  }
  return out;
}

/** What was typed, back as markdown. Only words, bold and italics can be made on screen. */
export function toMarkdown(node, inCell = false) {
  let out = "";
  for (const child of node.childNodes) {
    if (child.nodeType === 3) {
      let t = child.nodeValue.replace(/\u00a0/g, " ").replace(/([\\`*])/g, "\\$1").replace(/(^|\W)_|_(?=\W|$)/g, (s) => s.replace("_", "\\_"));
      if (inCell) t = t.replace(/\|/g, "\\|").replace(/\n/g, " ");
      out += t;
      continue;
    }
    if (child.nodeType !== 1) continue;
    const tag = child.tagName;
    if (tag === "BR") { out += BREAK; continue; }
    const inner = toMarkdown(child, inCell);
    const style = child.getAttribute("style") || "";
    const bold = tag === "B" || tag === "STRONG" || /font-weight:\s*(bold|[6-9]00)/.test(style);
    const italic = tag === "I" || tag === "EM" || /font-style:\s*italic/.test(style);
    const wrap = (mark, s) => s.replace(/^(\s*)([\s\S]*?)(\s*)$/, (_, a, mid, b) => (mid ? `${a}${mark}${mid}${mark}${b}` : a + b));
    if (tag === "DIV" || tag === "P") out += (out ? BREAK : "") + inner;
    else if (tag === "A" && child.getAttribute("href")) out += `[${inner}](${child.getAttribute("href")})`;
    else if (tag === "CODE") out += `\`${child.textContent}\``;
    else out += italic ? wrap("*", bold ? wrap("**", inner) : inner) : bold ? wrap("**", inner) : inner;
  }
  return out;
}

/** The document with each changed stretch written back. `changes`: [{ block, seg, text }] */
export function applyEdits(source, changes) {
  let out = source;
  for (const { block, seg, text } of [...changes].sort((a, b) => b.seg.start - a.seg.start)) {
    const parts = text.split(BREAK).map((s) => s.trim()).filter(Boolean);
    if (seg.cell) { out = out.slice(0, seg.start) + parts.join("<br>") + out.slice(seg.end); continue; }
    if (!parts.length) { out = out.slice(0, seg.from) + out.slice(seg.to); continue; }
    const joined = block.type === "h" ? parts.join(" ")
      : block.type === "li" ? parts.join(`\n${block.marker}`)
      : block.type === "quote" ? parts.join(`\n${block.marker}`)
      : parts.join("\n\n");
    out = out.slice(0, seg.start) + joined + out.slice(seg.end);
  }
  return out;
}
