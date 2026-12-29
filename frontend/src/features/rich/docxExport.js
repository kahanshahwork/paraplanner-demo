/*
 * docxExport.js — a reply (or any markdown) as a clean Word file.
 *
 * It reads the SAME parse the screen draws from, so what is a table on the
 * screen is a table in Word, what is a figure is a picture, and the order is the
 * order. Nothing here knows what a Statement of Advice contains; it formats
 * structure — headings, paragraphs, lists, tables, pictures — and nothing else.
 *
 * House style: Calibri, justified body text, real heading styles (so Word's
 * navigation pane works), one table style throughout with a repeating header
 * row and rows that never split across pages, page numbers, and a page break only
 * where the text asks for one. A figure that cannot be drawn is left out and reported, never
 * replaced with an error message inside a client's document.
 */
import { ANSWER_CELL } from "./answerCell";
import {
  LineRuleType,
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType,
  ShadingType, BorderStyle, AlignmentType, Header, Footer, PageNumber, ImageRun,
  LevelFormat, TableLayoutType, VerticalAlign, ExternalHyperlink, PageBreak, CheckBox,
} from "docx";
import { lexDoc, figureKind, cellBlocks, cellText, headerIsEmpty } from "./richText";
import { renderFigure, svgToPng } from "./figure";

const FONT = "Calibri";
const INK = "0A0A0C", SOFT = "5B5B60", DIM = "8E8E94", RULE = "C8CBD2";
const PAGE_W = 11906, PAGE_H = 16838, MARGIN_X = 1247;
const CONTENT_W = PAGE_W - MARGIN_X * 2;               // 9412 twips
const BODY = 21;                                        // 10.5 pt, in half-points

const border = (color = RULE, size = 4) => ({ style: BorderStyle.SINGLE, size, color });
const NONE = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };

/* ── inline ── */
function runs(tokens, st = {}) {
  const out = [];
  for (const t of tokens || []) {
    switch (t.type) {
      case "text":
      case "escape":
        if (t.tokens?.length) out.push(...runs(t.tokens, st));
        else out.push(new TextRun({ text: String(t.text ?? t.raw ?? ""), ...st }));
        break;
      case "strong": out.push(...runs(t.tokens, { ...st, bold: true })); break;
      case "em": out.push(...runs(t.tokens, { ...st, italics: true })); break;
      case "del": out.push(...runs(t.tokens, { ...st, strike: true })); break;
      case "codespan": out.push(new TextRun({ text: t.text, ...st, font: "Consolas", size: (st.size || BODY) - 1 })); break;
      case "br": out.push(new TextRun({ break: 1 })); break;
      case "link":
        out.push(new ExternalHyperlink({ link: t.href, children: runs(t.tokens, { ...st, color: "1155CC", underline: {} }) }));
        break;
      case "html":
        if (/^<br\s*\/?>$/i.test(t.raw.trim())) out.push(new TextRun({ break: 1 }));
        break;
      default:
        if (t.raw) out.push(new TextRun({ text: t.raw, ...st }));
    }
  }
  return out;
}

const plain = (tokens) => (tokens || []).map((t) => (t.tokens ? plain(t.tokens) : (t.text ?? t.raw ?? ""))).join("");

/* ── tables ── */
const NUMERIC = /^[\s(]*[-−–+]?[$£€]?\s?[\d,]+(\.\d+)?\s?(%|[kKmMbB])?[)\s]*$/;

function columnWidths(tok) {
  const n = tok.header.length;
  const rows = [tok.header, ...tok.rows];
  const w = Array.from({ length: n }, (_, j) => {
    const lens = rows.map((r) => (r[j] ? cellText(r[j]).length : 0));
    const avg = lens.reduce((a, b) => a + b, 0) / (lens.length || 1);
    return Math.min(Math.max(avg, 10), 80);
  });
  // a label column beside a much wider content column keeps to a label's width
  if (n === 2 && w[1] > w[0] * 1.6) { w[0] = Math.max(w[0], 12); w[1] = w[0] * 3.2; }
  const total = w.reduce((a, b) => a + b, 0);
  const floor = Math.floor(CONTENT_W * 0.09);
  let tw = w.map((x) => Math.max(floor, Math.round((x / total) * CONTENT_W)));
  const diff = CONTENT_W - tw.reduce((a, b) => a + b, 0);
  tw[tw.indexOf(Math.max(...tw))] += diff;
  return tw;
}

let cellNumInstance = 1000;

function cellChildren(cell, { header, first, align }) {
  // An answer cell stays EMPTY — room to type, nothing the app could mistake for
  // an answer when the file comes back.
  if (!header && cellText(cell).trim() === ANSWER_CELL) {
    return [0, 1, 2].map(() => new Paragraph({ children: [new TextRun({ text: "", size: BODY - 1 })],
      spacing: { after: 60, line: 264, lineRule: LineRuleType.AUTO } }));
  }
  const blocks = cellBlocks(cell.tokens);
  const base = { size: BODY - 1, bold: header || undefined, color: INK };
  const len = cellText(cell).length;
  const numeric = !header && NUMERIC.test(cellText(cell)) && len <= 18;
  const al = numeric ? AlignmentType.RIGHT
    : align === "right" ? AlignmentType.RIGHT : align === "center" ? AlignmentType.CENTER
    : len > 110 && !header ? AlignmentType.JUSTIFIED : AlignmentType.LEFT;
  const boldFirst = first && !header && len <= 60;
  const out = [];
  for (const b of blocks) {
    // Choices to tick are drawn as real boxes, so one press answers in Word.
    if (b.kind === "p" && b.lines.every((l) => plain(l).trim().startsWith("☐"))) {
      b.lines.forEach((l) => out.push(new Paragraph({
        children: [new CheckBox(), new TextRun({ ...base, text: ` ${plain(l).trim().slice(1).trim()}` })],
        spacing: { after: 60, line: 264, lineRule: LineRuleType.AUTO },
      })));
    } else if (b.kind === "p") {
      const kids = [];
      b.lines.forEach((l, i) => { if (i) kids.push(new TextRun({ break: 1 })); kids.push(...runs(l, { ...base, bold: base.bold || boldFirst || undefined })); });
      out.push(new Paragraph({ children: kids, alignment: al, spacing: { after: 60, line: 264, lineRule: LineRuleType.AUTO } }));
    } else {
      const inst = b.kind === "ol" ? ++cellNumInstance : 0;
      b.lines.forEach((l) => out.push(new Paragraph({
        children: runs(l, base), alignment: AlignmentType.LEFT, spacing: { after: 40, line: 264, lineRule: LineRuleType.AUTO },
        numbering: { reference: b.kind === "ul" ? "cell-bullets" : "cell-numbers", level: 0, instance: inst || undefined },
      })));
    }
  }
  if (!out.length) out.push(new Paragraph({ children: [new TextRun({ text: "", size: BODY - 1 })] }));
  return out;
}

function buildTable(tok) {
  const widths = columnWidths(tok);
  const hasHead = !headerIsEmpty(tok);
  const multi = tok.header.length > 1;
  const mk = (cells, header) => new TableRow({
    tableHeader: header || undefined, cantSplit: true,
    children: cells.map((c, j) => new TableCell({
      width: { size: widths[j], type: WidthType.DXA },
      verticalAlign: VerticalAlign.TOP,
      margins: { top: 70, bottom: 50, left: 110, right: 110 },
      shading: header ? { type: ShadingType.CLEAR, fill: "E9ECF1", color: "auto" }
        : !header && cellText(c).trim() === ANSWER_CELL ? { type: ShadingType.CLEAR, fill: "FFF7DB", color: "auto" }
        : multi && j === 0 ? { type: ShadingType.CLEAR, fill: "F6F6F8", color: "auto" } : undefined,
      children: cellChildren(c, { header, first: j === 0 && multi, align: tok.align[j] }),
    })),
  });
  const rows = [];
  if (hasHead) rows.push(mk(tok.header, true));
  tok.rows.forEach((r) => {
    // a short row is padded so the grid stays rectangular
    const cells = widths.map((_, j) => r[j] || { tokens: [] });
    rows.push(mk(cells, false));
  });
  const b = border();
  return new Table({
    width: { size: CONTENT_W, type: WidthType.DXA }, columnWidths: widths,
    layout: TableLayoutType.FIXED, rows,
    borders: { top: b, bottom: b, left: b, right: b, insideHorizontal: b, insideVertical: b },
  });
}

/* ── the walk ── */
const spacer = (after = 120) => new Paragraph({ children: [], spacing: { after, line: 120, lineRule: LineRuleType.AUTO } });

async function convert(tokens, ctx) {
  const out = [];
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    switch (t.type) {
      case "space": break;
      case "heading": {
        const isTitle = t.depth === 1 && ctx.first;
        ctx.first = false;
        const kids = runs(t.tokens);
        if (isTitle) {
          ctx.title = plain(t.tokens);
          out.push(new Paragraph({ style: "Title", children: kids }));
          const nx = tokens[i + 1];
          if (nx && nx.type === "paragraph") { out.push(new Paragraph({ style: "Subtitle", children: runs(nx.tokens) })); i++; }
        } else {
          out.push(new Paragraph({ style: `Heading${Math.min(t.depth, 4)}`, children: kids, keepNext: true }));
        }
        break;
      }
      case "paragraph": {
        ctx.first = false;
        out.push(new Paragraph({
          children: runs(t.tokens, ctx.quote ? { italics: true, color: SOFT } : {}),
          alignment: AlignmentType.JUSTIFIED,
          indent: ctx.quote ? { left: 360 } : undefined,
          border: ctx.quote ? { left: { style: BorderStyle.SINGLE, size: 12, color: RULE, space: 8 } } : undefined,
        }));
        break;
      }
      case "list": {
        ctx.first = false;
        const inst = t.ordered ? ++cellNumInstance : 0;
        for (const item of t.items) {
          const head = []; const rest = [];
          for (const k of item.tokens) (k.type === "list" || k.type === "table" || k.type === "code" ? rest : head).push(k);
          const inl = head.filter((k) => k.type === "text" || k.type === "paragraph");
          if (inl.length) {
            out.push(new Paragraph({
              children: inl.flatMap((k, n) => [...(n ? [new TextRun({ break: 1 })] : []), ...runs(k.tokens || [k])]),
              alignment: AlignmentType.JUSTIFIED, spacing: { after: 60 },
              numbering: { reference: t.ordered ? "numbers" : "bullets", level: Math.min(ctx.level, 3), instance: inst || undefined },
            }));
          }
          const nested = await convert(rest, { ...ctx, level: ctx.level + 1, first: false });
          out.push(...nested);
        }
        out.push(spacer(80));
        break;
      }
      case "table": ctx.first = false; out.push(buildTable(t)); out.push(spacer(160)); break;
      case "hr":
        out.push(new Paragraph({ children: [], spacing: { before: 60, after: 120 }, border: { bottom: { style: BorderStyle.SINGLE, size: 4, color: RULE, space: 1 } } }));
        break;
      case "blockquote": out.push(...await convert(t.tokens, { ...ctx, quote: true, first: false })); break;
      case "code": {
        ctx.first = false;
        const kind = figureKind(t);
        if (kind) { out.push(...await figureParagraphs(kind, t.text, ctx)); break; }
        out.push(new Paragraph({
          children: t.text.split("\n").flatMap((l, n) => [...(n ? [new TextRun({ break: 1 })] : []), new TextRun({ text: l, font: "Consolas", size: 18 })]),
          shading: { type: ShadingType.CLEAR, fill: "F3F3F4", color: "auto" },
          border: { left: { style: BorderStyle.SINGLE, size: 12, color: RULE, space: 6 } },
          spacing: { after: 160 },
        }));
        break;
      }
      case "html":                                     // a stray tag is not content
        if (/^<!--\s*pagebreak\s*-->/.test(t.raw.trim())) out.push(new Paragraph({ children: [new PageBreak()] }));
        break;
      default:
        if (t.raw && t.raw.trim()) out.push(new Paragraph({ children: [new TextRun({ text: t.raw.trim() })] }));
    }
  }
  return out;
}

async function figureParagraphs(kind, source, ctx) {
  const r = await renderFigure(kind, source);
  if (!r.ok) { ctx.warnings.push(`A ${kind === "chart" ? "chart" : "diagram"} could not be drawn and was left out.`); return []; }
  let png;
  try { png = await svgToPng(r.svg, { scale: 2.5, maxWidth: 900 }); }
  catch (e) { ctx.warnings.push(`A figure could not be turned into a picture and was left out (${e.message}).`); return []; }
  const data = new Uint8Array(await png.blob.arrayBuffer());
  const maxW = 600;
  const k = Math.min(1, maxW / png.width);
  const out = [];
  if (r.title) out.push(new Paragraph({ children: [new TextRun({ text: r.title, bold: true, size: 20, color: INK })], keepNext: true, spacing: { before: 120, after: 80 } }));
  out.push(new Paragraph({
    alignment: AlignmentType.CENTER, keepNext: !!r.caption, spacing: { after: r.caption ? 60 : 160, line: 240, lineRule: LineRuleType.AUTO },
    children: [new ImageRun({
      type: "png", data,
      transformation: { width: Math.round(png.width * k), height: Math.round(png.height * k) },
      altText: { title: r.title || "Figure", description: r.caption || r.title || "Figure", name: "figure" },
    })],
  }));
  if (r.caption) out.push(new Paragraph({ children: [new TextRun({ text: r.caption, italics: true, size: 18, color: SOFT })], spacing: { after: 160 } }));
  return out;
}

/** → { blob, title, warnings } */
export async function buildDocx(markdown, { headerRight = "", footerLeft = "" } = {}) {
  const tokens = lexDoc(markdown);
  const ctx = { first: true, level: 0, quote: false, title: "", warnings: [] };
  const children = await convert(tokens, ctx);

  const mkLevels = (fmt, texts) => texts.map((tx, lvl) => ({
    level: lvl, format: fmt, text: tx, alignment: AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 360 + lvl * 360, hanging: 260 } } },
  }));
  const doc = new Document({
    creator: "ParaIQ", title: ctx.title || "Document",
    styles: {
      default: { document: { run: { font: FONT, size: BODY, color: INK }, paragraph: { spacing: { after: 120, line: 276, lineRule: LineRuleType.AUTO } } } },
      paragraphStyles: [
        { id: "Title", name: "Title", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: FONT, size: 56, bold: true, color: INK },
          paragraph: { spacing: { before: 0, after: 80, line: 240, lineRule: LineRuleType.AUTO } } },
        { id: "Subtitle", name: "Subtitle", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: FONT, size: 26, color: SOFT },
          paragraph: { spacing: { after: 360 }, border: { bottom: { style: BorderStyle.SINGLE, size: 8, color: INK, space: 10 } } } },
        { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: FONT, size: 34, bold: true, color: INK },
          paragraph: { spacing: { before: 420, after: 140 }, keepNext: true, outlineLevel: 0,
            border: { bottom: { style: BorderStyle.SINGLE, size: 4, color: RULE, space: 4 } } } },
        { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: FONT, size: 28, bold: true, color: INK },
          paragraph: { spacing: { before: 300, after: 110 }, keepNext: true, outlineLevel: 1 } },
        { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: FONT, size: 24, bold: true, color: "26262A" },
          paragraph: { spacing: { before: 240, after: 90 }, keepNext: true, outlineLevel: 2 } },
        { id: "Heading4", name: "Heading 4", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: FONT, size: 22, bold: true, italics: true, color: "26262A" },
          paragraph: { spacing: { before: 200, after: 80 }, keepNext: true, outlineLevel: 3 } },
      ],
    },
    numbering: {
      config: [
        { reference: "bullets", levels: mkLevels(LevelFormat.BULLET, ["•", "–", "▪", "·"]) },
        { reference: "numbers", levels: mkLevels(LevelFormat.DECIMAL, ["%1.", "%2.", "%3.", "%4."]) },
        { reference: "cell-bullets", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 240, hanging: 200 } } } }] },
        { reference: "cell-numbers", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 300, hanging: 260 } } } }] },
      ],
    },
    sections: [{
      properties: { page: { size: { width: PAGE_W, height: PAGE_H }, margin: { top: 1300, bottom: 1200, left: MARGIN_X, right: MARGIN_X, header: 560, footer: 500 } } },
      headers: { default: new Header({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, spacing: { after: 0 },
        children: [new TextRun({ text: headerRight || ctx.title, size: 16, color: DIM })] })] }) },
      footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 0 },
        border: { top: { style: BorderStyle.SINGLE, size: 4, color: RULE, space: 6 } },
        children: [
          ...(footerLeft ? [new TextRun({ text: footerLeft + "   ·   ", size: 16, color: DIM })] : []),
          new TextRun({ text: "Page ", size: 16, color: DIM }),
          new TextRun({ children: [PageNumber.CURRENT], size: 16, color: DIM }),
          new TextRun({ text: " of ", size: 16, color: DIM }),
          new TextRun({ children: [PageNumber.TOTAL_PAGES], size: 16, color: DIM }),
        ] })] }) },
      children,
    }],
  });
  const blob = await Packer.toBlob(doc);
  return { blob, title: ctx.title, warnings: ctx.warnings };
}
