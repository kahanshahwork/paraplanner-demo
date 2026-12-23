/**
 * Turning a review into comments on the client file. No React here, so it is tested on
 * its own. Each matter appears once: a finding, a confirmation or a strategy the facts
 * point to, pointed at the value or the words it is about.
 */
const LEVEL = { blocking: "must", attention: "good" };

export const keysOf = (f) => [...(f.refers_to?.parameters || []), ...(f.refers_to?.narratives || [])];

export function reviewItems(review, { showDismissed = false } = {}) {
  const out = [];
  for (const f of review?.findings || []) {
    if (f.status === "dismissed" && !showDismissed) continue;
    out.push({ id: f.finding_id, source: "finding", level: LEVEL[f.severity] || "good", title: f.title || f.query || "Matter",
               line: f.query || f.detail || "", keys: keysOf(f), done: !!f.resolution || f.status !== "open",
               tag: f.resolution ? "Answered" : f.status === "dismissed" ? "Set aside" : "", raw: f });
  }
  for (const c of review?.confirmations || []) {
    out.push({ id: c.confirmation_id, source: "confirmation", level: "good", title: c.asked_as || "To confirm",
               line: c.means || "", keys: keysOf(c), done: !!c.resolution || c.status !== "open",
               tag: c.resolution ? "Answered" : "To confirm", raw: c });
  }
  for (const x of review?.candidates || []) {
    out.push({ id: x.candidate_id, source: "candidate", level: "idea", title: x.strategy_name || x.strategy_id,
               line: x.unheld_items?.length ? `Not held: ${x.unheld_items.join(", ")}` : "The client's facts point to this.",
               keys: keysOf(x), done: false, raw: x });
  }
  return out;
}
