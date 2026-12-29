/*
 * reviewDoc.js — the Initial review as markdown, so the adviser query pack goes
 * through the same Word export as everything else.
 *
 * It mirrors exactly what "Export PDF" prints: the findings and confirmations
 * the screen is showing (dismissed ones only when "Show dismissed" is on), and
 * never the candidate strategies, which the screen marks as excluded.
 */
import { ANSWER_CELL } from "./answerCell";
import { asksOf } from "../annotate/asks";
import { stamp } from "../../lib/datetime";

const cell = (s) => String(s ?? "").replace(/\|/g, "\\|").replace(/\r?\n/g, "<br>").trim();
const bullets = (a) => (a || []).map((x) => `• ${cell(x)}`).join("<br>");

const boxes = (options) => options.map((o) => `☐ ${cell(o)}`).join("<br>");
const CHOICES = { confirm: ["Yes", "No"], send: ["Sent", "Not available"] };
const choicesOf = (a) => (a.answer === "choose" ? a.options : CHOICES[a.answer] || []);

/** The questions of one query, each with its boxes to tick. */
function questionRows(f) {
  const asks = asksOf(f);
  if (!asks.length) return f.query ? [`| Query | ${cell(f.query)} |`] : [];
  return asks.flatMap((a, i) => [
    `| Question${asks.length > 1 ? ` ${i + 1}` : ""} | **${cell(a.ask)}** |`,
    a.known.length ? `| Already held | ${bullets(a.known)} |` : "",
    choicesOf(a).length ? `| Tick one | ${boxes(choicesOf(a))} |` : "",
  ].filter(Boolean));
}

export function reviewToMarkdown({ review, groups, grouped, confirmations }) {
  const L = [];
  L.push("# Adviser query pack", "");
  L.push(`Case review of CCM v${review.ccm_version} · generated ${stamp(review.generated_at)}`, "");
  // THE REFERENCE THE ANSWERS COME BACK AGAINST. The app reads the returned file
  // by this review's id and by each query's own reference (never by position or
  // wording), so a file made from an earlier review is recognised as one.
  if (review.review_id) L.push(`Review ref: ${review.review_id}`, "");
  L.push("**To answer:** type in the shaded “Adviser’s answer” cell under each question, or tick a box, save the file, and return it. "
    + "Please leave the Reference rows as they are — the answers are matched to the queries by them.", "");
  if (review.summary?.headline) L.push(review.summary.headline, "");

  if (review.nominated_strategies?.length) {
    L.push("## Nominated strategies", "", "Bound from the adviser's instructions.", "",
      "| Strategy | Eligible | Information |", "|---|---|---|");
    for (const s of review.nominated_strategies)
      L.push(`| ${cell(`${s.strategy_id} — ${s.strategy_name}`)} | ${cell(s.eligible || "—")} | ${cell(s.information || "—")} |`);
    L.push("");
  }

  for (const g of groups) {
    const items = grouped[g.key] || [];
    if (!items.length) continue;
    L.push(`## ${g.label} (${items.length})`, "", g.hint + ".", "");
    items.forEach((f, i) => {
      L.push(`### ${i + 1}. ${cell(f.title)}${f.authored_by === "paraplanner" ? " (added by the paraplanner)" : ""}${f.status === "dismissed" ? " (dismissed)" : ""}`, "");
      L.push("| | |", "|---|---|");
      L.push(`| Reference | ${cell(f.finding_id)} |`);
      L.push(...questionRows(f));
      L.push(`| Adviser's answer | ${f.resolution ? cell(f.resolution) : ANSWER_CELL} |`);
      if (f.holds?.length) L.push(`| The picture holds | ${bullets(f.holds)} |`);
      if (f.missing_items?.length) L.push(`| Not held (${f.missing_items.length}) | ${bullets(f.missing_items)} |`);
      if (f.detail) L.push(`| Detail | ${cell(f.detail)} |`);
      const src = f.about?.id || f.requirement_source?.id;
      if (src) L.push(`| Source | ${cell(`${f.about?.type || f.requirement_source?.type}: ${src}${f.about?.name ? ` · ${f.about.name}` : ""}`)} |`);
      L.push("");
    });
  }

  if (confirmations.length) {
    L.push(`## Confirmations (${confirmations.length})`, "", "Yes/no judgement calls only the adviser can make.", "",
      "| Ref | Question | Why it matters | Tick one | Adviser's answer |", "|---|---|---|---|---|");
    confirmations.forEach((c) => L.push(
      `| ${cell(c.confirmation_id)} | ${cell(c.asked_as)} | ${cell(c.means)} | ${c.resolution ? "" : boxes(["Yes", "No"])} | ${c.resolution ? cell(c.resolution) : ANSWER_CELL} |`));
    L.push("");
  }
  return L.join("\n");
}
