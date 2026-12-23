import { useEffect, useRef } from "react";
import { Plus, X } from "lucide-react";

/** One optional thing, as a small tile at the side. */
export function Tile({ icon: Icon, title, summary, onOpen }) {
  return (
    <button type="button" className={`sp-tile${summary ? " on" : ""}`} onClick={onOpen} aria-haspopup="dialog">
      <Icon size={18} aria-hidden="true" />
      <span><strong>{title}</strong><small>{summary || "Optional"}</small></span>
      {!summary && <Plus size={16} aria-hidden="true" />}
    </button>
  );
}

/** Its panel, opened over the page. It stays mounted while closed, so nothing typed is lost. */
export default function SidePanel({ title, open, onClose, children }) {
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const before = document.activeElement;
    box.current?.focus();
    const key = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("keydown", key); before?.focus?.(); };
  }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="sp" hidden={!open}>
      <div className="sp-shade" onClick={onClose} />
      <section className="sp-panel" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={box}>
        <header><h2>{title}</h2>
          <button type="button" className="btn btn-sm btn-primary" onClick={onClose}>Done</button>
          <button type="button" className="sp-x" aria-label="Close" onClick={onClose}><X size={18} aria-hidden="true" /></button>
        </header>
        <div className="sp-body">{children}</div>
      </section>
    </div>
  );
}
