/**
 * Turning a review into comments on the client file. No React here, so it is tested on
 * its own. Each matter appears once: a finding, a confirmation or a strategy the facts
 * point to, pointed at the value or the words it is about.
 */
import { isAnswered } from "../../annotate/asks.js";

/** How one matter's question hangs on another's, in words. */
export function linkedSays(review, item) {
  const id = (x) => x.finding_id || x.confirmation_id;
  const all = [...(review?.findings || []), ...(review?.confirmations || [])];
  const name = (x) => x.title || x.asked_as || id(x);
  const under = all.filter((x) => (item.asked_in || []).includes(id(x))).map(name);
  const covers = all.filter((x) => (x.asked_in || []).includes(id(item))).map(name);
  return [under.length && `Answered with the question under: ${under.join("; ")}.`,
          covers.length && `This answer also settles: ${covers.join("; ")}.`].filter(Boolean).join(" ");
}

const LEVEL = { blocking: "must", attention: "good" };

export const keysOf = (f) => [...(f.refers_to?.parameters || []), ...(f.refers_to?.narratives || [])];

export function reviewItems(review, { showDismissed = false } = {}) {
  const out = [];
  for (const f of review?.findings || []) {
    if (f.status === "dismissed" && !showDismissed) continue;
    out.push({ id: f.finding_id, number: f.number, source: "finding", level: LEVEL[f.severity] || "good", title: f.title || f.query || "Matter",
               line: f.query || f.detail || "", keys: keysOf(f), done: isAnswered(f) || f.status !== "open",
               // Shown beside the matter whose question covers it, and not counted a second time.
               linked: !f.number && !(f.asks || []).length && (f.asked_in || []).length > 0,
               tag: isAnswered(f) ? "Answered" : f.status === "dismissed" ? "Set aside" : f.partial ? "Partly answered" : "", raw: f });
  }
  for (const c of review?.confirmations || []) {
    out.push({ id: c.confirmation_id, number: c.number, source: "confirmation", level: "good", title: c.asked_as || "To confirm",
               line: c.means || "", keys: keysOf(c), done: isAnswered(c) || c.status !== "open",
               tag: isAnswered(c) ? "Answered" : "To confirm", raw: c });
  }
  for (const x of review?.candidates || []) {
    out.push({ id: x.candidate_id, source: "candidate", level: "idea", title: x.strategy_name || x.strategy_id,
               line: x.unheld_items?.length ? `Not held: ${x.unheld_items.join(", ")}` : "The client's facts point to this.",
               keys: keysOf(x), done: false, raw: x });
  }
  return out;
}
