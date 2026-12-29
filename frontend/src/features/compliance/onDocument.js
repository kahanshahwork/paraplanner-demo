/**
 * A compliance review as comments on the advice it checked. No React here, so it is
 * tested on its own.
 *
 * One matter, one comment: a figure or a sum that a requirement already quotes joins
 * that requirement's comment, and a matter the draft's own notes already raised says
 * where it stands there instead of arriving as new.
 */
import { squash } from "../annotate/anchors.js";
import { asksOf } from "../annotate/asks.js";
import { putBefore, settled, statusOf, steps } from "./compliance.js";

const DOCUMENT_ACTIONS = ["add_to_document", "correct_document", "remove_from_document"];
export const changesDocument = (e) => (e.how_to_close?.steps || []).some((s) => DOCUMENT_ACTIONS.includes(s?.action));

const overlaps = (a, b) => {
  const x = squash(a), y = squash(b);
  return x.length > 7 && y.length > 7 && (x.includes(y) || y.includes(x));
};

const quoteIn = (evidence, docId) => (evidence || []).find((x) => x?.quote && x.document === docId && !x.unmatched)?.quote || "";

export function complianceItems(result, documents, acknowledgements = [], reviewId = null, issues = []) {
  const docId = documents[0]?.doc_id;
  const acks = new Map(acknowledgements.filter((a) => a.review_id === reviewId).map((a) => [a.entry_id, a]));
  const items = [];
  const earlier = (quote) => quote && issues.find((i) => overlaps(i.where, quote));

  for (const e of result.ledger.filter((x) => x.applies && !["pass", "demonstrated"].includes(x.status))) {
    const quote = quoteIn(e.evidence, docId);
    const seen = earlier(quote);
    const ack = acks.get(e.entry_id);
    items.push({
      id: e.entry_id, source: "requirement", level: e.confirm && e.status === "adviser_to_confirm" ? "figure" : "must", title: e.title, line: e.finding, quote,
      heading: (e.evidence || []).find((x) => x?.document === docId && x.location)?.location || "",
      done: !!ack, tag: ack ? "Acknowledged" : e.already_raised ? "Already raised" : seen ? "Raised at drafting" : statusOf(e).label,
      put: putBefore(result, e),
      entry: { ...e, ack }, earlier: seen || null, figures: [], asks: asksOf(e),
      fixable: changesDocument(e), how: steps(e).map((s) => [s.action, s.what].filter(Boolean).join(": ")).join("\n"),
    });
  }

  const joinOrAdd = (value, note, make, asks) => {
    const host = items.find((i) => i.source === "requirement" && i.quote && squash(value).length > 2 && squash(i.quote).includes(squash(value)));
    // The question of a figure goes with whichever comment now holds it.
    if (host) { host.figures.push(note); host.asks = [...(host.asks || []), ...asks]; }
    else items.push({ level: "figure", quote: value, figures: [note], asks, ...make });
  };
  for (const t of result.source_trace.filter((x) => !settled(x))) {
    const note = { what: t.item, value: t.document_value, needed: t.source_needed || "" };
    joinOrAdd(t.document_value, note, { id: t.trace_id, source: "figure", title: t.item, quote: quoteIn(t.evidence, docId) || t.document_value,
      line: t.source_needed || "Nothing in the file supports this figure as it stands.",
      heading: t.document_locations?.[0] || "", tag: t.outcome === "contradicted" ? "Contradicted" : "No source", fixable: false }, asksOf(t));
  }
  result.cross_checks.filter((x) => x.agrees === false).forEach((x, n) => {
    const note = { what: x.what, value: x.document_value, needed: `Worked out again, it is ${x.recomputed_value}. ${x.working || ""}` };
    joinOrAdd(x.document_value, note, { id: `sum-${n}`, source: "sum", quote: quoteIn(x.evidence, docId) || x.document_value, title: x.what, line: note.needed, tag: "Sum does not agree",
      fixable: true, how: `The figure should be ${x.recomputed_value}. ${x.working || ""}` }, asksOf(x));
  });

  const byEntry = new Map(result.ledger.map((e) => [e.entry_id, e]));
  const practices = (list, level, prefix) => list.forEach((p, n) => {
    const related = (p.related_obligations || []).map((id) => byEntry.get(id) || result.ledger.find((e) => e.obligation_id === id)).filter(Boolean);
    const quote = quoteIn(p.evidence, docId) || related.map((e) => quoteIn(e.evidence, docId)).find(Boolean) || "";
    items.push({ id: `${prefix}-${n}`, source: "practice", level, title: p.practice, line: p.what_it_would_add, quote,
      heading: (p.evidence || []).find((x) => x?.document === docId && x.location)?.location || p.area || "", done: false, tag: p.weight ? `${p.weight} weight` : "", practice: p,
      fixable: true, how: p.what_it_would_add, figures: [] });
  });
  practices(result.good_to_have, "good", "good");
  practices(result.best_practice, "best", "best");
  return items;
}

/** What the draft is asked to change, for the chosen comments only. */
export function matterFor(item, direction = "") {
  return { id: String(item.id).slice(0, 40), title: (item.title || "").slice(0, 600),
           what: (item.line || "").slice(0, 4000), where: (item.quote || "").slice(0, 2000),
           how: (item.how || "").slice(0, 4000), answer: direction.slice(0, 4000) };
}
