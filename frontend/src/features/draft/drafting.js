/**
 * The words and the sorting for the SoA and RoA section, and the turning of each source's
 * matters into comments. No screen and no network, so it is tested on its own.
 */
import { asksOf } from "../annotate/asks.js";
import { ANSWER_CELL } from "../rich/answerCell.js";
import { fresh, points } from "../annotate/words.js";

export const KIND = { soa: "Statement of Advice", roa: "Record of Advice" };
export const STATUS = { open: "Open", answered: "Answer saved", dismissed: "Set aside", settled: "Settled" };
export const isDone = (i) => i.status === "settled" || i.status === "dismissed";

/** Plain headings for the groups the writer files its matters under. */
export const groupName = (g) => String(g || "Other").replace(/\s*[—–-]\s*not in the document.*$/i, "");

export function counts(issues) {
  const c = { must: 0, good: 0, best: 0, idea: 0, answered: 0, done: 0 };
  for (const i of issues) {
    if (isDone(i)) { c.done += 1; continue; }
    c[i.kind === "suggestion" ? "idea" : i.level] += 1;
    if (i.status === "answered") c.answered += 1;
  }
  return c;
}

/** Matters grouped for the overview, what must be settled first. */
export function byGroup(issues) {
  const rank = { must: 0, good: 1, best: 2 };
  const groups = new Map();
  for (const i of issues) {
    const g = groupName(i.group);
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(i);
  }
  return [...groups].map(([name, items]) => ({ name, items: items.sort((a, b) => rank[a.level] - rank[b.level]) }))
    .sort((a, b) => rank[a.items[0].level] - rank[b.items[0].level]);
}

/** What goes to a revision run for one matter. */
export const matterOf = (i) => ({ id: i.id, title: i.title, what: i.what || "", where: i.quote || i.heading || "",
                                  how: i.do || "", answer: i.answer || "", group: i.group || "" });

/** The adviser's comment, as a matter for the one pass: their words are their direction. */
export const WHOLE = "uall";
export const commentMatter = (c) => ({ id: c.id, title: c.id === WHOLE ? "The adviser's instructions" : "The adviser's comment",
                                       what: c.id === WHOLE ? "Instructions for the document as a whole." : "The adviser selected these words and commented on them.",
                                       where: c.quote || "", how: "Do what it asks, and change nothing else.", answer: c.text, group: "" });

export const VERDICT = {
  suits: { label: "Suits", tone: "green" },
  suits_with_changes: { label: "Suits with changes", tone: "amber" },
  does_not_suit: { label: "Does not suit", tone: "red" },
  cannot_be_done: { label: "Cannot be done", tone: "red" },
  facts_needed: { label: "Facts needed", tone: "gray" },
};
export const SCORE = ["Works against it", "No change", "Helps a little", "Helps clearly", "Meets it"];
export const ANSWER = { yes: { label: "Yes", tone: "green" }, no: { label: "No", tone: "red" }, undetermined: { label: "Not settled", tone: "amber" } };

export const STEP_FIELDS = [
  ["strategy", "Strategy", "What is done in this step"],
  ["amount", "Amount", "How much"],
  ["source", "Money comes from", "Where the money is now"],
  ["destination", "Money goes to", "Where it ends up"],
  ["timing", "When", "Date, age or event"],
  ["note", "Note", "Anything else Orin should keep to"],
];
export const emptyStep = () => Object.fromEntries(STEP_FIELDS.map(([k]) => [k, ""]));
/** A new step assumes nothing about the one before it. */
export const nextStep = () => emptyStep();

/**
 * The Word file for the adviser: the questions on one page, then about three to a page, each
 * with everything known about it and a box to answer in. A matter whose wording is ready
 * needs nothing from the adviser.
 */
export function queryPack(issues, title, fixes = {}) {
  const rank = { must: 0, good: 1, best: 2 };
  const asked = issues.filter((i) => !isDone(i) && i.kind !== "suggestion" && !["ready", "applied"].includes(fixes[i.id]?.state))
    .sort((a, b) => rank[a.level] - rank[b.level]);
  if (!asked.length) return "";
  const when = (i) => (i.level === "must" ? "Before issue" : "Worth checking");
  const many = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
  const must = asked.filter((i) => i.level === "must").length;
  const L = ["# Questions for you", "", title, "",
    `There ${asked.length === 1 ? "is" : "are"} **${many(asked.length, "question")}** for you. Each one has a box for your answer.`
      + (must ? ` ${must} must be answered before the advice can be issued.` : ""), "",
  ];
  for (const name of ["Before issue", "Worth checking"]) {
    const rows = asked.flatMap((i, n) => (when(i) === name ? [`- **${n + 1}**   ${i.title}`] : []));
    if (rows.length) L.push(`**${name}**`, "", ...rows, "");
  }
  asked.forEach((i, n) => {
    const f = fixes[i.id];
    const asks = asksOf(f).length ? asksOf(f) : asksOf(i);
    const seen = new Set();
    const put = (label, text) => {
      const list = fresh(points(text), seen);
      if (!list.length) return;
      if (label) L.push(`**${label}:**`, "");
      L.push(...(list.length === 1 && !label ? list : list.map((p) => `- ${p}`)), "");
    };
    L.push("", n % 3 ? "---" : "<!-- pagebreak -->", "", `### ${n + 1}. ${i.title}`, "");
    // A query with its question written: the question, its boxes, then everything behind it.
    if (asks.length) {
      asks.forEach((a) => {
        L.push(`**${a.ask}**`, "");
        if (a.known.length) L.push(...a.known.map((k) => `- ${k}`), "");
        const choices = a.answer === "choose" ? a.options : { confirm: ["Yes", "No"], send: ["Sent", "Not available"] }[a.answer] || [];
        if (choices.length) L.push("| Tick one |", "|---|", `| ${choices.map((o) => `☐ ${o.replace(/\|/g, "\\|")}`).join("<br>")} |`, "");
      });
      L.push("| Your answer |", "|---|", `| ${ANSWER_CELL} |`, "", "**Detail**", "");
      put("", i.what);
      put("Why", [i.why, f?.why].filter(Boolean).join("\n"));
      if (i.quote) L.push(`> **In the advice:** “${i.quote}”`, "");
      else if (i.heading) L.push(`> **In the advice:** ${i.heading}`, "");
      return;
    }
    put("", i.what);
    if (f?.state === "need") {
      put("Please send", [f.what, f.form].filter(Boolean).join("\n"));
    } else if (f?.state === "decide") {
      put("Your decision", f.question);
    } else put("What we need", i.do);
    put("Why", [i.why, f?.why].filter(Boolean).join("\n"));
    if (i.quote) L.push(`> **In the advice:** “${i.quote}”`, "");
    else if (i.heading) L.push(`> **In the advice:** ${i.heading}`, "");
    L.push("| Your answer |", "|---|", `| ${ANSWER_CELL} |`);
  });
  return L.join("\n");
}
