// A screen that breaks tells the supplier, instead of showing a blank page and
// waiting for a phone call.
//
// WHAT IS SENT: the error's class, a short message, and the route with ids
// replaced by {id}. The server scrubs the message again (paths, file names,
// emails, long numbers). NOT sent: the stack, the page's contents, anything
// typed, the full address.
//
// WHAT KEEPS IT SAFE: a per-minute cap, de-duplication of an identical error for
// five minutes, and a hard limit on length. A broken render loop must not become
// a flood. No imports; also run by `node --test`.

const ID_SEGMENT = /^(?:[A-Za-z]{2,5}_[0-9a-f]{4,}|[0-9a-f]{8,}|\d+)$/i;

/** /clients/cli_8f3a12/cases/cas_77aa01  ->  /clients/{id}/cases/{id} */
export function routeLabel(pathname) {
  return String(pathname || "")
    .split("/")
    .map((s) => (s && ID_SEGMENT.test(s) ? "{id}" : s))
    .join("/")
    .slice(0, 120);
}

const IGNORED = [
  /ResizeObserver loop/i,
  /^Script error\.?$/i,            // cross-origin noise with no information
  /AbortError/i,
  /The user aborted a request/i,
  /Non-Error promise rejection captured/i,
];

export function isIgnorable(message, cls) {
  const text = `${cls || ""} ${message || ""}`;
  return IGNORED.some((re) => re.test(text) || re.test(String(message || "")));
}

/** Pure rate limiter: returns true if this error may be sent now. */
export function allow(state, key, now, { perMinute = 5, dedupeMs = 5 * 60 * 1000 } = {}) {
  state.times = (state.times || []).filter((t) => now - t < 60000);
  state.seen = state.seen || {};
  if (state.seen[key] && now - state.seen[key] < dedupeMs) return false;
  if (state.times.length >= perMinute) return false;
  state.times.push(now);
  state.seen[key] = now;
  return true;
}

const state = {};

export function reportError({ cls = "Error", message = "", where } = {}) {
  try {
    if (typeof window === "undefined") return;
    const msg = String(message || "").slice(0, 500);
    if (isIgnorable(msg, cls)) return;
    const route = where || routeLabel(window.location.pathname);
    const key = `${cls}|${route}|${msg.slice(0, 80)}`;
    if (!allow(state, key, Date.now())) return;
    const ui = typeof __UI_BUILD__ !== "undefined" ? __UI_BUILD__ : "dev"; // eslint-disable-line no-undef
    fetch("/api/client-error", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cls: String(cls).slice(0, 80), message: msg, where: route, ui }),
      keepalive: true,
    }).catch(() => {});
  } catch { /* reporting must never throw */ }
}

export function installErrorReporting() {
  if (typeof window === "undefined" || window.__ppErrors) return;
  window.__ppErrors = true;
  window.addEventListener("error", (e) => {
    const err = e.error;
    reportError({ cls: (err && err.name) || "Error", message: (err && err.message) || e.message });
  });
  window.addEventListener("unhandledrejection", (e) => {
    const r = e.reason;
    reportError({ cls: (r && r.name) || "UnhandledRejection",
                  message: (r && r.message) || String(r || "") });
  });
}
