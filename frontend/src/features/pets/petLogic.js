/**
 * The decisions behind a pet, kept apart from how it is drawn so they can be
 * tested without a browser (petLogic.test.mjs).
 *
 * A PET IS ONE CASE'S RUN, SHOWN AS ORIN AT A LITTLE SCREEN. Its expression is
 * chosen from what the app actually knows (working, finished, failed, stopped),
 * the same rule Orin.jsx follows: a face that changes for no reason is noise.
 */

export const PET_STATES = ["working", "done", "failed", "stopped"];

/* Orin's own moods (public/orin/<mood>.svg). While working the pet alternates
   two so it never looks frozen; every other state has one. */
const MOODS = {
  working: ["attentive", "curious"],
  done: ["excited"],
  failed: ["confused"],
  stopped: ["sleepy"],
};

export function petMood(state, tick = 0) {
  const list = MOODS[state] || MOODS.working;
  const n = Number.isFinite(tick) ? Math.abs(Math.trunc(tick)) : 0;
  return list[n % list.length];
}

const STATUS = { working: "WORKING", done: "DONE", failed: "FAILED", stopped: "STOPPED" };
const GLYPH = { working: "", done: "✓", failed: "!", stopped: "■" };

export function petStatus(state) {
  return STATUS[state] || STATUS.working;
}

export function petGlyph(state) {
  return state in GLYPH ? GLYPH[state] : "";
}

/* The screen is small. A name that fits is shown still; a longer one scrolls
   (the full name is always in the hover text). */
export const LONG_NAME = 20;

export function cleanName(name) {
  const s = String(name == null ? "" : name).replace(/\s+/g, " ").trim();
  return s || "Untitled case";
}

export function isLongName(name) {
  return cleanName(name).length > LONG_NAME;
}

/* 75 -> "01:15"; 3725 -> "1:02:05". Anything that is not a time is "". */
export function elapsed(seconds) {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) return "";
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const two = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${two(m)}:${two(r)}` : `${two(m)}:${two(r)}`;
}

/* THE PREVIEW'S PLAY MODE. Sample cases work for a while and then end in each of
   the three ways a run can end, so every look can be seen without running a real
   case. Case i works for 16 + 4*(i mod 3) seconds, then shows its ending for 6,
   then starts again. Time t is in seconds. */
const ENDINGS = ["done", "failed", "stopped"];

function demoPhase(index, t) {
  const i = Number.isFinite(index) ? Math.abs(Math.trunc(index)) : 0;
  const len = 16 + (i % 3) * 4;
  const phase = (Number.isFinite(t) ? Math.max(0, Math.floor(t)) : 0) % (len + 6);
  return { i, len, phase };
}

export function demoState(index, t) {
  const { i, len, phase } = demoPhase(index, t);
  return phase < len ? "working" : ENDINGS[i % 3];
}

/* How long a working sample has been going; null once it has ended. */
export function demoSeconds(index, t) {
  const { len, phase } = demoPhase(index, t);
  return phase < len ? phase : null;
}

export function clamp(v, lo, hi) {
  if (hi < lo) return lo;
  return Math.min(hi, Math.max(lo, v));
}

/* PET MODE ON/OFF. Remembered per browser, ON unless somebody turned it off.
   Storage can throw (private windows, blocked site data), so every read and
   write is guarded and the default is "on". */
export const PETS_OFF_KEY = "paraiq.pets.off";

function defaultStorage() {
  try { return typeof window !== "undefined" ? window.localStorage : null; } catch { return null; }
}

export function petsEnabled(storage = defaultStorage()) {
  try { return !(storage && storage.getItem(PETS_OFF_KEY) === "1"); } catch { return true; }
}

export function setPetsEnabled(on, storage = defaultStorage()) {
  try {
    if (!storage) return;
    if (on) storage.removeItem(PETS_OFF_KEY); else storage.setItem(PETS_OFF_KEY, "1");
  } catch { /* the choice just does not persist */ }
}

/* THE DESKTOP PETS' SETTINGS (0.7.17). The settings live on the server, for the PC
   the app is installed on; these turn what it says into words for the page. */
export const SIZE_OPTIONS = [["small", "Small"], ["medium", "Medium"], ["large", "Large"]];

/* One line saying where the desktop pets stand, and how worried to look about it.
   `s` is what GET /api/pets/state returns, or null before it has answered. */
export function overlayStatus(s) {
  if (!s || !s.prefs) return { tone: "info", text: "Checking\u2026" };
  if (!s.overlay_supported) {
    return { tone: "info", text: "Pets on the desktop need Windows. The pets still show on this page." };
  }
  if (!s.prefs.enabled) return { tone: "off", text: "Off. No pets are shown on the desktop." };
  if (s.overlay_running) return { tone: "ok", text: "On. Pets appear on your desktop while work is running." };
  return { tone: "warn", text: "On, but the desktop pets have not started yet. They start within a few seconds; if they do not, switch them off and on again." };
}

/* Only the PC the app is installed on may change the settings, because the pets are
   drawn on that PC's screen. Anyone else sees them but cannot change them. */
export function canChangePets(s) {
  return !!(s && s.this_pc && s.overlay_supported);
}

/* The server's running jobs, as the props a <Pet> takes. Unknown states are working. */
export function petProps(p) {
  const state = PET_STATES.includes(p && p.state) ? p.state : "working";
  return {
    id: String((p && p.id) || ""), name: p && p.name, task: (p && p.task) || "", state,
    seconds: state === "working" && typeof (p && p.seconds) === "number" ? p.seconds : null,
  };
}
