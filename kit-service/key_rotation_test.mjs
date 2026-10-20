/*
 * A firm's model key can be rotated, and only that firm's installs are told.
 *
 *   node key_rotation_test.mjs
 *
 * WHAT THIS GUARDS. The key lived on the licence record and left the Worker in
 * exactly one place, /v1/activate. A key that expired or was rotated therefore
 * stayed dead on every machine until somebody re-entered the licence key. Two
 * things had to change on this side:
 *
 *   1. The heartbeat carries the firm's current key — to an APPROVED machine
 *      only, the same rule activation applies.
 *   2. The settings version an install polls is GLOBAL, so on its own it could
 *      never move because one firm's key changed. It now includes that firm's
 *      own key-change stamp, and nobody else's.
 *
 * configVersion is exercised for real; the handler wiring is checked in source,
 * in the style of the other tests here, because the handlers are one large
 * function that cannot be driven without the whole Worker.
 */
import fs from "node:fs";

const PASS = [], FAIL = [];
function check(name, cond, detail = "") {
  (cond ? PASS : FAIL).push(name);
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
}

const src = fs.readFileSync(new URL("./worker.js", import.meta.url), "utf8");

const grab = (name, kind = "async function") => {
  const at = src.indexOf(`${kind} ${name}(`);
  if (at < 0) throw new Error(`${name} not found`);
  let depth = 0, i = src.indexOf("{", at);
  for (; i < src.length; i++) {
    if (src[i] === "{") depth++;
    else if (src[i] === "}" && --depth === 0) break;
  }
  return src.slice(at, i + 1);
};

const configVersion = eval(`(${grab("configVersion")})`);

const dbWith = (globalStamp) => ({
  prepare: () => ({ first: async () => ({ v: globalStamp }) }),
});
const brokenDb = { prepare: () => ({ first: async () => { throw new Error("down"); } }) };
const licenceWith = (stamp) => ({ config: stamp ? { key_updated_at: stamp } : {} });

const G = "2026-10-01T05:44:19.484Z";          // when the global settings last changed
const NEWER = "2026-10-13T05:00:00.000Z";       // a key rotated after that
const OLDER = "2026-09-01T05:00:00.000Z";       // a key rotated before it

console.log("\n-- the version a firm sees -------------------------------------");
check("with no licence it is exactly the global figure (admin adoption count)",
      (await configVersion({ DB: dbWith(G) })) === G);
check("a firm that never rotated a key sees the global figure",
      (await configVersion({ DB: dbWith(G) }, licenceWith(""))) === G);
check("a key rotated AFTER the global change moves that firm's version",
      (await configVersion({ DB: dbWith(G) }, licenceWith(NEWER))) === NEWER,
      "the install would never think to fetch the new key");
check("a key rotated BEFORE the global change does not drag it backwards",
      (await configVersion({ DB: dbWith(G) }, licenceWith(OLDER))) === G);
check("another firm's version is untouched by this one's key",
      (await configVersion({ DB: dbWith(G) }, licenceWith(""))) === G
      && (await configVersion({ DB: dbWith(G) }, licenceWith(NEWER))) === NEWER);
check("with nothing global yet, the firm's own stamp still counts",
      (await configVersion({ DB: dbWith(null) }, licenceWith(NEWER))) === NEWER);
check("an unreadable database says 'cannot say', not a made-up version",
      (await configVersion({ DB: brokenDb }, licenceWith(NEWER))) === "",
      "a failed query must not cause a refresh storm");

console.log("\n-- the handlers are wired to it -------------------------------");
const hello = src.slice(src.indexOf('if (path === "/v1/hello")'),
                        src.indexOf('if (path === "/v1/activate")'));
check("the heartbeat's version is per licence",
      hello.includes("config_version: await configVersion(env, licence)"));
check("the heartbeat carries the firm's key",
      hello.includes("model_key:") && hello.includes("cfg.openrouter_key"));
check("and only to an approved machine",
      /machine\.status === "active"\s*&&\s*cfg\.openrouter_key/.test(hello),
      "a pending machine must never receive a credential it could spend");
check("and sends null, not an empty string, when there is nothing to send",
      /\?\s*cfg\.openrouter_key\s*:\s*null/.test(hello),
      "an empty string reads as 'clear it' to a careless client");

// Ended at the NEXT "not found" AFTER the events handler starts. Searching from
// the top of the file finds an earlier one and slices a negative range.
const eventsAt = src.indexOf('if (path === "/v1/events")');
const events = src.slice(eventsAt,
                         src.indexOf('return json({ error: "not found" }, 404);', eventsAt));
check("both event replies carry the per-licence version",
      (events.match(/configVersion\(env, licence\)/g) || []).length === 2,
      "the 30-second batch is how a running install learns of the change");

const adoption = src.slice(src.indexOf('if (path === "/admin/adoption"'),
                           src.indexOf('if (path === "/admin/adoption"') + 600);
check("the admin adoption count stays global",
      adoption.includes("configVersion(env)") && !adoption.includes("licence"));

console.log("\n-- the panel's save stamps the change -------------------------");
const cfgEndpoint = src.slice(src.indexOf('if (path === "/admin/firm-config"'),
                              src.indexOf('// ---- the model assignment'));
check("a changed key is stamped with its time",
      cfgEndpoint.includes("config.key_updated_at = new Date().toISOString()"));
check("only when it actually changed",
      /\(config\.openrouter_key \|\| ""\) !== before/.test(cfgEndpoint),
      "re-saving a form must not make every machine refresh");
check("a blank key still leaves the existing one alone",
      cfgEndpoint.includes('body.openrouter_key !== ""'));
check("the key is still never echoed back",
      !cfgEndpoint.includes("openrouter_key: config.openrouter_key")
      && cfgEndpoint.includes("model_key_set:"));

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
if (FAIL.length) { FAIL.forEach(f => console.log("  - " + f)); process.exit(1); }
console.log("all key-rotation checks passed");
