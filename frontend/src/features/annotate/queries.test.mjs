import { asEmail, askedIn, byWho, whoName } from "./queries.js";

let pass = 0, fail = 0;
const check = (name, ok) => { console.log(`${ok ? "  ok " : "  FAIL "} ${name}`); ok ? pass++ : fail++; };

check("nobody named means the adviser", whoName("") === "Ask the adviser");
check("a client's super fund is the fund, not the client", whoName("The client's super fund.") === "Ask the super fund");
check("the client", whoName("The client.") === "Ask the client");
check("someone else keeps their name", whoName("Sample Lending.") === "Ask Sample Lending");
check("who is read from an instruction", whoName(askedIn("Ask the client for a current statement.")) === "Ask the client");
check("an instruction that names nobody gives nobody", askedIn("Confirm the date.") === "");
check("groups keep the order they first appear",
  byWho([{ w: "b" }, { w: "a" }, { w: "b" }], (i) => i.w).map(([k, v]) => k + v.length).join() === "b2,a1");
check("one email numbers each request", asEmail([{ ask: "A\nWhy: x" }, { ask: "B" }]) === "1. A\n   Why: x\n\n2. B");
check("the client by name, through anyone, is the client", whoName("Jo, through you, with the answer on file", ["Jo Lee"]) === "Ask the client");
check("a long sentence is not used as a group name", whoName("The person who keeps the records of the old employer plan").length < 30);
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
