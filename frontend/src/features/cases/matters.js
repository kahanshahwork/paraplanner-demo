// Goals, instructions and notes grouped by matter, for the screens. The picture
// keeps every narrative as read; `matters` only lists which belong together. One
// the list does not mention (added by hand, say) stands on its own, so nothing
// is ever hidden. A picture read before grouping gives one group per narrative.
export function matterGroups(narratives = [], matters = []) {
  const byId = new Map(narratives.filter((n) => n?.narrative_id).map((n) => [n.narrative_id, n]));
  const placed = new Set();
  const groups = [];
  for (const m of matters || []) {
    const items = [];
    for (const id of m?.narrative_ids || []) {
      if (byId.has(id) && !placed.has(id)) { placed.add(id); items.push(byId.get(id)); }
    }
    if (items.length) groups.push({ id: m.matter_id || items[0].narrative_id, title: m.title || "", differs: m.differs || "", items });
  }
  for (const n of narratives) {
    if (!placed.has(n.narrative_id)) groups.push({ id: `m_${n.narrative_id}`, title: "", differs: "", items: [n] });
  }
  return groups;
}

/** A group needs its own heading when it holds several statements or they differ. */
export const isGroup = (g) => g.items.length > 1 || Boolean(g.differs);
