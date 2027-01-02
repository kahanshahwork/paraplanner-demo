import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { CopyButton } from "../fixes/FixBox";
import { indexText, locate } from "./anchors";
import { asEmail, byWho, groupTitle, whoOf } from "./queries";
import Find, { hit } from "./Find";
import "./annotate.css";

/**
 * A document and the queries on it. One view for a draft's matters, the initial review on the
 * client file and compliance findings on the advice, so the three read the same way.
 *
 * The document opens first, with its contents beside it and nothing marked. "See queries" then
 * offers three ways through them: on the document (only the one opened shows, beside its words),
 * one at a time (the query beside the passage it is about), and the whole list.
 *
 * `items`: { id, level, title, line, quote?, keys?, heading?, done?, answered?, tag?, who?,
 *            question?, ask?, body, about?, aside? } — `who` is who it is put to, `question` what
 *            is asked, in one line, `ask` the words to send on,
 *            `body` what shows when the query is open, `about` more of what it says, used to find
 *            its place, `aside` set on one the person has set aside. The page is never edited to
 *            draw the marks. `aside` (the prop) is what is set aside on the whole case.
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
const VIEWS = [["doc", "On the document"], ["one", "One at a time"], ["list", "Whole list"]];
// A drawn reply shows "#" as h3 and "##" as h4, so every level is looked for.
const HEADINGS = "h1, h2, h3, h4, h5";
const depth = (h) => +h.tagName[1];
/** The headings for the contents. A first heading above all the others is the document's title. */
const headingsOf = (root) => {
  const all = [...root.querySelectorAll(HEADINGS)];
  return all.length > 1 && all.slice(1).every((h) => depth(h) > depth(all[0])) ? all.slice(1) : all;
};
const squash = (title) => String(title || "").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
/** The contents: each main heading, with the headings under it numbered from 1. */
const contentsOf = (heads) => {
  const top = Math.min(...heads.map(depth));
  let n = 0;
  return heads.map((h) => ({ text: h.textContent, sub: depth(h) > top, n: depth(h) > top ? ++n : (n = 0) }));
};
const above = (heads, at) => {
  let found = null;
  for (const h of heads) if (h.compareDocumentPosition(at.startContainer) & Node.DOCUMENT_POSITION_FOLLOWING) found = h;
  return found;
};
/** Where an item points, as a range. A row or a heading found whole is also given back as
    it is, so that all of it is marked. */
function place(root, item, index = indexText(root)) {
  const found = locate(root, index, item);
  if (!found) return null;
  if (!found.nodeType) return { range: found, el: null, start: found.startContainer };
  const range = root.ownerDocument.createRange();
  range.selectNodeContents(found);
  return { range, el: found, start: found };
}
const rectsOf = (at, base) => [...(at.el ? [at.el.getBoundingClientRect()] : at.range.getClientRects())]
  .filter((r) => r.width > 1 && r.height > 1)
  .map((r) => ({ left: r.left - base.left, top: r.top - base.top, width: r.width, height: r.height, row: at.el?.tagName === "TR" }));

/** The part of the document one query is about, copied from the page as it stands. */
function Passage({ page, item, version }) {
  const box = useRef(null), body = useRef(null);
  const [marks, setMarks] = useState([]);
  const [found, setFound] = useState({ heading: "", ok: false });
  useLayoutEffect(() => {
    const root = page.current, into = body.current;
    into.replaceChildren();
    setMarks([]);
    const at = place(root, item);
    if (!at) { setFound({ heading: "", ok: false }); return; }
    const start = at.start.nodeType === 1 ? at.start : at.start.parentElement;
    const head = above(headingsOf(root), at.range);
    into.className = `markdown${start.closest(".cf") ? " cf" : ""}`;       // the client file keeps its tables' look
    const copy = (el, dim) => { const c = el.cloneNode(true); c.removeAttribute("id"); if (dim) c.classList.add("an-dim"); into.append(c); };
    const row = start.closest("tbody tr");
    const block = row ? row.closest("table") : start.closest("ul, ol, p, blockquote, h1, h2, h3, h4, h5, pre, figure") || start;
    if (head && head !== block) copy(head);
    if (row) {                                              // a table keeps its header and the one row
      const table = block.cloneNode(false), body_ = document.createElement("tbody");
      const top = block.querySelector("thead");
      if (top) table.append(top.cloneNode(true));
      body_.append(row.cloneNode(true));
      table.append(body_);
      into.append(table);
    } else {
      copy(block);
      if (block.nextElementSibling && !block.nextElementSibling.matches(HEADINGS)) copy(block.nextElementSibling, true);
    }
    const here = place(into, item);
    if (here) setMarks(rectsOf(here, box.current.getBoundingClientRect()));
    setFound({ heading: head?.textContent || "", ok: true });
  }, [page, item, version]);
  return (
    <div className="an-passage">
      <p className="an-where">{found.ok ? `Where this is${found.heading ? ` · ${found.heading}` : ""}` : "About the document as a whole"}</p>
      <div className="an-excerpt" ref={box} hidden={!found.ok}>
        <div className="markdown" ref={body} />
        {marks.map((m, i) => <span key={i} className={`an-mark an-${item.level} on`} style={{ left: m.left, top: m.top, width: m.width, height: m.height }} aria-hidden="true" />)}
      </div>
    </div>
  );
}

export default function Annotated({ items, children, extra = null, actions = null, version = "", names = null,
                                    onComment = null, noun = "matters", aside = null, onRaise = null }) {
  const named = useMemo(() => ({ ...NAME, ...names }), [names]);
  const [on, setOn] = useState(false);
  const [view, setView] = useState("doc");
  const [active, setActive] = useState(null);
  const [showDone, setShowDone] = useState(false);
  const [only, setOnly] = useState("all");
  const [group, setGroup] = useState("who");
  const [find, setFind] = useState("");
  const [layout, setLayout] = useState({ marks: {}, order: [], section: {}, heads: [] });
  const [width, setWidth] = useState(1200);
  const [cardTop, setCardTop] = useState(0);
  const [here, setHere] = useState(0);                      // the heading being read
  const box = useRef(null), page = useRef(null), card = useRef(null);

  // What is set aside keeps its own group: it is not on the page and not in the counts.
  const live = useMemo(() => items.filter((i) => !i.aside), [items]);
  const set = useMemo(() => {
    const rows = (aside || []).map((r) => ({ ...r, item: items.find((i) => i.aside && squash(i.title) === squash(r.title)) }));
    for (const item of items) {
      if (item.aside && !rows.some((r) => r.item === item)) rows.push({ title: item.title, item });
    }
    return rows;
  }, [aside, items]);
  // One meaning of "open" for every count on the screen: neither settled nor answered.
  const open = live.filter((i) => !i.done && !i.answered);
  const counting = open.filter((i) => i.level !== "idea" && i.level !== "mine" && !i.linked);
  const dealt = live.length - open.length;

  const measure = useCallback(() => {
    const root = page.current, frame = box.current;
    if (!root || !frame) return;
    setWidth(frame.clientWidth);
    const base = frame.getBoundingClientRect(), index = indexText(root), heads = headingsOf(root);
    const marks = {}, section = {}, at = {};
    for (const item of live) {
      const where = place(root, item, index);
      if (!where) continue;
      const rects = rectsOf(where, base);
      if (!rects.length) continue;
      marks[item.id] = rects;
      section[item.id] = above(heads, where.range)?.textContent || "";
      at[item.id] = rects[0].top * 10000 + rects[0].left;
    }
    // Numbers run down the page. Queries about the whole document come first.
    const order = [...live].sort((a, b) => (at[a.id] ?? -1) - (at[b.id] ?? -1)).map((i) => i.id);
    setLayout({ marks, section, order, heads: contentsOf(heads) });
  }, [live]);

  useLayoutEffect(() => { measure(); }, [measure, on, view, version]);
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

  // Where a heading has to land to be clear of the app's header and the bar stuck under it.
  const picked = useRef(0), toc = useRef(null);
  const clear = () => {
    const bar = box.current?.parentElement?.querySelector(".an-bar");
    // The bar sticks under the app's header, so both heights count.
    return bar ? (parseFloat(getComputedStyle(bar).top) || 0) + bar.offsetHeight + 16 : 0;
  };
  const jump = (i) => {
    const head = headingsOf(page.current)[i];
    if (!head) return;
    picked.current = Date.now() + 1200;                       // the one pressed stays lit while the page moves
    setHere(i);
    head.style.scrollMarginTop = `${clear()}px`;
    head.scrollIntoView({ block: "start", behavior: "smooth" });
  };
  useEffect(() => {
    const list = toc.current, lit = list?.querySelector("button.on");
    if (!lit) return;
    const a = lit.getBoundingClientRect(), b = list.getBoundingClientRect();
    if (a.top < b.top || a.bottom > b.bottom) list.scrollTop += a.top - b.top - list.clientHeight / 3;
  }, [here]);

  useEffect(() => {
    const spy = () => {
      if (!page.current || Date.now() < picked.current) return;
      const heads = headingsOf(page.current), line = clear() + 24;
      let n = 0;
      heads.forEach((h, i) => { if (h.getBoundingClientRect().top < line) n = i; });
      setHere(n);
    };
    window.addEventListener("scroll", spy, true);
    return () => window.removeEventListener("scroll", spy, true);
  }, []);

  const byId = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);
  const ordered = layout.order.map((id) => byId.get(id)).filter(Boolean);
  const walk = ordered.filter((i) => !i.done || showDone || i.id === active);
  const picked_ = byId.get(active);
  const current = (picked_ && (!picked_.aside || view === "one") ? picked_ : null) || walk.find((i) => !i.done) || walk[0];
  const number = (item) => layout.order.indexOf(item.id) + 1;

  const narrow = width < 860, roomy = width >= 1060;
  const beside = on && view === "doc" && !narrow;
  const showContents = view === "doc" && layout.heads.length > 1 && (beside ? roomy : width >= 900);

  // The open query sits level with its words.
  const first = current && layout.marks[current.id]?.[0];
  useLayoutEffect(() => {
    if (!beside || !card.current) return;
    const top = first ? Math.max(0, first.top + first.height / 2 - card.current.offsetHeight / 2) : 0;
    setCardTop(Math.max(0, Math.min(top, first ? first.top - 12 : 0)));
  }, [beside, first, current, layout]);

  // Another way through starts from the top of the queries, not from where the page was.
  const first_ = useRef(true);
  useEffect(() => {
    if (first_.current) { first_.current = false; return; }
    if (on && view !== "doc") box.current?.scrollIntoView({ block: "start" });
  }, [on, view]);
  const scrollTo = (selector) => requestAnimationFrame(() =>
    box.current?.querySelector(selector)?.scrollIntoView({ block: "center", behavior: "smooth" }));
  const choose = (item, to = view) => {
    setActive(item.id);
    setView(to);
    if (to === "doc") scrollTo(`[data-mark="${item.id}"]`);
  };
  const at = current ? walk.findIndex((i) => i.id === current.id) : -1;
  const step = (d) => { if (walk.length) choose(walk[(at + d + walk.length) % walk.length]); };
  const seeQueries = () => { setOn(true); setView("doc"); if (current) { setActive(current.id); scrollTo(`[data-mark="${current.id}"]`); } };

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
    const r = range.getBoundingClientRect(), base = box.current.getBoundingClientRect();
    setPick({ quote: quote.slice(0, 1500), before: lead.toString().slice(-60),
              top: r.bottom - base.top + 6, left: Math.max(0, Math.min(r.left - base.left, base.width - 300)) });
  };
  const closePick = () => { setPick(null); setSaid(""); };
  const keep = async () => {
    if (await onComment({ quote: pick.quote, before: pick.before, text: said.trim() }) !== false) { closePick(); setOn(true); }
  };

  const pill = (item) => (item.done ? <span className="an-tag an-done">{item.tag || "Done"}</span>
    : <span className={`an-tag an-${item.level}`}>{named[item.level]}</span>);

  const open_ = current && (
    <article className={`an-card an-${current.level}`} key={current.id} ref={card}>
      <p className="an-kick">{current.aside ? <span className="an-tag an-done">Set aside</span> : pill(current)}
        {!current.aside && <span>{current.number ? `Q${current.number}, ` : ""}{number(current)} of {live.length}</span>}<span>{whoOf(current)}</span>
        {current.tag && !current.done && !current.aside && <span className="an-status">{current.tag}</span>}</p>
      <h3 className={current.question ? "an-label" : undefined}>{current.title}</h3>
      <div className="an-body">{current.body}</div>
      {current.ask && !current.done && !current.noCopy && <CopyButton text={current.ask} label="Copy question" />}
    </article>
  );

  const counted = Object.entries(open.reduce((c, i) => ({ ...c, [i.level]: (c[i.level] || 0) + 1 }), {}));
  const listed = ordered.filter((i) => (only === "all" ? true : only === "open" ? !i.done && !i.answered : i.level === only && !i.done && !i.answered))
    .filter((i) => hit(find, [`Q${number(i)}`, i.title, i.question, i.line, i.about, i.quote, i.heading]));
  const groups = byWho(listed, group === "who" ? whoOf : (i) => layout.section[i.id] || "The document as a whole");

  return (
    <div className={`annotated${on ? " asked" : ""}`}>
      <div className="an-bar" role="toolbar" aria-label={noun}>
        {!on ? (
          <>
            <span className="an-summary">{live.length || set.length
              ? <><b>{counting.length}</b> {noun} open{counted.map(([l, n]) => <span key={l}> · {n} {named[l].toLowerCase()}</span>)}{dealt > 0 && <span> · {dealt} done</span>}{set.length > 0 && <span> · {set.length} set aside</span>}</>
              : `No ${noun} on this document.`}</span>
            {live.length + set.length > 0 && <button type="button" className="btn btn-primary an-see" onClick={seeQueries}>See {noun} <b>{counting.length}</b></button>}
          </>
        ) : (
          <>
            <span className="an-progress"><span><b>{dealt}</b> of {live.length} done{set.length > 0 && ` · ${set.length} set aside`}</span><i><i style={{ width: `${live.length ? (100 * dealt) / live.length : 0}%` }} /></i></span>
            <span className="an-seg" role="group" aria-label={`How to go through the ${noun}`}>
              {VIEWS.map(([id, label]) => <button key={id} type="button" aria-pressed={view === id} onClick={() => { setView(id); if (id === "doc" && current) scrollTo(`[data-mark="${current.id}"]`); }}>{label}</button>)}
            </span>
            <span className="an-acts">{extra}<button type="button" className="btn btn-sm" onClick={() => setOn(false)}>Hide {noun}</button></span>
          </>
        )}
      </div>
      {on && actions}

      <div className={`an-frame view-${on ? view : "doc"}${showContents ? " contents" : ""}${beside ? " beside" : ""}${narrow ? " narrow" : ""}`} ref={box}>
        {showContents && (
          <nav className="an-toc" aria-label="Contents">
            <div ref={toc}>
              <h4>Contents</h4>
              {layout.heads.map((h, i) => {
                const n = on ? open.filter((q) => layout.section[q.id] === h.text).length : 0;
                return (
                  <button key={i} type="button" className={`${h.sub ? "sub" : "top"}${here === i ? " on" : ""}`}
                          aria-current={here === i ? "location" : undefined} onClick={() => jump(i)}>
                    <b aria-hidden="true">{h.sub ? `${h.n}.` : "•"}</b><span>{h.text}</span>{n > 0 && <i title={`${n} open here`}>{n}</i>}
                  </button>
                );
              })}
            </div>
          </nav>
        )}

        {/* The page stays in place in every view: the marks and the passages are read from it. */}
        <div className={`an-page${on && view !== "doc" ? " aside" : ""}`} ref={page} onMouseUp={selected} onKeyUp={selected}>{children}</div>
        {pick && (!on || view === "doc") && (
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

        {on && view === "doc" && (
          <>
            <div className="an-margin" style={beside ? { minHeight: cardTop + (card.current?.offsetHeight || 0) + 60 } : undefined}>
              <div className="an-hold" style={beside ? { top: cardTop } : undefined}>
                {current && !layout.marks[current.id] && <p className="an-loosehead">About the document as a whole</p>}
                {open_ || <p className="an-none">Nothing is open. Every one is dealt with.</p>}
                {walk.length > 1 && (
                  <p className="an-steps">
                    <button type="button" onClick={() => step(-1)}><ChevronLeft size={15} aria-hidden="true" />Previous</button>
                    <button type="button" onClick={() => step(1)}>Next<ChevronRight size={15} aria-hidden="true" /></button>
                  </p>
                )}
              </div>
            </div>
            <div className="an-overlay">
              {walk.map((i) => (layout.marks[i.id] || []).map((m, n) => (
                <button key={`${i.id}-${n}`} type="button" tabIndex={n ? -1 : 0} data-mark={i.id} aria-label={`${number(i)}. ${i.title}`}
                        className={`an-mark an-${i.level}${m.row ? " row" : ""}${current?.id === i.id ? " on" : ""}`}
                        style={{ left: m.left, top: m.top, width: m.width, height: m.height }} onClick={() => setActive(i.id)} />
              )))}
              {walk.map((i) => {
                const m = layout.marks[i.id]?.[layout.marks[i.id].length - 1];
                return m && <button key={i.id} type="button" tabIndex={-1} aria-hidden="true" className={`an-dot an-${i.level}${current?.id === i.id ? " on" : ""}`}
                                    style={{ left: m.left + m.width - 4, top: m.top - 9 }} onClick={() => setActive(i.id)}>{number(i)}</button>;
              })}
              {beside && current && layout.marks[current.id] && <Line mark={layout.marks[current.id]} box={box} top={cardTop} card={card} level={current.level} />}
            </div>
          </>
        )}

        {on && view === "one" && current && (
          <div className="an-one">
            <div>
              {open_}
              {walk.length > 1 && (
                <p className="an-steps">
                  <button type="button" onClick={() => step(-1)}><ChevronLeft size={15} aria-hidden="true" />{walk[(at - 1 + walk.length) % walk.length]?.title}</button>
                  <button type="button" onClick={() => step(1)}>{walk[(at + 1) % walk.length]?.title}<ChevronRight size={15} aria-hidden="true" /></button>
                </p>
              )}
            </div>
            <div>
              <Passage page={page} item={current} version={version} />
              {layout.marks[current.id] && <button type="button" className="btn btn-sm" onClick={() => choose(current, "doc")}>Open in the document</button>}
            </div>
          </div>
        )}
        {on && view === "one" && !current && <p className="an-none">Nothing is open. Every one is dealt with.</p>}

        {on && view === "list" && (
          <div className="an-list">
            <Find value={find} onChange={setFind} label={`Search these ${noun}`} />
            <div className="an-filters">
              <span className="an-seg" role="group" aria-label="Which to show">
                {[["all", `All ${live.length}`], ...counted.map(([l, n]) => [l, `${named[l]} ${n}`]), ["open", `Not answered ${open.length}`]]
                  .map(([id, label]) => <button key={id} type="button" aria-pressed={only === id} onClick={() => setOnly(id)}>{label}</button>)}
              </span>
              <span className="an-seg" role="group" aria-label="Group by">
                {[["who", "One list"], ["section", "By section"]].map(([id, label]) => <button key={id} type="button" aria-pressed={group === id} onClick={() => setGroup(id)}>{label}</button>)}
              </span>
            </div>
            {groups.map(([name, rows]) => {
              const send = rows.filter((i) => !i.done && !i.answered && i.ask);
              return (
                <section key={name}>
                  <header>
                    <h4>{groupTitle(name)} <span>{rows.filter((i) => !i.done && !i.answered).length} of {rows.length} left</span></h4>
                    {send.length > 0 && <CopyButton text={asEmail(send)} label="Copy these as one email" />}
                  </header>
                  {rows.map((i) => (
                    <button key={i.id} type="button" className={`an-row${i.done || i.answered ? " done" : ""}`}
                            onClick={() => { setShowDone(showDone || i.done); choose(i, "one"); }}>
                      {i.answered && !i.done ? <span className="an-tag an-done">Answer saved</span> : pill(i)}
                      <span>{number(i)}. {i.question || i.title}</span>
                      <small>{layout.section[i.id] || ""}</small>
                      <b>{i.done || i.answered ? "View" : "Answer"}</b>
                    </button>
                  ))}
                </section>
              );
            })}
            {!listed.length && <p className="an-none">Nothing to show here.</p>}
            {set.length > 0 && only === "all" && (
              <section className="an-aside">
                <header><h4>Set aside on this case <span>{set.length}</span></h4></header>
                {set.map((r) => (
                  <div key={squash(r.title)} className="an-setrow">
                    <div>
                      <p>{r.title}</p>
                      <small>{[r.reason || r.item?.why_aside, r.by, r.at && new Date(r.at).toLocaleDateString("en-AU")].filter(Boolean).join(" · ")}</small>
                    </div>
                    {r.item && <button type="button" className="btn btn-sm" onClick={() => choose(r.item, "one")}>View</button>}
                    {onRaise && <button type="button" className="btn btn-sm" onClick={() => onRaise(r.title, r.item?.id)}>Raise again</button>}
                  </div>
                ))}
              </section>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

/** From the words, along the space above their line, to the open query. */
function Line({ mark, box, top, card, level }) {
  const [d, setD] = useState(null);
  useLayoutEffect(() => {
    if (!card.current || !box.current) return;
    const c = card.current.getBoundingClientRect(), base = box.current.getBoundingClientRect();
    const last = mark[mark.length - 1], x = last.left + last.width + 5, y = last.top - 4, end = c.left - base.left;
    const to = Math.min(Math.max(y, c.top - base.top + 16), c.bottom - base.top - 16);
    setD({ path: `M ${x} ${last.top - 9} V ${y} H ${end - 34} C ${end - 16} ${y}, ${end - 18} ${to}, ${end} ${to}`, x: end, y: to });
  }, [mark, box, top, card]);
  return d && (
    <svg className={`an-lines an-${level}`} aria-hidden="true"><path d={d.path} /><circle cx={d.x} cy={d.y} r="3.5" /></svg>
  );
}
