import { useId, useState } from "react";
import { ChevronDown } from "lucide-react";

/** One pill-shaped heading that opens what is under it. */
export default function Expand({ title, count = "", children, start = false }) {
  const [open, setOpen] = useState(start);
  const id = useId();
  return (
    <section className={`share-fold${open ? " open" : ""}`}>
      <button type="button" className="share-fold-head" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}>
        <span>{title}</span>
        {count !== "" && <span className="share-fold-count">{count}</span>}
        <ChevronDown size={16} aria-hidden="true" />
      </button>
      {open && <div className="share-fold-body" id={id}>{children}</div>}
    </section>
  );
}

/** A small choice that is on or off. */
export function Pill({ on, onClick, children, sent = false, ...rest }) {
  return (
    <button type="button" className={`share-pill${on ? " on" : ""}`} aria-pressed={Boolean(on)} onClick={onClick} {...rest}>
      <span className="share-pill-words">{children}</span>
      {sent && <span className="share-pill-sent">Sent</span>}
    </button>
  );
}
