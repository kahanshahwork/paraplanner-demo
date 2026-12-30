import { money } from "./format.js";

/**
 * How the client picture is put into words. Verify and Client information both read
 * from here, so the same fact is never described two ways.
 *
 * The picture refers to people and documents by id; a person knows them by name, so
 * an id is only ever shown when the picture itself has nothing better.
 */
const STATUS = {
  established:   ["Established", "green"],
  derived:       ["Worked out", "blue"],
  not_disclosed: ["Not disclosed", "amber"],
  not_held:      ["Not held", "gray"],
  conflicted:    ["Conflicted", "red"],
  unknown:       ["Unknown", "amber"],
};
export function statusOf(p) {
  const [label, tone] = STATUS[p.status] || STATUS.unknown;
  return { label, tone };
}

export function showValue(value, unit) {
  if (value === null || value === undefined || value === "") return "";
  if (unit === "AUD") return money(value);
  if (unit === "percent") return `${value}%`;
  if (unit === "years") return `${value} years`;
  return String(value);
}

export const subjectName = (s) => s?.display_name || s?.name || "";

/** "Morgan", "Joint", or "Not said whose" when the picture gives no owner. */
export function ownerName(ccm, id) {
  if (!id) return "Not said whose";
  if (id === "joint") return "Joint";
  return subjectName((ccm?.subjects || []).find((s) => s.subject_id === id)) || id;
}

/** Everyone a goal or a note is about, in words. */
export const scopeNames = (ccm, ids) => (Array.isArray(ids) ? ids : ids ? [ids] : []).map((i) => ownerName(ccm, i)).join(" and ");

export function docName(ccm, id) {
  const d = (ccm?.documents || []).find((x) => x.doc_id === id);
  return d?.filename || d?.title || id || "Document not recorded";
}

/** "Fact find.docx, page 2" */
export const sourceText = (ccm, s) => (s ? docName(ccm, s.doc_id) + (s.page ? `, page ${s.page}` : "") : "");

const KIND = { goal: "Goal", reason_for_advice: "Reason for advice", scope_statement: "Scope",
               adviser_instruction: "Adviser instruction", note: "Note" };
export const NARRATIVE_KINDS = Object.entries(KIND);
export function narrativeKind(n) {
  const k = n.kind || n.type || "note";
  return KIND[k] || (k.charAt(0).toUpperCase() + k.slice(1)).replace(/_/g, " ");
}
/** The entry as written. Older pictures kept it under `verbatim` or `text`. */
export const narrativeText = (n) => n.statement || n.verbatim || n.text || "";

/** An area's values under the person each belongs to: each subject in turn, then joint,
 *  then anyone the picture names without listing, so nothing can disappear. */
export function byOwner(ccm, params) {
  const order = [...(ccm?.subjects || []).map((s) => s.subject_id), "joint"];
  const groups = new Map(order.map((k) => [k, []]));
  for (const p of params) {
    const k = p.owner || "";
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(p);
  }
  return [...groups].filter(([, rows]) => rows.length).map(([key, rows]) => ({ key, name: ownerName(ccm, key), rows }));
}
