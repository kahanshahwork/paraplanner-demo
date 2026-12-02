/*
 * richText.js — turns a model reply into things the screen can draw.
 *
 * WHY THIS EXISTS. The chat used a hand-written markdown routine that knew
 * paragraphs, lists and code, and nothing else. A pipe table arrived as raw
 * `| a | b |` text, `---` printed as three dashes, and a model had no way to
 * give the client a picture.
 *
 * NOTHING HERE KNOWS WHAT A STATEMENT OF ADVICE CONTAINS. It never looks at a
 * heading, a word or a position. A table is whatever the markdown parser says is
 * a table; a figure is a fenced block whose tag is `chart` or `mermaid`. What the
 * model puts in them, and where, is the model's reasoning, not this file's.
 *
 * NOTHING IS DROPPED. Whatever cannot be drawn is shown as the text the model
 * wrote. A reply never loses content because it was malformed.
 */
import { marked, Parser } from "marked";
import DOMPurify from "dompurify";
import { repairMarkdown, looksLikeBrokenTable } from "./mdRepair.js";

export const FIGURE_KINDS = { chart: "chart", mermaid: "mermaid" };

const esc = (s) => String(s).replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[c]));

/* ── a table cell: `<br>` is a line break, a line starting "• " is a bullet and a
      line starting "1." is a numbered item. Everything else is inline markdown. ── */
const isBr = (t) => t.type === "html" && /^<br\s*\/?>$/i.test(t.raw.trim());

function startsWith(tokens, re) {
  const first = tokens[0];
  return first && first.type === "text" && re.test(first.raw);
}
function stripLead(tokens, re) {
  const t = tokens.slice();
  t[0] = { ...t[0], raw: t[0].raw.replace(re, ""), text: String(t[0].text ?? t[0].raw).replace(re, "") };
  if (t[0].tokens) t[0] = { ...t[0], tokens: undefined };
  return t;
}
const BULLET = /^\s*[•▪◦·]\s+|^\s*[-*]\s+/;
const NUMBER = /^\s*\d+[.)]\s+/;

/** A cell's tokens as blocks: [{kind:"p"|"ul"|"ol", lines:[inlineTokens]}]. */
export function cellBlocks(cellTokens) {
  const lines = [[]];
  for (const t of cellTokens || []) {
    if (isBr(t)) lines.push([]); else lines[lines.length - 1].push(t);
  }
  const blocks = [];
  let para = null;
  const push = (kind, line) => {
    const last = blocks[blocks.length - 1];
    if (kind !== "p" && last && last.kind === kind) last.lines.push(line);
    else blocks.push({ kind, lines: [line] });
  };
  for (const line of lines) {
    if (!line.length) { para = null; continue; }
    if (startsWith(line, BULLET)) { push("ul", stripLead(line, BULLET)); para = null; }
    else if (startsWith(line, NUMBER)) { push("ol", stripLead(line, NUMBER)); para = null; }
    else if (para) para.lines.push(line);
    else { para = { kind: "p", lines: [line] }; blocks.push(para); }
  }
  return blocks;
}

const inlineHtml = (tokens) => Parser.parseInline(tokens || []);

function cellHtml(cell) {
  const blocks = cellBlocks(cell.tokens);
  if (!blocks.length) return "";
  return blocks.map((b) => {
    if (b.kind === "p") return `<p>${b.lines.map(inlineHtml).join("<br>")}</p>`;
    const tag = b.kind;
    return `<${tag}>${b.lines.map((l) => `<li>${inlineHtml(l)}</li>`).join("")}</${tag}>`;
  }).join("");
}

export const cellText = (cell) => (cell.tokens || []).map((t) => (isBr(t) ? " " : (t.text ?? t.raw ?? ""))).join("").replace(/\s+/g, " ").trim();

/** A table whose whole header row is empty has no header worth drawing. */
export const headerIsEmpty = (tok) => tok.header.every((h) => !cellText(h));

const renderer = {
  heading({ tokens, depth }) {
    const n = Math.min(depth + 2, 6);           // # → h3 …, as the chat always did
    return `<h${n}>${Parser.parseInline(tokens)}</h${n}>`;
  },
  code({ text, lang }) {
    const l = (lang || "").trim().split(/\s/)[0];
    return `<div class="code-block"><div class="code-bar"><span>${esc(l) || "code"}</span>` +
      `<button class="code-copy" data-code="${encodeURIComponent(text)}">Copy</button></div>` +
      `<pre><code>${esc(text)}</code></pre></div>`;
  },
  link({ href, tokens }) {
    return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${Parser.parseInline(tokens)}</a>`;
  },
  // A PICTURE FROM ANOTHER WEBSITE IS NEVER LOADED. Loading one is a request to
  // that site, and a reply steered by text hidden in a client document could put
  // client details in the picture's address -- sent the moment the reply is drawn,
  // with no click. So a markdown image becomes a plain link the person can choose
  // to open. A picture held in the reply itself (data:image/...) is still shown.
  image({ href, text }) {
    const alt = esc(text || "");
    if (isInlineImage(href)) return `<img src="${esc(href)}" alt="${alt}">`;
    if (!/^https?:\/\//i.test(String(href || ""))) return alt;
    return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer" class="rt-image-link">` +
      `Image${alt ? `: ${alt}` : ""}</a>`;
  },
  table(tok) {
    const al = (i) => (tok.align[i] ? ` style="text-align:${tok.align[i]}"` : "");
    const head = headerIsEmpty(tok) ? "" :
      `<thead><tr>${tok.header.map((h, i) => `<th${al(i)}>${cellHtml(h)}</th>`).join("")}</tr></thead>`;
    const body = `<tbody>${tok.rows.map((r) =>
      `<tr>${r.map((c, i) => `<td${al(i)}>${cellHtml(c)}</td>`).join("")}</tr>`).join("")}</tbody>`;
    return `<div class="rt"><div class="rt-bar"><button class="rt-copy" type="button">Copy table</button></div>` +
      `<div class="rt-scroll"><table>${head}${body}</table></div></div>`;
  },
};
marked.use({ gfm: true, breaks: false, renderer });

/* ── WHAT A MODEL REPLY MAY CONTAIN ONCE IT IS HTML ─────────────────────────────
 * A reply is text from a model that has read client documents, and a document can
 * carry instructions written to the model ("prompt injection"). The model may
 * then write HTML of its own. DOMPurify already removes anything that runs code;
 * these rules also remove what can SEND something somewhere or DRESS UP the page:
 *
 *   - no tag that loads from elsewhere or posts (style, svg, math, media, frames,
 *     forms) -- an <img> from another site is turned into a plain link instead
 *   - no attribute that loads or posts (srcset, poster, background, action, ping)
 *   - an inline style only as the table alignment this file writes itself
 *     (text-align), never position, background or anything that could fake a
 *     button or cover the page
 *
 * The Content-Security-Policy the server sends is the second wall: even what got
 * past this could not load from, or send to, another website. */
const isInlineImage = (src) => /^data:image\/(png|jpe?g|gif|webp|bmp);/i.test(String(src || ""));
const SAFE_STYLE = /^\s*text-align\s*:\s*(left|right|center|justify)\s*;?\s*$/i;
const PURIFY = {
  ADD_ATTR: ["target"],
  FORBID_TAGS: ["style", "svg", "math", "video", "audio", "source", "picture", "track",
                "iframe", "frame", "frameset", "object", "embed", "form", "link", "meta",
                "base", "template", "dialog", "portal"],
  FORBID_ATTR: ["srcset", "poster", "background", "action", "formaction", "ping",
                "xlink:href", "lowsrc", "dynsrc", "longdesc"],
};

let hooked = false;
function hook() {
  if (hooked) return;
  hooked = true;
  DOMPurify.addHook("uponSanitizeAttribute", (node, data) => {
    if (data.attrName === "style" && !SAFE_STYLE.test(String(data.attrValue || ""))) {
      data.keepAttr = false;
    }
  });
  DOMPurify.addHook("afterSanitizeAttributes", (n) => {
    if (n.tagName === "A") { n.setAttribute("target", "_blank"); n.setAttribute("rel", "noopener noreferrer"); }
    if (n.tagName === "INPUT" && String(n.getAttribute("type") || "").toLowerCase() !== "checkbox") {
      n.remove();                                   // only the task-list tick box is ever written
      return;
    }
    if (n.tagName === "IMG") {
      const src = n.getAttribute("src") || "";
      if (isInlineImage(src)) return;
      const doc = n.ownerDocument;
      const alt = n.getAttribute("alt") || "";
      if (/^https?:\/\//i.test(src)) {
        const a = doc.createElement("a");
        a.setAttribute("href", src);
        a.setAttribute("target", "_blank");
        a.setAttribute("rel", "noopener noreferrer");
        a.setAttribute("class", "rt-image-link");
        a.textContent = alt ? `Image: ${alt}` : "Image";
        n.replaceWith(a);
      } else {
        n.replaceWith(doc.createTextNode(alt));
      }
    }
  });
}

export function sanitize(html) {
  hook();
  return DOMPurify.sanitize(html, PURIFY);
}

/** Top-level tokens of a reply. */
export function lexDoc(text, streaming = false) {
  // Model output is repaired before it is parsed: a table whose delimiter row has the
  // wrong number of cells, a missing blank line, full-width pipes, an unclosed figure
  // fence. Valid text comes back unchanged. Never throws: on any fault, parse as written.
  let src = String(text || "");
  try { src = repairMarkdown(src, { streaming }).text; } catch { /* parse as written */ }
  return marked.lexer(src);
}

const figureKind = (tok) => {
  if (tok.type !== "code") return null;
  const tag = (tok.lang || "").trim().split(/\s/)[0].toLowerCase();
  return FIGURE_KINDS[tag] || null;
};
export { figureKind };

const closedFence = (raw) => /\n {0,3}(`{3,}|~{3,})[ \t]*\n?$/.test(raw.replace(/\s+$/, "") + "\n") &&
  raw.trimEnd().split("\n").length > 1;

/**
 * Blocks to draw, in order: {type:"html"|"figure"|"pending", …}.
 * `streaming` matters for one thing only: a figure whose closing fence has not
 * arrived yet is a half-written description, so it waits instead of flashing
 * as an error.
 */
export function toBlocks(text, streaming = false) {
  const tokens = lexDoc(text, streaming);
  const links = tokens.links;
  const blocks = [];
  let buf = [];
  const flush = () => {
    if (!buf.length) return;
    const chunk = buf; chunk.links = links; buf = [];
    const html = marked.parser(chunk);
    if (html.trim()) blocks.push({ type: "html", html: sanitize(html) });
  };
  tokens.forEach((tok, i) => {
    const kind = figureKind(tok);
    const last = i === tokens.length - 1;
    // Text that is still a table after repair (it did not parse as one): show the lines
    // as written with a notice, never as one run-on paragraph of pipes. A reply that is
    // still arriving may be half a table, so its last paragraph waits.
    if (!kind && tok.type === "paragraph" && !(streaming && last) && looksLikeBrokenTable(tok.raw)) {
      flush();
      blocks.push({ type: "broken-table", raw: tok.raw.replace(/\s+$/, "") });
      return;
    }
    if (!kind) { buf.push(tok); return; }
    flush();
    if (streaming && last && !closedFence(tok.raw)) blocks.push({ type: "pending", kind });
    else blocks.push({ type: "figure", kind, source: tok.text, key: `${kind}:${tok.text.length}:${i}` });
  });
  flush();
  return blocks;
}

/**
 * A case-bound reply used to be stored whole, separators and all. New replies
 * arrive already split; this reads the old ones the same way so no chat that
 * exists today shows the trace.
 */
export function splitArtefacts(text) {
  const s = String(text || "");
  const m1 = s.match(/^===ISSUE_SUMMARY===[ \t]*$/m);
  const m2 = s.match(/^===TRACE===[ \t]*$/m);
  if (!m1 && !m2) return { document: s, issues: "", separated: false };
  const cut1 = m1 ? m1.index : Infinity;
  const cut2 = m2 ? m2.index : Infinity;
  const first = Math.min(cut1, cut2);
  const document = s.slice(0, first).trim();
  let issues = "";
  if (m1) {
    const from = m1.index + m1[0].length;
    const to = m2 && m2.index > m1.index ? m2.index : s.length;
    issues = s.slice(from, to).trim();
  }
  return { document, issues, separated: true };
}
