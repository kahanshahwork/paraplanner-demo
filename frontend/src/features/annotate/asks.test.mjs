import assert from "node:assert/strict";
import { asksOf, compose, headline, isAnswered, partsOf, questionLines, OTHER } from "./asks.js";

assert.deepEqual(asksOf({ query: "old record" }), []);
const asks = asksOf({ asks: [
  { ask: "Which fund is it?", answer: "choose", options: ["Fund A", "Fund B"], known: ["The statement names both."] },
  { ask: "What is the balance?", answer: "fill" },
  { ask: "" },
] });
assert.equal(asks.length, 2);
assert.equal(headline(asks), "Which fund is it? (and 1 more)");
assert.deepEqual(questionLines(asks), ["Which fund is it?", "Choose one: Fund A / Fund B", "What is the balance?"]);
const said = (list, replies) => compose(list, partsOf(list, replies));
assert.deepEqual(partsOf(asks, [{ pick: "Fund A" }, {}]), { 0: "Fund A" }, "each part counts on its own");
assert.equal(said(asks, [{ pick: "Fund A" }, {}]), "Which fund is it? Fund A");
assert.equal(said(asks, [{ pick: "Fund A" }, { text: " $10 " }]), "Which fund is it? Fund A\nWhat is the balance? $10");
assert.equal(said([asks[0]], [{ pick: OTHER, text: "Fund C" }]), "Fund C");
const yes = [{ ask: "Is that right?", answer: "confirm", options: [], known: [] }];
assert.equal(said(yes, [{ pick: "Yes" }]), "Yes");
assert.equal(said(yes, [{ pick: "No" }]), "");
assert.equal(said(yes, [{ pick: "No", text: "It is 2019." }]), "No: It is 2019.");
assert.equal(said([{ ask: "Send the statement.", answer: "send", options: [], known: [] }], [{ pick: "Sent" }]), "Sent");
assert.equal(isAnswered({ resolution: "a", partial: true }), false);
assert.equal(isAnswered({ resolution: "a" }), true);
console.log("asks.test ok");
