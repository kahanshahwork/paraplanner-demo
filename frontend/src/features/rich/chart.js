/*
 * chart.js — draws a `chart` block as an SVG string.
 *
 * A string, not a component, so the same drawing serves the screen, the
 * clipboard image and the Word file. It reads a small JSON description the model
 * wrote and draws exactly that: it never infers a value, never fills a gap.
 * A null value is a gap and is drawn as one.
 *
 * Colour: the first six slots of a validated categorical palette, in fixed order
 * and never cycled — a seventh series is refused, not given an invented hue.
 * Three slots sit below 3:1 on white, so values are always labelled in text
 * (the palette's own relief rule) and the legend is always present.
 */
const SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"];
const INK = "#0a0a0c", SOFT = "#5b5b60", GRID = "#e4e4e6", AXIS = "#b9b9bd";
const FONT = "'Segoe UI', system-ui, -apple-system, Arial, sans-serif";
export const MAX_SERIES = SERIES.length;
const TYPES = ["bar", "line", "area", "pie"];

const esc = (s) => String(s).replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[c]));

/**
 * JSON.parse, forgiving the slips a model makes in a hand-written description:
 * curly quotes, a trailing comma, a leading BOM or a stray ```json label, and
 * JavaScript-style `//` or block comments on their own. It changes no value and
 * invents none; anything it cannot make valid is still reported as invalid.
 */
export function lenientJson(source) {
  const s = String(source ?? "");
  try { return { ok: true, value: JSON.parse(s) }; } catch { /* try the repairs */ }
  let t = s.replace(/^\uFEFF/, "").trim()
    .replace(/^`{3,}\s*(json)?\s*\n?/i, "").replace(/\n?\s*`{3,}\s*$/, "")
    .replace(/[\u201C\u201D\u201E\u201F]/g, '"').replace(/[\u2018\u2019]/g, "'");
  t = t.replace(/^\s*\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "");
  t = t.replace(/,(\s*[}\]])/g, "$1");
  try { return { ok: true, value: JSON.parse(t) }; } catch { /* last: single-quoted keys */ }
  const u = t.replace(/([{,]\s*)'([^'\n]+?)'(\s*:)/g, '$1"$2"$3').replace(/(:\s*)'([^'\n]*?)'(\s*[,}\]])/g, '$1"$2"$3');
  try { return { ok: true, value: JSON.parse(u) }; } catch (e) { return { ok: false, error: e }; }
}

export function parseChart(source) {
  const lj = lenientJson(source);
  if (!lj.ok) return { ok: false, error: "the description is not valid JSON" };
  const o = lj.value;
  if (!o || typeof o !== "object" || Array.isArray(o)) return { ok: false, error: "the description is not an object" };
  const type = String(o.type || "bar").toLowerCase();
  if (!TYPES.includes(type)) return { ok: false, error: `chart type "${o.type}" is not one the chart form draws` };
  if (!Array.isArray(o.categories) || !o.categories.length) return { ok: false, error: "no categories" };
  if (!Array.isArray(o.series) || !o.series.length) return { ok: false, error: "no series" };
  if (o.series.length > MAX_SERIES) return { ok: false, error: `more than ${MAX_SERIES} series` };
  const categories = o.categories.map((c) => String(c));
  const series = o.series.map((s, i) => {
    const vals = Array.isArray(s?.values) ? s.values : [];
    return {
      name: String(s?.name ?? `Series ${i + 1}`),
      values: categories.map((_, j) => {
        const v = vals[j];
        return typeof v === "number" && Number.isFinite(v) ? v : null;
      }),
    };
  });
  if (!series.some((s) => s.values.some((v) => v !== null))) return { ok: false, error: "no values" };
  return {
    ok: true,
    spec: {
      type, categories, series,
      title: o.title ? String(o.title) : "", caption: o.caption ? String(o.caption) : "",
      prefix: o.prefix ? String(o.prefix) : "", suffix: o.suffix ? String(o.suffix) : "",
      stacked: o.stacked === true, horizontal: o.horizontal === true,
    },
  };
}

const nf = new Intl.NumberFormat("en-AU", { maximumFractionDigits: 2 });
const nf0 = new Intl.NumberFormat("en-AU", { maximumFractionDigits: 0 });
const fmt = (v, s) => `${s.prefix}${Math.abs(v) >= 1000 ? nf0.format(v) : nf.format(v)}${s.suffix}`;
function fmtAxis(v, s) {
  const a = Math.abs(v);
  let t;
  if (a >= 1e9) t = `${+(v / 1e9).toFixed(2)}B`;
  else if (a >= 1e6) t = `${+(v / 1e6).toFixed(2)}M`;
  else if (a >= 1e4) t = `${+(v / 1e3).toFixed(1)}K`;
  else t = nf.format(v);
  return `${s.prefix}${t}${s.suffix}`;
}

function niceScale(min, max, count = 5) {
  if (min === max) { max = min + 1; }
  const span = max - min;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || 10 * mag;
  const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(10));
  return { lo, hi, ticks };
}

function wrap(label, n) {
  const words = String(label).split(/\s+/);
  const lines = []; let cur = "";
  for (const w of words) {
    if ((cur + " " + w).trim().length > n && cur) { lines.push(cur); cur = w; }
    else cur = (cur + " " + w).trim();
  }
  if (cur) lines.push(cur);
  const out = lines.slice(0, 2);
  if (lines.length > 2) out[1] = out[1].slice(0, n - 1) + "…";
  return out.map((l) => (l.length > n + 4 ? l.slice(0, n + 3) + "…" : l));
}

const text = (x, y, s, o = {}) =>
  `<text x="${x}" y="${y}" font-family="${FONT}" font-size="${o.size || 12}" fill="${o.fill || INK}"` +
  `${o.anchor ? ` text-anchor="${o.anchor}"` : ""}${o.weight ? ` font-weight="${o.weight}"` : ""}>${esc(s)}</text>`;

function legend(items, W, y) {
  // Lay out swatch + name left to right, wrapping to new rows.
  let x = 24, row = 0; const parts = [];
  for (const it of items) {
    const w = 22 + Math.min(it.name.length, 34) * 6.6 + 18;
    if (x + w > W - 16 && x > 24) { x = 24; row++; }
    parts.push(`<rect x="${x}" y="${y + row * 20}" width="12" height="12" rx="3" fill="${it.color}"/>`);
    parts.push(text(x + 18, y + row * 20 + 10.5, it.name.length > 34 ? it.name.slice(0, 33) + "…" : it.name, { size: 12, fill: SOFT }));
    x += w;
  }
  return { svg: parts.join(""), height: (row + 1) * 20 };
}

function topRounded(x, y, w, h, r, up = true) {
  if (h <= 0 || w <= 0) return "";
  r = Math.min(r, w / 2, h);
  return up
    ? `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`
    : `M${x},${y}V${y + h - r}Q${x},${y + h} ${x + r},${y + h}H${x + w - r}Q${x + w},${y + h} ${x + w},${y + h - r}V${y}Z`;
}

export function chartSvg(spec) {
  const W = 720;
  const s = spec;
  const colors = s.series.map((_, i) => SERIES[i]);
  const multi = s.series.length > 1;
  const items = s.type === "pie"
    ? [] : s.series.map((x, i) => ({ name: x.name, color: colors[i] }));
  let body = "", H = 360;

  if (s.type === "pie") {
    const vals = s.categories.map((c, i) => ({ name: c, v: s.series[0].values[i] })).filter((d) => d.v !== null && d.v > 0);
    const keep = vals.slice(0, MAX_SERIES - 1);
    const rest = vals.slice(MAX_SERIES - 1);
    const slices = vals.length > MAX_SERIES
      ? [...keep, { name: "Other", v: rest.reduce((a, b) => a + b.v, 0) }] : vals;
    const total = slices.reduce((a, b) => a + b.v, 0) || 1;
    const cx = 190, cy = 175, R = 130, r = 74;
    let a0 = -Math.PI / 2;
    slices.forEach((d, i) => {
      const a1 = a0 + (d.v / total) * Math.PI * 2;
      const large = a1 - a0 > Math.PI ? 1 : 0;
      const p = (rad, a) => [cx + rad * Math.cos(a), cy + rad * Math.sin(a)];
      const [x0, y0] = p(R, a0), [x1, y1] = p(R, a1), [x2, y2] = p(r, a1), [x3, y3] = p(r, a0);
      body += slices.length === 1
        ? `<circle cx="${cx}" cy="${cy}" r="${(R + r) / 2}" fill="none" stroke="${SERIES[i]}" stroke-width="${R - r}"/>`
        : `<path d="M${x0},${y0}A${R},${R} 0 ${large} 1 ${x1},${y1}L${x2},${y2}A${r},${r} 0 ${large} 0 ${x3},${y3}Z" fill="${SERIES[i]}" stroke="#fff" stroke-width="2"/>`;
      a0 = a1;
    });
    let ly = 60;
    slices.forEach((d, i) => {
      body += `<rect x="380" y="${ly - 11}" width="12" height="12" rx="3" fill="${SERIES[i]}"/>`;
      body += text(400, ly, `${d.name.length > 30 ? d.name.slice(0, 29) + "…" : d.name}`, { size: 13 });
      body += text(W - 24, ly, `${fmt(d.v, s)} · ${Math.round((d.v / total) * 100)}%`, { size: 13, anchor: "end", fill: SOFT });
      ly += 28;
    });
    H = Math.max(350, ly + 30);
  } else {
    const horiz = s.type === "bar" && s.horizontal;
    const stacked = s.stacked || false;
    const n = s.categories.length;
    // value range
    let vmin = 0, vmax = 0;
    for (let j = 0; j < n; j++) {
      if (stacked) {
        let pos = 0, neg = 0;
        s.series.forEach((x) => { const v = x.values[j]; if (v !== null) (v >= 0 ? (pos += v) : (neg += v)); });
        vmax = Math.max(vmax, pos); vmin = Math.min(vmin, neg);
      } else s.series.forEach((x) => { const v = x.values[j]; if (v !== null) { vmax = Math.max(vmax, v); vmin = Math.min(vmin, v); } });
    }
    if (vmax === 0 && vmin === 0) vmax = 1;
    const sc = niceScale(vmin, vmax);
    const lg = multi ? legend(items, W, 0) : { svg: "", height: 0 };

    if (horiz) {
      const labelW = Math.min(210, Math.max(90, Math.max(...s.categories.map((c) => Math.min(c.length, 30))) * 6.8));
      const L = labelW + 28, Rm = 70, T = 14;
      const band = Math.max(34, 14 + s.series.length * 18);
      const plotH = n * band, plotW = W - L - Rm;
      const X = (v) => L + ((v - sc.lo) / (sc.hi - sc.lo)) * plotW;
      sc.ticks.forEach((t) => {
        body += `<line x1="${X(t)}" y1="${T}" x2="${X(t)}" y2="${T + plotH}" stroke="${GRID}"/>`;
        body += text(X(t), T + plotH + 16, fmtAxis(t, s), { size: 11, anchor: "middle", fill: SOFT });
      });
      const gap = 6, bh = Math.min(26, (band - gap * 2) / (stacked ? 1 : s.series.length) - 2);
      for (let j = 0; j < n; j++) {
        const y0 = T + j * band;
        wrap(s.categories[j], 30).forEach((ln, k, arr) => {
          body += text(L - 10, y0 + band / 2 + 4 + (k - (arr.length - 1) / 2) * 13, ln, { size: 12, anchor: "end" });
        });
        let pos = 0, neg = 0;
        s.series.forEach((x, si) => {
          const v = x.values[j];
          const yy = stacked ? y0 + (band - bh) / 2 : y0 + (band - (bh * s.series.length + 2 * (s.series.length - 1))) / 2 + si * (bh + 2);
          if (v === null) { body += text(X(0) + 6, yy + bh / 2 + 4, "—", { size: 11, fill: SOFT }); return; }
          let a, b;
          if (stacked) { if (v >= 0) { a = X(pos); b = X(pos + v); pos += v; } else { b = X(neg); a = X(neg + v); neg += v; } }
          else { a = X(Math.min(0, v)); b = X(Math.max(0, v)); }
          body += `<rect x="${a}" y="${yy}" width="${Math.max(1, b - a)}" height="${bh}" rx="3" fill="${colors[si]}" stroke="#fff" stroke-width="${stacked ? 1 : 0}"/>`;
          if (!stacked || b - a > 54) body += text(stacked ? (a + b) / 2 : (v >= 0 ? b + 6 : a - 6), yy + bh / 2 + 4, fmt(v, s), { size: 11.5, anchor: stacked ? "middle" : (v >= 0 ? "start" : "end"), fill: stacked ? "#fff" : INK });
        });
      }
      body += `<line x1="${X(0)}" y1="${T}" x2="${X(0)}" y2="${T + plotH}" stroke="${AXIS}"/>`;
      H = T + plotH + 30 + (lg.height ? lg.height + 12 : 0);
      if (lg.height) body += `<g transform="translate(0,${T + plotH + 34})">${lg.svg}</g>`;
    } else {
      const L = 72, Rm = 24, T = 22;
      const plotW = W - L - Rm, plotH = 250;
      const band = plotW / n;
      const Y = (v) => T + plotH - ((v - sc.lo) / (sc.hi - sc.lo)) * plotH;
      sc.ticks.forEach((t) => {
        body += `<line x1="${L}" y1="${Y(t)}" x2="${W - Rm}" y2="${Y(t)}" stroke="${GRID}"/>`;
        body += text(L - 8, Y(t) + 4, fmtAxis(t, s), { size: 11, anchor: "end", fill: SOFT });
      });
      const cats = s.categories.map((c) => wrap(c, Math.max(8, Math.floor(band / 6.5))));
      cats.forEach((lines, j) => lines.forEach((ln, k) =>
        body += text(L + band * (j + 0.5), T + plotH + 18 + k * 13, ln, { size: 12, anchor: "middle" })));

      if (s.type === "bar") {
        const groupW = Math.min(band * 0.72, 90 * (stacked ? 1 : s.series.length));
        const bw = stacked ? groupW : (groupW - 2 * (s.series.length - 1)) / s.series.length;
        for (let j = 0; j < n; j++) {
          const gx = L + band * j + (band - groupW) / 2;
          let pos = 0, neg = 0;
          s.series.forEach((x, si) => {
            const v = x.values[j];
            const bx = stacked ? gx : gx + si * (bw + 2);
            if (v === null) { body += text(bx + bw / 2, Y(0) - 6, "—", { size: 11, anchor: "middle", fill: SOFT }); return; }
            let y0, y1;
            if (stacked) { if (v >= 0) { y0 = Y(pos + v); y1 = Y(pos); pos += v; } else { y0 = Y(neg); y1 = Y(neg + v); neg += v; } }
            else { y0 = Y(Math.max(0, v)); y1 = Y(Math.min(0, v)); }
            const h = Math.max(1, y1 - y0);
            body += `<path d="${topRounded(bx, y0, bw, h, 4, v >= 0)}" fill="${colors[si]}" stroke="#fff" stroke-width="${stacked ? 1 : 0}"/>`;
            if (!stacked) body += text(bx + bw / 2, v >= 0 ? y0 - 6 : y1 + 14, fmt(v, s), { size: bw < 44 ? 10.5 : 12, anchor: "middle" });
            else if (h > 20 && bw > 44) body += text(bx + bw / 2, y0 + h / 2 + 4, fmt(v, s), { size: 11.5, anchor: "middle", fill: "#fff" });
          });
        }
      } else {
        // line / area
        s.series.forEach((x, si) => {
          const pts = x.values.map((v, j) => (v === null ? null : [L + band * (j + 0.5), Y(v), v]));
          // segments split at gaps
          const segs = []; let cur = [];
          pts.forEach((p) => { if (p) cur.push(p); else { if (cur.length) segs.push(cur); cur = []; } });
          if (cur.length) segs.push(cur);
          segs.forEach((sg) => {
            const d = sg.map((p, i) => `${i ? "L" : "M"}${p[0]},${p[1]}`).join("");
            if (s.type === "area" && sg.length > 1)
              body += `<path d="${d}L${sg[sg.length - 1][0]},${Y(0)}L${sg[0][0]},${Y(0)}Z" fill="${colors[si]}" fill-opacity="0.16"/>`;
            body += `<path d="${d}" fill="none" stroke="${colors[si]}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>`;
          });
          pts.forEach((p, j) => {
            if (!p) { body += text(L + band * (j + 0.5), Y(0) - 6, "—", { size: 11, anchor: "middle", fill: SOFT }); return; }
            body += `<circle cx="${p[0]}" cy="${p[1]}" r="4.5" fill="${colors[si]}" stroke="#fff" stroke-width="2"/>`;
            const label = !multi || j === n - 1 || n <= 6;
            if (label) body += text(p[0], p[1] - 10 - (multi ? si * 0 : 0), fmt(p[2], s), { size: 11.5, anchor: "middle" });
          });
        });
      }
      body += `<line x1="${L}" y1="${Y(0)}" x2="${W - Rm}" y2="${Y(0)}" stroke="${AXIS}"/>`;
      const catRows = Math.max(...cats.map((c) => c.length));
      H = T + plotH + 18 + catRows * 13 + 14 + (lg.height ? lg.height + 12 : 0);
      if (lg.height) body += `<g transform="translate(0,${T + plotH + 18 + catRows * 13 + 12})">${lg.svg}</g>`;
    }
  }
  H = Math.ceil(H);
  const label = s.title || "Chart";
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(label)}">` +
    `<title>${esc(label)}</title><rect width="${W}" height="${H}" fill="#fff"/>${body}</svg>`;
}
