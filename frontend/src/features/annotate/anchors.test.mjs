// Comments must land on the words they are about, and never on top of each other.
// Run:  node src/features/annotate/anchors.test.mjs
import { JSDOM } from "jsdom";
import { indexText, locate, rangeFor, squash, stack } from "./anchors.js";

let pass = 0, fail = 0;
const check = (name, cond) => { if (cond) { pass++; console.log("  ok   " + name); } else { fail++; console.log("  FAIL " + name); } };

const { document } = new JSDOM(`<div id="root"><h2>Your goals</h2><p>You have <strong>$412,300</strong> in your fund.</p>
<table><tr><td>Fee</td><td>0.22%</td></tr></table><p data-anchor="p_age">Age 61</p><svg><text>412300</text></svg></div>`).window;
const root = document.getElementById("root");
const index = indexText(root);

check("a quotation with written marks is found across elements", rangeFor(index, "You have **$412,300** in your fund.", document)?.toString() === "You have $412,300 in your fund");
check("a table row quoted with bars is found", rangeFor(index, "| Fee | 0.22% |", document)?.toString().replace(/\s/g, "") === "Fee0.22");
check("words that are not there are not guessed", rangeFor(index, "You have $500,000", document) === null);
check("a drawing's labels are not anchored to", squash(index.text).split("412300").length === 2);
check("a named fact is found", locate(root, index, { keys: ["nope", "p_age"] }).textContent === "Age 61");
check("a heading is found", locate(root, index, { heading: "your goals" }).tagName === "H2");
check("a matter about the whole document has no place", locate(root, index, {}) === null);
const s = stack([{ id: "b", want: 10, height: 50 }, { id: "a", want: 0, height: 50 }, { id: "c", want: 400, height: 20 }], 10);
check("cards do not overlap and keep their order", s.tops.a === 0 && s.tops.b === 60 && s.tops.c === 400 && s.height === 430);

const sec = new JSDOM(`<div id="r"><h3>Risk products</h3><p>Quotes obtained on 3 March 2026.</p><table><tr><td>Premium</td><td>$947.50</td></tr></table><h3>Fees</h3><p>$999 a year.</p></div>`).window.document;
const r = sec.getElementById("r"), ri = indexText(r);
check("a matter filed under a heading is tied to the date it names", locate(r, ri, { heading: "Risk products", title: "Quote date", line: "Dated 3 March 2026." }).toString() === "3 March 2026");
check("or to the amount it names", locate(r, ri, { heading: "Risk products", line: "Is $947.50 current?" }).toString() === "947.50");
check("but not to one in another section", locate(r, ri, { heading: "Risk products", line: "$999" }).tagName === "H3");

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
