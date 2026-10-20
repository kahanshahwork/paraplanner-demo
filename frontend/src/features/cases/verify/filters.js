/* WHICH PARAMETERS A FILTER KEEPS. Blank means the picture holds no value (not
   held, not disclosed, unknown) whether or not it has been acknowledged. An open
   item is something still waiting on the paraplanner: a conflict not yet resolved,
   or a blank not yet acknowledged. "New" is only offered after documents were
   added, and means what those documents introduced or touched. */
const BLANK = ["not_held", "not_disclosed", "unknown"];
export const isBlank = (p) => BLANK.includes(p.status);
export const isOpen = (p) =>
  (p.status === "conflicted" && (!p.conflict || p.conflict.resolution == null)) ||
  (isBlank(p) && !p.acknowledged);

export function paramMatches(p, filter, marks) {
  if (filter === "blanks") return isBlank(p);
  if (filter === "open") return isOpen(p);
  if (filter === "new") return !!marks?.[p.param_id];
  return true;
}
