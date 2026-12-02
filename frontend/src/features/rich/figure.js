/*
 * figure.js — one pipeline for every figure, whatever it will be used for.
 *
 *   renderFigure(kind, source)  → { ok, svg, width, height, title, caption } | { ok:false, error }
 *   svgToPng(svg, opts)         → { blob, width, height }
 *
 * The screen, "Copy as image", "Download PNG" and the Word export all go through
 * these two, so a figure looks the same everywhere.
 *
 * A figure the parser rejects is first put right by rules (figureRepair.js), which
 * change syntax only and are held to "says exactly what the model said". The result
 * then carries `repaired`, so a caller can store the corrected text. A figure the
 * rules cannot fix comes back as { ok:false, repairable:true, detail } and the screen
 * decides what to do next (ask for a repair, or draw nothing). It is never shown as
 * an error with the model's code under it.
 */
import { parseChart, chartSvg } from "./chart";
import { ruleRepair, verifyCandidate, parseChartStrict } from "./figureRepair";

const cache = new Map();

/* ── mermaid: loaded on first use, never at startup (it is large) ── */
let mermaidP = null;
let queue = Promise.resolve();
function loadMermaid() {
  if (!mermaidP) {
    mermaidP = import("mermaid").then((m) => {
      const mm = m.default;
      mm.initialize({
        startOnLoad: false,
        securityLevel: "strict",
        theme: "base",
        // Plain SVG text, not HTML inside <foreignObject>: the latter cannot be
        // turned into a picture for the clipboard or a Word file.
        htmlLabels: false,
        flowchart: { htmlLabels: false, curve: "basis", padding: 14 },
        fontFamily: "'Segoe UI', system-ui, -apple-system, Arial, sans-serif",
        themeVariables: {
          background: "#ffffff", primaryColor: "#eef3fb", primaryBorderColor: "#2a78d6",
          primaryTextColor: "#0a0a0c", secondaryColor: "#fdf1ea", tertiaryColor: "#eaf7f2",
          lineColor: "#5b5b60", textColor: "#0a0a0c", fontSize: "15px",
        },
      });
      return mm;
    });
  }
  return mermaidP;
}
let nextId = 0;
/** Run `fn` after everything already queued: Mermaid's render is not re-entrant. */
function serial(fn) {
  const p = queue.then(fn, fn);
  queue = p.catch(() => {});
  return p;
}
const parseMm = (mm) => async (src) => { await mm.parse(splitFrontMatter(src).code); };   // throws on bad syntax

/** Draw `source`; when Mermaid rejects it, try the rules. Resolves { svg, source, rules } or throws. */
function renderMermaid(source) {
  return serial(async () => {
    const mm = await loadMermaid();
    let use = source, rules = [];
    try { await parseMm(mm)(use); }
    catch (first) {
      const r = await ruleRepair("mermaid", source, parseMm(mm));
      if (!r.ok) { const e = new Error(String(first?.message || first)); e.repairable = true; throw e; }
      use = r.source; rules = r.rules;
    }
    const { svg } = await mm.render(`ppmm${++nextId}`, splitFrontMatter(use).code);
    return { svg, source: use, rules };
  });
}

/**
 * Would a repair a model proposed be accepted? Same two tests the rules answer to:
 * the real parser takes it, and it says exactly what the original said.
 */
export async function verifyModelRepair(kind, original, candidate) {
  if (kind === "chart") return verifyCandidate("chart", original, candidate, parseChartStrict);
  const mm = await loadMermaid();
  return serial(() => verifyCandidate("mermaid", original, candidate, parseMm(mm)));
}

/** `title:` and `caption:` from leading front matter; the rest is left alone. */
export function splitFrontMatter(src) {
  const m = String(src).match(/^\s*---[ \t]*\n([\s\S]*?)\n---[ \t]*(?:\n|$)/);
  if (!m) return { title: "", caption: "", code: String(src).trim() };
  let title = "", caption = "";
  const kept = [];
  for (const line of m[1].split("\n")) {
    const t = line.match(/^\s*title\s*:\s*(.*)$/i);
    const c = line.match(/^\s*caption\s*:\s*(.*)$/i);
    const unq = (v) => v.trim().replace(/^(["'])(.*)\1$/, "$2");
    if (t) title = unq(t[1]); else if (c) caption = unq(c[1]); else kept.push(line);
  }
  const rest = String(src).slice(m[0].length);
  const fm = kept.some((l) => l.trim()) ? `---\n${kept.join("\n")}\n---\n` : "";
  return { title, caption, code: (fm + rest).trim() };
}

/** Numeric width/height and xmlns, so the SVG can be drawn on a canvas. */
export function normalizeSvg(svg) {
  let w = 0, h = 0;
  const vb = svg.match(/viewBox="([\d.\-\s,]+)"/);
  if (vb) { const p = vb[1].trim().split(/[\s,]+/).map(Number); w = p[2]; h = p[3]; }
  if (!w || !h) {
    const mw = svg.match(/<svg[^>]*\swidth="([\d.]+)(?:px)?"/), mh = svg.match(/<svg[^>]*\sheight="([\d.]+)(?:px)?"/);
    w = mw ? +mw[1] : 720; h = mh ? +mh[1] : 400;
  }
  w = Math.ceil(w); h = Math.ceil(h);
  let out = svg.replace(/<svg\b([^>]*)>/, (full, attrs) => {
    let a = attrs.replace(/\s(width|height)="[^"]*"/g, "").replace(/\sstyle="[^"]*"/, "");
    if (!/xmlns=/.test(a)) a += ' xmlns="http://www.w3.org/2000/svg"';
    return `<svg${a} width="${w}" height="${h}">`;
  });
  return { svg: out, width: w, height: h };
}

const firstLines = (e) => String(e?.message || e).split("\n").slice(0, 3).join("\n").slice(0, 400);

export async function renderFigure(kind, source) {
  const key = `${kind}\u0000${source}`;
  if (cache.has(key)) return cache.get(key);
  let res;
  try {
    if (kind === "chart") {
      let p = parseChart(source), use = source, rules = [];
      if (!p.ok) {
        const r = await ruleRepair("chart", source, parseChartStrict);
        if (r.ok) { use = r.source; rules = r.rules; p = parseChart(use); }
      }
      if (!p.ok) res = { ok: false, error: p.error, detail: p.error, repairable: true };
      else {
        const n = normalizeSvg(chartSvg(p.spec));
        res = { ok: true, ...n, title: p.spec.title, caption: p.spec.caption, ...(rules.length ? { repaired: { source: use, rules } } : {}) };
      }
    } else {
      const fm = splitFrontMatter(source);
      if (!fm.code) res = { ok: false, error: "the diagram is empty", detail: "", repairable: false };
      else {
        const m = await renderMermaid(source);
        const fm2 = splitFrontMatter(m.source);
        res = { ok: true, ...normalizeSvg(m.svg), title: fm2.title, caption: fm2.caption, ...(m.rules.length ? { repaired: { source: m.source, rules: m.rules } } : {}) };
      }
    }
  } catch (e) {
    res = { ok: false, error: String(e?.message || e).split("\n")[0].slice(0, 200), detail: firstLines(e), repairable: e?.repairable !== false };
  }
  cache.set(key, res);
  return res;
}

/* ── picture ── */
function lines(ctx, textStr, maxW) {
  const out = []; let cur = "";
  for (const w of String(textStr).split(/\s+/)) {
    const t = cur ? `${cur} ${w}` : w;
    if (ctx.measureText(t).width > maxW && cur) { out.push(cur); cur = w; } else cur = t;
  }
  if (cur) out.push(cur);
  return out;
}

/**
 * The figure as a PNG. With `title`/`caption` they are drawn into the picture,
 * for the clipboard and downloads, where a picture on its own would lose what
 * it is for. Word gets the bare picture and carries title and caption as text.
 */
export async function svgToPng(svg, { scale = 2, title = "", caption = "", maxWidth = 0 } = {}) {
  const { svg: s, width, height } = normalizeSvg(svg);
  const img = new Image();
  img.decoding = "async";
  const url = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(s);
  await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error("the figure could not be turned into a picture")); img.src = url; });
  const pad = title || caption ? 20 : 0;
  const fit = maxWidth && width > maxWidth ? maxWidth / width : 1;
  const iw = width * fit, ih = height * fit;
  const W = Math.max(iw + pad * 2, 0);
  const probe = document.createElement("canvas").getContext("2d");
  const FONT = "'Segoe UI', system-ui, Arial, sans-serif";
  probe.font = `600 17px ${FONT}`;
  const tl = title ? lines(probe, title, W - pad * 2) : [];
  probe.font = `italic 13.5px ${FONT}`;
  const cl = caption ? lines(probe, caption, W - pad * 2) : [];
  const top = tl.length ? tl.length * 23 + 10 : 0;
  const bottom = cl.length ? cl.length * 19 + 12 : 0;
  const H = ih + top + bottom + pad * 2;
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(W * scale); canvas.height = Math.round(H * scale);
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, W, H);
  let y = pad;
  if (tl.length) { ctx.fillStyle = "#0a0a0c"; ctx.font = `600 17px ${FONT}`; ctx.textBaseline = "top"; tl.forEach((l, i) => ctx.fillText(l, pad, y + i * 23)); y += top; }
  ctx.drawImage(img, pad, y, iw, ih); y += ih;
  if (cl.length) { y += 12; ctx.fillStyle = "#5b5b60"; ctx.font = `italic 13.5px ${FONT}`; ctx.textBaseline = "top"; cl.forEach((l, i) => ctx.fillText(l, pad, y + i * 19)); }
  const blob = await new Promise((res, rej) => canvas.toBlob((b) => (b ? res(b) : rej(new Error("picture could not be made"))), "image/png"));
  return { blob, width: Math.round(W), height: Math.round(H) };
}
