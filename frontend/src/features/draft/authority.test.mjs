import assert from "node:assert/strict";
import { withAuthority } from "./authority.js";

const one = withAuthority("# Statement of Advice", { kind: "soa", client: "Morgan Example", adviser: "Alex Nguyen", licensee: "Bridge Point" });
assert.match(one, /^# Statement of Advice\n\n# Authority to Proceed/);
assert.match(one, /I want to go ahead with the advice/);
assert.match(one, /Bridge Point Financial Services Guide/);
assert.match(one, /\*\*Adviser:\*\* Alex Nguyen/);
const two = withAuthority("x", { kind: "roa", client: "Morgan and Jordan Example" });
assert.match(two, /We want to go ahead with the advice/);
assert.match(two, /this Record of Advice/);
assert.equal(two.match(/Client name: _/g).length, 2);
assert.doesNotMatch(two, /[a-z,] We /);
assert.match(withAuthority("x", { kind: "soa", client: "Morgan Example and Jordan Sample" }), /\*\*Jordan Sample:\*\*/);
assert.match(two, /licensee's Financial Services Guide/);
assert.doesNotMatch(two, /\{|undefined/);
console.log("authority.test ok");
