/*
 * Fleet: health, logins, errors, change log, diagnostics, and the free-tier rules.
 *
 *   node fleet_test.mjs        (Node 22 or later: it uses the built-in SQLite)
 *
 * WHAT THIS GUARDS. The fleet code lets us see each install's state and ask it
 * for a support bundle, on Cloudflare's FREE plan. Two things have to stay true
 * and neither is visible from reading the code:
 *
 *   1. IT NEVER OUTGROWS THE FREE LIMITS' SHAPE. Workers free allows 50 D1
 *      queries per invocation and KV free allows 1,000 writes and 1,000 list
 *      calls a day. The hot path (hello, events) must stay a handful of D1
 *      queries and touch no KV write or list at all; the admin fleet screens
 *      must read D1 only. These tests COUNT the calls, so a future edit that
 *      adds a KV list to a screen somebody leaves open all day fails here.
 *   2. NOTHING CAN BE PUSHED UNASKED. A support bundle is accepted only against
 *      a request we opened, once, with its own token; and a payload cannot
 *      write fields that were not meant to leave the machine.
 *
 * It runs the real worker.js against a REAL SQLite built from schema-full.sql,
 * not a stub that answers what the test expects.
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
  v: "0.7.14", ui_build: "0.7.14-abc123", integrity: "ok", integrity_bad: 0,
  ui_seen: { current: 12, other: 0, legacy: 0 }, os: "Windows-11", disk_free_gb: 120,
  office: { word: true, excel: true, powerpoint: true }, key: "ok", lease: "active",
  kit: { ok: true }, clock_skew_s: 3, security: ["Sophos Intercept X"],
};
const HELLO = { install_id: "ins_1", firm: "Acme", app_version: "0.7.14",
                fingerprint: "mac_aaa", hostname: "RECEPTION-PC", os: "Windows 11" };

console.log("\n-- health rides the hello, and costs the free plan almost nothing --");
resetCounters();
let r = await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("hello still answers 200", r.status === 200, JSON.stringify(r.body).slice(0, 120));
check("the reply carries the commands we can issue", r.body.commands && r.body.commands.telemetry === "full"
      && "ui_epoch" in r.body.commands && r.body.commands.diag === null, JSON.stringify(r.body.commands));
const h1 = rows("SELECT * FROM install_health WHERE install_id = 'ins_1'");
check("one health row is stored for the install", h1.length === 1 && h1[0].ui_build === "0.7.14-abc123"
      && h1[0].integrity === "ok", JSON.stringify(h1));
check("even a COLD first hello (builds its tables, runs the daily purge) stays well under the 50 D1 queries a free invocation allows", d1.calls <= 32, "queries: " + d1.calls);
check("hello does no KV write, list or delete", kv.puts === 0 && kv.lists === 0 && kv.deletes === 0,
      `puts ${kv.puts} lists ${kv.lists} deletes ${kv.deletes}`);
check("hello reads KV only a few times", kv.gets <= 3, "gets: " + kv.gets);

const stamp = h1[0].updated_at;
await new Promise((res) => setTimeout(res, 15));
resetCounters();
await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("a normal (warm) hello is about a dozen D1 queries", d1.calls <= 14, "queries: " + d1.calls);
check("an unchanged snapshot is NOT rewritten (saves rows written)",
      rows("SELECT updated_at FROM install_health")[0].updated_at === stamp);
await v1("/v1/hello", { ...HELLO, health: { ...HEALTH, integrity: "bad", integrity_bad: 2,
                                            integrity_files: ["backend/app/main.py"] } });
check("a changed snapshot IS rewritten", rows("SELECT integrity FROM install_health")[0].integrity === "bad");
const big = { ...HEALTH, filler: "x".repeat(HEALTH_MAX_GUESS()) };
function HEALTH_MAX_GUESS() { return 9000; }
await v1("/v1/hello", { ...HELLO, health: big });
check("an oversized snapshot is cut down, not stored whole",
      rows("SELECT length(data) AS n FROM install_health")[0].n < 6001);

console.log("\n-- logins, errors and run detail ride the events batch ------------");
await v1("/v1/hello", { ...HELLO, health: HEALTH });
resetCounters();
const nowS = Date.now() / 1000;
r = await v1("/v1/events", {
  install_id: "ins_1",
  events: [
    { event: "extraction.run", ts: nowS, team_id: "t1", user_id: "u1", role: "owner", model: "x/y",
      tokens_in: 100, tokens_out: 50, ms: 1000, ok: true,
      meta: { provider: "Novita", gen: "gen-abc", finish: "length", ttft_ms: 900,
              client_name: "NOT ALLOWED TO MATTER" } },
    { event: "soa.chat", ts: nowS, ms: 5, ok: true, secret_field: "should be dropped" },
  ],
  ops: [
    { kind: "session.login", ts: nowS, team_id: "t1", user_id: "u1", role: "owner", detail: { ui: "0.7.14-abc123", br: "Chrome 130", via: "lan" } },
    { kind: "session.login_failed", ts: nowS, ok: false, detail: { n: 3, reason: "bad_credentials" } },
    { kind: "evil.kind", ts: nowS },
  ],
  errors: [
    { fp: "fp_aaaaaaaa", kind: "server", where: "POST /api/clients/:id", cls: "KeyError", message: "'x'", v: "0.7.14", ui: "0.7.14-abc123", n: 2 },
    { fp: "fp_bbbbbbbb", kind: "browser", where: "/clients/:id/cases/:id", cls: "TypeError", message: "undefined is not a function", n: 1 },
  ],
  health: HEALTH,
});
check("events answers 200 and says what it stored", r.status === 200 && r.body.stored === 2, JSON.stringify(r.body));
check("the reply carries the commands and the config version", !!r.body.commands && "config_version" in r.body);
const ev = rows("SELECT * FROM events ORDER BY id");
check("run detail (provider, generation id, finish reason) is stored with the run",
      ev.length === 2 && JSON.parse(ev[0].meta).provider === "Novita" && JSON.parse(ev[0].meta).finish === "length");
check("a field that is not on the allowlist is not stored", !("secret_field" in ev[1]) && !JSON.stringify(ev).includes("should be dropped"));
const ops = rows("SELECT * FROM ops_events ORDER BY id");
check("sign-ins and failed sign-ins are stored; an unknown kind is dropped",
      ops.length === 2 && ops[0].kind === "session.login" && ops[1].ok === 0, JSON.stringify(ops.map((o) => o.kind)));
check("errors are stored once per fingerprint", rows("SELECT * FROM errors").length === 2);
check("the whole batch cost few D1 queries", d1.calls <= 20, "queries: " + d1.calls);
check("and no KV write, list or delete", kv.puts === 0 && kv.lists === 0 && kv.deletes === 0);

await v1("/v1/events", { install_id: "ins_1", events: [],
  errors: [{ fp: "fp_aaaaaaaa", kind: "server", where: "POST /api/clients/:id", cls: "KeyError", message: "'x'", n: 5 }] });
check("a recurring error is ONE row whose counter grows, not a new row each time",
      rows("SELECT count FROM errors WHERE fp = 'fp_aaaaaaaa'").length === 1
      && rows("SELECT count FROM errors WHERE fp = 'fp_aaaaaaaa'")[0].count === 7);
await adm("/admin/errors/status", "POST", { fp: "fp_aaaaaaaa", status: "resolved" });
check("resolving marks it resolved", rows("SELECT status FROM errors WHERE fp = 'fp_aaaaaaaa'")[0].status === "resolved");
await v1("/v1/events", { install_id: "ins_1", events: [], errors: [{ fp: "fp_aaaaaaaa", kind: "server", n: 1 }] });
check("a resolved error that happens again reopens itself",
      rows("SELECT status FROM errors WHERE fp = 'fp_aaaaaaaa'")[0].status === "open");
await adm("/admin/errors/status", "POST", { fp: "fp_bbbbbbbb", status: "ignored" });
await v1("/v1/events", { install_id: "ins_1", events: [], errors: [{ fp: "fp_bbbbbbbb", kind: "browser", n: 1 }] });
check("an ignored error stays ignored when it recurs", rows("SELECT status FROM errors WHERE fp = 'fp_bbbbbbbb'")[0].status === "ignored");

const many = Array.from({ length: 250 }, (_, i) => ({ event: "chat.message", ts: nowS, ms: i }));
const manyOps = Array.from({ length: 90 }, () => ({ kind: "session.login", ts: nowS }));
const before = rows("SELECT COUNT(*) AS n FROM events")[0].n, beforeOps = rows("SELECT COUNT(*) AS n FROM ops_events")[0].n;
await v1("/v1/events", { install_id: "ins_1", events: many, ops: manyOps });
check("a batch of events is capped at 200", rows("SELECT COUNT(*) AS n FROM events")[0].n - before === 200);
check("a batch of sign-ins is capped at 60", rows("SELECT COUNT(*) AS n FROM ops_events")[0].n - beforeOps === 60);

console.log("\n-- the valve: lean and off thin what is stored, cost events never --");
await adm("/admin/telemetry-level", "POST", { level: "lean" });
let b0 = rows("SELECT COUNT(*) AS n FROM ops_events")[0].n;
r = await v1("/v1/events", { install_id: "ins_1", events: [{ event: "chat.message", ts: nowS }],
  ops: [{ kind: "session.login", ts: nowS }, { kind: "session.login_failed", ts: nowS, ok: false }] });
check("hello and events tell the install the level", r.body.commands.telemetry === "lean");
check("lean keeps failures and drops routine sign-ins", rows("SELECT COUNT(*) AS n FROM ops_events")[0].n - b0 === 1);
check("cost events are stored in lean mode", r.body.stored === 1);
await adm("/admin/telemetry-level", "POST", { level: "off" });
b0 = rows("SELECT COUNT(*) AS n FROM ops_events")[0].n;
const e0 = rows("SELECT COUNT(*) AS n FROM events")[0].n;
r = await v1("/v1/events", { install_id: "ins_1", events: [{ event: "soa.chat", ts: nowS }],
  ops: [{ kind: "session.login_failed", ts: nowS }], errors: [{ fp: "fp_cccccccc", kind: "server" }] });
check("off stores no sign-ins and no errors", rows("SELECT COUNT(*) AS n FROM ops_events")[0].n === b0
      && rows("SELECT COUNT(*) AS n FROM errors WHERE fp = 'fp_cccccccc'")[0].n === 0);
check("but billing events are STILL stored when telemetry is off", rows("SELECT COUNT(*) AS n FROM events")[0].n - e0 === 1);
check("a bad level is refused", (await adm("/admin/telemetry-level", "POST", { level: "loud" })).status === 400);
await adm("/admin/telemetry-level", "POST", { level: "full" });

console.log("\n-- the admin fleet screens read D1 only and stay cheap -------------");
resetCounters();
let f = await adm("/admin/fleet");
check("fleet answers", f.status === 200 && Array.isArray(f.body.rows) && f.body.rows.length === 1, JSON.stringify(f.body).slice(0, 160));
check("it makes NO KV call at all (KV list is 1,000 a day on the free plan)",
      kv.gets === 0 && kv.lists === 0 && kv.puts === 0, `gets ${kv.gets} lists ${kv.lists}`);
check("and a handful of D1 calls", d1.calls <= 12, "calls: " + d1.calls);
const row = f.body.rows[0];
check("the row carries health, last sign-in and counts", row.health && row.health.ui_build === "0.7.14-abc123"
      && !!row.last_login && row.logins_24h >= 1 && row.errors_open >= 1, JSON.stringify(row).slice(0, 220));
check("a new machine is flagged as waiting for approval", row.alerts.some((a) => a.code === "machine_pending"));
await v1("/v1/hello", { ...HELLO, health: { ...HEALTH, ui_build: "0.7.13-zz", ui_seen: { current: 1, other: 0, legacy: 4 },
  integrity: "bad", integrity_bad: 3, integrity_files: ["frontend/dist/index.html"], key: "rejected",
  office: { word: false, excel: true, powerpoint: true }, clock_skew_s: 900, disk_free_gb: 2 } });
f = await adm("/admin/fleet");
const codes = f.body.rows[0].alerts.map((a) => a.code);
for (const c of ["integrity", "ui_build", "ui_stale", "key", "office", "clock", "disk", "cutoff"])
  check("alert raised: " + c, codes.includes(c), codes.join(","));
check("a failed-sign-in alert needs real volume, one is not an alarm", !codes.includes("logins"));

resetCounters();
let e = await adm("/admin/errors?status=open");
check("errors list: grouped by fingerprint", e.status === 200 && e.body.rows.length >= 1 && e.body.rows[0].fp, JSON.stringify(e.body).slice(0, 120));
check("errors list makes no KV call", kv.gets + kv.lists + kv.puts === 0);
e = await adm("/admin/errors?status=ignored");
check("filter by ignored works", e.body.rows.length === 1 && e.body.rows[0].fp === "fp_bbbbbbbb");
e = await adm("/admin/errors?status=open&fp=fp_aaaaaaaa");
check("one error can be broken down per install", e.body.per_install.length === 1);
const lg = await adm("/admin/logins?days=7");
check("logins list returns sign-ins and failures", lg.body.rows.length >= 2 && lg.body.rows.some((x) => x.kind === "session.login_failed"));
await v1("/v1/roster", { install_id: "ins_1", teams: [], members: [{ user_id: "u1", team_id: null, name: "Kahan Shah", role: "owner", status: "active" }] });
const lg2 = await adm("/admin/logins?days=7&install_id=ins_1");
check("names are joined from the roster at read time", lg2.body.rows.some((x) => x.user_name === "Kahan Shah"));

console.log("\n-- the change log ---------------------------------------------------");
await adm("/admin/release", "POST", { app_version: "0.7.14", notes: "fleet" }, "kahan");
await adm("/admin/diag-request", "POST", { install_id: "ins_1", secret: "hunter2", openrouter_key: "sk-or-123" }, "kahan");
const au = await adm("/admin/audit");
check("an admin write is recorded with who did it", au.body.rows.some((x) => x.actor === "kahan" && x.action.includes("release")));
const blob = JSON.stringify(au.body.rows);
check("secret-looking fields are blanked in the log", !blob.includes("hunter2") && !blob.includes("sk-or-123") && blob.includes("***"));
const n0 = rows("SELECT COUNT(*) AS n FROM audit")[0].n;
await adm("/admin/fleet");
check("reads are not logged", rows("SELECT COUNT(*) AS n FROM audit")[0].n === n0);
const bad = await worker.fetch(new Request("https://w.test/admin/release", { method: "POST",
  headers: { "x-admin-secret": "wrong" }, body: "{}" }), env, ctx);
check("a rejected secret is refused and not logged", bad.status === 403 && rows("SELECT COUNT(*) AS n FROM audit")[0].n === n0);

console.log("\n-- remote diagnostics: only against a request we opened -----------");
let d = await adm("/admin/diag?install_id=ins_1");
check("a request is open and waiting", d.body.requested === true && d.body.waiting === true);
r = await v1("/v1/hello", { ...HELLO, health: HEALTH });
const tok = r.body.commands.diag;
check("the install learns of it on its next hello", typeof tok === "string" && tok.length > 6);
check("a wrong token is refused", (await v1("/v1/diag", { install_id: "ins_1", token: "nope", bundle: { a: 1 } })).status === 409);
check("the right token is accepted", (await v1("/v1/diag", { install_id: "ins_1", token: tok, bundle: { snapshot: HEALTH, log_tail: ["x"] } })).status === 200);
check("the same token cannot be used twice", (await v1("/v1/diag", { install_id: "ins_1", token: tok, bundle: { a: 2 } })).status === 409);
d = await adm("/admin/diag?install_id=ins_1");
check("we can read the bundle back", d.body.bundle && d.body.bundle.snapshot && d.body.waiting === false);
r = await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("and the install is no longer asked", r.body.commands.diag === null);
const unasked = await v1("/v1/diag", { install_id: "ins_other", token: "x", bundle: { a: 1 } });
check("a bundle for an install we never asked is refused", unasked.status === 409);

console.log("\n-- the refresh command ---------------------------------------------");
await adm("/admin/ui-refresh", "POST", {});
r = await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("every install is handed a new screen epoch", /^\d{4}-/.test(r.body.commands.ui_epoch), r.body.commands.ui_epoch);

console.log("\n-- retention: bounded, once a day ----------------------------------");
const old = new Date(Date.now() - 120 * 86400000).toISOString();
d1.db.prepare("INSERT INTO ops_events (install_id, ts, day, kind) VALUES ('ins_1', ?, ?, 'session.login')").run(old, old.slice(0, 10));
d1.db.prepare("DELETE FROM config WHERE key = 'last_purge'").run();
await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("sign-ins older than the retention window are purged", rows("SELECT COUNT(*) AS n FROM ops_events WHERE day = ?", old.slice(0, 10))[0].n === 0);
check("recent ones are kept", rows("SELECT COUNT(*) AS n FROM ops_events")[0].n > 0);
d1.db.prepare("INSERT INTO ops_events (install_id, ts, day, kind) VALUES ('ins_1', ?, ?, 'session.login')").run(old, old.slice(0, 10));
await v1("/v1/hello", { ...HELLO, health: HEALTH });
check("the purge runs once a day, not on every hello", rows("SELECT COUNT(*) AS n FROM ops_events WHERE day = ?", old.slice(0, 10))[0].n === 1);

console.log("\n-- the headroom estimate -------------------------------------------");
const bud = await adm("/admin/budget");
check("budget reports the free limits and an estimate", bud.status === 200
      && bud.body.estimate.d1_rows_written_limit === 100000 && bud.body.estimate.kv_reads_limit === 100000
      && bud.body.estimate.d1_rows_written > 0, JSON.stringify(bud.body).slice(0, 200));

console.log("\n-- a fresh Worker builds its own tables --------------------------");
const d2 = new DatabaseSync(":memory:");
// Only the OLD tables: what a deployed Worker has before this version.
d2.exec(schema);
d2.exec("DROP TABLE install_health; DROP TABLE ops_events; DROP TABLE errors; DROP TABLE audit; DROP TABLE diag; ALTER TABLE events DROP COLUMN meta;");
const env2 = { DB: { calls: 0, prepare(sql) { return new Stmt(this, sql); }, async batch(s) { const o = []; for (const x of s) o.push(await x._go(true)); return o; }, db: d2 }, KITS: kv, ADMIN_SECRET: ADMIN };
const had = d2.prepare("SELECT name FROM sqlite_master WHERE name = 'errors'").all().length;
// A NEW isolate: the Worker remembers "schema ready" per isolate, so the old
// database needs a module instance of its own, as a fresh deploy would have.
writeFileSync(join(dir, "worker2.mjs"), readFileSync(new URL("./worker.js", import.meta.url), "utf8"));
const worker2 = (await import(pathToFileURL(join(dir, "worker2.mjs")).href)).default;
const r2 = await worker2.fetch(new Request("https://w.test/admin/fleet", { headers: { "x-admin-secret": ADMIN } }), env2, ctx);
check("an old database is upgraded on first use, with no manual migrate", had === 0 && r2.status === 200,
      "status " + r2.status);
check("including the events.meta column", d2.prepare("PRAGMA table_info(events)").all().some((c) => c.name === "meta"));

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
process.exit(FAIL.length ? 1 : 0);
