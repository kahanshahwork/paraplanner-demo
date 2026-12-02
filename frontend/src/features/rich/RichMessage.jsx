import { useEffect, useMemo, useState } from "react";
import "./rich.css";
import { toBlocks } from "./richText";
import { renderFigure, svgToPng, verifyModelRepair } from "./figure";
import { api } from "../../api/client";
import { copyTable, copyPng, saveBlob } from "./clipboard";

/**
 * A model reply, drawn. Tables are real tables with their own Copy; a figure is a
 * picture with its own Copy as image. Everything else is ordinary text.
 *
 * Which of these a reply contains, and where, is entirely the model's — this
 * component only draws what it finds, in the order it finds it.
 *
 * `figureFix` = { chatId, onFixed(kind, original, repaired) } lets a figure that cannot
 * be drawn be put right in place (see Figure below). Without it a figure the rules
 * cannot fix is simply not drawn.
 */
export default function RichMessage({ text, streaming = false, figureFix = null }) {
  const blocks = useMemo(() => toBlocks(text, streaming), [text, streaming]);

  const onClick = async (e) => {
    const btn = e.target.closest(".rt-copy");
    if (!btn) return;
    const table = btn.closest(".rt")?.querySelector("table");
    if (!table) return;
    const ok = await copyTable(table);
    btn.textContent = ok ? "Copied" : "Copy failed";
    setTimeout(() => { btn.textContent = "Copy table"; }, 1600);
  };

  return (
    <div className="rich-root" onClick={onClick}>
      {blocks.map((b, i) => {
        if (b.type === "html") return <div key={i} className="rich-html" dangerouslySetInnerHTML={{ __html: b.html }} />;
        if (b.type === "broken-table") return (
          <div key={i} className="fig fig-failed broken-table">
            <div className="fig-note">This looks like a table that could not be drawn. It is shown as written. Use Regenerate to ask for it again.</div>
            <pre className="fig-source">{b.raw}</pre>
          </div>
        );
        if (b.type === "pending") return <div key={i} className="fig fig-pending">Drawing the {b.kind === "chart" ? "chart" : "diagram"}…</div>;
        return <Figure key={b.key} kind={b.kind} source={b.source} fix={figureFix} settled={!streaming} />;
      })}
    </div>
  );
}

/* What became of each figure this session, so a figure given up on is not tried again
   every time its message is drawn: "gone" or { source } for a repaired one. */
const outcomes = new Map();
const keyOf = (chatId, kind, source) => `${chatId || ""}\u0000${kind}\u0000${source}`;

/**
 * One figure. A figure that does not draw is NOT shown as an error and NOT shown as the
 * code the model wrote. In order:
 *   1. renderFigure tries the rules (syntax only, judged by the real parser).
 *   2. If they cannot, and the reply has finished, the chat's own model is asked for a
 *      syntax-only repair of just this figure, up to twice. Each answer must parse AND say
 *      exactly what the original said before it is used.
 *   3. A repair that passes replaces the figure in place, in this message, and is stored.
 *   4. Otherwise the figure is not drawn: nothing replaces it, nothing says it failed. If
 *      the person wants it they ask for it in the conversation.
 * Meanwhile the figure looks like any figure being drawn.
 */
function Figure({ kind, source, fix, settled }) {
  const [state, setState] = useState({ status: "loading" });
  const [note, setNote] = useState("");

  useEffect(() => {
    let alive = true;
    const set = (v) => { if (alive) setState(v); };
    const k = keyOf(fix?.chatId, kind, source);
    if (outcomes.get(k) === "gone") { set({ status: "gone" }); return () => { alive = false; }; }
    setState({ status: "loading" });
    (async () => {
      const r = await renderFigure(kind, source);
      if (r.ok) {
        set({ status: "ok", ...r });
        if (r.repaired && settled && fix?.chatId) store(fix, kind, source, r.repaired.source, "rules");
        return;
      }
      if (!settled) return;                                  // the reply is still arriving: keep looking busy
      if (!r.repairable || !fix?.chatId) { outcomes.set(k, "gone"); set({ status: "gone" }); return; }
      const fixed = await askModel(fix.chatId, kind, source, r.detail);
      if (fixed) {
        const rr = await renderFigure(kind, fixed);          // already drawn once while checking: from the cache
        if (rr.ok) set({ status: "ok", ...rr });             // shown now, whatever happens to the save
        store(fix, kind, source, fixed, "model");            // then stored; the parent swaps the text in the message
        return;
      }
      outcomes.set(k, "gone");
      api.commitFigure(fix.chatId, { kind, original: source, how: "dropped" }).catch(() => {});
      set({ status: "gone" });
    })();
    return () => { alive = false; };
  }, [kind, source, settled, fix]);

  const flash = (m) => { setNote(m); setTimeout(() => setNote(""), 1800); };
  const picture = () => svgToPng(state.svg, { title: state.title, caption: state.caption });

  if (state.status === "loading") return <div className="fig fig-pending">Drawing the {kind === "chart" ? "chart" : "diagram"}…</div>;
  if (state.status === "gone") return null;
  return (
    <figure className="fig">
      {state.title && <figcaption className="fig-title">{state.title}</figcaption>}
      <div className="fig-art" style={{ maxWidth: state.width }} dangerouslySetInnerHTML={{ __html: state.svg }} />
      {state.caption && <div className="fig-caption">{state.caption}</div>}
      <div className="fig-actions">
        <button type="button" onClick={async () => { const p = await picture().catch(() => null); flash(p && await copyPng(p.blob) ? "Copied as image" : "Copy failed"); }}>Copy as image</button>
        <button type="button" onClick={async () => { const p = await picture().catch(() => null); if (p) saveBlob(p.blob, `${(state.title || "figure").replace(/[^\w\- ]+/g, "").trim().slice(0, 60) || "figure"}.png`); else flash("Download failed"); }}>Download PNG</button>
        {note && <span className="fig-flash">{note}</span>}
      </div>
    </figure>
  );
}


/** Store a repair the screen has accepted, then let the parent swap the text. Once per figure. */
const storing = new Set();
function store(fix, kind, original, repaired, how) {
  const k = keyOf(fix.chatId, kind, original);
  if (storing.has(k)) return;
  storing.add(k);
  api.commitFigure(fix.chatId, { kind, original, repaired, how })
    .then((res) => { if (res?.changed && fix.onFixed) fix.onFixed(kind, original, repaired); })
    .catch(() => { storing.delete(k); });
}

/**
 * Ask the model for a repair, up to twice, and return text that is safe to use or null.
 * "Safe" is decided here, by the real parser and the same-meaning test, never by the model.
 */
async function askModel(chatId, kind, source, detail) {
  let previous = "", previousError = "";
  for (let attempt = 0; attempt < 2; attempt++) {
    let resp = null;
    try { resp = await api.repairFigure(chatId, { kind, source, error: detail || "", previous, previous_error: previousError }); }
    catch { return null; }
    const cand = resp?.candidate;
    if (!cand) return null;                                  // none, or already tried: nothing more to ask
    const r = await renderFigure(kind, cand);                // the rules may finish what the model started
    const final = r.ok ? (r.repaired?.source || cand) : cand;
    if (r.ok && (await verifyModelRepair(kind, source, final))) return final;
    previous = cand;
    previousError = r.ok ? "That attempt changed the wording, the links, the numbers or the direction, which is not allowed. Change syntax only." : (r.detail || "");
  }
  return null;
}
