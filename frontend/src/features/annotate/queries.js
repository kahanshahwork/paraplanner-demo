/**
 * Who can answer a query, and the words that go to them. No React, so it is tested on its own.
 */
const WHO = [
  [/super(annuation)? fund|\bfund\b|trustee/i, "Ask the super fund"],
  [/insurer|insurance company/i, "Ask the insurer"],
  [/accountant/i, "Ask the accountant"],
  [/\bclient\b/i, "Ask the client"],
  [/advis[eo]r/i, "Ask the adviser"],
  [/paraplanner/i, "For the paraplanner"],
  [/licensee|practice/i, "Ask the licensee"],
];
export const WHO_DEFAULT = "Ask the adviser";

/** The name of the group a query belongs to, from whoever it was said to come from. */
export function whoName(from) {
  const text = String(from || "").trim();
  if (!text) return WHO_DEFAULT;
  return WHO.find(([re]) => re.test(text))?.[1] || `Ask ${text.replace(/[.\s]+$/, "")}`;
}

/** An instruction such as "Ask the client for a statement" says who in its first words. */
export const askedIn = (text) => /^\s*(?:ask|get (?:this )?from|request from)\s+((?:the\s+)?[\w'’]+(?:\s+fund)?)/i.exec(String(text || ""))?.[1] || "";

export const whoOf = (item) => item.who || WHO_DEFAULT;

/** Groups in the order their first query appears. */
export function byWho(items, key) {
  const groups = new Map();
  for (const i of items) {
    const k = key(i);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(i);
  }
  return [...groups];
}

/** The heading over a group in the list: who it goes to, without "Ask". */
export const groupTitle = (name) => name.replace(/^(Ask|For) (.)/, (_, __, c) => c.toUpperCase());

export const asEmail = (items) => items.map((i, n) => `${n + 1}. ${i.ask.split("\n").join("\n   ")}`).join("\n\n");
