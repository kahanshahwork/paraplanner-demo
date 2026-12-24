import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Bold, Italic } from "lucide-react";
import RichMessage from "../rich/RichMessage";
import { applyEdits, blocks, toMarkdown } from "./editSource";
import { editablePlaces } from "./editPlaces";

/**
 * The draft, typed over where it stands. The page is drawn exactly as it is always
 * drawn, tables and charts included; its words are then made editable in place, and
 * only the stretches that were changed are written back to the source.
 */
export default function DraftEditor({ source, onSave, onCancel }) {
  const parts = useMemo(() => blocks(source), [source]);
  const page = useRef(null);
  const spots = useRef([]);
  const [busy, setBusy] = useState(false);

  useLayoutEffect(() => {
    spots.current = editablePlaces(page.current, parts).map(({ el, block, seg }) => {
      el.contentEditable = "true";
      el.spellcheck = true;
      el.classList.add("de-spot");
      return { el, block, seg, was: toMarkdown(el, seg.cell) };
    });
  }, [parts]);

  const format = (cmd) => (e) => { e.preventDefault(); document.execCommand(cmd); };
  const save = async () => {
    const changes = spots.current.map((s) => ({ ...s, text: toMarkdown(s.el, s.seg.cell) })).filter((s) => s.text !== s.was);
    setBusy(true);
    await onSave(applyEdits(source, changes));
    setBusy(false);
  };
  const keys = (e) => { if (e.key === "Enter") { e.preventDefault(); document.execCommand("insertLineBreak"); } };
  const paste = (e) => { e.preventDefault(); document.execCommand("insertText", false, e.clipboardData.getData("text/plain")); };

  return (
    <section className="dr-card de">
      <div className="de-bar" role="toolbar" aria-label="Formatting">
        <button type="button" className="btn btn-sm" onMouseDown={format("bold")} aria-label="Bold"><Bold size={14} aria-hidden="true" /></button>
        <button type="button" className="btn btn-sm" onMouseDown={format("italic")} aria-label="Italics"><Italic size={14} aria-hidden="true" /></button>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={save}>Save</button>
        <button type="button" className="btn btn-sm" onClick={onCancel}>Cancel</button>
      </div>
      <div className="markdown de-page" ref={page} onKeyDown={keys} onPaste={paste}><RichMessage text={source} /></div>
    </section>
  );
}
