/**
 * What a compliance review says, sorted for reading. No screen and no network here, so
 * the page and the Word report cannot tell two different stories.
 *
 * Three standards, never mixed: what is MANDATORY (the only thing that can be a
 * finding), what is GOOD TO HAVE, and BEST PRACTICE. The last two are suggestions and
 * are never counted with the first.
 */
import { count } from "../clients/status.js";

export const STATUS = {
  pass: { label: "Met", tone: "green" },
  demonstrated: { label: "Shown in the file", tone: "green" },
  fail: { label: "Not met", tone: "red" },
  not_demonstrated: { label: "Not shown in the file", tone: "red" },
  partly_demonstrated: { label: "Partly shown", tone: "amber" },
  conflicted: { label: "Documents disagree", tone: "amber" },
  adviser_to_confirm: { label: "For the adviser to confirm", tone: "blue" },
  not_checked: { label: "Could not be checked", tone: "gray" },
};
export const statusOf = (e) => (e.applies ? STATUS[e.status] || STATUS.not_checked : { label: "Does not apply", tone: "gray" });
export const isOpen = (e) => e.applies && !["pass", "demonstrated"].includes(e.status);

export const SEVERITY = [
  { id: "critical", label: "Critical", about: "Fix before anything else." },
  { id: "material", label: "Material", about: "Needs to be put right." },
  { id: "minor", label: "Minor", about: "Small, and still required." },
  { id: "none", label: "Not graded", about: "No severity was given." },
];

export const OUTCOME = {
  contradicted: { label: "Contradicted", tone: "red" },
  no_source_found: { label: "No source found", tone: "amber" },
  not_settled: { label: "Not settled", tone: "gray" },
  calculated: { label: "Worked out", tone: "green" },
  traced: { label: "Found in the file", tone: "green" },
};
export const settled = (t) => t.outcome === "traced" || t.outcome === "calculated";

const FIX = ["fail", "not_demonstrated", "partly_demonstrated", "conflicted"];

/** The mandatory findings, by what a reader does about them. `acks` are the practice's
    own acknowledgements; an acknowledged finding moves to its own group and keeps
    everything else about it. */
export function sortLedger(ledger, acks = [], reviewId = null) {
  const mine = new Map(acks.filter((a) => a.review_id === reviewId).map((a) => [a.entry_id, a]));
  const open = ledger.filter(isOpen);
  const waiting = open.filter((e) => !mine.has(e.entry_id));
  const fix = waiting.filter((e) => FIX.includes(e.status));
  return {
    fix: SEVERITY.map((s) => ({ ...s, items: fix.filter((e) => e.severity === s.id) })).filter((g) => g.items.length),
    fixCount: fix.length,
    confirm: waiting.filter((e) => e.status === "adviser_to_confirm"),
    unchecked: waiting.filter((e) => e.status === "not_checked"),
    acknowledged: open.filter((e) => mine.has(e.entry_id)).map((e) => ({ ...e, ack: mine.get(e.entry_id) })),
    met: ledger.filter((e) => e.applies && !isOpen(e)),
    notApplicable: ledger.filter((e) => !e.applies),
  };
}

/** One sentence in counts. Never a verdict. */
export function headline(result, sorted) {
  const loose = result.source_trace.filter((t) => !settled(t)).length;
  const bits = [
    sorted.fixCount && `${count(sorted.fixCount, "thing")} to fix`,
    sorted.confirm.length && `${sorted.confirm.length} for the adviser to confirm`,
    sorted.unchecked.length && `${sorted.unchecked.length} that could not be checked`,
    loose && `${count(loose, "figure")} without a clear source`,
  ].filter(Boolean);
  if (!bits.length) return result.incomplete ? "Incomplete report." : `Nothing open across ${count(result.coverage.obligations_considered, "requirement")}.`;
  const last = bits.pop();
  const s = bits.length ? `${bits.join(", ")} and ${last}` : last;
  return `${s[0].toUpperCase()}${s.slice(1)}.`;
}

const ACTION = {
  obtain: "Get", record: "Record", add_to_document: "Add to the document", correct_document: "Correct in the document",
  remove_from_document: "Take out of the document", contact_client: "Contact the client",
  adviser_to_reconsider: "For the adviser to reconsider", licensee_to_assess: "For the licensee to assess",
};
const WHO = { adviser: "Adviser", paraplanner: "Paraplanner", practice: "Practice", licensee: "Licensee" };
export const steps = (e) => (Array.isArray(e.how_to_close?.steps) ? e.how_to_close.steps : [])
  .filter((s) => s && s.what).map((s) => ({ action: ACTION[s.action] || "", what: s.what, who: WHO[s.who] || "" }));

const TEST = {
  client_based: "Based on this client", starting_point_and_alternatives: "Where they start, and the alternatives",
  better_off: "Better off", priority: "Client's interests first", weighing_and_order: "How it was weighed",
  scope_and_what_the_position_raises: "What was in scope", understandable: "Easy to understand",
};
const RESULT = { yes: "Yes", partly: "Partly", no: "No" };
export const tests = (e) => (Array.isArray(e.assessment?.tests) ? e.assessment.tests : [])
  .filter((t) => t && RESULT[t.result]).map((t) => ({ label: TEST[t.test] || t.test, result: RESULT[t.result], reasons: t.reasons || "" }));

export const UNMATCHED = "Check this against the page: these words were not found in the document's text.";

/** "Fact find.docx, page 2" for a cited document id. */
export function cite(ev, documents) {
  const d = documents.find((x) => x.doc_id === ev?.document);
  return [d?.name || ev?.document, ev?.location].filter(Boolean).join(", ");
}

export const NOTE = "This is an automated check. It counts what it found and never decides whether advice is compliant. That judgement, and the final sign-off, stay with you.";
export const suppliedText = { whole: "the whole file", part: "part of the file", not_stated: "a file not stated to be complete" };

// ------------------------------------------------------------------ Word ---
const cell = (s) => String(s ?? "").replace(/\|/g, "\\|").replace(/\r?\n/g, "<br>").trim();
const line = (s) => String(s ?? "").replace(/\s*\r?\n\s*/g, " ").replace(/^([#>|-])/, "\\$1").trim();

export function reportToMarkdown({ rec, clientName, caseName, when }) {
  const { result, documents } = rec;
  const s = sortLedger(result.ledger, rec.acknowledgements, rec.review_id);
  const L = ["# Compliance review", "", `**${line(documents[0].name)}**`, "",
    "| | |", "|---|---|",
    `| Client | ${cell(clientName)} |`, `| Advice | ${cell(caseName)} |`, `| Reviewed | ${cell(when)}, by ${cell(rec.by)} |`,
    `| Checked against | The law as held at ${cell(rec.as_at)}, version ${cell(rec.res_version || "not recorded")} |`,
    `| Given to the review | ${cell(`${count(documents.length - 1, "file document")}, answered as ${suppliedText[rec.supplied]}`)} |`, "",
    `**${headline(result, s)}**`, "", ...(result.incomplete ? [`**${result.incomplete}**`, ""] : []), NOTE, ""];

  const finding = (e, i) => {
    L.push(`### ${i + 1}. ${line(e.title)}`, "", "| | |", "|---|---|", `| Status | ${statusOf(e).label} |`);
    if (e.source_reference) L.push(`| Requirement | ${cell(e.source_reference)} |`);
    if (e.finding) L.push(`| What the file shows | ${cell(e.finding)} |`);
    const ev = e.evidence.filter((x) => x?.quote || x?.location).map((x) => `${x.quote ? `“${cell(x.quote)}” ` : ""}${cell(cite(x, documents))}${x.unmatched ? `. ${UNMATCHED}` : ""}`);
    if (ev.length) L.push(`| Evidence | ${ev.join("<br>")} |`);
    const st = steps(e).map((x, n) => `${n + 1}. ${cell([x.action, x.what].filter(Boolean).join(": "))}${x.who ? ` (${x.who})` : ""}`);
    if (st.length) L.push(`| How to fix it | ${st.join("<br>")} |`);
    if (e.ack) L.push(`| Acknowledged | ${cell(`${e.ack.by}, ${String(e.ack.at).slice(0, 10)}. ${e.ack.reason}`)} |`);
    L.push("");
  };
  const group = (title, items, note) => {
    if (!items.length) return;
    L.push(`## ${title} (${items.length})`, "");
    if (note) L.push(note, "");
    items.forEach(finding);
  };
  s.fix.forEach((g) => group(`Mandatory: ${g.label.toLowerCase()}`, g.items, g.about));
  group("For the adviser to confirm", s.confirm);
  group("Could not be checked", s.unchecked);
  group("Acknowledged by the practice", s.acknowledged);

  const loose = result.source_trace.filter((t) => !settled(t));
  if (loose.length) {
    L.push(`## Figures and facts without a clear source (${loose.length})`, "", "| Figure or fact | In the document | Result | What would settle it |", "|---|---|---|---|");
    loose.forEach((t) => L.push(`| ${cell(t.item)} | ${cell(t.document_value)} | ${OUTCOME[t.outcome].label} | ${cell(t.source_needed)} |`));
    L.push("");
  }
  const practices = (title, items) => {
    if (!items.length) return;
    L.push(`## ${title} (${items.length})`, "", "Suggestions only. None of these is a finding.", "");
    items.forEach((p) => L.push(`- **${line(p.practice)}** ${line(p.what_it_would_add)}`));
    L.push("");
  };
  practices("Good to have", result.good_to_have);
  practices("Best practice", result.best_practice);
  if (result.inputs_not_seen.length) L.push("## Not supplied", "", ...result.inputs_not_seen.map((x) => `- ${line(x)}`), "");
  L.push(`## Everything checked (${result.ledger.length})`, "", "| Requirement | Reference | Result |", "|---|---|---|",
    ...result.ledger.map((e) => `| ${cell(e.title)} | ${cell(e.source_reference)} | ${statusOf(e).label} |`), "");
  return L.join("\n");
}

/** What to say about a row whose question hangs on another, or was put at an earlier step. */
export function putBefore(result, row) {
  const all = [...(result.ledger || []), ...(result.source_trace || []), ...(result.cross_checks || [])];
  const name = (id) => {
    const x = all.find((y) => [y.obligation_id, y.trace_id, y.entry_id].includes(id));
    return x ? x.title || x.item || x.what : "";
  };
  const under = (Array.isArray(row.asked_in) ? row.asked_in : []).map(name).filter(Boolean);
  return [row.already_raised && `Already raised: ${row.already_raised}.`,
          under.length && `Answered with the question under: ${under.join("; ")}.`].filter(Boolean).join(" ");
}
