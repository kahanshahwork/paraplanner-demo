// Supporting material kept beside a picture (the CCM's `supplementary` section). The
// app attaches it; a person can only take an item out or put a left-out one back.
// No React here, so it is tested on its own.

export const supplementsOf = (ccm) =>
  Array.isArray(ccm?.supplementary) ? ccm.supplementary.filter((e) => e && e.supp_id) : [];

export function pagesLabel(e) {
  if (!e.first_page) return "";
  return !e.last_page || e.last_page === e.first_page
    ? `page ${e.first_page}` : `pages ${e.first_page} to ${e.last_page}`;
}

/** What later stages receive besides the description. */
export const TEXT_NOTE = {
  none: "No text on these pages: later steps get the description only",
  partial: "Some pages have no text",
  no_pages: "Pages not identified: later steps get the description only",
};

/** The items to show under a chosen document; "" means every document. */
export const inDocument = (list, doc) => list.filter((e) => !doc || e.doc_id === doc);

/** Items under their subject, subjects in the order first met, items in page order. */
export function byTopic(list) {
  const groups = new Map();
  for (const e of list) {
    const topic = (e.topic || "").trim() || "Other";
    const key = topic.toLowerCase();
    if (!groups.has(key)) groups.set(key, { topic, items: [] });
    groups.get(key).items.push(e);
  }
  const out = [...groups.values()];
  out.forEach((g) => g.items.sort((a, b) => String(a.doc_id).localeCompare(String(b.doc_id), undefined, { numeric: true })
    || (a.first_page || 0) - (b.first_page || 0)));
  return out;
}

export function supplementAttention(ccm, meta) {
  const state = meta?.supplements || {};
  return supplementsOf(ccm).some((e) => ["updated", "removed"].includes(state[e.supp_id]?.state));
}
