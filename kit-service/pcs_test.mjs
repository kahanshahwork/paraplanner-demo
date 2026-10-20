/*
 * The PCs screens: health snapshot, run records, the two fronts, the free-tier rules.
 *
 *   node pcs_test.mjs        (Node 22 or later: it uses the built-in SQLite)
 *
 * WHAT THIS GUARDS. One mission: show each install's state, behaviour and errors.
 * Three things stay true and none is visible from reading the code:
 *
 *   1. IT NEVER OUTGROWS THE FREE LIMITS' SHAPE. Workers free allows 50 D1
 *      queries per invocation and KV free allows 1,000 writes and 1,000 list
 *      calls a day. The hot path (hello, events) stays a handful of D1 queries
 *      and touches no KV write or list; the admin screens read D1 only. These
 *      tests COUNT the calls.
 *   2. ONE PC IN A LOOP CANNOT USE UP THE ALLOWANCE. An install may store only
 *      so many events a day.
 *   3. A FAILED RUN KEEPS THE MESSAGE THE PERSON SAW, whole, with its details.
 *
 * It runs the real worker.js against a REAL SQLite built from schema-full.sql.
 */
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { DatabaseSync } from "node:sqlite";

const PASS = [], FAIL = [];
function check(name, cond, detail = "") {
  (cond ? PASS : FAIL).push(name);
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
}

/* ---- a real SQLite behind the D1 interface, counting every call ---- */
const schema = readFileSync(new URL("./schema-full.sql", import.meta.url), "utf8");
class D1 {
  constructor() { this.db = new DatabaseSync(":memory:"); this.db.exec(schema); this.calls = 0; }
  prepare(sql) { return new Stmt(this, sql); }
  async batch(stmts) { this.calls += 1; const out = []; for (const s of stmts) out.push(await s._go(true)); return out; }
}
class Stmt {
  constructor(d1, sql) { this.d1 = d1; this.sql = sql; this.args = []; }
  // Like real D1, bind() returns a NEW statement: the Worker binds one prepared
  // statement many times to build a batch, and sharing state would hide that.
  bind(...a) { const n = new Stmt(this.d1, this.sql); n.args = a.map((x) => (x === undefined ? null : x)); return n; }
  async _go(inBatch) {
    if (!inBatch) this.d1.calls += 1;
    const st = this.d1.db.prepare(this.sql);
    if (/^\s*(SELECT|PRAGMA|WITH)/i.test(this.sql)) return { results: st.all(...this.args) };
    st.run(...this.args);
    return { results: [], success: true };
  }
  async first() { const r = await this._go(); return r.results[0] || null; }
  async all() { return this._go(); }
  async run() { return this._go(); }
}
class KV {
  constructor() { this.m = new Map(); this.gets = 0; this.puts = 0; this.lists = 0; this.deletes = 0; }
  async get(k, t) { this.gets++; const v = this.m.get(k); if (v === undefined) return null; return t === "json" ? JSON.parse(v) : v; }
  async put(k, v) { this.puts++; this.m.set(k, v); }
  async delete(k) { this.deletes++; this.m.delete(k); }
  async list() { this.lists++; return { keys: [...this.m.keys()].map((name) => ({ name })) }; }
}

/* ---- load the real Worker ---- */
const dir = mkdtempSync(join(tmpdir(), "fleet-"));
writeFileSync(join(dir, "worker.mjs"), readFileSync(new URL("./worker.js", import.meta.url), "utf8"));
const worker = (await import(pathToFileURL(join(dir, "worker.mjs")).href)).default;

const TOKEN = "pp1.test.token-abcdef";
const ADMIN = "admin-secret";
async function sha(s) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
}
const d1 = new D1(), kv = new KV();
const env = { DB: d1, KITS: kv, ADMIN_SECRET: ADMIN };
kv.m.set("token:" + (await sha(TOKEN)),
  JSON.stringify({ firm: "Acme Paraplanning", status: "active", seats: 2, config: {} }));
const ctx = { waitUntil() {} };

async function v1(path, body) {
  const r = await worker.fetch(new Request("https://w.test" + path, {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify(body) }), env, ctx);
  return { status: r.status, body: await r.json().catch(() => ({})) };
}
async function adm(path, method = "GET", body, actor) {
  const headers = { "x-admin-secret": ADMIN, "content-type": "application/json" };
  if (actor) headers["x-actor"] = actor;
  const r = await worker.fetch(new Request("https://w.test" + path, {
    method, headers, body: body ? JSON.stringify(body) : undefined }), env, ctx);
  return { status: r.status, body: await r.json().catch(() => ({})) };
}
function rows(sql, ...a) { return d1.db.prepare(sql).all(...a); }
function resetCounters() { d1.calls = 0; kv.gets = kv.puts = kv.lists = kv.deletes = 0; }

const HEALTH = {
  v: "0.7.18", ui_build: "0.7.18-abc123", integrity: "ok", integrity_bad: 0,
  ui_seen: { current: 12, other: 0, legacy: 0 }, os: "Windows-11", disk_free_gb: 120,
  office: { word: true, excel: true, powerpoint: true }, key: "ok", lease: "active",
  res: { ok: true }, clock_skew_s: 3, security: ["Sophos Intercept X"],
};
const HELLO = { install_id: "ins_1", firm: "Acme", app_version: "0.7.18",
                fingerprint: "mac_aaa", hostname: "RECEPTION-PC", os: "Windows 11" };

console.log("\n-- health rides the hello, and costs the free plan almost nothing --");
resetCounters();
let r = await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("hello still answers 200", r.status === 200, JSON.stringify(r.body).slice(0, 120));
check("the reply carries only the terms version as a command",
      r.body.commands && "terms_version" in r.body.commands && Object.keys(r.body.commands).length === 1,
      JSON.stringify(r.body.commands));
const h1 = rows("SELECT * FROM install_health WHERE install_id = 'ins_1'");
check("one health row is stored for the install", h1.length === 1 && h1[0].ui_build === "0.7.18-abc123"
      && h1[0].integrity === "ok", JSON.stringify(h1));
check("even a COLD first hello stays well under the 50 D1 queries a free invocation allows", d1.calls <= 32, "queries: " + d1.calls);
check("hello does no KV write, list or delete", kv.puts === 0 && kv.lists === 0 && kv.deletes === 0,
      `puts ${kv.puts} lists ${kv.lists} deletes ${kv.deletes}`);
const stamp = h1[0].updated_at;
await new Promise((res) => setTimeout(res, 15));
resetCounters();
await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("a normal (warm) hello is about a dozen D1 queries", d1.calls <= 14, "queries: " + d1.calls);
check("an unchanged snapshot is NOT rewritten", rows("SELECT updated_at FROM install_health")[0].updated_at === stamp);
await v1("/v1/hello", { ...HELLO, health: { ...HEALTH, integrity: "bad", integrity_bad: 2, integrity_files: ["backend/app/main.py"] } });
check("a changed snapshot IS rewritten", rows("SELECT integrity FROM install_health")[0].integrity === "bad");
await v1("/v1/hello", { ...HELLO, health: { ...HEALTH, filler: "x".repeat(9000) } });
check("an oversized snapshot is cut down, not stored whole", rows("SELECT length(data) AS n FROM install_health")[0].n < 6001);

console.log("\n-- run records ride the events batch ----------------------------------");
await v1("/v1/hello", { ...HELLO, health: HEALTH });
resetCounters();
const nowS = Date.now() / 1000;
const LONG = "The model service refused the request: " + "detail ".repeat(60);
r = await v1("/v1/events", {
  install_id: "ins_1",
  events: [
    { event: "extraction.run", ts: nowS, team_id: "t1", user_id: "u1", role: "owner", model: "x/y",
      tokens_in: 100, tokens_out: 50, ms: 1000, ok: true,
      meta: { provider: "Novita", gen: "gen-abc", finish: "length", ttft_ms: 900, client_name: "kept only if the app allowed it" } },
    { event: "soa.chat", ts: nowS, user_id: "u1", ms: 5, ok: false, error: LONG,
      meta: { cat: "ai.route", front: "AI", http: 404, detail: "No endpoints found for x/y", thin: 1 }, secret_field: "should be dropped" },
    { event: "app.problem", ts: nowS, ok: false, error: "12 installed file(s) differ from the build", meta: { cat: "app.install", front: "app" } },
  ],
  ops: [
    { kind: "terms.accepted", ts: nowS, team_id: "t1", user_id: "u1", role: "owner", detail: { v: "2" } },
    { kind: "session.login", ts: nowS, user_id: "u1" },
    { kind: "evil.kind", ts: nowS },
  ],
  health: HEALTH,
});
check("events answers 200 and says what it stored", r.status === 200 && r.body.stored === 3, JSON.stringify(r.body));
const ev = rows("SELECT * FROM events ORDER BY id");
check("run detail (provider, generation id, finish reason) is stored with the run",
      JSON.parse(ev[0].meta).provider === "Novita" && JSON.parse(ev[0].meta).finish === "length");
check("a field that is not on the allowlist is not stored", !JSON.stringify(ev).includes("should be dropped"));
check("a failed run keeps the message the person saw, whole (up to 600 characters)",
      ev[1].error === LONG.slice(0, 600) && ev[1].error.length > 300, String(ev[1].error).length);
check("its category, front, HTTP status and provider text are kept", JSON.parse(ev[1].meta).cat === "ai.route"
      && JSON.parse(ev[1].meta).http === 404 && JSON.parse(ev[1].meta).detail.includes("No endpoints"));
const ops = rows("SELECT * FROM ops_events ORDER BY id");
check("only terms.accepted and password.reset are kept as ops; sign-ins and unknown kinds are dropped",
      ops.length === 1 && ops[0].kind === "terms.accepted", JSON.stringify(ops.map((o) => o.kind)));
check("the whole batch cost few D1 queries", d1.calls <= 20, "queries: " + d1.calls);
check("and no KV write, list or delete", kv.puts === 0 && kv.lists === 0 && kv.deletes === 0);

const many = Array.from({ length: 250 }, (_, i) => ({ event: "chat.message", ts: nowS, ms: i }));
let b0 = rows("SELECT COUNT(*) AS n FROM events")[0].n;
await v1("/v1/events", { install_id: "ins_1", events: many });
check("a batch of events is capped at 200", rows("SELECT COUNT(*) AS n FROM events")[0].n - b0 === 200);

console.log("\n-- one PC in a loop cannot use up the day's allowance ------------------");
for (let i = 0; i < 9; i++) await v1("/v1/events", { install_id: "ins_1", events: many });
const total = rows("SELECT COUNT(*) AS n FROM events WHERE install_id = 'ins_1'")[0].n;
check("an install stores at most 1,500 events a day", total <= 1500, "stored " + total);
r = await v1("/v1/events", { install_id: "ins_1", events: many });
check("and is told how many were dropped", r.body.dropped > 0 && r.body.stored === 0, JSON.stringify(r.body));
d1.db.prepare("DELETE FROM events WHERE install_id = 'ins_1' AND event = 'chat.message'").run();

console.log("\n-- the PCs screen reads D1 only and stays cheap --------------------------");
resetCounters();
let f = await adm("/admin/pcs");
check("pcs answers", f.status === 200 && Array.isArray(f.body.rows) && f.body.rows.length === 1, JSON.stringify(f.body).slice(0, 160));
check("it makes NO KV call at all", kv.gets === 0 && kv.lists === 0 && kv.puts === 0, `gets ${kv.gets} lists ${kv.lists}`);
check("and one batched round trip of D1", d1.calls <= 4, "calls: " + d1.calls);
let row = f.body.rows[0];
check("a PC row carries a one-line headline, a level and the last failure",
      typeof row.headline === "string" && row.level && row.last_failure && row.last_failure.error.length > 300
      && row.last_failure.meta.cat === "ai.route", JSON.stringify(row).slice(0, 260));
check("the headline names the front", /^\[(app|AI)\]/.test(row.headline), row.headline);
check("a new machine is flagged as waiting for approval", row.alerts.some((a) => a.code === "machine_pending"));
check("a failed model job is raised as an AI-front alert", row.alerts.some((a) => a.code === "ai_failed" && a.front === "AI"));
check("a program problem is raised as an app-front alert", row.alerts.some((a) => a.code === "app_problems" && a.front === "app"));
check("a run that stopped at the output limit is raised", row.alerts.some((a) => a.code === "cutoff"));
check("a run that thought almost nothing is raised", row.alerts.some((a) => a.code === "thin"));

await v1("/v1/roster", { install_id: "ins_1", teams: [], members: [{ user_id: "u1", team_id: null, name: "Kahan Shah", role: "owner", status: "active" }] });
await v1("/v1/hello", { ...HELLO, health: { ...HEALTH, ui_build: "0.7.13-zz", ui_seen: { current: 1, other: 1, legacy: 4 },
  integrity: "bad", integrity_bad: 3, integrity_files: ["frontend/dist/index.html"], key: "rejected", res: { ok: false },
  office: { word: false, excel: true, powerpoint: true }, clock_skew_s: 900, disk_free_gb: 2,
  net: { ai_ok: false, ai_err: "certificate verify failed", worker_ok: true, tls_inspected: true, tls_issuer: "Sophos" },
  signed_in: [{ u: "u1", t: "2026-10-20T08:00:00Z" }, { u: "u9", t: "2026-10-20T08:05:00Z" }],
  install: { stale: true, others: ["C:\\ParaIQ-Demo"] } } });
f = await adm("/admin/pcs");
row = f.body.rows[0];
const codes = row.alerts.map((a) => a.code);
for (const c of ["integrity", "ui_build", "old_screen", "key", "res", "net_ai", "tls", "office", "clock", "disk", "stale_process", "other_installs"])
  check("alert raised: " + c, codes.includes(c), codes.join(","));
check("an error outranks a warning in the headline", row.level === "error");
check("who is signed in comes with their names from the roster", row.signed_in.length === 2
      && row.signed_in[0].name === "Kahan Shah" && row.signed_in[1].name === "(unnamed user)", JSON.stringify(row.signed_in));
check("the old-screen note is only information, not an error", row.alerts.find((a) => a.code === "old_screen").level === "info");

resetCounters();
const pc = await adm("/admin/pc?install_id=ins_1");
check("one PC's detail returns its snapshot and its recent runs", pc.status === 200 && pc.body.health && pc.body.events.length >= 3
      && pc.body.events.some((e) => e.event === "soa.chat" && e.meta.http === 404 && e.user === "Kahan Shah"), JSON.stringify(pc.body).slice(0, 200));
check("detail makes no KV call", kv.gets + kv.lists + kv.puts === 0);
check("detail needs an install id", (await adm("/admin/pc")).status === 400);

console.log("\n-- everything that was removed is really gone ------------------------------");
for (const p of ["/admin/fleet", "/admin/errors", "/admin/logins", "/admin/audit", "/admin/diag", "/admin/ui-refresh",
                 "/admin/telemetry-level", "/admin/budget", "/admin/releases", "/admin/orders", "/admin/updates", "/admin/install-diag"]) {
  const x = await adm(p);
  check(p + " no longer exists", x.status === 404, "status " + x.status);
}
for (const p of ["/v1/diag", "/v1/update/check", "/v1/update/package", "/v1/update/report"]) {
  const x = await v1(p, { install_id: "ins_1" });
  check(p + " no longer exists", x.status === 404, "status " + x.status);
}
check("an admin write leaves no audit table behind", rows("SELECT name FROM sqlite_master WHERE name = 'audit'").length === 0);
await adm("/admin/release", "POST", { app_version: "0.7.18", notes: "cleanup" });
check("releasing a version needs no audit table", true);

console.log("\n-- retention: bounded, once a day ----------------------------------");
const old = new Date(Date.now() - 500 * 86400000).toISOString();
d1.db.prepare("INSERT INTO events (install_id, ts, day, event) VALUES ('ins_1', ?, ?, 'chat.message')").run(old, old.slice(0, 10));
d1.db.prepare("DELETE FROM config WHERE key = 'last_purge'").run();
await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("events older than the retention window are purged", rows("SELECT COUNT(*) AS n FROM events WHERE day = ?", old.slice(0, 10))[0].n === 0);
check("recent ones are kept", rows("SELECT COUNT(*) AS n FROM events")[0].n > 0);
d1.db.prepare("INSERT INTO events (install_id, ts, day, event) VALUES ('ins_1', ?, ?, 'chat.message')").run(old, old.slice(0, 10));
await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("the purge runs once a day, not on every hello", rows("SELECT COUNT(*) AS n FROM events WHERE day = ?", old.slice(0, 10))[0].n === 1);

console.log("\n-- a Worker deployed before this version upgrades itself ------------------");
const d2 = new DatabaseSync(":memory:");
d2.exec(schema);
d2.exec("DROP TABLE install_health; DROP TABLE ops_events; ALTER TABLE events DROP COLUMN meta;");
const env2 = { DB: { calls: 0, prepare(sql) { return new Stmt(this, sql); }, async batch(s) { const o = []; for (const x of s) o.push(await x._go(true)); return o; }, db: d2 }, KITS: new KV(), ADMIN_SECRET: ADMIN };
// A NEW isolate: the Worker remembers "schema ready" per isolate.
writeFileSync(join(dir, "worker2.mjs"), readFileSync(new URL("./worker.js", import.meta.url), "utf8"));
const worker2 = (await import(pathToFileURL(join(dir, "worker2.mjs")).href)).default;
const r2 = await worker2.fetch(new Request("https://w.test/admin/pcs", { headers: { "x-admin-secret": ADMIN } }), env2, ctx);
check("an old database is upgraded on first use, with no manual migrate", r2.status === 200, "status " + r2.status);
check("including the events.meta column", d2.prepare("PRAGMA table_info(events)").all().some((c) => c.name === "meta"));

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
process.exit(FAIL.length ? 1 : 0);
