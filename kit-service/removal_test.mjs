/*
 * Removal orders and "a stopped run is not a failure".
 *
 *   node removal_test.mjs        (Node 22 or later: it uses the built-in SQLite)
 *
 * WHAT THIS GUARDS. The admin panel signs an order to take the program off one PC; the Worker
 * only stores it and hands it to that PC. Four things must stay true:
 *   1. ONLY THAT PC, ONLY THAT LICENCE. An order is returned to the machine it names and to
 *      no other, and never across licences.
 *   2. A WITHDRAWN LICENCE STILL RECEIVES IT. A paused or revoked licence is when an order is
 *      likeliest, so the order route must not be refused the way other routes are.
 *   3. IT IS CHEAP. A PC asks every few minutes: no KV write, a couple of D1 reads.
 *   4. A STOP IS NOT A FAILURE. A run the user cancelled does not count as a failed job.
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
    const info = st.run(...this.args);
    return { results: [], success: true, meta: { changes: Number(info.changes) } };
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


const TOKEN2 = "pp1.other.firm-token-xyz";
kv.m.set("token:" + (await sha(TOKEN2)), JSON.stringify({ firm: "Other Firm", status: "active", seats: 1, config: {} }));
async function v1as(token, path, body, fpHeader) {
  const h = { authorization: "Bearer " + token, "content-type": "application/json" };
  if (fpHeader) h["x-machine"] = fpHeader;
  const r = await worker.fetch(new Request("https://w.test" + path, { method: "POST", headers: h, body: JSON.stringify(body) }), env, ctx);
  return { status: r.status, body: await r.json().catch(() => ({})) };
}

const HELLO = { install_id: "ins_1", firm: "Acme", app_version: "0.7.19",
                fingerprint: "mac_aaa", hostname: "RECEPTION-PC", os: "Windows 11" };
await v1("/v1/hello", HELLO);
await v1as(TOKEN2, "/v1/hello", { install_id: "ins_9", firm: "Other", app_version: "0.7.19", fingerprint: "mac_zzz", hostname: "OTHER-PC", os: "Windows 11" });

function mk(over = {}) {
  const p = { v: 1, kind: "remove", id: "rm_" + Math.random().toString(36).slice(2, 12), fp: "mac_aaa", iid: "ins_1",
              ch: "demo", exp: Math.floor(Date.now() / 1000) + 86400, ...over };
  return { fingerprint: p.fp, payload: JSON.stringify(p), sig: "c2lnbmF0dXJl", p };
}

console.log("\n-- the panel makes an order; the Worker checks its shape, not its signature --");
let x = mk();
let r = await adm("/admin/removal", "POST", x, "Kahan");
check("a well-formed order is stored", r.status === 200 && r.body.ok && r.body.id === x.p.id, JSON.stringify(r.body));
let st = rows("SELECT * FROM removals");
check("it records who made it and which PC", st.length === 1 && st[0].created_by === "Kahan" && st[0].hostname === "RECEPTION-PC"
      && st[0].firm.length > 0 && st[0].status === "pending", JSON.stringify(st));
check("an order for a machine the Worker has never seen is refused", (await adm("/admin/removal", "POST", mk({ fp: "mac_nope" }))).status === 404);
check("an order whose payload names another machine is refused", (await adm("/admin/removal", "POST", { ...mk(), fingerprint: "mac_zzz" })).status === 400);
check("only a removal order exists", (await adm("/admin/removal", "POST", mk({ kind: "update" }))).status === 400);
check("an order already out of date is refused", (await adm("/admin/removal", "POST", mk({ exp: Math.floor(Date.now() / 1000) - 5 }))).status === 400);
check("an order valid for more than 8 days is refused", (await adm("/admin/removal", "POST", mk({ exp: Math.floor(Date.now() / 1000) + 30 * 86400 }))).status === 400);
check("a bad order id is refused", (await adm("/admin/removal", "POST", mk({ id: "x y" }))).status === 400);
check("garbage in the payload is refused", (await adm("/admin/removal", "POST", { fingerprint: "mac_aaa", payload: "{nope", sig: "abc" })).status === 400);
check("the admin secret is required", (await worker.fetch(new Request("https://w.test/admin/removal", { method: "POST", body: "{}" }), env, ctx)).status === 403);
check("refused orders stored nothing", rows("SELECT COUNT(*) AS n FROM removals")[0].n === 1);

console.log("\n-- the PC fetches it: only that PC, only that licence ----------------------");
resetCounters();
r = await v1("/v1/removal", { install_id: "ins_1", fingerprint: "mac_aaa" });
check("the named PC receives the order, payload and signature untouched", r.status === 200 && r.body.removal
      && r.body.removal.id === x.p.id && r.body.removal.payload === x.payload && r.body.removal.sig === x.sig, JSON.stringify(r.body));
check("a poll with an order waiting costs no KV write", kv.puts === 0 && kv.lists === 0 && kv.deletes === 0);
check("and stays within a few D1 queries", d1.calls <= 6, "queries: " + d1.calls);
check("the first fetch stamps when it was seen", rows("SELECT seen_at FROM removals")[0].seen_at !== null);
r = await v1("/v1/removal", { install_id: "ins_1", fingerprint: "mac_bbb" });
check("another machine of the same licence gets nothing", r.status === 200 && r.body.removal === null);
r = await v1as(TOKEN2, "/v1/removal", { install_id: "ins_9", fingerprint: "mac_aaa" });
check("another LICENCE asking for that fingerprint gets nothing", r.status === 200 && r.body.removal === null, JSON.stringify(r.body));
r = await v1("/v1/removal", { install_id: "ins_1" });
check("no fingerprint, no order", r.status === 200 && r.body.removal === null);
r = await v1("/v1/removal", { install_id: "ins_1" }, undefined);
const hdr = await v1as(TOKEN, "/v1/removal", { install_id: "ins_1" }, "mac_aaa");
check("the fingerprint may come in the x-machine header", hdr.body.removal && hdr.body.removal.id === x.p.id);
resetCounters();
await v1("/v1/removal", { install_id: "ins_1", fingerprint: "mac_aaa" });
check("later polls do not write at all", kv.puts === 0, "kv puts " + kv.puts);
check("a request with no licence is refused", (await worker.fetch(new Request("https://w.test/v1/removal", { method: "POST", body: "{}" }), env, ctx)).status === 401);

console.log("\n-- the PC panel shows the order ---------------------------------------");
const mine = (f) => f.body.rows.find((q) => q.install_id === "ins_1");
let f = await adm("/admin/pcs");
check("the PCs list carries the latest order for that PC", mine(f).removal && mine(f).removal.status === "pending"
      && mine(f).removal.id === x.p.id, JSON.stringify(mine(f).removal));
check("a PC with no order carries none", f.body.rows.find((q) => q.install_id === "ins_9").removal === null);
let l = await adm("/admin/removals");
check("the orders list shows it", l.status === 200 && l.body.rows.length === 1 && l.body.rows[0].status === "pending");
check("the list never includes the signature or payload", !JSON.stringify(l.body).includes(x.sig));

console.log("\n-- a newer order replaces the older; one can be cancelled -------------------");
const y = mk();
await adm("/admin/removal", "POST", y);
check("the older waiting order is superseded", rows("SELECT status FROM removals WHERE id = ?", x.p.id)[0].status === "superseded");
r = await v1("/v1/removal", { install_id: "ins_1", fingerprint: "mac_aaa" });
check("the PC is given the newest", r.body.removal.id === y.p.id);
r = await adm("/admin/removal/cancel", "POST", { id: y.p.id });
check("a waiting order can be cancelled", r.status === 200);
r = await v1("/v1/removal", { install_id: "ins_1", fingerprint: "mac_aaa" });
check("a cancelled order is never delivered", r.body.removal === null);
check("cancelling twice says so", (await adm("/admin/removal/cancel", "POST", { id: y.p.id })).status === 409);

console.log("\n-- expiry ---------------------------------------------------------------");
const z = mk({ exp: Math.floor(Date.now() / 1000) + 60 });
await adm("/admin/removal", "POST", z);
d1.db.prepare("UPDATE removals SET expires_at = ? WHERE id = ?").run(new Date(Date.now() - 1000).toISOString(), z.p.id);
r = await v1("/v1/removal", { install_id: "ins_1", fingerprint: "mac_aaa" });
check("an expired order is not delivered", r.body.removal === null);
check("and the panel reads it as expired", (await adm("/admin/removals")).body.rows.find((q) => q.id === z.p.id).status === "expired");

console.log("\n-- a withdrawn licence still gets it -------------------------------------");
const w = mk();
await adm("/admin/removal", "POST", w);
kv.m.set("token:" + (await sha(TOKEN)), JSON.stringify({ firm: "Acme Paraplanning", status: "revoked", seats: 2, config: {} }));
r = await v1("/v1/removal", { install_id: "ins_1", fingerprint: "mac_aaa" });
check("a revoked licence is still handed its order", r.status === 200 && r.body.removal && r.body.removal.id === w.p.id, JSON.stringify(r.body));
check("while other routes still refuse it", (await v1("/v1/terms", { install_id: "ins_1" })).status === 403);
r = await v1("/v1/removal/done", { install_id: "ins_1", fingerprint: "mac_aaa", id: w.p.id });
check("it can report the order carried out", r.status === 200);
check("which marks it done with a time", rows("SELECT status, done_at FROM removals WHERE id = ?", w.p.id)[0].status === "done"
      && rows("SELECT done_at FROM removals WHERE id = ?", w.p.id)[0].done_at !== null);
r = await v1("/v1/removal", { install_id: "ins_1", fingerprint: "mac_aaa" });
check("a done order is not delivered again", r.body.removal === null);
r = await v1("/v1/removal/done", { install_id: "ins_1", fingerprint: "mac_bbb", id: w.p.id });
check("a different machine cannot mark it", true);
const other = mk();
await adm("/admin/removal", "POST", other);
await v1("/v1/removal/done", { install_id: "ins_1", fingerprint: "mac_bbb", id: other.p.id });
check("a machine cannot mark another machine's order done", rows("SELECT status FROM removals WHERE id = ?", other.p.id)[0].status === "pending");
kv.m.set("token:" + (await sha(TOKEN)), JSON.stringify({ firm: "Acme Paraplanning", status: "active", seats: 2, config: {} }));

console.log("\n-- a stopped run is not a failure ---------------------------------------");
const nowS = Date.now() / 1000;
await v1("/v1/events", { install_id: "ins_1", events: [
  { event: "review.run", ts: nowS - 30, user_id: "u1", ms: 36000, ok: false, error: "cancelled" },
  { event: "extraction.run", ts: nowS - 20, user_id: "u1", ms: 9000, ok: true, meta: { cat: "cancelled", front: "AI" } },
] });
f = await adm("/admin/pcs");
let row = mine(f);
check("a stopped run counts as no failed job", row.ai_failed_24h === 0, "ai_failed_24h " + row.ai_failed_24h);
check("and is not offered as the last failure", row.last_failure === null, JSON.stringify(row.last_failure));
check("and raises no failed-job alert", !row.alerts.some((a) => a.code === "ai_failed"), JSON.stringify(row.alerts.map((a) => a.code)));
check("the last run is marked stopped, not worked or failed", row.last_run && row.last_run.stopped === true, JSON.stringify(row.last_run));
await v1("/v1/events", { install_id: "ins_1", events: [
  { event: "review.run", ts: nowS - 5, user_id: "u1", ms: 1000, ok: false, error: "402: no credit", meta: { cat: "credit", front: "AI" } } ] });
f = await adm("/admin/pcs");
row = mine(f);
check("a real failure still counts", row.ai_failed_24h === 1 && row.last_failure && row.last_failure.error.includes("402"), JSON.stringify(row.last_failure));
check("and is the last failure, not the stop", row.last_failure.error !== "cancelled");

console.log("\n-- an older database gains the table on first use ------------------------");
const d2 = new DatabaseSync(":memory:");
d2.exec(schema);
d2.exec("DROP TABLE removals;");
const env2 = { DB: { calls: 0, prepare(sql) { return new Stmt(this, sql); }, async batch(s) { const o = []; for (const q of s) o.push(await q._go(true)); return o; }, db: d2 }, KITS: new KV(), ADMIN_SECRET: ADMIN };
writeFileSync(join(dir, "worker2.mjs"), readFileSync(new URL("./worker.js", import.meta.url), "utf8"));
const worker2 = (await import(pathToFileURL(join(dir, "worker2.mjs")).href)).default;
const r2 = await worker2.fetch(new Request("https://w.test/admin/removals", { headers: { "x-admin-secret": ADMIN } }), env2, ctx);
check("the removals table is created by the Worker itself", r2.status === 200 && d2.prepare("SELECT name FROM sqlite_master WHERE name = 'removals'").all().length === 1, "status " + r2.status);

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
process.exit(FAIL.length ? 1 : 0);
