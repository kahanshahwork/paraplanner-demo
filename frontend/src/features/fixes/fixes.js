/**
 * Ready wording and ready requests. No React and no network, so it is tested on its own.
 */
import { asksOf, questionLines } from "../annotate/asks.js";
const lines = (f) => {
  const asks = asksOf(f);
  return (asks.length ? [...questionLines(asks), f.why && `Why it is needed: ${f.why}`, f.from && `Held by: ${f.from}`]
    : [f.what, f.why && `Why it is needed: ${f.why}`, f.form && `Please send: ${f.form}`]).filter(Boolean);
};

/** One request, as it is sent. */
export const requestText = (f) => lines(f).join("\n");

/** Every request in one list, all for the adviser. Whoever holds a thing is named, not addressed. */
export const allRequestsText = (requests) => requests.map((f, i) => {
  const held = f.from && !asksOf(f).length ? [`Held by: ${f.from}`] : [];
  return `${i + 1}. ${[...lines(f), ...held].join("\n   ")}`;
}).join("\n\n");

/** What can go in one press: ready wording that is not a suggestion. A suggestion is
    the adviser's to take up, so each is applied on its own. */
export const readyForAll = (matters, fixes) =>
  matters.filter((m) => !m.suggestion && !m.done && fixes[m.id]?.state === "ready").map((m) => m.id);

/** Matters with input saved that the last pass has not yet worked from: it puts them in. */
export const waitingInputs = (matters, fixes, answers) =>
  matters.filter((m) => {
    const f = fixes[m.id];
    return !m.done && answers[m.id] && !["ready", "applied"].includes(f?.state) && (f?.state === "stale" || f?.made_from !== answers[m.id]);
  }).map((m) => m.id);

/** A decision is the adviser's, so for a paraplanner it is something to ask for too. */
export const decisionRequest = (f) => (asksOf(f).length ? { asks: asksOf(f), why: f.why }
  : { what: f.question, from: "The adviser", why: f.why, form: "A short written direction" });

export const openRequests = (matters, fixes) => matters.filter((m) => !m.done)
  .map((m) => fixes[m.id]).filter((f) => f?.state === "need" || f?.state === "decide")
  .map((f) => (f.state === "decide" ? decisionRequest(f) : f));

/** A matter of the initial review as a request. An older review holds the question only. */
export const reviewRequest = (f) => ({ what: f.query || f.title || "", from: f.from || "", why: f.why || "", form: f.form || "", asks: asksOf(f) });
