/*
 * Models must be readable the instant they are saved.
 *
 *   node models_persist_test.mjs
 *
 * WHY THIS FILE EXISTS. Models lived in KV, and KV is EVENTUALLY CONSISTENT — a
 * write can take up to a minute to become visible to reads. Saving the four
 * assignments genuinely succeeded, the Worker genuinely answered ok, and
 * reading them back seconds later genuinely returned the previous value. Every
 * dropdown reset to "not set" and the status page showed nothing. Nothing was
 * broken and nothing was miswired; the storage simply did not promise what a
 * settings screen needs.
 *
 * The fake KV here is DELIBERATELY STALE — its reads lag its writes, exactly
 * as KV does. A test with an instantly-consistent fake would pass against the
 * broken code, which is precisely how this reached a shipped build.
 */
import fs from "node:fs";

const PASS = [], FAIL = [];
function check(name, cond, detail = "") {
  (cond ? PASS : FAIL).push(name);
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
}

const src = fs.readFileSync(new URL("./worker.js", import.meta.url), "utf8");

// Pull the two functions under test out of the Worker source.
const grab = (name, kind = "async function") => {
  const at = src.indexOf(`${kind} ${name}(`);
  if (at < 0) throw new Error(`${name} not found`);
  let depth = 0, i = src.indexOf("{", at);
  const start = i;
  for (; i < src.length; i++) {
    if (src[i] === "{") depth++;
    else if (src[i] === "}" && --depth === 0) break;
  }
  return src.slice(at, i + 1);
};

const MODELS_KEY = "config:models";
const globalModels = eval(`(${grab("globalModels")})`);

// A KV that lags, like the real one.
const kvStore = new Map();
let kvVisible = new Map();
const KITS = {
  put: async (k, v) => { kvStore.set(k, v); },        // NOT visible yet
  get: async (k) => kvVisible.has(k) ? JSON.parse(kvVisible.get(k)) : null,
};
const propagate = () => { kvVisible = new Map(kvStore); };

// A D1 that behaves like D1: a write is visible immediately.
const d1 = new Map();
const DB = {
  prepare(sql) {
    return {
      bind(...args) { this.args = args; return this; },
      async first() {
        if (/FROM config/.test(sql)) {
          const v = d1.get("models");
          return v ? { value: v } : null;
        }
        return null;
      },
      async run() {
        if (/INTO config/.test(sql)) d1.set("models", this.args[0]);
        return {};
      },
    };
  },
};

const env = { KITS, DB };
const MODELS = { chat: { model: "z-ai/glm-5.2", effort: "high" } };

console.log("\n-- a save is readable at once, before KV has propagated ------");

// What the POST handler does, in the order it does it.
await env.DB.prepare("INSERT INTO config").bind(JSON.stringify(MODELS), "now").run();
await env.KITS.put(MODELS_KEY, JSON.stringify(MODELS));

const readBack = await globalModels(env);
check("models read back immediately after saving",
      readBack.chat && readBack.chat.model === "z-ai/glm-5.2",
      JSON.stringify(readBack) + " — this is the exact failure: KV had not "
      + "propagated, so the screen reset itself to 'not set'");

console.log("\n-- KV still works as a fallback when D1 is absent ------------");
propagate();
const noDb = await globalModels({ KITS });
check("a Worker with no database still serves models",
      noDb.chat && noDb.chat.model === "z-ai/glm-5.2", JSON.stringify(noDb));

console.log("\n-- D1 wins when the two disagree -----------------------------");
d1.set("models", JSON.stringify({ chat: { model: "newer/model", effort: "low" } }));
const both = await globalModels(env);
check("the strongly consistent copy is authoritative",
      both.chat.model === "newer/model", JSON.stringify(both));

console.log("\n-- an empty D1 row does not blank a good KV fallback ---------");
d1.set("models", JSON.stringify({}));
const empty = await globalModels(env);
check("an empty row falls through to KV",
      empty.chat && empty.chat.model === "z-ai/glm-5.2", JSON.stringify(empty));

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
FAIL.forEach((f) => console.log("  - " + f));
process.exit(FAIL.length ? 1 : 0);
