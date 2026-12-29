import assert from "node:assert/strict";
import { allRequestsText, openRequests, readyForAll, requestText } from "./fixes.js";

const need = { state: "need", what: "The fund statement.", from: "The client", why: "The balance has no date.", form: "PDF" };
assert.equal(requestText(need), "The fund statement.\nWhy it is needed: The balance has no date.\nPlease send: PDF");
const all = allRequestsText([need, { ...need, what: "The nomination." }, { what: "The rate.", from: "" }]);
assert.match(all, /^1\. The fund statement\.\n {3}Why it is needed/);
assert.match(all, /Held by: The client\n\n2\. The nomination\./);
assert.match(all, /3\. The rate\.$/);
const asked = { ...need, asks: [{ ask: "Which fund is it?", answer: "choose", options: ["A", "B"] }] };
assert.equal(requestText(asked), "Which fund is it?\nChoose one: A / B\nWhy it is needed: The balance has no date.\nHeld by: The client");

const matters = [{ id: "a" }, { id: "b", suggestion: true }, { id: "c", done: true }, { id: "d" }];
const fixes = { a: { state: "ready" }, b: { state: "ready" }, c: { state: "ready" }, d: need };
assert.deepEqual(readyForAll(matters, fixes), ["a"]);
assert.deepEqual(openRequests(matters, fixes), [need]);
console.log("fixes.test ok");
