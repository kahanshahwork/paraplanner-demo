// The overview must count what is still open and put what must be fixed first.
// Run:  node src/features/draft/drafting.test.mjs
import { byGroup, counts, matterOf, nextStep, queryPack } from "./drafting.js";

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
check("a new step assumes nothing from the last", nextStep([{ destination: "Super" }]).source === "" && nextStep([]).source === "");

const many = [1, 2, 3, 4].map((n) => ({ id: `q${n}`, title: `T${n}`, what: `W${n}`, why: `Y${n}`, do: `D${n}`, quote: `Q${n}`, level: n === 4 ? "must" : "good", kind: "matter", status: "open" }));
const pack = queryPack(many, "Sample");
check("the adviser's file lists every question first, those to settle before issue at the top",
  pack.indexOf("- **1**   T4") > 0 && pack.indexOf("- **4**   T3") < pack.indexOf("### 1. T4"));
check("three questions go to a page", pack.split("<!-- pagebreak -->").length === 3);
check("each keeps everything known about it and has a box", ["W2", "Y2", "D2", "Q2"].every((t) => pack.includes(t)) && pack.split("@@ANSWER@@").length === 5);
const one = queryPack([{ id: "z", title: "T", what: "What was found", level: "must", kind: "matter", status: "open",
  asks: [{ ask: "Which fund is it?", answer: "choose", options: ["A", "B"], known: ["Both are named."] }] }], "Sample");
check("a written question comes first, with its boxes, and the detail after the answer",
  one.indexOf("**Which fund is it?**") < one.indexOf("☐ A<br>☐ B") && one.indexOf("@@ANSWER@@") < one.indexOf("What was found"));
check("nothing to ask gives no file", queryPack([], "Sample") === "");

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
