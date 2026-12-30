/**
 * The questions a matter puts to the adviser, and the words an answer is saved as.
 * No React, so it is tested on its own.
 */
import { plain } from "./words.js";

const texts = (v) => (Array.isArray(v) ? v : []).map((t) => plain(String(t || "").trim())).filter(Boolean);

/** A record's questions. An older record holds none, and is shown as it was before. */
export const asksOf = (x) => (Array.isArray(x?.asks) ? x.asks : [])
  .filter((a) => a && String(a.ask || "").trim())
  .map((a) => ({ ask: plain(String(a.ask).trim()), answer: a.answer || "fill", options: texts(a.options), known: texts(a.known),
                  ...(a.practice ? { practice: true } : {}) }));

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

/** The replies given now, each under its question's place. One with no reply is left out. */
export const partsOf = (asks, replies) => Object.fromEntries(
  asks.map((a, i) => [String(i), replyText(a, replies[i])]).filter(([, said]) => said));

/** The words saved for a matter: the answers so far, each with its question where several were put. */
export function compose(asks, parts) {
  if (asks.length === 1) return parts["0"] || "";
  return asks.map((a, i) => (parts[i] ? `${a.ask} ${parts[i]}` : "")).filter(Boolean).join("\n");
}

/** Answered only when every part is, and nothing it waits on is open. */
export const isAnswered = (x) => Boolean(x?.resolution) && !x.partial;
