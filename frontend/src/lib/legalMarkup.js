/**
 * The policy text is written in a deliberately small markup so the supplier can
 * edit it in the admin panel with nothing but a text box:
 *
 *   ## Heading                 a part of the policy
 *   plain lines                a paragraph (line breaks are kept)
 *   **bold**   *italic*        emphasis, inside any line
 *   - item                     a bullet
 *   1. item                    a numbered item
 *   | a | b |  then  | --- | --- |  then rows      a table
 *
 * This file only turns that text into plain data. It never produces HTML, and the
 * screen draws the result as ordinary React text, so whatever is pasted into the
 * admin box - including tags and scripts - is shown as words and can never run.
 * Anything it does not recognise is simply a paragraph.
 */

const TABLE_RULE = /^:?-{3,}:?$/;

function cells(line) {
  let t = line.trim();
  if (t.startsWith("|")) t = t.slice(1);
  if (t.endsWith("|")) t = t.slice(0, -1);
  return t.split("|").map((c) => c.trim());
}

const isTableLine = (l) => l.trim().startsWith("|");
const isBullet = (l) => /^\s*-\s+\S/.test(l);
const isNumbered = (l) => /^\s*\d+\.\s+\S/.test(l);
const isHeading = (l) => /^##\s+\S/.test(l);

export function parseBlocks(text) {
  const lines = String(text ?? "").replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    if (isHeading(line)) {
      blocks.push({ type: "h2", text: line.replace(/^##\s+/, "").trim() });
      i++; continue;
    }

    if (isTableLine(line)) {
      const rows = [];
      while (i < lines.length && isTableLine(lines[i])) { rows.push(cells(lines[i])); i++; }
      const rule = rows.length > 1 && rows[1].length > 0 && rows[1].every((c) => TABLE_RULE.test(c));
      const head = rule ? rows[0] : null;
      const body = rows.slice(rule ? 2 : 0).filter((r) => !r.every((c) => TABLE_RULE.test(c)));
      blocks.push({ type: "table", head, rows: body });
      continue;
    }

    if (isBullet(line) || isNumbered(line)) {
      const ordered = isNumbered(line);
      const items = [];
      while (i < lines.length && (ordered ? isNumbered(lines[i]) : isBullet(lines[i]))) {
        items.push(lines[i].replace(ordered ? /^\s*\d+\.\s+/ : /^\s*-\s+/, "").trim());
        i++;
      }
      blocks.push({ type: ordered ? "ol" : "ul", items });
      continue;
    }

    const para = [];
    while (i < lines.length && lines[i].trim() && !isHeading(lines[i]) && !isTableLine(lines[i])
           && !isBullet(lines[i]) && !isNumbered(lines[i])) {
      para.push(lines[i].trim()); i++;
    }
    blocks.push({ type: "p", text: para.join("\n") });
  }
  return blocks;
}

/** One line of text -> [{t:"text"|"b"|"i", v}] . Unclosed markers stay as text. */
export function parseInline(str) {
  const s = String(str ?? "");
  const out = [];
  const re = /\*\*(.+?)\*\*|(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])/g;
  let last = 0, m;
  while ((m = re.exec(s))) {
    if (m.index > last) out.push({ t: "text", v: s.slice(last, m.index) });
    out.push(m[1] !== undefined ? { t: "b", v: m[1] } : { t: "i", v: m[2] });
    last = m.index + m[0].length;
  }
  if (last < s.length) out.push({ t: "text", v: s.slice(last) });
  return out;
}
