/*
 * The firm detail endpoint must return machines.
 *
 *   node firm_machines_test.mjs
 *
 * WHY. /admin/firms (the list) selected full machine rows; /admin/firm (the
 * detail) selected install_id alone and returned no machines at all. The admin
 * app's firms list therefore showed "1 waiting approval" while the firm page
 * beside it showed "0 known" — and the firm page is the ONLY screen with
 * Approve and Block buttons, because the Cloudflare panel is read-only now.
 *
 * A machine could be seen waiting and could not be approved from anywhere.
 *
 * The second case matters as much: a machine that has registered but never
 * reported usage has no install_id, which took an early return that omitted
 * machines entirely. That is EXACTLY the state a machine is in when it is
 * waiting for its first approval.
 */
import fs from "node:fs";

const PASS = [], FAIL = [];
function check(name, cond, detail = "") {
  (cond ? PASS : FAIL).push(name);
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
}

const src = fs.readFileSync(new URL("./worker.js", import.meta.url), "utf8");
// Sliced by BRACE DEPTH, not by hunting for the next route. The first attempt
// used the offset of /admin/firm-config as the end marker; that route is
// defined EARLIER in the file, so the slice was empty and every assertion
// failed for a reason that had nothing to do with the code under test.
const at = src.indexOf('if (path === "/admin/firm" && request.method === "GET")');
let depth = 0, i = src.indexOf("{", at), end = i;
for (; i < src.length; i++) {
  if (src[i] === "{") depth++;
  else if (src[i] === "}" && --depth === 0) { end = i; break; }
}
const block = src.slice(at, end + 1);
check("the endpoint was found", at > 0 && block.length > 200, `${block.length} chars`);

console.log("\n-- the detail endpoint selects real machine rows -------------");
check("it selects more than install_id",
      /SELECT fingerprint, install_id, hostname/.test(block),
      "selecting install_id alone is what produced an unapprovable machine");
check("hostname is included so a person can recognise the PC",
      /hostname/.test(block));
check("status is included so pending can be told from active",
      /status/.test(block));
check("app_version is included", /app_version/.test(block));

console.log("\n-- machines are returned in BOTH exits -----------------------");
const exits = block.match(/return json\(\{[^;]*?\}\);/gs) || [];
check("the endpoint has two returns", exits.length >= 2, `found ${exits.length}`);
for (const [i, e] of exits.entries()) {
  check(`return ${i + 1} carries machines`, /machines/.test(e),
        "a machine with no install_id takes the early exit — which is exactly "
        + "the state a machine is in while waiting for its first approval");
}

console.log("\n-- pending machines sort to the top --------------------------");
check("pending first", /status = 'pending'\) DESC/.test(block),
      "the thing needing action should not be below the things that do not");

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
FAIL.forEach((f) => console.log("  - " + f));
process.exit(FAIL.length ? 1 : 0);
