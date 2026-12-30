/**
 * Which documents each part of the picture comes from. No React here, so it is tested
 * on its own. A picture saved before every source was kept has one source a narrative
 * and reads the same way.
 */
export const sourcesOf = (n) => (n?.sources?.length ? n.sources : n?.source ? [n.source] : []);

const unique = (ids) => [...new Set(ids.filter(Boolean))];

/** Every passage behind a value: what states it, both sides of a disagreement, and any
 *  further document recorded as saying the same. */
export function paramCites(p) {
  const out = [], seen = new Set();
  for (const s of [...(p.provenance || []), ...(p.conflict?.values || [])]) {
    const key = `${s.doc_id}|${s.excerpt || ""}|${s.page || ""}`;
    if (s.doc_id && !seen.has(key)) { seen.add(key); out.push(s); }
  }
  for (const id of p.corroborated_by || []) {
    if (!out.some((s) => s.doc_id === id)) out.push({ doc_id: id });
  }
  return out;
}

export const paramDocs = (p) => unique(paramCites(p).map((s) => s.doc_id));
export const narrativeDocs = (n) => unique(sourcesOf(n).map((s) => s.doc_id));

/** An observation comes from the documents behind what it points at. */
export function observationDocs(ccm, o) {
  const params = new Set(o.refers_to?.parameters || []), words = new Set(o.refers_to?.narratives || []);
  const ids = sourcesOf(o).map((s) => s.doc_id);
  for (const a of ccm.areas || []) for (const p of a.parameters || []) if (params.has(p.param_id)) ids.push(...paramDocs(p));
  for (const n of ccm.narratives || []) if (words.has(n.narrative_id)) ids.push(...narrativeDocs(n));
  return unique(ids);
}

/** What was found in each document. An entry from several documents counts under each. */
export function docCounts(ccm) {
  const rows = new Map((ccm.documents || []).map((d) => [d.doc_id, { facts: 0, conflicts: 0, narratives: 0, observations: 0 }]));
  const add = (ids, key) => ids.forEach((id) => { if (rows.has(id)) rows.get(id)[key]++; });
  for (const a of ccm.areas || []) for (const p of a.parameters || []) {
    add(paramDocs(p), "facts");
    if (p.conflict) add(paramDocs(p), "conflicts");
  }
  for (const n of ccm.narratives || []) add(narrativeDocs(n), "narratives");
  for (const o of ccm.observations || []) add(observationDocs(ccm, o), "observations");
  return rows;
}

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const countWords = (c) => [plural(c.facts, "fact"), plural(c.conflicts, "conflict"),
  plural(c.narratives, "goal or note", "goals and notes"), plural(c.observations, "observation")].join(", ");

export const documentsLabel = (cites) => plural(unique(cites.map((s) => s.doc_id)).length, "document");

/** The test for each kind of entry under a chosen document; "" means every document. */
export const inDoc = (ccm, doc) => ({
  param: (p) => !doc || paramDocs(p).includes(doc),
  narrative: (n) => !doc || narrativeDocs(n).includes(doc),
  observation: (o) => !doc || observationDocs(ccm, o).includes(doc),
});

/** The disagreeing values, each once, with every document that states it. */
export function groupValues(values = []) {
  const out = [];
  for (const v of values) {
    let g = out.find((x) => x.value === v.value && x.unit === v.unit);
    if (!g) out.push(g = { value: v.value, unit: v.unit, docs: [] });
    if (v.doc_id && !g.docs.includes(v.doc_id)) g.docs.push(v.doc_id);
  }
  return out;
}
