import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { indexText, locate, stack } from "./anchors";
import "./annotate.css";

/**
 * A document with its comments beside it. One view for adviser matters on a draft, the
 * initial review on the client file, and compliance findings on the advice, so the three
 * read the same way.
 *
 * `items`: { id, level: "must"|"good"|"best"|"idea", title, line, quote?, keys?, heading?,
 *            done?, tag?, quick?, body }  — `quick` is the next step, shown without opening;
 *            `body` is what shows when a comment is opened.
 * The page itself is never edited to draw highlights: they are laid over it.
 */
export const LEVELS = [
  { id: "mine", label: "Your comment" },
  { id: "must", label: "Must fix" },
  { id: "good", label: "Good to have" },
  { id: "best", label: "Best practice" },
  { id: "idea", label: "Suggestion" },
  { id: "figure", label: "Figures and sums" },
];
const NAME = Object.fromEntries(LEVELS.map((l) => [l.id, l.label]));

export default function Annotated({ items, children, extra = null, version = "", names = null, onComment = null }) {
  const named = useMemo(() => ({ ...NAME, ...names }), [names]);
  const [active, setActive] = useState(null);
  const [off, setOff] = useState(() => new Set());
  const [showDone, setShowDone] = useState(false);
  const [layout, setLayout] = useState({ marks: {}, tops: {}, height: 0, lines: {}, placed: {} });
  const [narrow, setNarrow] = useState(false);
  const box = useRef(null), page = useRef(null), margin = useRef(null);
  const cards = useRef(new Map());

  // Selecting words opens a small box. Ignoring it costs nothing: it goes when the selection does.
  const [pick, setPick] = useState(null);
  const [said, setSaid] = useState("");
  const selected = () => {
    if (!onComment) return;
    const sel = window.getSelection(), root = page.current;
    const quote = String(sel || "").trim();
    if (quote.length < 3 || !sel.rangeCount || !root.contains(sel.anchorNode) || !root.contains(sel.focusNode)) {
      if (!said) setPick(null);
      return;
    }
    const range = sel.getRangeAt(0), lead = range.cloneRange();
    lead.setStart(root, 0);
    lead.setEnd(range.startContainer, range.startOffset);
    const at = range.getBoundingClientRect(), base = box.current.getBoundingClientRect();
    setPick({ quote: quote.slice(0, 1500), before: lead.toString().slice(-60),
              top: at.bottom - base.top + 6, left: Math.max(0, Math.min(at.left - base.left, base.width - 300)) });
  };
  const closePick = () => { setPick(null); setSaid(""); };
  const keep = async () => {
    if (await onComment({ quote: pick.quote, before: pick.before, text: said.trim() }) !== false) closePick();
  };

  const shown = useMemo(() => items.filter((i) => !off.has(i.level) && (showDone || !i.done)), [items, off, showDone]);
  const doneCount = items.filter((i) => i.done).length;

  const measure = useCallback(() => {
    const root = page.current, frame = box.current;
    if (!root || !frame) return;
    const isNarrow = frame.clientWidth < 900;
    setNarrow(isNarrow);
    const base = frame.getBoundingClientRect();
    const index = indexText(root);
    const marks = {}, placed = {}, want = [];
    for (const item of shown) {
      const at = locate(root, index, item);
      if (!at) continue;
      const rects = [...at.getClientRects()].filter((r) => r.width > 1 && r.height > 1);
      if (!rects.length) continue;
      marks[item.id] = rects.map((r) => ({ left: r.left - base.left, top: r.top - base.top, width: r.width, height: r.height }));
      placed[item.id] = true;
    }
    for (const item of shown) {
      if (!placed[item.id]) continue;
      // Each card is centred on the words it is about.
      const first = marks[item.id][0], height = cards.current.get(item.id)?.offsetHeight || 72;
      want.push({ id: item.id, want: Math.max(0, first.top + first.height / 2 - height / 2), height });
    }
    const loose = margin.current?.querySelector(".an-loose")?.offsetHeight || 0;
    // The room above the first comment, filled with a list of them all.
    const gap = want.length ? Math.min(...want.map((w) => w.want)) - loose : 0;
    for (const w of want) w.want = Math.max(w.want, loose ? loose + 12 : 0);
    const { tops, height } = stack(want);
    const lines = {};
    if (!isNarrow) {
      const edge = root.getBoundingClientRect().right - base.left;
      const card = (margin.current?.getBoundingClientRect().left || 0) - base.left;
      for (const id of Object.keys(tops)) {
        const last = marks[id][marks[id].length - 1];
        const y1 = last.top + last.height - 1, under = y1 + 5, x1 = Math.min(last.left + last.width, edge);
        const y2 = tops[id] + (cards.current.get(id)?.offsetHeight || 72) / 2;
        lines[id] = `M ${x1} ${y1} Q ${x1 + 1} ${under} ${x1 + 6} ${under} L ${edge + 4} ${under} C ${edge + 22} ${under}, ${card - 22} ${y2}, ${card - 3} ${y2}`;
      }
    }
    setLayout({ marks, tops, height, lines, placed, gap });
  }, [shown]);

  useLayoutEffect(() => { measure(); }, [measure, active, version]);
  useEffect(() => {
    // Charts and diagrams are drawn after the text, and move everything below them.
    let timer = 0;
    const later = () => { clearTimeout(timer); timer = setTimeout(measure, 60); };
    const size = new ResizeObserver(later);
    const change = new MutationObserver(later);
    if (page.current) { size.observe(page.current); change.observe(page.current, { childList: true, subtree: true }); }
    if (box.current) size.observe(box.current);
    document.fonts?.ready.then(later);
    return () => { clearTimeout(timer); size.disconnect(); change.disconnect(); };
  }, [measure]);

  const open = (id, from) => {
    setActive(id);
    requestAnimationFrame(() => {
      const el = from === "card" ? box.current?.querySelector(`[data-mark="${id}"]`) : cards.current.get(id);
      el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  };
  const order = useMemo(() => [...shown].sort((a, b) => (layout.tops[a.id] ?? -1) - (layout.tops[b.id] ?? -1)), [shown, layout.tops]);
  const step = (d) => {
    if (!order.length) return;
    const i = order.findIndex((x) => x.id === active);
    jump(order[(i + d + order.length) % order.length] || order[0]);
  };
  const jump = (next) => {
    setActive(next.id);
    requestAnimationFrame(() => (box.current?.querySelector(`[data-mark="${next.id}"]`) || cards.current.get(next.id))
      ?.scrollIntoView({ block: "center", behavior: "smooth" }));
  };
  const toggle = (level) => setOff((s) => { const n = new Set(s); if (n.has(level)) n.delete(level); else n.add(level); return n; });

  const card = (item, style) => (
    <article key={item.id} ref={(el) => { if (el) cards.current.set(item.id, el); else cards.current.delete(item.id); }}
             className={`an-card an-${item.level}${active === item.id ? " on" : ""}${item.done ? " done" : ""}`} style={style}>
      <button type="button" className="an-cardhead" aria-expanded={active === item.id}
              onClick={() => (active === item.id ? setActive(null) : open(item.id, "card"))}>
        <span className="an-tags"><span className="an-tag">{named[item.level]}</span>{item.tag && <span className="an-status">{item.tag}</span>}</span>
        <strong>{item.title}</strong>
        {active !== item.id && !item.quick && item.line && <span className="an-line">{item.line}</span>}
      </button>
      {active !== item.id && item.quick && <div className="an-quick">{item.quick}</div>}
      {active === item.id && <div className="an-body">{item.body}</div>}
    </article>
  );
  const loose = shown.filter((i) => !layout.placed[i.id]);

  return (
    <div className="annotated">
      <div className="an-bar" role="toolbar" aria-label="Comments">
        {LEVELS.map((l) => {
          const n = items.filter((i) => i.level === l.id && !i.done).length;
          if (!items.some((i) => i.level === l.id)) return null;
          return (
            <button key={l.id} type="button" className={`an-chip an-${l.id}`} aria-pressed={!off.has(l.id)} onClick={() => toggle(l.id)}>
              <i aria-hidden="true" />{named[l.id]} <b>{n}</b>
            </button>
          );
        })}
        {doneCount > 0 && <label className="an-showdone"><input type="checkbox" checked={showDone} onChange={(e) => setShowDone(e.target.checked)} />Show settled ({doneCount})</label>}
        <span className="an-acts">
        <button type="button" className="an-nav" onClick={() => step(-1)} aria-label="Previous comment"><ChevronUp size={16} aria-hidden="true" /></button>
        <button type="button" className="an-nav" onClick={() => step(1)} aria-label="Next comment"><ChevronDown size={16} aria-hidden="true" /></button>
        {extra}
        </span>
      </div>
      <div className={`an-frame${narrow ? " narrow" : ""}`} ref={box}>
        <div className="an-page" ref={page} onMouseUp={selected} onKeyUp={selected}>{children}</div>
        {pick && (
          <form className="an-new" style={{ top: pick.top, left: pick.left }} onSubmit={(e) => { e.preventDefault(); keep(); }}
                onKeyDown={(e) => { if (e.key === "Escape") closePick(); }}>
            <textarea rows={2} value={said} onChange={(e) => setSaid(e.target.value)} aria-label="Comment on the selected words"
                      placeholder="Add a comment on the selected words" />
            <div>
              <button type="submit" className="btn btn-sm btn-primary" disabled={!said.trim()}>Comment</button>
              <button type="button" className="btn btn-sm" onClick={closePick}>Close</button>
            </div>
          </form>
        )}
        <div className="an-margin" ref={margin} style={narrow ? undefined : { minHeight: layout.height }}>
          {loose.length > 0 && (
            <div className="an-loose">
              <p className="an-loosehead">About the document as a whole</p>
              {loose.map((i) => card(i))}
            </div>
          )}
          {!narrow && layout.gap > 200 && (
            <ul className="an-index" style={{ maxHeight: layout.gap - 24 }} aria-label="All comments">
              {order.filter((i) => layout.placed[i.id]).map((i) => (
                <li key={i.id} className={`an-${i.level}`}>
                  <button type="button" onClick={() => jump(i)}><i aria-hidden="true" />{i.title}</button>
                </li>
              ))}
            </ul>
          )}
          {shown.filter((i) => layout.placed[i.id]).map((i) => card(i, narrow ? undefined : { position: "absolute", top: layout.tops[i.id] ?? 0 }))}
          {!shown.length && <p className="an-none">Nothing to show here.</p>}
        </div>
        <div className="an-overlay">
          {shown.map((i) => (layout.marks[i.id] || []).map((m, n) => (
            <button key={`${i.id}-${n}`} type="button" tabIndex={n ? -1 : 0} data-mark={i.id} aria-label={`${named[i.level]}: ${i.title}`}
                    className={`an-mark an-${i.level}${active === i.id ? " on" : ""}`} style={m} onClick={() => open(i.id, "mark")} />
          )))}
          {!narrow && (
            <svg className="an-lines" aria-hidden="true">
              {shown.map((i) => layout.lines[i.id] && (
                <g key={i.id} className={`an-${i.level}${active === i.id ? " on" : ""}`}>
                  <path d={layout.lines[i.id]} markerEnd="" />
                  {active === i.id && <circle r="4" cx={Number(layout.lines[i.id].split(" ")[1])} cy={Number(layout.lines[i.id].split(" ")[2])} />}
                </g>
              ))}
            </svg>
          )}
        </div>
      </div>
    </div>
  );
}
