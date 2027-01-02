import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowUpRight, Pin, PinOff, Plus, Search, X } from "lucide-react";
import { useAuth } from "../../features/auth/AuthContext";
import { LISTS, SUB_ICON, read, usePins } from "./pins";
import useDismiss from "./useDismiss";

/** The small bar on the left. A pinned list opens beside it with its own search,
 *  so going to one client does not mean opening the whole Clients page. */
export default function PinBar({ asked, answered }) {
  const { user } = useAuth();
  const isOwner = user?.role === "owner";
  const [pins, toggle] = usePins(user?.username || "me");
  const [open, setOpen] = useState("");
  const [lists, setLists] = useState({});
  const [query, setQuery] = useState("");
  const { pathname, search } = useLocation();
  const close = useCallback(() => setOpen(""), []);
  const ref = useDismiss(!!open, close);
  useEffect(close, [pathname, search, close]);
  useEffect(() => setQuery(""), [open]);
  // The search pill at the top asks for a list to be opened here.
  useEffect(() => { if (asked) { setOpen(asked); answered(); } }, [asked, answered]);

  const load = useCallback((id) => {
    read(id, isOwner)
      .then((d) => setLists((l) => ({ ...l, [id]: d })))
      .catch((e) => setLists((l) => ({ ...l, [id]: { title: LISTS[id]?.label || "Pinned", failed: String(e.message || e), rows: [] } })));
  }, [isOwner]);
  // Pinned clients and cases need their names for the bar; a list is read when opened.
  useEffect(() => { pins.filter((p) => p.includes(":") && !lists[p]).forEach(load); }, [pins, lists, load]);
  useEffect(() => { if (open && open !== "+") load(open); }, [open, load]);

  const list = open && open !== "+" ? lists[open] : null;
  const words = query.trim().toLowerCase();
  const rows = (list?.rows || []).filter((r) => !words || `${r.title} ${r.sub}`.toLowerCase().includes(words));

  return (
    <div ref={ref}>
      <aside className="pinbar" aria-label="Pinned">
        {pins.map((id) => {
          const kind = id.split(":")[0];
          const Icon = LISTS[id]?.icon || SUB_ICON[kind] || Pin;
          const label = LISTS[id]?.label || lists[id]?.title || "…";
          return (
            <button key={id} type="button" className={`pin-item${open === id ? " on" : ""}`} title={label}
                    aria-expanded={open === id} onClick={() => setOpen((o) => (o === id ? "" : id))}>
              <Icon size={18} aria-hidden="true" /><span>{LISTS[id] ? LISTS[id].short || label : label.split(/[\s:]+/)[0]}</span>
            </button>
          );
        })}
        <button type="button" className={`pin-item pin-add${open === "+" ? " on" : ""}`} title="Pin a list"
                aria-expanded={open === "+"} onClick={() => setOpen((o) => (o === "+" ? "" : "+"))}>
          <Plus size={18} aria-hidden="true" /><span>Pin</span>
        </button>
      </aside>

      {open === "+" && (
        <section className="pin-panel" aria-label="Pin a list">
          <header><h2>Pin a list</h2><button type="button" className="pin-round" aria-label="Close" onClick={close}><X size={15} /></button></header>
          <div className="pin-rows">
            {Object.entries(LISTS).map(([id, l]) => (
              <button key={id} type="button" className="pin-row" aria-pressed={pins.includes(id)} onClick={() => toggle(id)}>
                <span className="dock-ico"><l.icon size={16} aria-hidden="true" /></span>
                <span className="pin-text"><b>{l.label}</b></span>
                {pins.includes(id) ? <PinOff size={15} aria-hidden="true" /> : <Pin size={15} aria-hidden="true" />}
              </button>
            ))}
          </div>
          <p className="pin-note">To pin one client, advisor or case, open its list and press the pin beside it.</p>
        </section>
      )}

      {open && open !== "+" && (
        <section className="pin-panel" aria-label={list?.title || "Pinned list"}>
          <header>
            <h2>{list?.title || "Opening…"}</h2>
            {list?.to && <Link className="pin-round" to={list.to} title="Open the whole page" aria-label="Open the whole page" onClick={close}><ArrowUpRight size={15} /></Link>}
            <button type="button" className="pin-round" title="Unpin" aria-label="Unpin" onClick={() => { toggle(open); close(); }}>
              {pins.includes(open) ? <PinOff size={15} /> : <Pin size={15} />}
            </button>
            <button type="button" className="pin-round" aria-label="Close" onClick={close}><X size={15} /></button>
          </header>
          {list && (list.rows.length > 0) && (
            <label className="pin-search"><Search size={15} aria-hidden="true" />
              <input autoFocus placeholder={`Search ${list.title.toLowerCase()}`} value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
          )}
          <div className="pin-rows">
            {list?.failed && <p className="pin-note">Could not open this list: {list.failed}</p>}
            {list?.gone && <p className="pin-note">This is no longer here. Unpin it above.</p>}
            {list && !list.failed && !list.gone && rows.length === 0 && <p className="pin-note">{words ? "Nothing matches." : "Nothing here yet."}</p>}
            {rows.map((r) => (
              <div className="pin-row" key={r.key}>
                <Link className="pin-text" to={r.to} onClick={close}><b>{r.title}</b>{r.sub && <small>{r.sub}</small>}</Link>
                {r.pin && (
                  <button type="button" className="pin-round" aria-pressed={pins.includes(r.pin)}
                          title={pins.includes(r.pin) ? "Unpin" : "Pin to the side bar"} aria-label={`${pins.includes(r.pin) ? "Unpin" : "Pin"} ${r.title}`}
                          onClick={() => toggle(r.pin)}>
                    {pins.includes(r.pin) ? <PinOff size={14} /> : <Pin size={14} />}
                  </button>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
