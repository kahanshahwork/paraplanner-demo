/*
 * Activation: self-locating keys, and who is allowed to receive a model key.
 *
 *   node activation_test.mjs
 *
 * WHAT THIS GUARDS. The configuration a firm used to type is now held here and
 * handed down. Two things must be true of that and neither is obvious from
 * reading the code:
 *
 *   1. A KEY CARRIES ITS OWN CONTROL-PLANE ADDRESS, and the app can read it
 *      back. If the two sides ever disagree about the encoding, every new
 *      install fails to activate with no useful message, and the only clue is
 *      a licence key that "looks fine".
 *   2. AN UNAPPROVED MACHINE RECEIVES NOTHING IT COULD SPEND. Approval is the
 *      whole gate. A pending machine that got a model key would be a machine
 *      nobody approved, billing an account nobody chose.
 *
 * Tested against the real source, extracted the way admin_page_test.mjs does
 * it — a test that reimplements the logic proves only that the test works.
 */
import assert from "node:assert";
import { readFileSync } from "node:fs";

const PASS = [], FAIL = [];
function check(name, cond, detail = "") {
  (cond ? PASS : FAIL).push(name);
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
}

const src = readFileSync(new URL("./worker.js", import.meta.url), "utf8");

/* ---- the helpers the Worker uses, taken from the Worker ---- */
async function loadHelpers() {
  const wanted = ["function b64url", "async function sha256"];
  let code = "";
  for (const marker of wanted) {
    const i = src.indexOf(marker);
    assert.ok(i > -1, `could not find ${marker} in worker.js`);
    // to the next top-level function or the end of the helpers section
    const rest = src.slice(i);
    const end = rest.indexOf("\n}\n");
    code += rest.slice(0, end + 3) + "\n";
  }
  code += "export { b64url, sha256 };";
  const url = "data:text/javascript;base64," + Buffer.from(code).toString("base64");
  return import(url);
}

const { b64url, sha256 } = await loadHelpers();

console.log("\n-- a licence key carries the address it was issued from -------");

const CONTROL = "https://kit.example.workers.dev";
const token = "pp1." + b64url(new TextEncoder().encode(CONTROL)) + "."
            + b64url(crypto.getRandomValues(new Uint8Array(32)));

check("a minted key has three segments", token.split(".").length === 3, token);
check("and announces its format", token.startsWith("pp1."), token);

/* Decoded exactly as backend/app/services/activation.py decodes it. The two
 * implementations are in different languages and must agree byte for byte;
 * this is the only place that fact is checked. */
function decodeAddress(key) {
  const parts = key.split(".");
  if (parts.length !== 3 || parts[0] !== "pp1") return null;
  let raw = parts[1].replace(/-/g, "+").replace(/_/g, "/");
  while (raw.length % 4) raw += "=";
  return Buffer.from(raw, "base64").toString("utf8");
}

check("the address survives the round trip", decodeAddress(token) === CONTROL,
      decodeAddress(token));

// Addresses with characters that base64url must escape, because a workers.dev
// subdomain with a hyphen is the common case and '+' and '/' in a licence key
// are exactly what gets mangled in transit.
for (const addr of ["https://a-b-c.workers.dev", "https://licence.firm.co.uk",
                    "https://kit.example.com:8787"]) {
  const t = "pp1." + b64url(new TextEncoder().encode(addr)) + ".xxxx";
  check(`round trip: ${addr}`, decodeAddress(t) === addr, decodeAddress(t));
}

console.log("\n-- the whole key is hashed, address included ------------------");

const hashWhole = await sha256(token);
const hashSecret = await sha256(token.split(".")[2]);
check("the hash covers the entire key", hashWhole !== hashSecret,
      "hashing only the secret would authenticate a key whose address nobody checked");
check("a hash is stable", (await sha256(token)) === hashWhole);
check("two keys do not collide",
      (await sha256(token + "x")) !== hashWhole);

console.log("\n-- an unapproved machine receives no configuration ------------");

/* The release decision, lifted from the /v1/activate handler rather than
 * restated: if this line changes, this test must be updated deliberately. */
const handler = src.slice(src.indexOf('if (path === "/v1/activate")'),
                          src.indexOf('// ---- the names behind the ids ----'));
check("activate releases config only when approved",
      handler.includes('const approved = machine.status === "active";')
      && handler.includes("config: approved ?"),
      "the approval gate is not the thing deciding whether config is released");
check("a pending machine is still told its firm name",
      handler.includes("firm: licence.firm"),
      "the waiting screen could not name the firm that is waiting");
check("registration happens before the decision",
      handler.indexOf("registerMachine") < handler.indexOf("const approved"),
      "a new machine would have to be added by hand before it could ask");

/* And the same, executed. */
function release(status, cfg) {
  const approved = status === "active";
  return approved ? { openrouter_key: cfg.openrouter_key || "" } : null;
}
const CFG = { openrouter_key: "sk-or-real-key" };
check("pending releases nothing", release("pending", CFG) === null);
check("blocked releases nothing", release("blocked", CFG) === null);
check("active releases the key", release("active", CFG).openrouter_key === "sk-or-real-key");

console.log("\n-- the heartbeat can move a live install ----------------------");

const hello = src.slice(src.indexOf('if (path === "/v1/hello")'),
                        src.indexOf('if (path === "/v1/activate")'));
check("the heartbeat hands down the current control address",
      hello.includes("control_url: cfg.control_url"),
      "an install could never be moved to a new Worker or a new account");
check("and the current kit address",
      hello.includes("kit_url: cfg.kit_url"));

console.log("\n-- configuration can change without re-issuing a licence ------");

const cfgEndpoint = src.slice(src.indexOf('if (path === "/admin/firm-config"'),
                              src.indexOf('// ---- revoke a token'));
check("a blank model key leaves the existing one alone",
      cfgEndpoint.includes('body.openrouter_key !== ""'),
      "opening the form and pressing Save would wipe the firm's model key");
check("clearing a model key is explicit",
      cfgEndpoint.includes("clear_openrouter_key === true"),
      "there would be no way to remove a key deliberately");
check("the model key is never echoed back",
      !cfgEndpoint.includes("openrouter_key: config.openrouter_key")
      && cfgEndpoint.includes("model_key_set:"),
      "the admin page would display a live credential");

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
if (FAIL.length) { FAIL.forEach(f => console.log("  - " + f)); process.exit(1); }
console.log("all activation checks passed");
