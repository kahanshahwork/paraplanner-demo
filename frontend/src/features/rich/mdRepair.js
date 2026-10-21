/*
 * mdRepair.js — makes a model's slightly-wrong Markdown tables, figure blocks and
 * numbered lists parse the way the model meant them, BEFORE the parser sees them.
 * (Lists: a numbered list that starts above 1 directly under a line of text is drawn
 * as one run-on paragraph; see "numbered lists" below. 0.7.20.)
 *
 * WHY THIS EXISTS. A reply showed a strategy as one paragraph of pipes. The
 * parser is a strict one: a table needs a delimiter row with the same number of
 * cells as the header, a blank line before it, and so on. A model that is right
 * forty-two times in forty-three will, once, write a delimiter with one cell too
 * few, or run the rows together, and a reader then sees raw pipes in front of a
 * client's advice.
 *
 * WHAT IT DOES, AND NEVER DOES.
 *   - It is structural. It never looks at a word or a heading; it counts cells and
 *     lines (and, for lists, reads the number at the start of a line). What the
 *     cells and the items say is the model's, and is passed through untouched.
 *   - It never drops text. Where it has to widen a table to keep a cell, it widens.
 *   - It leaves anything already valid byte for byte as it was, and it is
 *     idempotent: repairing a repaired text changes nothing.
 *   - It does not touch fenced code, apart from closing a chart or diagram fence
 *     the model forgot to close.
 *
 * WHAT IT CANNOT DO. Text that is not recognisably a table at all stays text. For
 * that, `looksLikeBrokenTable` lets the screen say so plainly and show the lines as
 * written, instead of passing a blob of pipes off as an ordinary paragraph.
 */

const FENCE_OPEN = /^ {0,3}(`{3,}|~{3,})\s*([^\s`]*)/;
const FIGURE_TAGS = new Set(["chart", "mermaid"]);
const DELIM_CELL = /^:?-+:?$/;
const STRICT_DELIM_CELL = /^:?-{3,}:?$/;
const FULLWIDTH = /[\uff5c\u2502\u2503\u00a6]/g;
const ODD_SPACE = /[\u00a0\u2007\u202f\u2002-\u2006\u2009\u200a]/g;
const ODD_SPACE_TEST = /[\u00a0\u2007\u202f\u2002-\u2006\u2009\u200a]/;

/**
 * Split a table line into trimmed cells the way the parser does: on every pipe
 * that is not escaped as `\|`. (Pipes inside `code` DO split a cell; counting them
 * differently from the parser would leave a cell the parser then cuts off.)
 */
export function splitRow(line, { keepOuter = false } = {}) {
  const s = String(line).trim();
  const cells = [];
  let cur = "";
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (c === "\\" && s[i + 1] === "|") { cur += "\\|"; i++; continue; }
    if (c === "|") { cells.push(cur); cur = ""; continue; }
    cur += c;
  }
  cells.push(cur);
  if (s.startsWith("|")) cells.shift();
  if (s.endsWith("|") && !s.endsWith("\\|") && cells.length) cells.pop();
  return keepOuter ? cells : cells.map((c) => c.trim());
}

const isPipeLine = (l) => l.trim().startsWith("|");

/** A delimiter row. `strict` wants three dashes a cell, so a row of "-" placeholders is not one. */
export function isDelimRow(line, strict = false) {
  const t = String(line).trim();
  if (!t.includes("|") || !t.includes("-")) return false;
  const cells = splitRow(t);
  const re = strict ? STRICT_DELIM_CELL : DELIM_CELL;
  return cells.length >= 1 && cells.every((c) => re.test(c));
}

const joinRow = (cells) => "| " + cells.map((c) => (c === "" ? " " : c)).join(" | ") + " |";
const alignOf = (c) => {
  const l = c.startsWith(":"), r = c.endsWith(":");
  return l && r ? ":---:" : l ? ":---" : r ? "---:" : "---";
};
const delimLine = (aligns, n) => {
  const cells = [];
  for (let i = 0; i < n; i++) cells.push(aligns[i] ? alignOf(aligns[i]) : "---");
  return "| " + cells.join(" | ") + " |";
};

/**
 * A line that is a whole table run together: header, delimiter and rows on one
 * line (the line breaks having been lost). Returns the lines it stands for, or
 * null when this line is not that.
 */
function expandCollapsed(line) {
  if (!line.includes("|")) return null;
  const cells = splitRow(line, { keepOuter: true });
  // the longest run of delimiter-looking cells
  let bestS = -1, bestN = 0;
  for (let i = 0; i < cells.length;) {
    if (STRICT_DELIM_CELL.test(cells[i].trim())) {
      let j = i;
      while (j < cells.length && STRICT_DELIM_CELL.test(cells[j].trim())) j++;
      if (j - i > bestN) { bestS = i; bestN = j - i; }
      i = j;
    } else i++;
  }
  if (bestN < 2) return null;                       // one "---" cell is a placeholder, not a delimiter
  const n = bestN;
  if (cells.length - n < 2) return null;            // a delimiter row on its own, or nearly
  const before = cells.slice(0, bestS);
  const after = cells.slice(bestS + n);
  // A real collapse leaves the empty cell where one row's closing pipe met the
  // next row's opening pipe. Without it this is an ordinary row that happens to
  // hold two "---" cells, and it is left alone.
  const startsClean = before.length === 0 || (before.length >= n + 1 && before[before.length - 1].trim() === "");
  const endsClean = after.length === 0 || after[0].trim() === "";
  if (!startsClean || !endsClean) return null;
  const aligns = cells.slice(bestS, bestS + n).map((c) => c.trim());

  let header, prefix = [];
  if (before.length >= n + 1 && before[before.length - 1].trim() === "") {
    header = before.slice(before.length - 1 - n, before.length - 1);
    prefix = before.slice(0, before.length - 1 - n);
  } else if (before.length >= n) {
    header = before.slice(before.length - n);
    prefix = before.slice(0, before.length - n);
  } else {
    header = before.slice();
    while (header.length < n) header.push("");
  }
  const rows = [];
  let i = 0;
  if (after.length && after[0].trim() === "") i = 1;           // the boundary after the delimiter row
  while (i < after.length) {
    const row = after.slice(i, i + n).map((c) => c.trim());
    while (row.length < n) row.push("");
    if (row.some((c) => c !== "")) rows.push(row);
    i += n + 1;                                                 // …and the boundary after each row
  }
  const out = [];
  const pre = prefix.map((c) => c.trim()).filter(Boolean).join(" | ");
  if (pre) { out.push(pre); out.push(""); }
  out.push(joinRow(header.map((c) => c.trim())));
  out.push(delimLine(aligns, n));
  for (const r of rows) out.push(joinRow(r));
  return out;
}

/** Repair one run of consecutive pipe lines. Returns the lines to put in their place. */
function repairBlock(lines, { atEnd, streaming }) {
  const rows = lines.map((l) => splitRow(l));
  let d = -1;
  if (lines.length > 1 && isDelimRow(lines[1])) d = 1;
  else d = lines.findIndex((l, i) => i !== 1 && isDelimRow(l, true));
  if (d === -1) {
    if (lines.length < 2 || (streaming && atEnd)) return { lines, changed: false };
    const n = Math.max(...rows.map((r) => r.length));
    const head = joinRow(new Array(n).fill(""));
    return { lines: [head, delimLine([], n), ...lines], changed: true, kind: "no-delimiter" };
  }
  if (d > 1) {
    // lines before the header are a headerless table of their own
    const first = repairBlock(lines.slice(0, d - 1), { atEnd: false, streaming });
    const rest = repairBlock(lines.slice(d - 1), { atEnd, streaming });
    return { lines: [...first.lines, "", ...rest.lines], changed: true, kind: "split-block" };
  }
  let body = lines.slice(d + 1);
  const headerCells = d === 0 ? null : rows[0];
  const delimCells = rows[d];
  const bodyMax = Math.max(0, ...rows.slice(d + 1).map((r) => r.length));
  const h = headerCells ? headerCells.length : 0;
  const n = Math.max(h, delimCells.length, bodyMax);
  const out = [];
  let changed = false;
  if (d === 0) {
    out.push(joinRow(new Array(n).fill("")));
    changed = true;
  } else if (h !== n) {
    const hc = headerCells.slice(); while (hc.length < n) hc.push("");
    out.push(joinRow(hc)); changed = true;
  } else out.push(lines[0]);
  if (delimCells.length !== n) { out.push(delimLine(delimCells, n)); changed = true; } else out.push(lines[d]);
  out.push(...body);
  return { lines: out, changed, kind: changed ? "table-shape" : undefined };
}

const indentOf = (l) => l.match(/^ */)[0].length;
const isListStart = (l) => /^\s*([-*+]|\d+[.)])\s/.test(l);

/**
 * @param {string} src    the model's text
 * @param {{streaming?: boolean}} opts   streaming: the end of `src` may be half-written
 * @returns {{text: string, fixes: {kind: string, line: number}[]}}
 */
export function repairMarkdown(src, { streaming = false } = {}) {
  const fixes = [];
  const original = String(src ?? "");
  if (!original) return { text: "", fixes };
  const note = (kind, line) => fixes.push({ kind, line });
  const input = original.replace(/\r\n?/g, "\n");
  if (input !== original) note("line-endings", 0);
  const lines = input.split("\n");

  // ---- pass 1: lines, outside fenced code --------------------------------
  const a = [];
  let fence = null;                                    // {ch, len, tag}
  for (let i = 0; i < lines.length; i++) {
    let l = lines[i];
    if (fence) {
      const close = l.match(/^ {0,3}(`{3,}|~{3,})\s*$/);
      const figure = FIGURE_TAGS.has(fence.tag);
      if (close && close[1][0] === fence.ch && (close[1].length >= fence.len || figure)) {
        if (close[1].length < fence.len) { l = " ".repeat(indentOf(l)) + fence.ch.repeat(fence.len); note("fence-close-length", i + 1); }
        fence = null; a.push(l); continue;
      }
      if (figure && /^ {0,3}#{1,6}\s+\S/.test(l)) {         // a heading cannot be inside a chart or diagram
        a.push(fence.ch.repeat(fence.len)); fence = null; note("fence-closed-at-heading", i + 1);
        a.push(l); continue;
      }
      a.push(l); continue;
    }
    const open = l.match(FENCE_OPEN);
    if (open) { fence = { ch: open[1][0], len: open[1].length, tag: (open[2] || "").toLowerCase() }; a.push(l); continue; }

    // odd pipes and spaces, but only on a line that is clearly table-shaped
    const fw = (l.match(FULLWIDTH) || []).length;
    if (fw >= 2 || (fw >= 1 && l.includes("|"))) { l = l.replace(FULLWIDTH, "|"); note("pipes", i + 1); }
    if (l.includes("|") && ODD_SPACE_TEST.test(l)) { l = l.replace(ODD_SPACE, " "); note("spaces", i + 1); }

    const exp = expandCollapsed(l);
    if (exp) { a.push(...exp); note("collapsed-table", i + 1); continue; }
    a.push(l);
  }
  if (fence && !streaming) {
    a.push(fence.ch.repeat(fence.len)); note("fence-closed-at-end", lines.length);
  }

  // ---- pass 2: runs of pipe lines, outside fenced code -------------------
  const out = [];
  fence = null;
  for (let i = 0; i < a.length;) {
    const l = a[i];
    if (fence) {
      const close = l.match(/^ {0,3}(`{3,}|~{3,})\s*$/);
      if (close && close[1][0] === fence.ch && close[1].length >= fence.len) fence = null;
      out.push(l); i++; continue;
    }
    const open = l.match(FENCE_OPEN);
    if (open) { fence = { ch: open[1][0], len: open[1].length }; out.push(l); i++; continue; }
    // a header written without a leading pipe ("Part | Detail") joins the table
    // that its delimiter row starts
    const bareHeader = !isPipeLine(l) && l.includes("|") && i + 1 < a.length
      && isPipeLine(a[i + 1]) && isDelimRow(a[i + 1], true);
    if (!isPipeLine(l) && !bareHeader) { out.push(l); i++; continue; }

    let j = bareHeader ? i + 1 : i;
    while (j < a.length && isPipeLine(a[j]) && !(FENCE_OPEN.test(a[j]))) j++;
    let block = a.slice(i, j);
    const atEnd = j >= a.length;
    // a table indented four spaces is code to the parser; take the indent off
    // unless it sits inside a list
    let prevIdx = out.length - 1;
    while (prevIdx >= 0 && out[prevIdx].trim() === "") prevIdx--;
    const prev = prevIdx >= 0 ? out[prevIdx] : "";
    const inList = prev && (isListStart(prev) || indentOf(prev) >= 2) && !isPipeLine(prev);
    if (!inList && block.some((x) => indentOf(x) >= 4)) {
      block = block.map((x) => x.replace(/^ +/, "")); note("indent", i + 1);
    }
    const r = repairBlock(block, { atEnd, streaming });
    if (r.changed) note(r.kind || "table-shape", i + 1);

    // a blank line before the table, and after it
    if (out.length && out[out.length - 1].trim() !== "" && !isPipeLine(out[out.length - 1])) {
      out.push(""); note("blank-before-table", i + 1);
    }
    out.push(...r.lines);
    if (!atEnd && a[j].trim() !== "") { out.push(""); note("blank-after-table", j + 1); }
    i = j;
  }
  // ---- pass 3: numbered lists that cannot start where the model put them ---
  const done = listRepair(out, note);
  const text = done.join("\n");
  return { text: fixes.length ? text : original, fixes };
}

// ---- numbered lists ------------------------------------------------------
//
// WHY. A numbered list that starts at a number other than 1 cannot begin on the line
// straight under a line of text: the parser reads "4. …" as more of that paragraph, and
// the whole group is drawn as one run-on paragraph. A model that numbers across groups
// (1 to 3 under one heading, 4 to 6 under the next) and writes the second group's label
// directly above "4." does exactly this. The adviser's notes were drawn that way.
//
// WHAT. (a) A blank line is put in before such a list. (b) Where the items themselves
// were written on one line ("**Label** 4. First 5. Second 6. Third"), they are put on
// their own lines first — but only for a RUN: the line must start with the first number
// (after an optional bold label) and carry the following numbers, in order, each after
// the end of a sentence and before a capital. A lone "4." in a sentence is never split.
// Both are structural; no word is read or changed, and text inside fences and tables, a
// list already open, and a list that starts at 1 are left exactly as written.
const ORDERED_START = /^ {0,3}(\d{1,2})[.)]\s+\S/;
const LIST_START = /^ {0,3}([-*+]|\d{1,9}[.)])\s+\S/;
const NOT_PARAGRAPH = /^ {0,3}(#{1,6}\s|>|[-*+]\s|\d{1,9}[.)]\s|`{3,}|~{3,}|([-*_]\s*){3,}$)/;
const RUN_HEAD = /^( {0,3})(?:(\*\*[^*\n]{1,80}\*\*|__[^_\n]{1,80}__)([ \t]+))?(\d{1,2})\.[ \t]+(?=\S)/;

/** "**Label** 4. A. 5. B. 6. C." -> ["**Label**", "", "4. A.", "5. B.", "6. C."]; null when it is not a run. */
function splitRun(line) {
  const m = line.match(RUN_HEAD);
  if (!m) return null;
  const first = Number(m[4]);
  const label = m[2] || "";
  const markerStart = m[1].length + (label ? label.length + m[3].length : 0);
  const cuts = [markerStart];
  let pos = markerStart + m[4].length + 2;
  for (let want = first + 1; want <= 99; want++) {
    const re = new RegExp("([.;:)\\]\u201d\"'*!?])([ \\t]+)(" + want + ")\\.[ \\t]+(?=[A-Z\u201c\"(*])", "g");
    re.lastIndex = pos;
    const f = re.exec(line);
    if (!f) break;
    const at = f.index + f[1].length + f[2].length;
    cuts.push(at);
    pos = at + String(want).length + 2;
  }
  if (cuts.length < 2) return null;
  const items = cuts.map((c, i) => line.slice(c, cuts[i + 1] ?? line.length).replace(/\s+$/, ""));
  return label ? [label, "", ...items] : items;
}

function listRepair(lines, note) {
  const done = [];
  let fence = null;
  let inList = false;        // a list is open: an item here continues it
  let blankBefore = false;
  const push = (l) => {
    if (l.trim() === "") { done.push(l); blankBefore = true; return; }
    if (LIST_START.test(l)) inList = true;
    else if (inList && /^ {2,}\S/.test(l)) { /* nested or continued item */ }
    else if (inList && !blankBefore) { /* lazy continuation of the item above */ }
    else inList = false;
    blankBefore = false;
    done.push(l);
  };
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (fence) {
      const close = l.match(/^ {0,3}(`{3,}|~{3,})\s*$/);
      if (close && close[1][0] === fence.ch && close[1].length >= fence.len) fence = null;
      done.push(l); continue;
    }
    const open = l.match(FENCE_OPEN);
    if (open) { fence = { ch: open[1][0], len: open[1].length }; inList = false; blankBefore = false; done.push(l); continue; }
    if (isPipeLine(l)) { inList = false; blankBefore = false; done.push(l); continue; }

    let parts = [l];
    const run = splitRun(l);
    if (run) { parts = run; note("list-run-split", i + 1); }
    for (const p of parts) {
      const m = p.match(ORDERED_START);
      if (m && Number(m[1]) !== 1 && !inList) {
        const prev = done.length ? done[done.length - 1] : "";
        if (prev.trim() !== "" && !NOT_PARAGRAPH.test(prev) && !isPipeLine(prev) && indentOf(prev) < 4) {
          push(""); note("list-blank-before", i + 1);
        }
      }
      push(p);
    }
  }
  return done;
}

/**
 * After parsing: does this paragraph look like a table that did NOT become one?
 * Two or more pipe-led lines, or a delimiter row, in a paragraph. The screen then
 * shows the lines as written, with a plain note, instead of one run-on paragraph.
 */
export function looksLikeBrokenTable(raw) {
  const lines = String(raw || "").split("\n");
  const pipeLines = lines.filter((l) => isPipeLine(l)).length;
  if (pipeLines >= 2) return true;
  return lines.some((l) => /\|\s*:?-{3,}:?\s*\|/.test(l));
}
