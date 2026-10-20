// Keeping the SCREENS honest: which build is this page, which build does the
// server hold, and what to do when they differ.
//
// WHY THIS EXISTS. An install can report the right version while a browser
// shows an older screen (a cached page, a half-replaced install, a tab left open
// across an update). Nothing on the page said so and nothing on the server could
// tell. Now every page states its build with every call, asks the server which
// build it holds, and moves itself forward when they differ.
//
// RULES THAT KEEP THIS SAFE
//  * An automatic reload happens only at LOAD, when nobody has started anything
//    that a reload would interrupt (an extraction or review stream, a half-typed
//    form). Later differences show a banner and let the person choose.
//  * Every reload is guarded: at most once per target build per browser tab, so
//    a broken install can never loop.
//  * A reload goes to the same page with ?ui=<build>, a different URL, which a
//    browser can never answer from a cached copy of the old page.
//
// No JSX: this file is also run by plain `node --test`.
import { reportError } from "./clientErrors.js";

/** The build id of THIS page, baked in at build time. */
export function myBuild() {
  // eslint-disable-next-line no-undef
  return typeof __UI_BUILD__ !== "undefined" ? __UI_BUILD__ : "dev";
}

/**
 * Decide what to do. Pure, so every branch is tested.
 *
 * @param mine         the build of this page
 * @param serverBuild  what GET /api/build says ("" if it does not know)
 * @param serverEpoch  the reload epoch the supplier may bump ("" if unset)
 * @param appliedEpoch the epoch this browser last acted on (null = never seen one)
 * @param reloadedFor  the build this tab already reloaded towards (or null)
 * @param atLoad       true for the first check after the page loaded
 * @returns {{action: "none"|"reload"|"banner", reason?: string, record?: string}}
 */
export function decide({ mine, serverBuild, serverEpoch, appliedEpoch, reloadedFor, atLoad }) {
  // A dev server, or a server that cannot say: nothing to compare.
  if (!serverBuild || !mine || mine.endsWith("+dev") || mine === "dev") {
    return { action: "none" };
  }
  if (serverBuild !== mine) {
    if (atLoad && reloadedFor !== serverBuild) return { action: "reload", reason: "build" };
    return { action: "banner", reason: "build" };
  }
  if (serverEpoch && serverEpoch !== appliedEpoch) {
    // First time this browser has seen any epoch: it is already on a fresh load,
    // so just remember it. Reloading here would be pointless and would loop.
    if (appliedEpoch === null || appliedEpoch === undefined) {
      return { action: "none", record: serverEpoch };
    }
    if (atLoad) return { action: "reload", reason: "epoch", record: serverEpoch };
    return { action: "banner", reason: "epoch", record: serverEpoch };
  }
  return { action: "none" };
}

/** The same address with ?ui=<build>, so the browser must go to the network. */
export function bustedUrl(href, build) {
  const u = new URL(href);
  u.searchParams.set("ui", build || String(Date.now()));
  return u.toString();
}

/** Remove our own cache-busting parameter from the address bar once loaded. */
export function cleanUrl(href) {
  const u = new URL(href);
  if (!u.searchParams.has("ui")) return null;
  u.searchParams.delete("ui");
  return u.pathname + (u.search || "") + u.hash;
}

// --------------------------------------------------------------------------- //
// Browser wiring. Everything below touches window/fetch/storage and is wrapped,
// because storage can be blocked and none of this may break the app.
// --------------------------------------------------------------------------- //

const listeners = new Set();
let banner = null;

export function getBanner() { return banner; }
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }
function setBanner(b) { banner = b; listeners.forEach((fn) => { try { fn(b); } catch { /* ignore */ } }); }

function ss(op, key, value) {
  try {
    if (op === "get") return window.sessionStorage.getItem(key);
    window.sessionStorage.setItem(key, value);
  } catch { /* blocked storage: treat as never reloaded; the guard below still holds per page load */ }
  return null;
}
function ls(op, key, value) {
  try {
    if (op === "get") return window.localStorage.getItem(key);
    window.localStorage.setItem(key, value);
  } catch { /* ignore */ }
  return null;
}

/**
 * Send X-ParaIQ-UI with every same-origin API call, including the ones that do
 * not go through api/client.js (chat streaming uses fetch directly).
 * Idempotent.
 */
export function installBuildHeader() {
  if (typeof window === "undefined" || window.__ppBuildHeader) return;
  window.__ppBuildHeader = true;
  const original = window.fetch.bind(window);
  const mine = myBuild();
  window.fetch = (input, init) => {
    try {
      const url = typeof input === "string" ? input : (input && input.url) || "";
      const path = url.startsWith("http") ? new URL(url).pathname : url;
      const sameOrigin = !url.startsWith("http") || url.startsWith(window.location.origin);
      if (sameOrigin && path.startsWith("/api/")) {
        const headers = new Headers((init && init.headers) || (input && input.headers) || undefined);
        if (!headers.has("X-ParaIQ-UI")) headers.set("X-ParaIQ-UI", mine);
        return original(input, { ...(init || {}), headers });
      }
    } catch { /* fall through to the plain call */ }
    return original(input, init);
  };
}

async function checkOnce(atLoad) {
  let info;
  try {
    const r = await fetch("/api/build", { cache: "no-store", credentials: "same-origin" });
    if (!r.ok) return;
    info = await r.json();
  } catch { return; }          // server unreachable: nothing to compare, say nothing

  const d = decide({
    mine: myBuild(),
    serverBuild: info.ui_build || "",
    serverEpoch: info.ui_epoch || "",
    appliedEpoch: ls("get", "pp_ui_epoch"),
    reloadedFor: ss("get", "pp_reloaded_for"),
    atLoad,
  });
  if (d.record) ls("set", "pp_ui_epoch", d.record);
  if (d.action === "reload") {
    ss("set", "pp_reloaded_for", info.ui_build || "epoch");
    window.location.replace(bustedUrl(window.location.href, info.ui_build));
  } else if (d.action === "banner") {
    setBanner({ reason: d.reason, build: info.ui_build });
    if (d.reason === "build") {
      // Still on the wrong build after the one allowed reload: say so to the
      // supplier, once. This is the case the whole mechanism exists to expose.
      reportError({ cls: "StaleScreen", where: "build-check",
                    message: `page ${myBuild()} vs server ${info.ui_build}` });
    }
  }
}

/** Start checking: at load, when the tab regains focus, and every ten minutes. */
export function startBuildWatcher() {
  if (typeof window === "undefined" || window.__ppBuildWatcher) return;
  window.__ppBuildWatcher = true;
  const clean = cleanUrl(window.location.href);
  if (clean) { try { window.history.replaceState(null, "", clean); } catch { /* ignore */ } }
  checkOnce(true);
  let last = Date.now();
  const again = () => {
    if (Date.now() - last < 60000) return;     // not more than once a minute
    last = Date.now();
    checkOnce(false);
  };
  window.addEventListener("focus", again);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") again();
  });
  setInterval(again, 10 * 60 * 1000);
}

/** The banner's button: reload to the current build, bypassing any cached copy. */
export function reloadNow() {
  window.location.replace(bustedUrl(window.location.href, String(Date.now())));
}
