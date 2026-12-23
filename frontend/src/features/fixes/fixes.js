/**
 * Ready wording and ready requests. No React and no network, so it is tested on its own.
 */
const lines = (f) => [f.what, f.why && `Why it is needed: ${f.why}`, f.form && `Please send: ${f.form}`].filter(Boolean);

/** One request, as it is sent. */
export const requestText = (f) => lines(f).join("\n");

/** Every request, one list for each person or organisation asked. */
export function allRequestsText(requests) {
  const by = new Map();
  for (const f of requests) {
    const who = f.from || "Not yet known who holds it";
    if (!by.has(who)) by.set(who, []);
    by.get(who).push(f);
  }
  return [...by].map(([who, list]) =>
    [`To: ${who}`, ...list.map((f, i) => `${i + 1}. ${lines(f).join("\n   ")}`)].join("\n")).join("\n\n");
}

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
export const decisionRequest = (f) => ({ what: f.question, from: "The adviser", why: f.why, form: "A short written direction" });

export const openRequests = (matters, fixes) => matters.filter((m) => !m.done)
  .map((m) => fixes[m.id]).filter((f) => f?.state === "need" || f?.state === "decide")
  .map((f) => (f.state === "decide" ? decisionRequest(f) : f));

/** A matter of the initial review as a request. An older review holds the question only. */
export const reviewRequest = (f) => ({ what: f.query || f.title || "", from: f.from || "", why: f.why || "", form: f.form || "" });
