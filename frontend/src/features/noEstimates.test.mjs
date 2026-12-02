// Run: node src/features/noEstimates.test.mjs     (from frontend/; preflight.py runs it)
//
// WHAT THIS PROTECTS. The screens show token numbers from ONE source: what the provider
// reported after a run. Before that there is nothing true to show, so there is a dash.
// Two places used to show the app's own size estimate instead (the Initial Review footer
// said "in 76,000 est"; the chat bar said "~76k prompt"). A number the app worked out for
// itself reads as a fact and is not one.
//
// TO PROVE IT CATCHES THE BUG: put `live.sizing?.prompt_tokens_est` back in Review.jsx.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const read = (rel) => readFileSync(join(here, rel), "utf8");
let PASS = 0, FAIL = 0;
const check = (name, cond, detail = "") => {
  if (cond) { PASS++; console.log("  ok   " + name); }
  else { FAIL++; console.log("  FAIL " + name + (detail ? "\n         " + detail : "")); }
};

const review = read("cases/review/Review.jsx");
const chat = read("chat/Chat.jsx");
// comments may talk about the old behaviour; only code is checked
const code = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

console.log("\n-- no estimate is shown ------------------------------------------");
check("the Review footer does not read the app's own size estimate", !/prompt_tokens_est/.test(code(review)));
check("the Review footer does not label a number 'est'", !/["'`]\s*est\s*["'`]/.test(code(review)));
check("the Review footer shows a dash until the provider reports a count", /live\.tokens_in \? live\.tokens_in\.toLocaleString\(\) : "—"/.test(review));
check("the chat bar has no '~Nk prompt' badge", !/k prompt/.test(code(chat)) && !/ctx\.prompt_tokens/.test(code(chat)));
check("the chat's fullness warning gives no token figure", !/room_left/.test(code(chat)));
check("whole-chat actual totals are still shown", /Whole-chat token totals/.test(chat) && /chat\.totals\.tokens_in/.test(chat));
check("each reply's actual in/out is still shown", /m\.tokens_in \|\| 0\)\.toLocaleString\(\)/.test(chat));

console.log(`\n${PASS} passed, ${FAIL} failed`);
process.exit(FAIL ? 1 : 0);
