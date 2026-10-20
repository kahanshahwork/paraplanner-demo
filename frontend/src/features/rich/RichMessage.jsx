import { useEffect, useMemo, useState } from "react";
import "./rich.css";
import { toBlocks } from "./richText";
import { renderFigure, svgToPng } from "./figure";
import { copyTable, copyPng, saveBlob } from "./clipboard";

/**
 * A model reply, drawn. Tables are real tables with their own Copy; a figure is a
 * picture with its own Copy as image. Everything else is ordinary text.
 *
 * Which of these a reply contains, and where, is entirely the model's — this
 * component only draws what it finds, in the order it finds it.
 */
export default function RichMessage({ text, streaming = false }) {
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
        return <Figure key={b.key} kind={b.kind} source={b.source} />;
      })}
    </div>
  );
}

function Figure({ kind, source }) {
  const [state, setState] = useState({ status: "loading" });
  const [note, setNote] = useState("");

  useEffect(() => {
    let alive = true;
    setState({ status: "loading" });
    renderFigure(kind, source).then((r) => { if (alive) setState(r.ok ? { status: "ok", ...r } : { status: "error", error: r.error }); });
    return () => { alive = false; };
  }, [kind, source]);

  const flash = (m) => { setNote(m); setTimeout(() => setNote(""), 1800); };
  const picture = () => svgToPng(state.svg, { title: state.title, caption: state.caption });

  if (state.status === "loading") return <div className="fig fig-pending">Drawing the {kind === "chart" ? "chart" : "diagram"}…</div>;
  if (state.status === "error") {
    // Never lose what the model wrote: show it, say plainly it could not be drawn.
    return (
      <div className="fig fig-failed">
        <div className="fig-note">This {kind === "chart" ? "chart" : "diagram"} could not be drawn ({state.error}). What was written:</div>
        <pre className="fig-source">{source}</pre>
      </div>
    );
  }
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
