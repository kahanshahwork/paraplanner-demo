/*
 * The real worker.js on a real local port, backed by a real SQLite, for
 * installer/update_e2e_test.py. It exists so that the update service and the Worker
 * are tested AGAINST EACH OTHER over HTTP, not against a hand-written imitation of
 * each other - which is where "the field is called x on one side and y on the other"
 * hides.
 *
 *   node update_e2e_server.mjs        prints "PORT <n>" when ready
 *
 * Test-only. Never deployed.
 */
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import http from "node:http";
import { DatabaseSync } from "node:sqlite";

const schema = readFileSync(new URL("./schema-full.sql", import.meta.url), "utf8");
class D1 {
  constructor() { this.db = new DatabaseSync(":memory:"); this.db.exec(schema); }
  prepare(sql) { return new Stmt(this, sql); }
  async batch(stmts) { const out = []; for (const s of stmts) out.push(await s._go()); return out; }
}
class Stmt {
  constructor(d1, sql) { this.d1 = d1; this.sql = sql; this.args = []; }
  bind(...a) { const n = new Stmt(this.d1, this.sql); n.args = a.map((x) => (x === undefined ? null : x)); return n; }
  async _go() {
    const st = this.d1.db.prepare(this.sql);
    if (/^\s*(SELECT|PRAGMA|WITH)/i.test(this.sql)) return { results: st.all(...this.args) };
    const res = st.run(...this.args);
    return { results: [], success: true, meta: { changes: Number(res.changes) } };
  }
  async first() { const r = await this._go(); return r.results[0] || null; }
  async all() { return this._go(); }
  async run() { return this._go(); }
}
class KV {
  constructor() { this.m = new Map(); }
  async get(k, t) { const v = this.m.get(k); if (v === undefined) return null; return t === "json" ? JSON.parse(v) : v; }
  async put(k, v) { this.m.set(k, v); }
  async delete(k) { this.m.delete(k); }
  async list() { return { keys: [...this.m.keys()].map((name) => ({ name })) }; }
}
async function sha(s) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
}

const dir = mkdtempSync(join(tmpdir(), "e2e-"));
writeFileSync(join(dir, "worker.mjs"), readFileSync(new URL("./worker.js", import.meta.url), "utf8"));
const worker = (await import(pathToFileURL(join(dir, "worker.mjs")).href)).default;
const kv = new KV();
const env = { DB: new D1(), KITS: kv, ADMIN_SECRET: "e2e-admin-secret", CHANNEL: "demo" };
kv.m.set("token:" + (await sha("pp1.e2e.active")), JSON.stringify({ firm: "Acme Paraplanning Ltd", status: "active", seats: 3, config: {} }));
kv.m.set("token:" + (await sha("pp1.e2e.revoked")), JSON.stringify({ firm: "Cut Off Ltd", status: "revoked", seats: 1, config: {} }));
const ctx = { waitUntil() {} };

const server = http.createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const body = Buffer.concat(chunks);
  const hasBody = !["GET", "HEAD"].includes(req.method);
  const r = await worker.fetch(new Request("http://127.0.0.1" + req.url, {
    method: req.method, headers: req.headers, body: hasBody ? body : undefined }), env, ctx);
  const out = Buffer.from(await r.arrayBuffer());
  res.writeHead(r.status, Object.fromEntries(r.headers));
  res.end(out);
});
server.listen(0, "127.0.0.1", () => console.log("PORT " + server.address().port));
