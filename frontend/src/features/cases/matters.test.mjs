import assert from "node:assert";
import { matterGroups, isGroup } from "./matters.js";

const n = ["a", "b", "c"].map((id) => ({ narrative_id: id }));
const got = matterGroups(n, [{ matter_id: "m1", title: "T", narrative_ids: ["b", "a", "gone", "a"] }]);
assert.deepStrictEqual(got.map((g) => g.items.map((x) => x.narrative_id)), [["b", "a"], ["c"]]);
assert.deepStrictEqual(got.map(isGroup), [true, false]);
assert.deepStrictEqual(matterGroups(n, undefined).map((g) => g.items.length), [1, 1, 1]);
console.log("matters: ok");
