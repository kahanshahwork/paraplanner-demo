import assert from "node:assert/strict";
import { allRequestsText, openRequests, readyForAll, requestText } from "./fixes.js";

const need = { state: "need", what: "The fund statement.", from: "The client", why: "The balance has no date.", form: "PDF" };
assert.equal(requestText(need), "The fund statement.\nWhy it is needed: The balance has no date.\nPlease send: PDF");
const all = allRequestsText([need, { ...need, what: "The nomination." }, { what: "The rate.", from: "" }]);
assert.match(all, /^To: The client\n1\. The fund statement\.\n {3}Why it is needed/);
assert.match(all, /2\. The nomination\./);
assert.match(all, /To: Not yet known who holds it\n1\. The rate\.$/);

const matters = [{ id: "a" }, { id: "b", suggestion: true }, { id: "c", done: true }, { id: "d" }];
const fixes = { a: { state: "ready" }, b: { state: "ready" }, c: { state: "ready" }, d: need };
assert.deepEqual(readyForAll(matters, fixes), ["a"]);
assert.deepEqual(openRequests(matters, fixes), [need]);
console.log("fixes.test ok");
