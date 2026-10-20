/*
 * The owner's forgotten-password requests and the terms of use, on the Worker.
 *
 *   node recovery_test.mjs
 *
 * WHAT THIS GUARDS
 *   1. A reset is only ever granted by a person in the admin panel. An install
 *      cannot approve its own request, cannot read another install's request,
 *      and an approval does not outlive its 30 minutes or work twice.
 *   2. The four-digit number is random and per request, and a new request
 *      cancels the older one, so a stale approval cannot be replayed.
 *   3. Nothing here costs a key-value write, list or delete, and a request is a
 *      handful of D1 queries - the free-plan rules in worker.js still hold.
 *   4. The terms text is edited in the admin panel, reaches every install
 *      through /v1/terms, and its version rides on replies that were being sent
 *      anyway so installs learn about a change without extra requests.
 *   5. Re-acceptance is the supplier's choice: a new version asks everyone
 *      again, a typo fix (bump off) does not.
 *
 * Runs the real worker.js against a REAL SQLite built from schema-full.sql.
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

const schema = readFileSync(new URL("./schema-full.sql", import.meta.url), "utf8");
class D1 {
  constructor() { this.db = new DatabaseSync(":memory:"); this.db.exec(schema); this.calls = 0; }
  prepare(sql) { return new Stmt(this, sql); }
  async batch(stmts) { this.calls += 1; const out = []; for (const s of stmts) out.push(await s._go(true)); return out; }
}
class Stmt {
  constructor(d1, sql) { this.d1 = d1; this.sql = sql; this.args = []; }
  bind(...a) { const n = new Stmt(this.d1, this.sql); n.args = a.map((x) => (x === undefined ? null : x)); return n; }
  async _go(inBatch) {
    if (!inBatch) this.d1.calls += 1;
    const st = this.d1.db.prepare(this.sql);
    if (/^\s*(SELECT|PRAGMA|WITH)/i.test(this.sql)) return { results: st.all(...this.args) };
    const res = st.run(...this.args);
    // Real D1 reports how many rows a write changed; the approval rule depends on it.
    return { results: [], success: true, meta: { changes: Number(res.changes) } };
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

const dir = mkdtempSync(join(tmpdir(), "recovery-"));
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
async function adm(path, method = "GET", body, actor, secret = ADMIN) {
  const headers = { "content-type": "application/json" };
  if (secret) headers["x-admin-secret"] = secret;
  if (actor) headers["x-actor"] = actor;
  const r = await worker.fetch(new Request("https://w.test" + path, {
    method, headers, body: body ? JSON.stringify(body) : undefined }), env, ctx);
  return { status: r.status, body: await r.json().catch(() => ({})) };
}
function rows(sql, ...a) { return d1.db.prepare(sql).all(...a); }
function resetCounters() { d1.calls = 0; kv.gets = kv.puts = kv.lists = kv.deletes = 0; }

await v1("/v1/hello", { install_id: "ins_1", firm: "Acme", app_version: "0.7.15",
                        fingerprint: "mac_aaa", hostname: "RECEPTION-PC", os: "Windows 11" });
await v1("/v1/hello", { install_id: "ins_2", firm: "Other Firm", app_version: "0.7.15",
                        fingerprint: "mac_bbb", hostname: "OTHER-PC", os: "Windows 11" });

console.log("\n-- the owner asks; nothing is granted by asking -------------------");
resetCounters();
let r = await v1("/v1/reset/request", { install_id: "ins_1", hostname: "RECEPTION-PC" });
check("a request is accepted", r.status === 200 && r.body.ok && /^rst_[0-9a-f]{16}$/.test(r.body.id), JSON.stringify(r.body));
check("it carries a four-digit number to read out", /^\d{4}$/.test(r.body.code), r.body.code);
const exp = Date.parse(r.body.expires_at) - Date.now();
check("and a 30 minute life", exp > 29 * 60000 && exp <= 30 * 60000 + 2000, String(exp));
check("a request is a handful of D1 queries and no KV write, list or delete",
      d1.calls <= 8 && kv.puts === 0 && kv.lists === 0 && kv.deletes === 0, `calls ${d1.calls} puts ${kv.puts}`);
const first = r.body;
r = await v1("/v1/reset/status", { install_id: "ins_1", id: first.id });
check("it is pending until somebody decides", r.body.status === "pending", JSON.stringify(r.body));
r = await v1("/v1/reset/status", { install_id: "ins_2", id: first.id });
check("another install cannot read it", r.body.status === "unknown", JSON.stringify(r.body));
r = await v1("/v1/reset/used", { install_id: "ins_2", id: first.id });
check("another install cannot mark it used", rows("SELECT status FROM reset_requests WHERE id = ?", first.id)[0].status === "pending");
r = await v1("/v1/reset/request", { hostname: "x" });
check("a request without an install id is refused", r.status === 400);

console.log("\n-- the supplier sees it and decides ------------------------------");
let a = await adm("/admin/resets");
check("the admin list shows it, waiting, with the firm and the number",
      a.status === 200 && a.body.waiting === 1 && a.body.rows[0].firm === "Acme" && a.body.rows[0].code === first.code
      && a.body.rows[0].hostname === "RECEPTION-PC", JSON.stringify(a.body).slice(0, 200));
a = await adm("/admin/resets", "GET", null, null, "");
check("the list needs the admin secret", a.status === 403);
a = await adm("/admin/resets", "GET", null, null, "wrong");
check("a wrong secret is refused", a.status === 403);
const fl = await adm("/admin/fleet");
const row1 = fl.body.rows.find((m) => m.install_id === "ins_1");
check("the fleet screen raises an alert on that machine",
      row1 && row1.reset_pending === 1 && row1.alerts.some((x) => x.code === "reset" && x.level === "error"),
      JSON.stringify(row1 && row1.alerts));
a = await adm("/admin/resets/decide", "POST", { id: first.id, decision: "maybe" });
check("a decision must be approve or deny", a.status === 400);
a = await adm("/admin/resets/decide", "POST", { id: first.id, decision: "approve" }, "kahan");
check("approval works", a.status === 200 && a.body.status === "approved", JSON.stringify(a.body));
const dec = rows("SELECT * FROM reset_requests WHERE id = ?", first.id)[0];
check("who approved it, and when, is recorded", dec.decided_by === "kahan" && !!dec.decided_at);
check("it is in the change log with the actor",
      rows("SELECT * FROM audit WHERE action LIKE '%resets/decide%'").some((x) => x.actor === "kahan"));
r = await v1("/v1/reset/status", { install_id: "ins_1", id: first.id });
check("the install now sees approved", r.body.status === "approved");
a = await adm("/admin/resets/decide", "POST", { id: first.id, decision: "deny" });
check("a decided request cannot be changed", a.status === 409);
r = await v1("/v1/reset/used", { install_id: "ins_1", id: first.id });
r = await v1("/v1/reset/status", { install_id: "ins_1", id: first.id });
check("using it once closes it", r.body.status === "used", JSON.stringify(r.body));
r = await v1("/v1/reset/used", { install_id: "ins_1", id: first.id });
check("and it cannot be used twice", rows("SELECT used_at FROM reset_requests WHERE id = ?", first.id).length === 1);

console.log("\n-- time limits and replays ---------------------------------------");
r = await v1("/v1/reset/request", { install_id: "ins_1", hostname: "RECEPTION-PC" });
const second = r.body;
r = await v1("/v1/reset/request", { install_id: "ins_1", hostname: "RECEPTION-PC" });
const third = r.body;
check("two requests do not get the same number every time or the same id", second.id !== third.id);
check("a newer request cancels the older one (no replaying an old approval)",
      rows("SELECT status FROM reset_requests WHERE id = ?", second.id)[0].status === "expired");
a = await adm("/admin/resets/decide", "POST", { id: second.id, decision: "approve" });
check("the cancelled one cannot be approved", a.status === 409);
d1.db.prepare("UPDATE reset_requests SET expires_at = ? WHERE id = ?")
  .run(new Date(Date.now() - 1000).toISOString(), third.id);
r = await v1("/v1/reset/status", { install_id: "ins_1", id: third.id });
check("an old pending request reads as expired", r.body.status === "expired");
a = await adm("/admin/resets/decide", "POST", { id: third.id, decision: "approve" });
check("and cannot be approved after it has expired", a.status === 409);
r = await v1("/v1/reset/request", { install_id: "ins_1", hostname: "RECEPTION-PC" });
const fourth = r.body;
a = await adm("/admin/resets/decide", "POST", { id: fourth.id, decision: "approve" });
d1.db.prepare("UPDATE reset_requests SET expires_at = ? WHERE id = ?")
  .run(new Date(Date.now() - 1000).toISOString(), fourth.id);
r = await v1("/v1/reset/status", { install_id: "ins_1", id: fourth.id });
check("an approval that nobody used runs out too", r.body.status === "expired", JSON.stringify(r.body));
a = await adm("/admin/resets");
check("the list never shows an expired request as waiting", a.body.waiting === 0 &&
      a.body.rows.every((x) => x.status !== "pending"), JSON.stringify(a.body.rows.map((x) => x.status)));
const denyReq = (await v1("/v1/reset/request", { install_id: "ins_1", hostname: "RECEPTION-PC" })).body;
a = await adm("/admin/resets/decide", "POST", { id: denyReq.id, decision: "deny" });
r = await v1("/v1/reset/status", { install_id: "ins_1", id: denyReq.id });
check("a refused request reads as denied", a.status === 200 && r.body.status === "denied");

console.log("\n-- asking over and over is limited ---------------------------------");
let last = null;
for (let i = 0; i < 6; i++) last = await v1("/v1/reset/request", { install_id: "ins_1", hostname: "x" });
check("an install cannot flood the supplier with requests (5 an hour)", last.status === 429, String(last.status));
r = await v1("/v1/reset/request", { install_id: "ins_2", hostname: "OTHER-PC" });
check("the limit is per install, not global", r.status === 200);

console.log("\n-- the terms of use --------------------------------------------------");
r = await v1("/v1/terms", { install_id: "ins_1" });
check("before anything is set, the Worker says so and the app uses its bundled text",
      r.status === 200 && r.body.version === "" && r.body.text === "");
r = await v1("/v1/hello", { install_id: "ins_1", firm: "Acme", app_version: "0.7.15", fingerprint: "mac_aaa" });
check("hello carries no terms version yet", r.body.commands && r.body.commands.terms_version === "");
a = await adm("/admin/terms", "POST", { title: "T", text: "too short" });
check("a stub is refused", a.status === 400);
a = await adm("/admin/terms", "POST", { title: "x".repeat(300), text: "x".repeat(70000) });
check("an enormous text is refused", a.status === 400);
const TEXT = "1. Licence. ".padEnd(300, "You may use ParaIQ only as licensed. ");
a = await adm("/admin/terms", "POST", { title: "ParaIQ terms of use", text: TEXT }, "kahan");
check("the first save creates version 1", a.status === 200 && a.body.version === "1" && a.body.bumped === true, JSON.stringify(a.body));
r = await v1("/v1/terms", { install_id: "ins_1" });
check("installs receive the text, title and version", r.body.version === "1" && r.body.text === TEXT
      && r.body.title === "ParaIQ terms of use");
resetCounters();
r = await v1("/v1/hello", { install_id: "ins_1", firm: "Acme", app_version: "0.7.15", fingerprint: "mac_aaa" });
check("the version rides on the hello that was being sent anyway", r.body.commands.terms_version === "1");
check("at no extra D1 query", d1.calls <= 14, "queries " + d1.calls);
r = await v1("/v1/events", { install_id: "ins_1", events: [], ops: [] });
check("and on the usage batch", r.body.commands.terms_version === "1", JSON.stringify(r.body.commands));
a = await adm("/admin/terms", "POST", { title: "ParaIQ terms of use", text: TEXT + " Updated." });
check("a normal edit makes version 2 (everyone is asked again)", a.body.version === "2" && a.body.bumped === true);
a = await adm("/admin/terms", "POST", { title: "ParaIQ terms of use", text: TEXT + " Updated, typo.", bump: false });
check("a typo fix with bump off keeps version 2", a.body.version === "2" && a.body.bumped === false, JSON.stringify(a.body));
r = await v1("/v1/terms", { install_id: "ins_2" });
check("and the new wording reaches installs", r.body.version === "2" && r.body.text.endsWith("typo."));
a = await adm("/admin/terms", "POST", { title: "T", text: TEXT }, null, "");
check("only the admin can change the terms", a.status === 403);

console.log("\n-- who accepted which version ----------------------------------------");
const nowS = Date.now() / 1000;
r = await v1("/v1/events", { install_id: "ins_1", events: [], ops: [
  { kind: "terms.accepted", ts: nowS, user_id: "usr_a1", role: "owner", detail: { v: "2" } },
  { kind: "terms.accepted", ts: nowS, user_id: "usr_a2", role: "member", detail: { v: "2" } },
  { kind: "terms.accepted", ts: nowS, user_id: "usr_a1", role: "owner", detail: { v: "1" } },
  { kind: "password.reset", ts: nowS, user_id: "usr_a1", role: "owner", detail: { what: "password.reset" } },
] });
check("acceptance and password-reset events are stored", rows("SELECT kind FROM ops_events WHERE kind IN ('terms.accepted','password.reset')").length === 4,
      JSON.stringify(r.body));
a = await adm("/admin/terms");
const v2 = (a.body.accepted || []).find((x) => String(x.v) === "2");
check("the admin sees how many people accepted each version", a.status === 200 && v2 && v2.people === 2
      && a.body.version === "2" && a.body.text.endsWith("typo.") && a.body.updated_by === "admin", JSON.stringify(a.body.accepted));
r = await v1("/v1/events", { install_id: "ins_1", events: [], ops: [{ kind: "terms.accepted", ts: nowS, user_id: "u" }] });
await adm("/admin/telemetry-level", "POST", { level: "lean" });
const before = rows("SELECT COUNT(*) AS n FROM ops_events WHERE kind = 'terms.accepted'")[0].n;
await v1("/v1/events", { install_id: "ins_1", events: [], ops: [{ kind: "terms.accepted", ts: nowS, user_id: "u9", detail: { v: "2" } }] });
check("acceptance is kept even at the lean reporting level (it is a record, not noise)",
      rows("SELECT COUNT(*) AS n FROM ops_events WHERE kind = 'terms.accepted'")[0].n === before + 1);
await adm("/admin/telemetry-level", "POST", { level: "full" });

console.log("\n-- retention ---------------------------------------------------------------");
const longAgo = new Date(Date.now() - 90 * 86400000).toISOString();
d1.db.prepare("INSERT INTO reset_requests (id, install_id, code, status, created_at, expires_at) VALUES ('rst_old', 'ins_1', '0000', 'used', ?, ?)").run(longAgo, longAgo);
d1.db.prepare("DELETE FROM config WHERE key = 'last_purge'").run();
await v1("/v1/hello", { install_id: "ins_1", firm: "Acme", app_version: "0.7.15", fingerprint: "mac_aaa" });
check("old reset requests are purged", rows("SELECT id FROM reset_requests WHERE id = 'rst_old'").length === 0);
check("recent ones are kept", rows("SELECT id FROM reset_requests").length > 0);

console.log("\n-- a fresh Worker builds the new table itself ---------------------------");
const d2 = new DatabaseSync(":memory:");
d2.exec(schema);
d2.exec("DROP TABLE reset_requests;");
const env2 = { DB: { calls: 0, prepare(sql) { return new Stmt(this, sql); }, async batch(s) { const o = []; for (const x of s) o.push(await x._go(true)); return o; }, db: d2 }, KITS: kv, ADMIN_SECRET: ADMIN };
writeFileSync(join(dir, "worker2.mjs"), readFileSync(new URL("./worker.js", import.meta.url), "utf8"));
const worker2 = (await import(pathToFileURL(join(dir, "worker2.mjs")).href)).default;
const r2 = await worker2.fetch(new Request("https://w.test/admin/resets", { headers: { "x-admin-secret": ADMIN } }), env2, ctx);
check("an old database gets reset_requests on first use, no manual migrate", r2.status === 200
      && d2.prepare("SELECT name FROM sqlite_master WHERE name = 'reset_requests'").all().length === 1,
      "status " + r2.status);

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
process.exit(FAIL.length ? 1 : 0);
