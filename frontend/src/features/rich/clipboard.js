/*
 * clipboard.js — what lands on the clipboard so that pasting works the way it
 * does from a word processor.
 *
 * A table is copied as an HTML table (with its borders written INTO the markup,
 * because Word, Excel and Google Docs ignore a web page's stylesheet) plus tab-
 * separated text, so it arrives as a real table in each of them. A figure is
 * copied as a picture.
 */
const CELL = "border:1px solid #bfc5cf;padding:5px 8px;vertical-align:top;font:11pt Calibri,Arial,sans-serif;";
const HEAD = "background:#eceef2;font-weight:bold;text-align:left;";

function styleTable(table) {
  table.setAttribute("style", "border-collapse:collapse;border:1px solid #bfc5cf;");
  table.setAttribute("border", "1");
  table.setAttribute("cellspacing", "0");
  table.querySelectorAll("th").forEach((c) => c.setAttribute("style", CELL + HEAD));
  table.querySelectorAll("td").forEach((c) => {
    const al = c.style.textAlign;
    c.setAttribute("style", CELL + (al ? `text-align:${al};` : ""));
  });
  table.querySelectorAll("p").forEach((p) => p.setAttribute("style", "margin:0 0 4px 0;"));
  table.querySelectorAll("ul,ol").forEach((l) => l.setAttribute("style", "margin:0 0 4px 18px;padding:0;"));
}

export function tableHtml(tableEl) {
  const c = tableEl.cloneNode(true);
  styleTable(c);
  return c.outerHTML;
}

function cellPlain(cell) {
  const parts = [];
  cell.childNodes.forEach((n) => {
    if (n.nodeName === "UL" || n.nodeName === "OL") n.querySelectorAll("li").forEach((li) => parts.push("• " + li.textContent.trim()));
    else parts.push(n.textContent.replace(/\s+/g, " ").trim());
  });
  return parts.filter(Boolean).join("\n");
}

export function tableTsv(tableEl) {
  const q = (s) => (/[\t\n"]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);
  return [...tableEl.querySelectorAll("tr")]
    .map((tr) => [...tr.children].map((c) => q(cellPlain(c))).join("\t")).join("\n");
}

export async function copyRich(html, plain) {
  try {
    if (navigator.clipboard?.write && window.ClipboardItem) {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([html], { type: "text/html" }),
        "text/plain": new Blob([plain], { type: "text/plain" }),
      })]);
      return true;
    }
  } catch { /* fall through */ }
  // Older route: select a hidden copy of the markup and ask the browser.
  try {
    const host = document.createElement("div");
    host.contentEditable = "true";
    host.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0;";
    host.innerHTML = html;
    document.body.appendChild(host);
    const range = document.createRange(); range.selectNodeContents(host);
    const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(range);
    const ok = document.execCommand("copy");
    sel.removeAllRanges(); document.body.removeChild(host);
    if (ok) return true;
  } catch { /* fall through */ }
  return copyText(plain);
}

export async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall through */ }
  try {
    const box = document.createElement("textarea");
    box.value = text;
    box.setAttribute("readonly", "");
    box.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0;";
    document.body.appendChild(box);
    box.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(box);
    return !!ok;
  } catch { return false; }
}

export async function copyPng(blob) {
  try {
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
    return true;
  } catch { return false; }
}

export function copyTable(tableEl) {
  return copyRich(tableHtml(tableEl), tableTsv(tableEl));
}

/** A whole rendered reply as HTML: tables keep their borders, a figure becomes a
 *  one-line stand-in (a figure has its own Copy as image; the Word export carries it). */
export function messageHtml(rootEl) {
  const c = rootEl.cloneNode(true);
  c.querySelectorAll(".rt-bar, .code-bar, .fig-actions, .fig-note").forEach((n) => n.remove());
  c.querySelectorAll(".rt-scroll").forEach((n) => n.replaceWith(...n.childNodes));
  c.querySelectorAll("table").forEach(styleTable);
  c.querySelectorAll(".fig").forEach((f) => {
    const t = f.querySelector(".fig-title")?.textContent?.trim();
    const p = document.createElement("p");
    p.innerHTML = `<em>[Figure${t ? `: ${t.replace(/[&<>]/g, "")}` : ""}]</em>`;
    f.replaceWith(p);
  });
  return c.innerHTML;
}

export function saveBlob(blob, filename) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
