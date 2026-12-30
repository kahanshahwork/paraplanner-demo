import assert from "node:assert/strict";
import { byTopic, supplementsOf, pagesLabel, inDocument, supplementAttention } from "./supplements.js";

const ccm = { supplementary: [
  { supp_id: "s1", doc_id: "d1", first_page: 4, last_page: 9 },
  { supp_id: "s2", doc_id: "d2", first_page: 2, last_page: 2 },
  { title: "not attached by the app" },
] };
assert.equal(supplementsOf(ccm).length, 2);
assert.equal(supplementsOf({}).length, 0);
assert.equal(pagesLabel(ccm.supplementary[0]), "pages 4 to 9");
assert.equal(pagesLabel(ccm.supplementary[1]), "page 2");
assert.equal(pagesLabel({}), "");
assert.deepEqual(inDocument(supplementsOf(ccm), "d2").map((e) => e.supp_id), ["s2"]);
assert.equal(inDocument(supplementsOf(ccm), "").length, 2);
assert.equal(supplementAttention(ccm, { supplements: { s1: { state: "current" } } }), false);
assert.equal(supplementAttention(ccm, { supplements: { s2: { state: "removed" } } }), true);
const grouped = byTopic([
  { topic: "Tax", doc_id: "d10", first_page: 1 }, { topic: "Super", doc_id: "d1" },
  { topic: "tax", doc_id: "d2", first_page: 5 }, { doc_id: "d3" }]);
assert.deepEqual(grouped.map((g) => [g.topic, g.items.map((e) => e.doc_id)]),
  [["Tax", ["d2", "d10"]], ["Super", ["d1"]], ["Other", ["d3"]]]);
console.log("supplements: all passed");
