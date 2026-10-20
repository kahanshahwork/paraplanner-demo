/*
 * The Worker's half of signed updates, repairs and removals.
 *
 *   node update_test.mjs
 *
 * WHAT THIS GUARDS
 *   1. The Worker RELAYS and never decides: an order or release is stored as it
 *      was signed, and handed only to the install it names (or to every install
 *      for an update). A removal can never be addressed to all.
 *   2. A package is served only while an open order for that install names that
 *      version, so a stolen licence key cannot be used to pull our packages.
 *   3. A paused or withdrawn licence still receives a REMOVAL order - and nothing
 *      else. (Taking a copyrighted program off a PC the supplier has cut off is
 *      the point of the feature.) A licence that does not exist gets nothing.
 *   4. Reports hide an order from the install that finished it, and only that one.
 *   5. One install can be put into fuller reporting for a limited time; others
 *      are untouched and it lapses by itself.
 *   6. A check costs a few D1 queries and no KV write; only an upload writes KV.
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


const TOKEN = "pp1.test.token-abcdef", TOKEN2 = "pp1.paused.token-zzzzzz", TOKEN3 = "pp1.nobody.token-nnnnnn";
const ADMIN = "admin-secret";
async function sha(s) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
}
async function shaBytes(buf) {
  const b = await crypto.subtle.digest("SHA-256", buf);
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
}
const d1 = new D1(), kv = new KV();
const env = { DB: d1, KITS: kv, ADMIN_SECRET: ADMIN, CHANNEL: "demo" };
kv.m.set("token:" + (await sha(TOKEN)), JSON.stringify({ firm: "Acme Paraplanning", status: "active", seats: 2, config: {} }));
kv.m.set("token:" + (await sha(TOKEN2)), JSON.stringify({ firm: "Cut Off Ltd", status: "revoked", seats: 1, config: {} }));
const ctx = { waitUntil() {} };

async function v1(path, body, token = TOKEN) {
  const r = await worker.fetch(new Request("https://w.test" + path, {
    method: "POST", headers: { authorization: "Bearer " + token, "content-type": "application/json" },
    body: JSON.stringify(body) }), env, ctx);
  const ct = r.headers.get("content-type") || "";
  if (ct.includes("zip")) return { status: r.status, bytes: new Uint8Array(await r.arrayBuffer()), headers: r.headers };
  return { status: r.status, body: await r.json().catch(() => ({})) };
}
async function adm(path, method = "GET", body, actor, secret = ADMIN, raw) {
  const headers = {};
  if (!raw) headers["content-type"] = "application/json";
  if (secret) headers["x-admin-secret"] = secret;
  if (actor) headers["x-actor"] = actor;
  const r = await worker.fetch(new Request("https://w.test" + path, {
    method, headers, body: raw ? raw : body ? JSON.stringify(body) : undefined }), env, ctx);
  return { status: r.status, body: await r.json().catch(() => ({})) };
}
function rows(sql, ...a) { return d1.db.prepare(sql).all(...a); }
function resetCounters() { d1.calls = 0; kv.gets = kv.puts = kv.lists = kv.deletes = 0; }
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64");
const hex = (n, c = "a") => c.repeat(n);
const NOW = Math.floor(Date.now() / 1000);
let seq = 0;
const nonce = () => (++seq).toString(16).padStart(24, "0");

// two installs of the good licence, one install of a revoked licence
await v1("/v1/hello", { install_id: "ins_1", firm: "Acme", app_version: "0.7.14", fingerprint: "mac_a", hostname: "PC-1", os: "Windows 11" });
await v1("/v1/hello", { install_id: "ins_2", firm: "Acme", app_version: "0.7.14", fingerprint: "mac_b", hostname: "PC-2", os: "Windows 11" });
await v1("/v1/hello", { install_id: "ins_cut", firm: "Cut Off", app_version: "0.7.14", fingerprint: "mac_c", hostname: "PC-3", os: "Windows 11" }, TOKEN2).catch(() => {});
d1.db.prepare("INSERT OR IGNORE INTO installs (install_id, firm, licence_hash, app_version, os, first_seen, last_seen) VALUES ('ins_cut','Cut Off Ltd','x','0.7.14','Windows','a','a')").run();

const ZIP = new Uint8Array(5000).map((_, i) => (i * 7) & 255);
const zipSha = await shaBytes(ZIP);
function release(over = {}) {
  const doc = { format: 1, channel: "demo", version: "0.7.15", build_seq: 2610191200, files: { "backend/app/main.py": hex(64) },
                zip_sha256: zipSha, zip_size: ZIP.length, ...over };
  return { release_json_b64: b64(doc), sig: hex(128, "b") };
}
function order(over = {}) {
  const doc = { v: 1, action: "update", install_id: "ins_1", channel: "demo", version: "0.7.15", issued_at: NOW,
                expires_at: NOW + 86400, not_before: 0, nonce: nonce(), allow_downgrade: false, note: "", ...over };
  return { order_b64: b64(doc), sig: hex(128, "c"), doc };
}

console.log("\n-- uploading a release -------------------------------------------");
let a = await adm("/admin/releases", "POST", release(), null, "");
check("needs the admin secret", a.status === 403);
a = await adm("/admin/releases", "POST", { release_json_b64: "!!", sig: hex(128) });
check("junk is refused", a.status === 400, JSON.stringify(a.body));
a = await adm("/admin/releases", "POST", release({ channel: "live" }));
check("a release for another channel is refused", a.status === 400 && /channel/.test(a.body.error), JSON.stringify(a.body));
a = await adm("/admin/releases", "POST", { ...release(), sig: "short" });
check("a malformed signature is refused", a.status === 400);
a = await adm("/admin/releases", "POST", release({ zip_size: 30 * 1024 * 1024 }));
check("a package too big for the Worker is refused up front", a.status === 400 && /MB/.test(a.body.error), JSON.stringify(a.body));
a = await adm("/admin/release-package?version=0.7.15", "PUT", null, null, ADMIN, ZIP);
check("a package before its description is refused", a.status === 400, JSON.stringify(a.body));
a = await adm("/admin/releases", "POST", release());
check("a good description is accepted", a.status === 200 && a.body.version === "0.7.15", JSON.stringify(a.body));
check("it is not offered until the package arrives", rows("SELECT has_package FROM releases")[0].has_package === 0);
a = await adm("/admin/release-package?version=0.7.15", "PUT", null, null, ADMIN, ZIP.slice(0, 100));
check("a package of the wrong size is refused", a.status === 400 && /bytes/.test(a.body.error), JSON.stringify(a.body));
const flipped = ZIP.slice(); flipped[10] ^= 1;
a = await adm("/admin/release-package?version=0.7.15", "PUT", null, null, ADMIN, flipped);
check("a package with one changed byte is refused", a.status === 400 && /sha-256/.test(a.body.error), JSON.stringify(a.body));
check("nothing reached KV from the refusals", kv.puts === 0);
a = await adm("/admin/release-package?version=0.7.15", "PUT", null, "kahan", ADMIN, ZIP);
check("the right package is accepted", a.status === 200 && a.body.bytes === ZIP.length, JSON.stringify(a.body));
check("and is held in KV as bytes", kv.puts === 1 && kv.m.get("relzip:demo:0.7.15").byteLength === ZIP.length);
check("and now offered", rows("SELECT has_package FROM releases")[0].has_package === 1);
check("the upload is in the change log (PUT is not audited by the wrapper)",
      rows("SELECT * FROM audit WHERE action LIKE 'PUT release-package%'").length === 1 &&
      rows("SELECT actor FROM audit WHERE action LIKE 'PUT release-package%'")[0].actor === "kahan");
a = await adm("/admin/releases");
check("the list shows it with its size", a.body.rows.length === 1 && a.body.rows[0].zip_size === ZIP.length && a.body.rows[0].has_package === 1);

console.log("\n-- sending orders --------------------------------------------------");
let o = order();
a = await adm("/admin/orders", "POST", { order_b64: o.order_b64, sig: o.sig }, null, "");
check("needs the admin secret", a.status === 403);
a = await adm("/admin/orders", "POST", { order_b64: "###", sig: o.sig });
check("junk is refused", a.status === 400);
a = await adm("/admin/orders", "POST", { ...order({ channel: "live" }), });
check("an order for another channel is refused", a.status === 400 && /channel/.test(a.body.error), JSON.stringify(a.body));
let bad = order({ expires_at: NOW - 5 });
a = await adm("/admin/orders", "POST", { order_b64: bad.order_b64, sig: bad.sig });
check("an expired order is refused", a.status === 400 && /expired/.test(a.body.error));
bad = order({ expires_at: NOW + 40 * 86400 });
a = await adm("/admin/orders", "POST", { order_b64: bad.order_b64, sig: bad.sig });
check("an over-long order is refused", a.status === 400 && /too long/.test(a.body.error));
bad = order({ action: "remove", install_id: "*", version: "" });
a = await adm("/admin/orders", "POST", { order_b64: bad.order_b64, sig: bad.sig });
check("a removal for every PC is refused here too", a.status === 400, JSON.stringify(a.body));
bad = order({ action: "remove", install_id: "ins_nobody", version: "" });
a = await adm("/admin/orders", "POST", { order_b64: bad.order_b64, sig: bad.sig });
check("a removal for an install we have never heard of is refused", a.status === 400 && /known/.test(a.body.error), JSON.stringify(a.body));
bad = order({ version: "0.9.9" });
a = await adm("/admin/orders", "POST", { order_b64: bad.order_b64, sig: bad.sig });
check("an update to a release that was never uploaded is refused", a.status === 400 && /uploaded/.test(a.body.error), JSON.stringify(a.body));
a = await adm("/admin/orders", "POST", { order_b64: o.order_b64, sig: o.sig }, "kahan");
check("a good order is accepted", a.status === 200 && a.body.nonce === o.doc.nonce, JSON.stringify(a.body));
a = await adm("/admin/orders", "POST", { order_b64: o.order_b64, sig: o.sig });
check("the same order twice is refused", a.status === 409);
check("sending an order is in the change log", rows("SELECT * FROM audit WHERE action = 'POST orders'").length >= 1);
const oAll = order({ install_id: "*" });
await adm("/admin/orders", "POST", { order_b64: oAll.order_b64, sig: oAll.sig });

console.log("\n-- the client's check ----------------------------------------------");
resetCounters();
let c = await v1("/v1/update/check", { install_id: "ins_1", version: "0.7.14", build_seq: 2610100000, channel: "demo",
                                      updater_version: "1", app_running: true, idle: true, last_outcome: "" });
check("an install is handed its order and the all-PCs order", c.status === 200 && c.body.ok && c.body.orders.length === 2, JSON.stringify(c.body).slice(0, 200));
check("with the signed release description for the version", c.body.releases["0.7.15"] && c.body.releases["0.7.15"].sig === hex(128, "b")
      && JSON.parse(c.body.releases["0.7.15"].release_json).zip_sha256 === zipSha);
check("a check costs a few D1 queries and no KV access at all", d1.calls <= 6 && kv.gets === 1 && kv.puts === 0, `calls ${d1.calls} gets ${kv.gets} puts ${kv.puts}`);
c = await v1("/v1/update/check", { install_id: "ins_2", version: "0.7.14", build_seq: 1, channel: "demo", app_running: false, idle: null });
check("another install gets only the all-PCs order", c.body.orders.length === 1 && Buffer.from(c.body.orders[0].order_b64, "base64").toString().includes('"install_id":"*"'));
check("what it reported about itself is kept",
      rows("SELECT * FROM update_status WHERE install_id='ins_2'")[0].app_running === 0 && rows("SELECT * FROM update_status WHERE install_id='ins_1'")[0].version === "0.7.14");
c = await v1("/v1/update/check", { channel: "demo" });
check("no install id is refused", c.status === 400);
c = await v1("/v1/update/check", { install_id: "ins_1" }, TOKEN3);
check("a licence that does not exist gets nothing", c.status === 403 && !c.body.orders);

console.log("\n-- the package -------------------------------------------------------")
let p = await v1("/v1/update/package", { install_id: "ins_1", version: "0.7.15" });
check("served while an order is open", p.status === 200 && p.bytes.length === ZIP.length && p.bytes[100] === ZIP[100]);
p = await v1("/v1/update/package", { install_id: "ins_1", version: "0.7.9" });
check("not for a version no order names", p.status === 403);
p = await v1("/v1/update/package", { install_id: "ins_1", version: "latest" });
check("a malformed version is refused", p.status === 400);
p = await v1("/v1/update/package", { install_id: "ins_1", version: "0.7.15" }, TOKEN2);
check("a withdrawn licence is never sent a package", p.status === 403);

console.log("\n-- reports and cancelling -------------------------------------------")
c = await v1("/v1/update/report", { install_id: "ins_1", nonce: o.doc.nonce, outcome: "deferred", detail: "busy", from_version: "0.7.14", to_version: "0.7.15", at: NOW });
check("a progress report is stored", c.status === 200 && rows("SELECT count(*) n FROM update_reports")[0].n === 1);
c = await v1("/v1/update/check", { install_id: "ins_1", version: "0.7.14", build_seq: 1, channel: "demo" });
check("…and does not hide the order (deferred is not the end)", c.body.orders.length === 2);
c = await v1("/v1/update/report", { install_id: "ins_1", nonce: o.doc.nonce, outcome: "ok", detail: "x".repeat(2000), from_version: "0.7.14", to_version: "0.7.15", at: NOW });
check("a finishing report is stored, its detail trimmed", c.status === 200 && rows("SELECT detail FROM update_reports WHERE outcome='ok'")[0].detail.length === 300);
c = await v1("/v1/update/check", { install_id: "ins_1", version: "0.7.15", build_seq: 2610191200, channel: "demo" });
check("it is no longer offered to that install", c.body.orders.length === 1);
c = await v1("/v1/update/check", { install_id: "ins_2", version: "0.7.14", build_seq: 1, channel: "demo" });
check("and still offered to the all-PCs order's other install", c.body.orders.length === 1);
c = await v1("/v1/update/report", { install_id: "ins_1", nonce: o.doc.nonce, outcome: "exploded" });
check("an unknown outcome is refused", c.status === 400);
c = await v1("/v1/update/report", { install_id: "ins_1", nonce: "ZZ", outcome: "ok" });
check("a malformed nonce is refused", c.status === 400);
console.log("\n-- a PC that has just updated shows its NEW version at once ------");
// The panel's list used to show the version a PC reported when it last CHECKED IN, which is
// hours before it updates, so a successful update sat beside the old version number.
const NONCE_R = "00112233445566778899aabbccddeeff";
const rowOf = (id) => d1.db.prepare("SELECT version, build_seq, last_outcome FROM update_status WHERE install_id = ?").get(id);
await v1("/v1/update/check", { install_id: "ins_rpt", version: "0.7.14", build_seq: 1, channel: "demo" });
check("a PC that checked in shows the version it reported", rowOf("ins_rpt")?.version === "0.7.14" && rowOf("ins_rpt")?.build_seq === 1, JSON.stringify(rowOf("ins_rpt")));
await v1("/v1/update/report", { install_id: "ins_rpt", nonce: NONCE_R, outcome: "deferred", from_version: "0.7.14", to_version: "0.7.15", at: NOW });
check("a deferred report changes nothing", rowOf("ins_rpt").version === "0.7.14");
await v1("/v1/update/report", { install_id: "ins_rpt", nonce: NONCE_R, outcome: "rolled_back", from_version: "0.7.14", to_version: "0.7.15", at: NOW });
check("a rolled-back update does not claim the new version", rowOf("ins_rpt").version === "0.7.14");
await v1("/v1/update/report", { install_id: "ins_rpt", nonce: NONCE_R, outcome: "ok", from_version: "0.7.14", to_version: "latest", at: NOW });
check("a version that is not a version number is ignored", rowOf("ins_rpt").version === "0.7.14");
await v1("/v1/update/report", { install_id: "ins_rpt", nonce: NONCE_R, outcome: "ok", from_version: "0.7.14", to_version: "0.7.15", at: NOW });
check("a successful update shows the new version straight away", rowOf("ins_rpt").version === "0.7.15" && rowOf("ins_rpt").last_outcome === "ok", JSON.stringify(rowOf("ins_rpt")));
check("…and that release's build, so it is no longer shown as behind", rowOf("ins_rpt").build_seq === 2610191200, JSON.stringify(rowOf("ins_rpt")));
await v1("/v1/update/report", { install_id: "ins_ghost", nonce: NONCE_R, outcome: "ok", from_version: "0.7.14", to_version: "0.7.15", at: NOW });
check("a report from a PC that never checked in does not invent a row", rowOf("ins_ghost") === undefined);
await v1("/v1/update/report", { install_id: "ins_rpt", nonce: NONCE_R, outcome: "ok_not_started", from_version: "0.7.15", to_version: "0.7.15", at: NOW });
check("an update that could not restart the app still counts as the new version", rowOf("ins_rpt").version === "0.7.15" && rowOf("ins_rpt").last_outcome === "ok_not_started");

a = await adm("/admin/orders/cancel", "POST", { nonce: oAll.doc.nonce });
check("an order can be cancelled", a.status === 200 && a.body.cancelled === true);
c = await v1("/v1/update/check", { install_id: "ins_2", version: "0.7.14", build_seq: 1, channel: "demo" });
check("a cancelled order is no longer offered", c.body.orders.length === 0);
p = await v1("/v1/update/package", { install_id: "ins_2", version: "0.7.15" });
check("…and its package is no longer served", p.status === 403);
const oOld = order({ install_id: "ins_2" });
await adm("/admin/orders", "POST", { order_b64: oOld.order_b64, sig: oOld.sig });
d1.db.prepare("UPDATE update_orders SET expires_at = ? WHERE nonce = ?").run(NOW - 10, oOld.doc.nonce);
c = await v1("/v1/update/check", { install_id: "ins_2", version: "0.7.14", build_seq: 1, channel: "demo" });
check("an order past its expiry is not offered", c.body.orders.length === 0);

console.log("\n-- the kill switch reaches a licence that has been cut off ---------")
const rm = order({ action: "remove", install_id: "ins_cut", version: "", note: "licence ended" });
a = await adm("/admin/orders", "POST", { order_b64: rm.order_b64, sig: rm.sig }, "kahan");
check("a removal order for that install is accepted", a.status === 200, JSON.stringify(a.body));
const upd = order({ install_id: "ins_cut" });
await adm("/admin/orders", "POST", { order_b64: upd.order_b64, sig: upd.sig });
c = await v1("/v1/update/check", { install_id: "ins_cut", version: "0.7.14", build_seq: 1, channel: "demo" }, TOKEN2);
check("a revoked licence is handed the REMOVAL and not the update",
      c.status === 200 && c.body.orders.length === 1 && Buffer.from(c.body.orders[0].order_b64, "base64").toString().includes('"action":"remove"'), JSON.stringify(c.body).slice(0, 200));
c = await v1("/v1/update/report", { install_id: "ins_cut", nonce: rm.doc.nonce, outcome: "removing", detail: "ok" }, TOKEN2);
check("and may report back", c.status === 200);
c = await v1("/v1/update/check", { install_id: "ins_cut", version: "0.7.14", build_seq: 1, channel: "demo" }, TOKEN2);
check("after it reports removal it is not told again", c.body.orders.length === 0);
c = await v1("/v1/lease", { install_id: "ins_cut", fingerprint: "mac_c" }, TOKEN2);
check("the lease still answers 'revoked' as before", c.status === 200 && c.body.status === "revoked");
c = await v1("/v1/events", { install_id: "ins_cut", events: [] }, TOKEN2);
check("every other endpoint is still closed to a revoked licence", c.status === 403);

console.log("\n-- the fleet view -----------------------------------------------------")
a = await adm("/admin/updates");
const r1 = a.body.rows.find((x) => x.install_id === "ins_1"), r2 = a.body.rows.find((x) => x.install_id === "ins_2");
check("shows each install's version and whether it is behind the latest release",
      a.status === 200 && a.body.latest.version === "0.7.15" && r1 && r1.firm === "Acme" && r1.behind === false
      && r2 && r2.behind === true, JSON.stringify(a.body).slice(0, 300));
check("and the most recent reports", a.body.reports.length >= 2 && a.body.reports[0].install_id);
a = await adm("/admin/orders?install_id=ins_1");
check("the order list shows who finished with what", a.body.rows.some((x) => x.nonce === o.doc.nonce && /ins_1:ok/.test(x.outcomes || "")), JSON.stringify(a.body).slice(0, 300));

console.log("\n-- one install in diagnostic mode -------------------------------------")
a = await adm("/admin/telemetry-level", "POST", { level: "lean" });
let ev = await v1("/v1/events", { install_id: "ins_1", events: [] });
check("normally an install gets the fleet-wide level and no diagnostic mode", ev.body.commands.telemetry === "lean" && ev.body.commands.diag_mode === null, JSON.stringify(ev.body.commands));
a = await adm("/admin/install-diag", "POST", { install_id: "ins_1", hours: 500, note: "slow screens" });
check("a diagnostic window is capped at 72 hours", a.status === 200 && a.body.until - NOW <= 72 * 3600 + 5 && a.body.until - NOW > 71 * 3600, JSON.stringify(a.body));
ev = await v1("/v1/events", { install_id: "ins_1", events: [] });
check("that install is told, and reports in full whatever the fleet level",
      ev.body.commands.diag_mode && ev.body.commands.diag_mode.until === a.body.until && ev.body.commands.telemetry === "full", JSON.stringify(ev.body.commands));
ev = await v1("/v1/events", { install_id: "ins_2", events: [] });
check("another install is untouched", ev.body.commands.telemetry === "lean" && ev.body.commands.diag_mode === null);
d1.db.prepare("UPDATE install_diag SET until = ? WHERE install_id = 'ins_1'").run(NOW - 1);
ev = await v1("/v1/events", { install_id: "ins_1", events: [] });
check("it lapses by itself", ev.body.commands.diag_mode === null && ev.body.commands.telemetry === "lean");
await adm("/admin/install-diag", "POST", { install_id: "ins_1", hours: 2 });
a = await adm("/admin/install-diag");
check("the list shows who is in diagnostic mode", a.body.rows.length === 1 && a.body.rows[0].install_id === "ins_1");
a = await adm("/admin/install-diag", "POST", { install_id: "ins_1", hours: 0 });
ev = await v1("/v1/events", { install_id: "ins_1", events: [] });
check("and it can be switched off early", ev.body.commands.diag_mode === null);
a = await adm("/admin/install-diag", "POST", { install_id: "bad id!", hours: 1 });
check("a malformed install id is refused", a.status === 400);

console.log("\n-- 'running, but on an older build' raises an alert --------------------------")
async function alertsAfter(health) {
  await v1("/v1/hello", { install_id: "ins_1", firm: "Acme", app_version: health.v, fingerprint: "mac_a", hostname: "PC-1", os: "Windows 11", health });
  d1.db.prepare("UPDATE install_health SET updated_at = ? WHERE install_id = 'ins_1'").run(new Date().toISOString());
  const f = await adm("/admin/fleet");
  const row = f.body.rows.find((x) => x.install_id === "ins_1");
  return (row ? row.alerts : []).map((a) => a.code);
}
const base = { v: "0.7.15", ui_build: "0.7.15+2610191200", integrity: "ok", key: "ok", lease: "active" };
let codes = await alertsAfter({ ...base, install: { stale: true }, updater: { state: "up to date" } });
check("a process older than the files on disk is an ERROR", codes.includes("stale_process"), codes.join(","));
codes = await alertsAfter({ ...base, install: { stale: false, others: ["ParaIQ-Demo"] }, updater: { state: "up to date", last_outcome: "ok" } });
check("another ParaIQ folder on the PC is noted", codes.includes("other_installs") && !codes.includes("stale_process"), codes.join(","));
codes = await alertsAfter({ ...base, install: {}, updater: { state: "failed", last_outcome: "rolled_back" } });
check("an update that was rolled back is flagged", codes.includes("updater_rolled_back"), codes.join(","));
codes = await alertsAfter({ ...base, install: {} });
check("0.7.15 with no update service reporting is flagged", codes.includes("no_updater"), codes.join(","));
codes = await alertsAfter({ ...base, v: "0.7.14", ui_build: "0.7.14+2610191200", install: {} });
check("…but an older build, which never had one, is not", !codes.includes("no_updater"), codes.join(","));
codes = await alertsAfter({ ...base, install: {}, updater: { state: "up to date", last_outcome: "ok" }, capped: { ops: 40 } });
check("a PC that hit its daily send limit is flagged", codes.includes("capped") && !codes.includes("no_updater"), codes.join(","));
codes = await alertsAfter({ ...base, install: { stale: false }, updater: { state: "up to date", last_outcome: "ok" } });
check("a healthy PC raises none of them", !codes.some((c) => ["stale_process", "no_updater", "capped", "other_installs"].includes(c) || c.startsWith("updater_")), codes.join(","));

console.log("\n-- the admin surface is closed without the secret ----------------------")
for (const [path, method] of [["/admin/releases", "GET"], ["/admin/orders", "GET"], ["/admin/updates", "GET"], ["/admin/install-diag", "GET"], ["/admin/orders/cancel", "POST"]]) {
  const r = await adm(path, method, method === "POST" ? {} : undefined, null, "wrong");
  check(`${method} ${path} refuses a wrong secret`, r.status === 403);
}

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
for (const f of FAIL) console.log("  -", f);
process.exit(FAIL.length ? 1 : 0);
