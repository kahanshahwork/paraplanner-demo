/*
 * The admin page, checked as a BROWSER receives it.
 *
 *   node admin_page_test.mjs
 *
 * WHY THIS IS WRITTEN THIS WAY. The first version of this test hand-unescaped
 * the template literal with a couple of regexes and declared the page fine.
 * The browser then refused it: `mach(''+fp+'','approve')` — a broken string
 * where an escaped quote was meant to be. The page had three levels of quoting
 * (JS string inside an HTML attribute inside a template literal) and the test
 * guessed at one of them.
 *
 * So it no longer guesses. The literal is EVALUATED, exactly as the Worker
 * evaluates it, and what comes out is what gets checked.
 */
import fs from "node:fs";

const PASS = [], FAIL = [];
function check(name, cond, detail = "") {
  (cond ? PASS : FAIL).push(name);
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
}

const src = fs.readFileSync(new URL("./worker.js", import.meta.url), "utf8");
const start = src.indexOf("const ADMIN_PAGE = `");
const end = src.indexOf("`;", start);
check("the page literal is found", start > 0 && end > start);

// eval, not a regex. This is the whole point of the file.
const page = eval(src.slice(start + 19, end + 1));
const js = page.slice(page.indexOf("<script>") + 8, page.lastIndexOf("</script>"));

console.log("\n-- the page a browser actually gets --------------------------");
let parsed = true;
try { new Function(js); } catch (e) { parsed = false; check("the script parses", false, e.message); }
if (parsed) check("the script parses", true);

// A dead button is the symptom the old bug produced, so check the entry points
// a browser needs by name rather than trusting the parse alone.
for (const fn of ["function load(", "function showFirms(", "function drill(",
                  "function showKits("]) {
  check(`${fn}) is defined`, js.includes(fn));
}

console.log("\n-- THE PAGE CANNOT CHANGE ANYTHING --------------------------");
//
// Read-only from 0.6.0. These are not stylistic checks: issuing a licence from
// this page printed the key on screen once and stored it nowhere, because the
// Worker keeps only a hash. Close the tab and the licence exists, is billable,
// and can never be sent to anybody. That happened to a real firm.
//
// Management lives in the ParaIQ Admin app, which writes the key to the
// supplier's own record BEFORE showing it. These assertions exist so a button
// cannot quietly return here later.
for (const fn of ["function issue(", "function revoke(", "function mach(",
                  "function saveConfig(", "function saveModels(",
                  "function setRelease(", "function deleteFirm("]) {
  check(`${fn}) is gone`, !js.includes(fn), "management moved to the admin app");
}
check("nothing is POSTed from this page", !/method\s*:\s*["']POST["']/.test(js),
      "a write crept back into a read-only page");
check("no licence key is ever rendered here", !js.includes("r.token"),
      "the key must only ever be shown by the app that saved it first");
check("the page says where management went",
      /admin app/i.test(page), "a read-only page must say where to go instead");

console.log("\n-- no quote-in-attribute construction remains ----------------");
// The exact shape that broke once: an onclick built by concatenating a
// fingerprint into a JS string inside an HTML attribute.
check("no inline onclick is built from data", !/onclick="[a-z]+\(''/.test(page),
      "an escaped quote collapsed again");
check("the drill button uses a data attribute", js.includes("data-drill="));
check("a delegated listener exists", js.includes('addEventListener("click"'));

console.log("\n-- the sections are still readable --------------------------");
for (const bit of ['id="firms"', 'id="kits"', "seat(s) used",
                   "Teams &amp; usage", "waiting approval"]) {
  check(`page contains ${bit}`, page.includes(bit));
}

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
FAIL.forEach((f) => console.log("  - " + f));
process.exit(FAIL.length ? 1 : 0);
