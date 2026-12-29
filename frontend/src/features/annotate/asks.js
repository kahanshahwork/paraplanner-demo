/**
 * The questions a matter puts to the adviser, and the words an answer is saved as.
 * No React, so it is tested on its own.
 */
import { plain } from "./words.js";

const texts = (v) => (Array.isArray(v) ? v : []).map((t) => plain(String(t || "").trim())).filter(Boolean);

/** A record's questions. An older record holds none, and is shown as it was before. */
export const asksOf = (x) => (Array.isArray(x?.asks) ? x.asks : [])
  .filter((a) => a && String(a.ask || "").trim())
  .map((a) => ({ ask: plain(String(a.ask).trim()), answer: a.answer || "fill", options: texts(a.options), known: texts(a.known) }));

/** A confirmation of the initial review is a yes or no question already. */
export const confirmAsks = (c) => (c?.asked_as
  ? asksOf({ asks: [{ ask: c.asked_as, answer: "choose", options: ["Yes", "No"], known: c.means ? [c.means] : [] }] }) : []);

/** A query in one line, for a list. */
export const headline = (asks) => (!asks.length ? ""
  : asks.length === 1 ? asks[0].ask : `${asks[0].ask} (and ${asks.length - 1} more)`);

/** The questions as they are copied to be sent on. */
export const questionLines = (asks) => asks.flatMap((a) =>
  [a.ask, a.options.length ? `Choose one: ${a.options.join(" / ")}` : ""].filter(Boolean));

/** What one reply comes to: `pick` is the button pressed, `text` what was typed. */
export function replyText(ask, { pick = "", text = "" } = {}) {
  const said = text.trim();
  if (ask.answer === "choose" && ask.options.length) return pick === OTHER ? said : pick;
  if (ask.answer === "confirm") return pick === "Yes" ? "Yes" : pick === "No" && said ? `No: ${said}` : "";
  if (ask.answer === "send") return [pick, said].filter(Boolean).join(". ");
  return said;
}
export const OTHER = "Something else";

/** The answer saved for a matter. Nothing until every question has its reply. */
export function compose(asks, replies) {
  const said = asks.map((a, i) => replyText(a, replies[i]));
  if (!said.length || said.some((s) => !s)) return "";
  return asks.length === 1 ? said[0] : asks.map((a, i) => `${a.ask} ${said[i]}`).join("\n");
}
