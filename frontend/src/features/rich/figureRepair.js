/*
 * figureRepair.js — puts a figure the model wrote badly right, or says it cannot.
 *
 * WHY THIS EXISTS. A diagram or chart block the renderer rejects used to be shown
 * as an error with the model's raw code under it. That is the wrong thing to put
 * in front of a client document, and the cause is always a slip of syntax in text
 * the model wrote, not anything about the client.
 *
 * THE RULE THAT GOVERNS EVERY LINE HERE. A repair may change SYNTAX ONLY. The
 * words, the numbers and the links of the figure must come out exactly as the
 * model wrote them. A figure that draws but shows a different picture is worse
 * than one that does not draw, so no repair is accepted on the strength of
 * "it parses". It is accepted when BOTH hold:
 *
 *    1. the real parser accepts it (Mermaid's own `parse`, or `parseChart`); and
 *    2. sameMeaning(original, repaired) — the same words in the same order, the
 *       same numbers, the same number of links, the same direction.
 *
 * The parser is the judge of (1); this file never guesses whether something is
 * valid. Rules run first (free, instant, no model). What they cannot fix goes to a
 * model that is allowed to touch syntax only, and its answer is held to the same
 * two tests here before anything is shown or stored. A figure that fails both is
 * not drawn: no placeholder, no error text.
 *
 * Nothing in this file imports Mermaid. The caller passes `parse`, so the browser
 * and the Node tests use the same code against the same parser.
 */
import { parseChart } from "./chart.js";

/* ───────────────────────── Mermaid: headers ───────────────────────── */

// canonical spelling → the form Mermaid detects (it is case-sensitive)
const HEADERS = [
  "flowchart", "graph", "sequenceDiagram", "classDiagram", "stateDiagram-v2", "stateDiagram",
  "erDiagram", "gantt", "pie", "journey", "mindmap", "timeline", "quadrantChart",
  "xychart-beta", "gitGraph", "requirementDiagram", "sankey-beta", "block-beta",
];
const HEADER_KEY = new Map(HEADERS.map((h) => [h.toLowerCase().replace(/[^a-z0-9]/g, ""), h]));
// slips seen in practice (and their obvious relatives) that edit distance alone would not catch
const HEADER_ALIAS = new Map([
  ["flowgraph", "flowchart"], ["flowchat", "flowchart"], ["flowdiagram", "flowchart"],
  ["flow", "flowchart"], ["flowchartdiagram", "flowchart"], ["graphchart", "graph"],
  ["sequence", "sequenceDiagram"], ["sequencediagramm", "sequenceDiagram"],
  ["classdiagrams", "classDiagram"], ["class", "classDiagram"],
  ["statechart", "stateDiagram-v2"], ["state", "stateDiagram-v2"],
  ["erdiagrams", "erDiagram"], ["er", "erDiagram"], ["gannt", "gantt"], ["piechart", "pie"],
  ["usejourney", "journey"], ["mindmaps", "mindmap"], ["gitgraphs", "gitGraph"],
]);
const DIRECTIONS = /^(TD|TB|BT|LR|RL)$/i;

function lev(a, b) {
  const m = a.length, n = b.length;
  if (Math.abs(m - n) > 2) return 3;
  let prev = Array.from({ length: n + 1 }, (_, j) => j);
  for (let i = 1; i <= m; i++) {
    const cur = [i];
    for (let j = 1; j <= n; j++) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    prev = cur;
  }
  return prev[n];
}

/** What a header word was meant to be, or null when it is not a header word at all. */
function headerFor(word) {
  const key = String(word).toLowerCase().replace(/[^a-z0-9]/g, "");
  if (!key) return null;
  if (HEADER_KEY.has(key)) return HEADER_KEY.get(key);
  if (HEADER_ALIAS.has(key)) return HEADER_ALIAS.get(key);
  if (key.length < 4) return null;                         // too short to guess from
  const tol = key.length <= 5 ? 1 : 2;
  let best = null, bestD = 99, tie = false;
  for (const [k, h] of HEADER_KEY) {
    const d = lev(key, k);
    if (d < bestD) { best = h; bestD = d; tie = false; } else if (d === bestD) tie = true;
  }
  return bestD <= tol && !tie ? best : null;
}

const FM_RE = /^\s*---[ \t]*\n[\s\S]*?\n---[ \t]*(?:\n|$)/;
/** The front matter (kept verbatim) and the diagram text after it. */
function splitFm(source) {
  const m = String(source).match(FM_RE);
  return m ? { prefix: m[0], body: String(source).slice(m[0].length) } : { prefix: "", body: String(source) };
}

/** Index of the first line that is neither blank nor a %% comment, or -1. */
function firstContentLine(lines) {
  return lines.findIndex((l) => l.trim() && !/^\s*%%/.test(l));
}

/** The header word(s) of a line and how many words they span: "flow chart TD" → "flow chart", 2. */
function headWords(line) {
  const words = line.trim().split(/\s+/);
  const one = words[0].replace(/[;:]+$/, "");
  const two = words.length > 1 ? (words[0] + words[1]).replace(/[;:]+$/, "") : "";
  // "flow chart" / "sequence Diagram": two words that are one header. Only when the first word on its
  // own is not already an exact header ("graph TD" must stay "graph" + "TD").
  const exactOne = HEADER_KEY.has(one.toLowerCase().replace(/[^a-z0-9]/g, ""));
  if (two && !exactOne && (HEADER_KEY.has(two.toLowerCase().replace(/[^a-z0-9]/g, "")) || HEADER_ALIAS.has(two.toLowerCase().replace(/[^a-z0-9]/g, ""))))
    return { n: 2, word: words[0] + words[1] };
  return { n: 1, word: one };
}

const ARROW = /[-=~.]{2,}[>xo)]?|[-=]>>?|<[-=]+>?|[→⟶⇒➔➜]/g;
const arrowCount = (t) => (String(t).match(ARROW) || []).length;
const HAS_FLOW_ARROW = /(-->|---|==>|-\.->|--[xo]\s|~~~|[\u2192\u27F6\u21D2\u2794\u279C])/;
// a lone "->" is a flowchart's arrow only where the nodes are drawn with brackets; in a sequence diagram it is valid as it stands
const looksFlow = (t) => HAS_FLOW_ARROW.test(t) || (/\s->\s/.test(t) && /[\p{L}\p{N}_][[({]/u.test(t));
const HAS_SEQ = /(->>|-->>|\bparticipant\b|\bactor\b)/;

/* ───────────────────────── Mermaid: labels ───────────────────────── */

const OPENERS = [  // longest first
  ["[[", "]]"], ["[(", ")]"], ["[/", "/]"], ["[\\", "\\]"], ["((", "))"], ["([", "])"], ["{{", "}}"],
  ["[", "]"], ["(", ")"], ["{", "}"],
];

/**
 * Split one flowchart line into plain stretches and label stretches, so a rule can
 * touch the text inside a label without touching the syntax around it.
 *   → [{ k:"s", t }, { k:"l", open, close, t }, { k:"e", t } (edge label between |…|), …]
 * A label's text is what sits between its opener and its closer. Quoted strings
 * are skipped whole. Brackets inside a label are matched by depth, so
 * A[Estate (net)] and A(Estate (net)) both come out right.
 */
function scanLine(line) {
  const out = []; let buf = ""; let i = 0;
  const flush = () => { if (buf) { out.push({ k: "s", t: buf }); buf = ""; } };
  const skipQuoted = (j) => { const q = line.indexOf('"', j + 1); return q < 0 ? -1 : q + 1; };
  while (i < line.length) {
    const ch = line[i];
    if (ch === '"') {                                       // a quoted string outside any label (e.g. subgraph "x")
      const j = skipQuoted(i);
      if (j < 0) { buf += line.slice(i); break; }
      buf += line.slice(i, j); i = j; continue;
    }
    if (ch === "|") {                                       // edge label  -->|text|
      const j = line.indexOf("|", i + 1);
      if (j > i) { flush(); out.push({ k: "e", t: line.slice(i + 1, j) }); i = j + 1; continue; }
    }
    const prevId = i > 0 && /[\p{L}\p{N}_]/u.test(line[i - 1]);   // a label opens right after a node id
    const op = prevId ? OPENERS.find(([o]) => line.startsWith(o, i)) : null;
    if (op) {
      const [open, close] = op;
      let end = -1;                                          // index of the first char of the closer
      if (open.length === 1) {                               // [ ] ( ) { }: match by depth
        let depth = 1, j = i + 1;
        while (j < line.length) {
          const c = line[j];
          if (c === '"') { const q = skipQuoted(j); if (q < 0) break; j = q; continue; }
          if (c === open) depth++;
          else if (c === close) { depth--; if (depth === 0) { end = j; break; } }
          j++;
        }
      } else {                                               // [[ ]] ((…)) [( )] etc.: the last closer of a run
        let j = i + open.length;
        while (j < line.length) {
          if (line[j] === '"') { const q = skipQuoted(j); if (q < 0) break; j = q; continue; }
          if (line.startsWith(close, j)) {
            let k = j;
            while (line.startsWith(close, k + 1) && line[k + close.length] === close[close.length - 1]) k++;
            end = k; break;
          }
          j++;
        }
      }
      if (end > 0) {
        flush();
        out.push({ k: "l", open, close, t: line.slice(i + open.length, end) });
        i = end + close.length; continue;
      }
    }
    buf += ch; i++;
  }
  flush();
  return out;
}

const RISKY = /[()[\]{}"'&;:%#\\<>`@!]|^\s*[-*+\d]+[.)]?\s|\b(end|graph|subgraph|style|class|click)\b/i;
const quoteText = (t) => (/^\s*".*"\s*$/s.test(t) ? t : `"${t.replace(/"/g, "#quot;")}"`);

const isFlow = (code) => { const ls = code.split("\n"); const i = firstContentLine(ls); return i >= 0 && /^(flowchart|graph)\b/.test(ls[i].trim()); };

function mapLabels(code, { which, onlyRisky }) {
  if (!isFlow(code)) return code;                           // sequence, class, state… keep their own label syntax
  return code.split("\n").map((line) => {
    if (/^\s*%%/.test(line)) return line;
    // lines that are not edges/nodes at all
    if (/^\s*(classDef|class|style|linkStyle|click|direction|accTitle|accDescr)\b/.test(line)) return line;
    return scanLine(line).map((seg) => {
      if (seg.k === "s") return seg.t;
      if (seg.k === "e") return which.edge && (!onlyRisky || RISKY.test(seg.t)) ? `|${quoteText(seg.t)}|` : `|${seg.t}|`;
      const q = which.node && (!onlyRisky || RISKY.test(seg.t)) ? quoteText(seg.t) : seg.t;
      return `${seg.open}${q}${seg.close}`;
    }).join("");
  }).join("\n");
}

/* ───────────────────────── Mermaid: the rules ───────────────────────── */

// Each rule: text → text. Pure, idempotent, never adds or drops a word.
const MERMAID_RULES = [
  { name: "clean", run: (t) => {
    let s = t.replace(/\uFEFF/g, "").replace(/[\u200B-\u200D\u2060]/g, "").replace(/\u00A0/g, " ").replace(/\r\n?/g, "\n");
    const ls = s.split("\n");
    while (ls.length && !ls[0].trim()) ls.shift();
    for (let guard = 0; guard < 4; guard++) {                                       // fences inside the fence
      while (ls.length && !ls[0].trim()) ls.shift();
      while (ls.length && !ls[ls.length - 1].trim()) ls.pop();
      if (ls.length && /^\s*`{3,}\s*(mermaid)?\s*$/i.test(ls[0])) ls.shift();
      else if (ls.length && /^\s*`{3,}\s*$/.test(ls[ls.length - 1])) ls.pop();
      else if (ls.length && /^\s*mermaid\s*$/i.test(ls[0])) ls.shift();            // a stray language label
      else break;
    }
    return ls.join("\n");
  } },
  { name: "header", run: (t) => {
    const ls = t.split("\n"); const i = firstContentLine(ls);
    if (i < 0) return t;
    const first = ls[i].trim();
    const { n, word } = headWords(first);
    const canon = headerFor(word);
    if (!canon || (n === 1 && canon === word)) return t;                  // not a header word, or already exact
    if (HAS_FLOW_ARROW.test(first) || /[[({]/.test(word)) return t;   // a node or edge line, not a header
    const rest = first.split(/\s+/).slice(n).join(" ");
    ls[i] = canon + (rest ? " " + rest : "");
    return ls.join("\n");
  } },
  { name: "add-header", run: (t) => {
    const ls = t.split("\n"); const i = firstContentLine(ls);
    if (i < 0) return t;
    const first = ls[i].trim().replace(/;$/, "");
    if (DIRECTIONS.test(first)) { ls[i] = `flowchart ${first.toUpperCase()}`; return ls.join("\n"); }
    const w = headWords(first).word;
    if (headerFor(w) && !HAS_FLOW_ARROW.test(first) && !/[[({]/.test(w)) return t;   // some header is there (the header rule handles a typo)
    if (HAS_SEQ.test(t) || !looksFlow(t)) return t;   // only where it is plainly a flowchart
    ls.splice(i, 0, "flowchart TD");                             // Mermaid's own default direction
    return ls.join("\n");
  } },
  { name: "single-dash-arrow", run: (t) => {
    const ls = t.split("\n"); const i = firstContentLine(ls);
    if (i < 0 || !/^(flowchart|graph)\b/.test(ls[i].trim())) return t;
    return ls.map((l, k) => k === i ? l : scanLine(l).map((s) => (s.k === "s" ? s.t.replace(/(\s)->(\s)/g, "$1-->$2") : s.k === "e" ? `|${s.t}|` : `${s.open}${s.t}${s.close}`)).join("")).join("\n");
  } },
  { name: "unicode-arrow", run: (t) => !isFlow(t) ? t : t.split("\n").map((l) => scanLine(l).map((s) => (s.k === "s" ? s.t.replace(/\s*[→⟶⇒➔➜]\s*/g, " --> ") : s.k === "e" ? `|${s.t}|` : `${s.open}${s.t}${s.close}`)).join("")).join("\n") },
  { name: "curly-quotes", run: (t) => t
      .replace(/([[({|])\s*[\u201C\u201D\u201E\u201F]/g, '$1"')
      .replace(/[\u201C\u201D\u201E\u201F]\s*([\])}|])/g, '"$1') },
  { name: "quote-risky-labels", run: (t) => mapLabels(t, { which: { node: true, edge: true }, onlyRisky: true }) },
  { name: "quote-all-labels", run: (t) => mapLabels(t, { which: { node: true, edge: true }, onlyRisky: false }) },
];

/* ───────────────────────── Chart: the rules ───────────────────────── */

/** Apply `fn` only to the stretches of JSON-ish text that are outside strings. */
function outsideStrings(text, fn) {
  let out = "", plain = "", i = 0;
  while (i < text.length) {
    const c = text[i];
    if (c === '"' || c === "'") {
      let j = i + 1;
      while (j < text.length && text[j] !== c) j += text[j] === "\\" ? 2 : 1;
      out += fn(plain); plain = "";
      out += text.slice(i, j + 1); i = j + 1; continue;
    }
    plain += c; i++;
  }
  return out + fn(plain);
}

const CHART_RULES = [
  { name: "clean", run: (t) => t.replace(/^\uFEFF/, "").replace(/[\u200B-\u200D\u2060]/g, "").replace(/\u00A0/g, " ").trim() },
  { name: "extract-object", run: (t) => {
    const a = t.indexOf("{"); const b = t.lastIndexOf("}");
    return a >= 0 && b > a ? t.slice(a, b + 1) : t;       // prose or a stray fence around the JSON
  } },
  { name: "literals", run: (t) => outsideStrings(t, (p) => p
      .replace(/\bNone\b/g, "null").replace(/\bTrue\b/g, "true").replace(/\bFalse\b/g, "false")
      .replace(/\b(?:NaN|undefined|Infinity|-Infinity)\b/g, "null")) },
  { name: "bare-keys", run: (t) => outsideStrings(t, (p) => p.replace(/([{,]\s*)([A-Za-z_]\w*)(\s*:)/g, '$1"$2"$3')) },
  { name: "numeric-strings", run: (t) => t.replace(/"(-?\d+(?:\.\d+)?)"(\s*[,\]])/g, "$1$2") },
];

/* ───────────────────────── meaning ───────────────────────── */

const strip = (s) => String(s).replace(/<[^>]*>/g, " ").replace(/&[a-z#0-9]+;|#[a-z]+;/gi, " ");

/** Mermaid: the words in order, the link count and the direction — header word excluded. */
function mermaidSignature(source) {
  const { prefix, body: raw } = splitFm(source);
  const ls = MERMAID_RULES[0].run(raw).split("\n");      // fence lines, a stray language label, a BOM are syntax, not words
  const i = firstContentLine(ls);
  let dir = "";
  if (i >= 0) {
    const first = ls[i].trim().replace(/;$/, "");
    const { n, word } = headWords(first);
    const rest = first.split(/\s+/).slice(n);
    if (headerFor(word) || DIRECTIONS.test(first)) {
      dir = (DIRECTIONS.test(first) ? first : rest.find((w) => DIRECTIONS.test(w)) || "").toUpperCase().replace("TB", "TD");
      ls.splice(i, 1);
    }
  }
  const text = strip(prefix + ls.join("\n"));
  const words = (text.toLowerCase().match(/[\p{L}\p{N}]+/gu) || []);
  return { words, arrows: arrowCount(ls.join("\n")), dir };
}

/** Chart: every string VALUE and every number, in order. Keys and JSON punctuation are syntax. */
function chartSignature(source) {
  const s = String(source); const vals = []; let i = 0;
  while (i < s.length) {
    const c = s[i];
    if (c === '"' || c === "'") {
      let j = i + 1;
      while (j < s.length && s[j] !== c) j += s[j] === "\\" ? 2 : 1;
      const str = s.slice(i + 1, j);
      const isKey = /^\s*:/.test(s.slice(j + 1));
      if (!isKey) {
        const t = str.replace(/\s+/g, " ").trim();
        vals.push(/^-?\d+(?:\.\d+)?$/.test(t) ? "n:" + Number(t) : "s:" + t.toLowerCase());   // "100" and 100 read the same
      }
      i = j + 1; continue;
    }
    const m = s.slice(i).match(/^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/);
    if (m && !/[\w"]/.test(s[i - 1] || " ")) { vals.push("n:" + Number(m[0])); i += m[0].length; continue; }
    i++;
  }
  return vals;
}

/** True when `repaired` says exactly what `original` said. */
export function sameMeaning(kind, original, repaired) {
  if (kind === "chart") {
    const a = chartSignature(original), b = chartSignature(repaired);
    return a.length === b.length && a.every((v, k) => v === b[k]);
  }
  const a = mermaidSignature(original), b = mermaidSignature(repaired);
  if (a.arrows !== b.arrows) return false;
  if (a.dir && b.dir && a.dir !== b.dir) return false;
  if (a.dir && !b.dir) return false;
  return a.words.length === b.words.length && a.words.every((w, k) => w === b.words[k]);
}

/* ───────────────────────── the repair itself ───────────────────────── */

/** Every subset of the rules, fewest rules first, each applied in the fixed order. */
function* subsets(rules) {
  const n = rules.length; const all = [];
  for (let m = 1; m < 1 << n; m++) all.push(m);
  const bits = (m) => { let c = 0; while (m) { c += m & 1; m >>= 1; } return c; };
  all.sort((x, y) => bits(x) - bits(y) || x - y);
  for (const m of all) yield rules.filter((_, k) => m & (1 << k));
}

/**
 * Rule repair. `parse(source)` must resolve for a source that draws and reject for
 * one that does not (for Mermaid, the real `mermaid.parse`; for a chart, parseChart).
 * Resolves { ok:true, source, rules:[names] } or { ok:false }.
 */
export async function ruleRepair(kind, source, parse) {
  const original = String(source);
  const rules = kind === "chart" ? CHART_RULES : MERMAID_RULES;
  const seen = new Set([original]);
  for (const set of subsets(rules)) {
    let cand = kind === "chart" ? original : splitFm(original).body;
    for (const r of set) cand = r.run(cand);
    const full = kind === "chart" ? cand : splitFm(original).prefix + cand;
    if (seen.has(full)) continue;
    seen.add(full);
    if (!full.trim()) continue;
    if (!sameMeaning(kind, original, full)) continue;       // cheap, and runs before the parser
    try { await parse(full); } catch { continue; }
    return { ok: true, source: full, rules: set.map((r) => r.name) };
  }
  return { ok: false };
}

/**
 * A candidate from the model: the same two tests, plus it must differ from what was
 * tried (a model that hands back the broken text unchanged has repaired nothing).
 */
export async function verifyCandidate(kind, original, candidate, parse) {
  const cand = String(candidate ?? "").trim();
  if (!cand || cand === String(original).trim()) return false;
  if (!sameMeaning(kind, original, cand)) return false;
  try { await parse(cand); return true; } catch { return false; }
}

/** The parser a chart goes through, in the shape ruleRepair/verifyCandidate expect. */
export async function parseChartStrict(source) {
  const p = parseChart(source);
  if (!p.ok) throw new Error(p.error);
  return p;
}

/* ───────────────────────── finding a figure in a message ───────────────────────── */

const FENCE_OPEN = /^( {0,3})(`{3,}|~{3,})\s*([A-Za-z0-9_-]*)[^\n]*$/;

/** [{ kind, start, end, inner }] for every ```mermaid / ```chart fence in `text`; start/end bound the inner text. */
export function figureFences(text) {
  const lines = String(text).split("\n"); const out = [];
  let pos = 0, i = 0;
  while (i < lines.length) {
    const m = lines[i].match(FENCE_OPEN);
    if (m) {
      const fence = m[2], tag = m[3].toLowerCase();
      const innerStart = pos + lines[i].length + 1;
      let j = i + 1, p = innerStart;
      while (j < lines.length) {
        const t = lines[j].trim();
        if (t.startsWith(fence[0].repeat(fence.length)) && /^[`~]+$/.test(t)) break;
        p += lines[j].length + 1; j++;
      }
      if (tag === "mermaid" || tag === "chart") {
        out.push({ kind: tag, start: innerStart, end: Math.max(innerStart, p - 1), inner: String(text).slice(innerStart, Math.max(innerStart, p - 1)) });
      }
      for (let k = i; k <= j && k < lines.length; k++) pos += lines[k].length + 1;
      i = j + 1; continue;
    }
    pos += lines[i].length + 1; i++;
  }
  return out;
}

const norm = (s) => String(s).replace(/\r\n?/g, "\n").trim();

/**
 * `text` with the figure whose source is `original` replaced by `repaired`; null when
 * no such figure is in the text. Only the inside of a mermaid/chart fence is ever
 * touched, so a repair cannot reach into the rest of the document.
 */
export function replaceFigure(text, kind, original, repaired) {
  const want = norm(original);
  let out = String(text), hit = false;
  const fs = figureFences(out).filter((f) => f.kind === kind && norm(f.inner) === want);
  for (const f of fs.reverse()) { out = out.slice(0, f.start) + String(repaired).trim() + out.slice(f.end); hit = true; }
  return hit ? out : null;
}
