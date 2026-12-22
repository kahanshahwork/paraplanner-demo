import assert from "node:assert/strict";
import { complianceItems, matterFor } from "./onDocument.js";

let passed = 0;
const check = (name, fn) => { fn(); passed += 1; console.log("  ok " + name); };
const docs = [{ doc_id: "d1" }];
const result = {
  ledger: [
    { entry_id: "E1", applies: true, status: "fail", title: "Fees", finding: "Not stated", severity: "material",
      evidence: [{ document: "d1", quote: "The fee is $3,300 each year" }],
      how_to_close: { steps: [{ action: "add_to_document", what: "The fee basis" }] } },
    { entry_id: "E2", applies: true, status: "pass", title: "Fine", evidence: [] },
  ],
  source_trace: [{ trace_id: "T1", item: "Annual fee", document_value: "$3,300", outcome: "no_source_found" },
                 { trace_id: "T2", item: "Balance", document_value: "$210,000", outcome: "no_source_found" }],
  cross_checks: [], good_to_have: [{ practice: "A summary table", what_it_would_add: "Easier to read", related_obligations: ["E1"] }],
  best_practice: [],
};

check("a met requirement makes no comment", () => assert.equal(complianceItems(result, docs).some((i) => i.id === "E2"), false));
check("a figure already quoted by a requirement joins it", () => {
  const items = complianceItems(result, docs);
  assert.equal(items.find((i) => i.id === "E1").figures.length, 1);
  assert.equal(items.some((i) => i.id === "T1"), false);
  assert.equal(items.some((i) => i.id === "T2"), true);
});
check("a matter raised at drafting says so", () => {
  const items = complianceItems(result, docs, [], null, [{ where: "The fee is $3,300 each year", status: "answered" }]);
  assert.equal(items[0].tag, "Raised at drafting");
});
check("a suggestion is anchored through the requirement it supports", () =>
  assert.equal(complianceItems(result, docs).find((i) => i.level === "good").quote, "The fee is $3,300 each year"));
check("a chosen comment becomes a matter for the draft", () => {
  const m = matterFor(complianceItems(result, docs)[0], "State it per year");
  assert.equal(m.where, "The fee is $3,300 each year");
  assert.match(m.how, /The fee basis/);
  assert.equal(m.answer, "State it per year");
});
console.log(`${passed} passed, 0 failed`);
