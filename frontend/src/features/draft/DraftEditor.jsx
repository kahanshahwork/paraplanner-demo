import { useMemo, useRef, useState } from "react";
import { Bold, Italic } from "lucide-react";
import { marked } from "marked";
import DOMPurify from "dompurify";
import { applyEdits, blocks, toMarkdown } from "./editSource";

const html = (text) => DOMPurify.sanitize(marked.parseInline(text || ""));

/** The draft, typed over where it stands: words, bold and italics. Nothing is sent anywhere
    until the adviser saves, and saving costs no AI call. */
export default function DraftEditor({ source, onSave, onCancel }) {
  const parts = useMemo(() => blocks(source), [source]);
  const spots = useRef(new Map());
  const [busy, setBusy] = useState(false);

  const spot = (block, seg, Tag, className) => (
    <Tag key={seg.start} className={className} contentEditable suppressContentEditableWarning role="textbox" spellCheck
         ref={(el) => {
           if (!el || spots.current.get(seg.start)?.el === el) return;
           el.innerHTML = html(seg.text);
           spots.current.set(seg.start, { el, block, seg, was: toMarkdown(el, seg.cell) });
         }}
         onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); document.execCommand("insertLineBreak"); } }}
         onPaste={(e) => { e.preventDefault(); document.execCommand("insertText", false, e.clipboardData.getData("text/plain")); }} />
  );
  const format = (cmd) => (e) => { e.preventDefault(); document.execCommand(cmd); };
  const save = async () => {
    const changes = [...spots.current.values()]
      .map((s) => ({ ...s, text: toMarkdown(s.el, s.seg.cell) })).filter((s) => s.text !== s.was);
    setBusy(true);
    await onSave(applyEdits(source, changes));
    setBusy(false);
  };

  return (
    <section className="dr-card de">
      <div className="de-bar" role="toolbar" aria-label="Formatting">
        <button type="button" className="btn btn-sm" onMouseDown={format("bold")} aria-label="Bold"><Bold size={14} aria-hidden="true" /></button>
        <button type="button" className="btn btn-sm" onMouseDown={format("italic")} aria-label="Italics"><Italic size={14} aria-hidden="true" /></button>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={save}>Save</button>
        <button type="button" className="btn btn-sm" onClick={onCancel}>Cancel</button>
        <span className="dr-dim">Saving costs no AI call and can be undone.</span>
      </div>
      <div className="markdown de-page">
        {parts.map((b, i) => {
          if (b.type === "h") return spot(b, b.seg, `h${b.level}`);
          if (b.type === "p") return spot(b, b.seg, "p");
          if (b.type === "quote") return <blockquote key={i}>{spot(b, b.seg, "p")}</blockquote>;
          if (b.type === "li") return (
            <div key={i} className="de-item" style={{ marginLeft: (b.marker.length - b.marker.trimStart().length) * 8 }}>
              <span aria-hidden="true">{/\d/.test(b.marker) ? b.marker.trim() : "•"}</span>{spot(b, b.seg, "div")}
            </div>
          );
          if (b.type === "table") return (
            <table key={i}><tbody>{b.rows.map((row, n) => <tr key={n}>{row.map((c) => spot(b, c, n ? "td" : "th"))}</tr>)}</tbody></table>
          );
          if (b.type === "rule") return <hr key={i} />;
          return <p key={i} className="de-fixed">{b.note}</p>;
        })}
      </div>
    </section>
  );
}
