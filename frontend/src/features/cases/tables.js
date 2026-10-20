// Spreadsheets attached to a picture (the CCM's `tables` section). The app owns
// them: the extraction model never writes one. Which parameters came from a
// workbook is read from the provenance each parameter already carries, so it
// follows the person's edits (an added or deleted parameter changes the list).

export const tablesOf = (ccm) =>
  Array.isArray(ccm?.tables) ? ccm.tables.filter((t) => t && t.table_id) : [];

export function docIdsOf(p) {
  const ids = new Set();
  (p.provenance || []).forEach((pr) => { if (pr?.doc_id) ids.add(pr.doc_id); });
  (p.conflict?.values || []).forEach((v) => { if (v?.doc_id) ids.add(v.doc_id); });
  return ids;
}

/** doc_id -> table, for the tables the model's document ids could be matched to. */
export function tableByDoc(ccm) {
  const m = {};
  tablesOf(ccm).forEach((t) => { if (t.doc_id) m[t.doc_id] = t; });
  return m;
}

/** The parameters in the picture taken from this workbook. */
export function paramsOfTable(ccm, table) {
  if (!table?.doc_id) return [];
  const subj = {};
  (ccm.subjects || []).forEach((s) => { subj[s.subject_id] = s.display_name || s.name; });
  const out = [];
  (ccm.areas || []).forEach((a) => (a.parameters || []).forEach((p) => {
    if (docIdsOf(p).has(table.doc_id)) {
      out.push({
        param_id: p.param_id, label: p.label || "", area: a.label || "", area_id: a.area_id,
        owner: p.owner === "joint" ? "Joint" : (subj[p.owner] || p.owner || ""),
      });
    }
  }));
  return out;
}

/** What needs the person's attention: tables updated since or gone from the case,
 *  and tables the later models are not sent because of size. */
export function tableAttention(ccm, meta) {
  const state = meta?.state || {};
  const updated = tablesOf(ccm).filter((t) => state[t.table_id]?.state === "updated");
  const gone = tablesOf(ccm).filter((t) => state[t.table_id]?.state === "removed");
  const omitted = meta?.budget?.omitted || [];
  return { updated, gone, omitted, any: updated.length + gone.length + omitted.length > 0 };
}
