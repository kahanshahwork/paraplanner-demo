import assert from "node:assert/strict";
import { asksOf, compose, headline, questionLines, OTHER } from "./asks.js";

assert.deepEqual(asksOf({ query: "old record" }), []);
const asks = asksOf({ asks: [
  { ask: "Which fund is it?", answer: "choose", options: ["Fund A", "Fund B"], known: ["The statement names both."] },
  { ask: "What is the balance?", answer: "fill" },
  { ask: "" },
] });
assert.equal(asks.length, 2);
assert.equal(headline(asks), "Which fund is it? (and 1 more)");
assert.deepEqual(questionLines(asks), ["Which fund is it?", "Choose one: Fund A / Fund B", "What is the balance?"]);
assert.equal(compose(asks, [{ pick: "Fund A" }, {}]), "", "every question is answered before anything is saved");
assert.equal(compose(asks, [{ pick: "Fund A" }, { text: " $10 " }]), "Which fund is it? Fund A\nWhat is the balance? $10");
assert.equal(compose([asks[0]], [{ pick: OTHER, text: "Fund C" }]), "Fund C");
const yes = [{ ask: "Is that right?", answer: "confirm", options: [], known: [] }];
assert.equal(compose(yes, [{ pick: "Yes" }]), "Yes");
assert.equal(compose(yes, [{ pick: "No" }]), "");
assert.equal(compose(yes, [{ pick: "No", text: "It is 2019." }]), "No: It is 2019.");
assert.equal(compose([{ ask: "Send the statement.", answer: "send", options: [], known: [] }], [{ pick: "Sent" }]), "Sent");
console.log("asks.test ok");
