import assert from "node:assert/strict";
import { withAuthority } from "./authority.js";

const one = withAuthority("# Statement of Advice", { kind: "soa", client: "Morgan Example", adviser: "Alex Nguyen", licensee: "Bridge Point" });
assert.match(one, /^# Statement of Advice\n\n# Authority to Proceed/);
assert.match(one, /I wish to proceed/);
assert.match(one, /Bridge Point Financial Services Guide/);
assert.match(one, /\*\*Adviser:\*\* Alex Nguyen/);
const two = withAuthority("x", { kind: "roa", client: "Morgan and Jordan Example" });
assert.match(two, /We wish to proceed/);
assert.match(two, /this Record of Advice/);
assert.match(two, /\*\*Jordan Example:\*\*/);
assert.match(two, /licensee's Financial Services Guide/);
assert.doesNotMatch(two, /\{|undefined/);
console.log("authority.test ok");
