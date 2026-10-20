// petLogic: which face a pet wears, how a case name is shown, the timer text, and the
// on/off choice (which must survive storage that throws).
// Run:  node src/features/pets/petLogic.test.mjs   (from frontend/)
import {
  PET_STATES, petMood, petStatus, petGlyph, cleanName, isLongName, LONG_NAME,
  elapsed, clamp, petsEnabled, setPetsEnabled, PETS_OFF_KEY, demoState, demoSeconds,
  SIZE_OPTIONS, overlayStatus, canChangePets, petProps,
} from "./petLogic.js";

let pass = 0, fail = 0;
const check = (name, ok, why = "") => { (ok ? pass++ : fail++); console.log((ok ? "  ok   " : "  FAIL ") + name + (ok ? "" : "\n         " + why)); };

console.log("\n-- the face follows what the app knows ---------------------------");
check("four states", PET_STATES.join() === "working,done,failed,stopped");
check("working alternates two moods", petMood("working", 0) !== petMood("working", 1) && petMood("working", 2) === petMood("working", 0));
check("done is excited", petMood("done") === "excited" && petMood("done", 7) === "excited");
check("failed is confused", petMood("failed") === "confused");
check("stopped is sleepy", petMood("stopped") === "sleepy");
check("an unknown state is treated as working", ["attentive", "curious"].includes(petMood("???")));
check("a bad tick does not throw", ["attentive", "curious"].includes(petMood("working", NaN)) && ["attentive", "curious"].includes(petMood("working", -3)));
// every mood named must be a real Orin file, or the pet shows a broken image
import fs from "node:fs";
import path from "node:path";
const orinDir = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")), "../../../public/orin");
const used = new Set(PET_STATES.flatMap((s) => [0, 1, 2, 3].map((t) => petMood(s, t))));
check("every mood the pet uses exists as an Orin file", [...used].every((m) => fs.existsSync(path.join(orinDir, m + ".svg"))), [...used].join());

console.log("\n-- status words and marks ----------------------------------------");
check("words", petStatus("working") === "WORKING" && petStatus("done") === "DONE" && petStatus("failed") === "FAILED" && petStatus("stopped") === "STOPPED");
check("marks", petGlyph("done") === "✓" && petGlyph("failed") === "!" && petGlyph("stopped") === "■" && petGlyph("working") === "");
check("an unknown state has a word and no mark", petStatus("x") === "WORKING" && petGlyph("x") === "");

console.log("\n-- the case name -------------------------------------------------");
check("spaces are tidied", cleanName("  Patel   retirement \n review ") === "Patel retirement review");
check("empty becomes a placeholder", cleanName("") === "Untitled case" && cleanName(null) === "Untitled case" && cleanName(undefined) === "Untitled case");
check("a number is a name", cleanName(2041) === "2041");
check("a name that fits is not scrolled", !isLongName("x".repeat(LONG_NAME)));
check("a longer one scrolls", isLongName("x".repeat(LONG_NAME + 1)));
check("padding does not make a short name long", !isLongName("   Smith   "));

console.log("\n-- the timer -----------------------------------------------------");
check("under an hour", elapsed(75) === "01:15" && elapsed(0) === "00:00" && elapsed(59.9) === "00:59");
check("over an hour", elapsed(3725) === "1:02:05");
check("not a time is empty", elapsed(-1) === "" && elapsed(NaN) === "" && elapsed("5") === "" && elapsed(null) === "" && elapsed(Infinity) === "");

console.log("\n-- the preview's play mode ---------------------------------------");
check("each sample starts by working", [0, 1, 2].every((i) => demoState(i, 0) === "working" && demoSeconds(i, 0) === 0));
check("and ends in a different way each", demoState(0, 17) === "done" && demoState(1, 21) === "failed" && demoState(2, 25) === "stopped",
      [demoState(0, 17), demoState(1, 21), demoState(2, 25)].join());
check("an ending has no running timer", demoSeconds(0, 17) === null);
check("then it starts again", demoState(0, 22) === "working" && demoSeconds(0, 22) === 0);
check("the timer counts up while working", demoSeconds(0, 9) === 9);
check("a fourth sample behaves like the first", demoState(3, 17) === "done");
check("bad input is a fresh start, not an error", demoState(NaN, NaN) === "working" && demoState(0, -5) === "working");

console.log("\n-- clamp ---------------------------------------------------------");
check("inside, below, above", clamp(5, 0, 10) === 5 && clamp(-5, 0, 10) === 0 && clamp(50, 0, 10) === 10);
check("a stage smaller than the pet pins it to the corner", clamp(30, 0, -20) === 0);

console.log("\n-- pet mode on/off -----------------------------------------------");
const mem = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
let s = mem();
check("on by default", petsEnabled(s) === true);
setPetsEnabled(false, s);
check("turned off", petsEnabled(s) === false && s.getItem(PETS_OFF_KEY) === "1");
setPetsEnabled(true, s);
check("turned back on", petsEnabled(s) === true && s.getItem(PETS_OFF_KEY) === null);
const boom = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); }, removeItem() { throw new Error("blocked"); } };
let threw = false;
try { petsEnabled(boom); setPetsEnabled(false, boom); setPetsEnabled(true, boom); } catch { threw = true; }
check("storage that throws never breaks the page", !threw && petsEnabled(boom) === true);
check("no storage at all means on", petsEnabled(null) === true);

console.log("\n-- the desktop pets' settings, in words ---------------------------");
const st = (o) => ({ prefs: { enabled: true, size: "medium", hide_names: false }, this_pc: true, overlay_supported: true, overlay_running: true, pets: [], ...o });
check("before the server answers", overlayStatus(null).tone === "info" && overlayStatus({}).tone === "info");
check("running", overlayStatus(st()).tone === "ok" && /appear on your desktop/.test(overlayStatus(st()).text));
check("on but not started yet is a gentle warning that says what to do",
      overlayStatus(st({ overlay_running: false })).tone === "warn" && /switch them off and on/.test(overlayStatus(st({ overlay_running: false })).text));
check("off", overlayStatus(st({ prefs: { enabled: false } })).tone === "off");
check("not Windows: says so, and is not a warning",
      overlayStatus(st({ overlay_supported: false })).tone === "info" && /need Windows/.test(overlayStatus(st({ overlay_supported: false })).text));
check("only this PC may change the settings", canChangePets(st()) === true && canChangePets(st({ this_pc: false })) === false);
check("nobody can change what this PC cannot show", canChangePets(st({ overlay_supported: false })) === false);
check("nothing known, nothing changeable", canChangePets(null) === false);
check("three sizes, in order", SIZE_OPTIONS.map((o) => o[0]).join() === "small,medium,large");
check("a running job becomes a working pet with its timer",
      JSON.stringify(petProps({ id: "a", name: "Patel", task: "Review", state: "working", seconds: 12 })) === JSON.stringify({ id: "a", name: "Patel", task: "Review", state: "working", seconds: 12 }));
check("an ended job has no timer", petProps({ id: "a", state: "done", seconds: 99 }).seconds === null);
check("an unknown state is working; missing fields do not throw", petProps({ id: 5, state: "??" }).state === "working" && petProps(null).state === "working" && petProps(undefined).id === "");

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
