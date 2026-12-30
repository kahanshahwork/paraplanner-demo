import assert from "node:assert";
import { docCounts, documentsLabel, groupValues, inDoc, observationDocs, paramCites, sourcesOf } from "./cites.js";

const ccm = {
  documents: [{ doc_id: "d1" }, { doc_id: "d2" }, { doc_id: "d3" }],
  areas: [{ parameters: [
    { param_id: "p1", provenance: [{ doc_id: "d1", excerpt: "a" }, { doc_id: "d2", excerpt: "a" }], corroborated_by: ["d2"] },
    { param_id: "p2", provenance: [], conflict: { values: [{ value: 1, doc_id: "d2" }, { value: 2, doc_id: "d3" }, { value: 1, doc_id: "d3" }] } },
  ] }],
  narratives: [{ narrative_id: "n1", sources: [{ doc_id: "d1" }, { doc_id: "d3" }] },
               { narrative_id: "n2", source: { doc_id: "d2" }, verbatim: "old picture" }],
  observations: [{ observation_id: "o1", refers_to: { narratives: ["n2"], parameters: ["p1"] } }],
};
const [p1, p2] = ccm.areas[0].parameters;

assert.deepStrictEqual(sourcesOf(ccm.narratives[1]), [{ doc_id: "d2" }]);
assert.strictEqual(paramCites(p1).length, 2);
assert.strictEqual(documentsLabel(paramCites(p1)), "2 documents");
assert.deepStrictEqual(observationDocs(ccm, ccm.observations[0]).sort(), ["d1", "d2"]);
const counts = docCounts(ccm);
assert.deepStrictEqual(counts.get("d1"), { facts: 1, conflicts: 0, narratives: 1, observations: 1 });
assert.deepStrictEqual(counts.get("d2"), { facts: 2, conflicts: 1, narratives: 1, observations: 1 });
assert.deepStrictEqual(counts.get("d3"), { facts: 1, conflicts: 1, narratives: 1, observations: 0 });
assert.strictEqual(inDoc(ccm, "d3").param(p1), false);
assert.strictEqual(inDoc(ccm, "d3").param(p2), true);
assert.strictEqual(inDoc(ccm, "").param(p1), true);
assert.deepStrictEqual(groupValues(p2.conflict.values).map((g) => g.docs), [["d2", "d3"], ["d3"]]);
console.log("cites: ok");
