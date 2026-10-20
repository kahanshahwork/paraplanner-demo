/*
 * The Firms view: a licence, its machines, its teams and its people BY NAME.
 *
 *   node firms_test.mjs
 *
 * WHAT THIS GUARDS. The page read "No licences issued yet" on a control plane
 * with a live firm on it, because tokens have always lived in KV and the D1
 * `licences` table was new and empty. Machines are listed under their firm, so
 * a pending machine had nowhere to appear either — the whole section looked
 * dead while everything behind it worked.
 */
import fs from "node:fs";

const PASS = [], FAIL = [];
const check = (n, c, d = "") => {
  (c ? PASS : FAIL).push(n);
  console.log((c ? "  ok   " : "  FAIL ") + n + (!c && d ? "  — " + d : ""));
};

/* ---- stand-ins ---- */
class KV {
  constructor(o) { this.m = new Map(Object.entries(o)); }
  async list({ prefix }) { return { keys: [...this.m.keys()].filter(k => k.startsWith(prefix)).map(name => ({ name })) }; }
  // The worker calls get(key, "json"). Ignoring that second argument returned
  // a raw string, so every field read as undefined — a fault in this fake, not
  // in the worker.
  async get(k, type) {
    const v = this.m.get(k) ?? null;
    return (v && type === "json") ? JSON.parse(v) : v;
  }
  async put(k, v) { this.m.set(k, v); }
}
class DB {
  constructor() { this.licences = new Map(); }
  prepare(sql) { return new S(this, sql); }
  async batch(st) { for (const x of st) await x.run(); return []; }
}
class S {
  constructor(db, sql) { this.db = db; this.sql = sql.replace(/\s+/g, " ").trim(); this.a = []; }
  bind(...a) { this.a = a; return this; }
  async run() {
    if (this.sql.startsWith("INSERT INTO licences")) {
      const [hash, firm, note, seats, status, issued] = this.a;
      this.db.licences.set(hash, { licence_hash: hash, firm, note, seats, status, issued_at: issued });
    }
    return {};
  }
  async first() { return null; }
  async all() { return { results: [] }; }
}

const src = fs.readFileSync(new URL("./worker.js", import.meta.url), "utf8");
const body = src.slice(src.indexOf("async function syncLicencesFromKV"),
                       src.indexOf("/* ---------", src.indexOf("async function syncLicencesFromKV")));
const { syncLicencesFromKV } = await new Function(
  "return (async () => { " + body + " return { syncLicencesFromKV }; })()")();

console.log("\n-- a licence issued before the table existed -----------------");
const kv = new KV({
  "token:abc123": JSON.stringify({ firm: "Elevate Consultancy", note: "first client",
                                   status: "active", issued_at: "2026-08-01T00:00:00Z" }),
  "token:def456": JSON.stringify({ firm: "Bridge Point", status: "revoked",
                                   seats: 2, issued_at: "2026-07-01T00:00:00Z" }),
});
const db = new DB();
const n = await syncLicencesFromKV({ KITS: kv, DB: db });
check("both KV licences are brought into D1", n === 2, `${n} synced`);
check("the firm name comes across",
      db.licences.get("abc123").firm === "Elevate Consultancy",
      JSON.stringify(db.licences.get("abc123")));
check("a licence with no seats defaults to 1",
      db.licences.get("abc123").seats === 1, String(db.licences.get("abc123").seats));
check("an explicit seat count is kept",
      db.licences.get("def456").seats === 2, String(db.licences.get("def456").seats));
// Revoked has to survive the sync, or a re-read would quietly reactivate it.
check("a revoked licence stays revoked",
      db.licences.get("def456").status === "revoked", db.licences.get("def456").status);

console.log("\n-- running it twice changes nothing --------------------------");
const again = await syncLicencesFromKV({ KITS: kv, DB: db });
check("it is idempotent", again === 2 && db.licences.size === 2,
      `${db.licences.size} rows`);

console.log("\n-- the page no longer shows raw ids --------------------------");
const st = src.indexOf("const ADMIN_PAGE = `"), en = src.indexOf("`;", st);
const page = eval(src.slice(st + 19, en + 1));
check("the cumulative 'Everything' block is gone", !page.includes('id="totals"'));
check("the raw-id 'By team' block is gone", !page.includes('id="teamsu"'));
// The separate Installations block is gone: it listed the same machines a
// second time, keyed by install id instead of by firm, which meant one PC
// appearing twice on one page under two different names. Machines are now shown
// only under the firm that licenses them.
check("the duplicate Installations block is gone",
      !page.includes("<h2>Installations</h2>"), "");
check("machines are shown under their firm instead",
      page.includes("seat(s) used"), "");
check("teams are drilled into by name",
      page.includes("x.name||x.team_id"), "");
check("people are drilled into by name",
      page.includes("m.name||m.user_id"), "");
// THE STRUCTURE, NOT JUST THE NAMES. Teams and people used to print as two
// flat lists under separate headings, so working out who was in a team meant
// matching names by eye down a column — the same fault the firm's own Teams &
// users screen had. Both now nest, so a support call is not spent translating
// between two different layouts of the same facts.
check("people are nested inside their team, not listed separately",
      page.includes('class="tcard"') && page.includes('class="prow"'), "");
check("the separate People heading is gone",
      !page.includes("<h3>People</h3>"), "");

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
FAIL.forEach(f => console.log("  - " + f));
process.exit(FAIL.length ? 1 : 0);
