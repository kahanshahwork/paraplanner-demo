import { useEffect, useId, useRef, useState } from "react";
import { AlertTriangle, Check, Info, MoreHorizontal } from "lucide-react";
import "./ui.css";

/** Two letters for a person or client: first letters of the first two words. */
function initials(name) {
  const words = String(name || "").split(/[\s&]+/).filter(Boolean);
  if (!words.length) return "?";
  return (words.length > 1 ? words[0][0] + words[1][0] : words[0].slice(0, 2)).toUpperCase();
}

/** The same name always gets the same tint, so a client is recognised by colour
 *  as well as by name. It says who, never good or bad. */
function tintOf(name) {
  let h = 2166136261;                          // FNV-1a, then its high bits: they vary most
  for (const ch of String(name || "")) h = Math.imul(h ^ ch.codePointAt(0), 16777619) >>> 0;
  return ((h >>> 13) % 6) + 1;
}

export function Avatar({ name, size = 38 }) {
  const t = tintOf(name);
  return (
    <span className="avatar" aria-hidden="true"
          style={{ width: size, height: size, fontSize: Math.round(size * .36),
                   background: `var(--tint-${t})`, color: `var(--tint-${t}-ink)` }}>
      {initials(name)}
    </span>
  );
}

/** The top of every page: what it is, one line about it, and what you can do. */
export function PageHead({ title, sub, badge, children }) {
  return (
    <header className="page-head">
      <div className="page-head-text">
        <h1 className="page-title">{title}{badge}</h1>
        {sub && <p className="page-sub">{sub}</p>}
      </div>
      {children && <div className="page-actions">{children}</div>}
    </header>
  );
}

/** Nothing here yet: say what goes here, and offer the way to add it. */
export function Empty({ icon: Icon, title, children, action }) {
  return (
    <div className="empty">
      {Icon && <span className="empty-icon"><Icon size={22} aria-hidden="true" /></span>}
      {title && <strong>{title}</strong>}
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

/** Grey rows in the shape of what is coming. Said aloud as "Loading". */
export function Skeleton({ rows = 4, label = "Loading" }) {
  return (
    <div className="skel" role="status" aria-label={label}>
      {Array.from({ length: rows }, (_, i) => (
        <div className="skel-row" key={i}>
          <span className="skel-dot" />
          <span className="skel-lines"><i style={{ width: `${46 - (i % 3) * 9}%` }} /><i style={{ width: `${28 - (i % 2) * 8}%` }} /></span>
        </div>
      ))}
    </div>
  );
}

/** One line that says how something went. `tone` is good, warn, bad or nothing. */
export function Notice({ tone = "", children }) {
  const Icon = tone === "good" ? Check : tone ? AlertTriangle : Info;
  return (
    <div className={`notice ${tone}`.trim()} role={tone === "bad" ? "alert" : "status"}>
      <Icon size={18} aria-hidden="true" /><div>{children}</div>
    </div>
  );
}

/**
 * Figures in columns. cols: [{key, label, numeric, render(row)}]; `actions(row)` adds
 * what can be done with a row at its end. On a phone each row is a labelled block.
 */
export function DataTable({ cols, rows, rowKey, actions }) {
  return (
    <table className="data">
      <thead>
        <tr>
          {cols.map((c) => <th key={c.key} scope="col" className={c.numeric ? "num" : undefined}>{c.label}</th>)}
          {actions && <th><span className="sr-only">Actions</span></th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={rowKey ? rowKey(r) : i}>
            {cols.map((c) => <td key={c.key} data-label={c.label} className={c.numeric ? "num" : undefined}>{c.render(r)}</td>)}
            {actions && <td className="end">{actions(r)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Plain counts in one line. Not cards: a count is not a thing to press. */
export function Stats({ items }) {
  return (
    <dl className="stats">
      {items.map((s) => (
        <div key={s.label} className="stats-item">
          <dt>{s.label}</dt>
          <dd className={s.tone && s.value ? `tone-${s.tone}` : undefined}>{s.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * The "more" button at the end of a row, for what is done rarely (such as Delete).
 * Arrow keys move, Esc closes and returns to the button. It opens upward when
 * there is no room below.
 */
export function RowMenu({ label, items }) {
  const [open, setOpen] = useState(false);
  const [up, setUp] = useState(false);
  const box = useRef(null);
  const btn = useRef(null);
  const id = useId();

  useEffect(() => {
    if (!open) return undefined;
    box.current?.querySelector('[role="menuitem"]')?.focus();
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const onKeyDown = (e) => {
    e.stopPropagation();                       // the row behind has its own Enter
    if (!open) return;
    const all = [...box.current.querySelectorAll('[role="menuitem"]')];
    const at = all.indexOf(document.activeElement);
    if (e.key === "Escape") { setOpen(false); btn.current?.focus(); }
    else if (e.key === "Tab") setOpen(false);
    else if (e.key === "ArrowDown") { e.preventDefault(); all[(at + 1) % all.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); all[(at - 1 + all.length) % all.length]?.focus(); }
  };

  return (
    <div className="rowmenu" ref={box} onClick={(e) => e.stopPropagation()} onKeyDown={onKeyDown}>
      <button ref={btn} type="button" className="icon-btn" aria-label={label} aria-haspopup="menu"
              aria-expanded={open} aria-controls={open ? id : undefined}
              onClick={() => {
                const r = btn.current.getBoundingClientRect();
                setUp(window.innerHeight - r.bottom < 60 + items.length * 40);
                setOpen((o) => !o);
              }}>
        <MoreHorizontal size={18} aria-hidden="true" />
      </button>
      {open && (
        <div className={"menu" + (up ? " menu-up" : "")} role="menu" id={id}>
          {items.map((it) => (
            <button key={it.label} type="button" role="menuitem" tabIndex={-1}
                    className={"menu-item" + (it.danger ? " danger" : "")}
                    onClick={() => { setOpen(false); it.onSelect(); }}>
              {it.icon && <it.icon size={16} aria-hidden="true" />}{it.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
