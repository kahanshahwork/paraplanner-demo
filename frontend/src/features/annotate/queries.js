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

const squashed = (t) => String(t || "").toLowerCase().replace(/[^\p{L}\p{N} ]/gu, " ");

/** The name of the group a query belongs to, from whoever it was said to come from.
    `people` are the client's own names, so that "Ask Jo, through you" is the client. */
export function whoName(from, people = []) {
  const text = String(from || "").trim();
  if (!text) return WHO_DEFAULT;
  const words = ` ${squashed(text)} `;
  const named = people.flatMap((n) => squashed(n).split(" ")).filter((w) => w.length > 1);
  const hit = WHO.find(([re]) => re.test(text))?.[1];
  if (hit && !/adviser$|you$/i.test(hit)) return hit;
  if (named.some((w) => words.includes(` ${w} `))) return "Ask the client";
  if (hit) return hit;
  // A long sentence is not a name: its first few words are, when they are few.
  const short = text.split(/[,;:(]|\bthrough\b|\bwith\b|\band\b/i)[0].replace(/[.\s]+$/, "").trim();
  return short && short.split(/\s+/).length <= 5 ? `Ask ${short}` : WHO_DEFAULT;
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
