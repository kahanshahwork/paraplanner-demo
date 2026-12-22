// The overview must count what is still open and put what must be fixed first.
// Run:  node src/features/draft/drafting.test.mjs
import { byGroup, counts, matterOf, nextStep } from "./drafting.js";

let pass = 0, fail = 0;
const check = (name, cond) => { if (cond) { pass++; console.log("  ok   " + name); } else { fail++; console.log("  FAIL " + name); } };
const i = (id, level, group, more) => ({ id, level, group, kind: "matter", status: "open", ...more });
const issues = [i("a", "good", "Figures"), i("b", "must", "Facts to resolve", { status: "answered", answer: "x", quote: "q" }),
  i("c", "must", "Figures", { status: "settled" }), i("d", "good", "Suggestions — not in the document", { kind: "suggestion" })];

const c = counts(issues);
check("settled matters leave the counts", c.must === 1 && c.good === 1 && c.idea === 1 && c.answered === 1 && c.done === 1);
const g = byGroup(issues);
check("the group with something to fix comes first", g[0].items[0].level === "must");
check("the suggestions group is named plainly", g.some((x) => x.name === "Suggestions"));
check("an answer goes to the revision with its place", matterOf(issues[1]).answer === "x" && matterOf(issues[1]).where === "q");
check("a new step starts where the last ended", nextStep([{ destination: "Super" }]).source === "Super" && nextStep([]).source === "");

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
