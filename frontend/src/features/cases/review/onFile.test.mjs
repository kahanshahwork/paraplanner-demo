import assert from "node:assert/strict";
import { reviewItems } from "./onFile.js";

let passed = 0;
const check = (name, fn) => { fn(); passed += 1; console.log("  ok " + name); };
const review = {
  findings: [
    { finding_id: "f1", severity: "blocking", status: "open", title: "Balance not held", query: "What is it?", refers_to: { parameters: ["p1"], narratives: ["n1"] } },
    { finding_id: "f2", severity: "attention", status: "dismissed", title: "Old" },
    { finding_id: "f3", severity: "attention", status: "resolved", resolution: "Yes", title: "Done" },
  ],
  confirmations: [{ confirmation_id: "c1", asked_as: "Is this right?", status: "open" }],
  candidates: [{ candidate_id: "s1", strategy_name: "A strategy", unheld_items: ["a fact"] }],
};

check("severity becomes a level and references become anchors", () => {
  const f = reviewItems(review)[0];
  assert.equal(f.level, "must");
  assert.deepEqual(f.keys, ["p1", "n1"]);
});
check("dismissed matters are left out until asked for", () => {
  assert.equal(reviewItems(review).some((i) => i.id === "f2"), false);
  assert.equal(reviewItems(review, { showDismissed: true }).some((i) => i.id === "f2"), true);
});
check("answered matters are settled", () => assert.equal(reviewItems(review).find((i) => i.id === "f3").done, true));
check("each matter appears once", () => {
  const ids = reviewItems(review, { showDismissed: true }).map((i) => i.id);
  assert.equal(new Set(ids).size, ids.length);
});
console.log(`${passed} passed, 0 failed`);
