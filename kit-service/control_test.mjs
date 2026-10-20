/*
 * Control plane: licences, machines, approval.
 *
 *   node control_test.mjs
 *
 * WHAT THIS GUARDS. A licence key on a second PC used to be invisible: the kit
 * endpoint checked only that the key was valid, and install_id lives in a file
 * that can be copied, so five machines reported as one. These tests drive the
 * real handler functions against an in-memory D1 and KV, so the approval logic
 * is exercised rather than described.
 */
import assert from "node:assert";

const PASS = [], FAIL = [];
function check(name, cond, detail = "") {
  (cond ? PASS : FAIL).push(name);
  console.log((cond ? "  ok   " : "  FAIL ") + name + (!cond && detail ? "  — " + detail : ""));
}

/* ---- a small stand-in for D1, enough for the queries used here ---- */
class FakeDB {
  constructor() { this.machines = new Map(); this.licences = new Map(); }
  prepare(sql) { return new FakeStmt(this, sql); }
  async batch(stmts) { for (const s of stmts) await s.run(); return []; }
}
class FakeStmt {
  constructor(db, sql) { this.db = db; this.sql = sql.replace(/\s+/g, " ").trim(); this.args = []; }
  bind(...a) { this.args = a; return this; }
  async first() {
    const s = this.sql, a = this.args;
    if (s.startsWith("SELECT fingerprint, status, reason FROM machines"))
      return this.db.machines.get(a[0]) || null;
    if (s.startsWith("SELECT status, reason FROM machines"))
      return this.db.machines.get(a[0]) || null;
    if (s.startsWith("SELECT licence_hash FROM machines"))
      return this.db.machines.get(a[0]) || null;
    if (s.startsWith("SELECT seats FROM licences"))
      return this.db.licences.get(a[0]) || null;
    if (s.includes("COUNT(*) AS n FROM machines")) {
      let n = 0;
      for (const [fp, m] of this.db.machines)
        if (m.licence_hash === a[0] && m.status === "active" &&
            (a.length < 2 || fp !== a[1])) n++;
      return { n };
    }
    if (s.includes("release_channel")) return { app_version: "0.4.0", notes: "" };
    return null;
  }
  async run() {
    const s = this.sql, a = this.args;
    // TWO different INSERT shapes hit this table: the full one from
    // registerMachine, and the short one from machineAllowed recording a
    // machine that fetched kits before registering. Their bind positions
    // differ, so the fake has to tell them apart — mapping one onto the other
    // is what made this test fail while the worker was correct.
    if (s.startsWith("INSERT INTO machines (fingerprint, licence_hash, hostname")) {
      const fp = a[0];
      if (!this.db.machines.has(fp)) {
        this.db.machines.set(fp, {
          fingerprint: fp, licence_hash: a[1], install_id: "", firm: "",
          hostname: a[2], os: "", app_version: "",
          status: "pending", reason: "seen fetching kits before registering",
          first_seen: a[3], last_seen: a[3],
        });
      }
      return {};
    }
    if (s.startsWith("INSERT INTO machines")) {
      const fp = a[0];
      const prev = this.db.machines.get(fp);
      if (prev) {
        Object.assign(prev, { licence_hash: a[1], install_id: a[2], firm: a[3],
                              hostname: a[4], last_seen: a[10] });
      } else {
        this.db.machines.set(fp, {
          fingerprint: fp, licence_hash: a[1], install_id: a[2], firm: a[3],
          hostname: a[4], os: a[5], app_version: a[6],
          status: a[7] ?? "pending", reason: a[8] ?? null,
          first_seen: a[9], last_seen: a[9],
        });
      }
      return {};
    }
    if (s.startsWith("UPDATE machines SET status='active'")) {
      const m = this.db.machines.get(a[0]); if (m) { m.status = "active"; m.reason = null; }
      return {};
    }
    if (s.startsWith("UPDATE machines SET status='blocked' WHERE licence_hash")) {
      for (const m of this.db.machines.values())
        if (m.licence_hash === a[0]) { m.status = "blocked"; m.reason = "licence revoked"; }
      return {};
    }
    if (s.startsWith("UPDATE machines SET status='blocked'")) {
      const m = this.db.machines.get(a[0]); if (m) { m.status = "blocked"; m.reason = a[1]; }
      return {};
    }
    if (s.startsWith("DELETE FROM machines")) { this.db.machines.delete(a[0]); return {}; }
    return {};
  }
  async all() { return { results: [] }; }
}

const src = await import("node:fs").then((fs) =>
  fs.promises.readFile(new URL("./worker.js", import.meta.url), "utf8"));

// Pull the two functions under test out of the worker source. Importing the
// module would need a Workers runtime; the logic is plain JS and is what matters.
const body = src.slice(src.indexOf("async function registerMachine"),
                       src.indexOf("const EVENT_COLUMNS"));
const mod = new Function("return (async () => { " + body +
  " return { registerMachine, machineAllowed }; })()");
const { registerMachine, machineAllowed } = await mod();

const req = (headers = {}) => ({ headers: { get: (k) => headers[k.toLowerCase()] ?? null } });
const NOW = new Date().toISOString();

console.log("\n-- a new machine arrives pending ----------------------------");
const db = new FakeDB();
db.licences.set("lic1", { seats: 1 });
const env = { DB: db };

let r = await registerMachine(env, req(), {
  fingerprint: "mac_aaa", firm: "Bridge Point", hostname: "RECEPTION-PC",
}, "lic1", { firm: "Bridge Point", seats: 1 }, "ins_1", NOW);
check("it is pending, not active", r.status === "pending", JSON.stringify(r));
check("and says why", (r.reason || "").includes("approval"), String(r.reason));

let gate = await machineAllowed(env, req({ "x-machine": "mac_aaa" }), "lic1");
check("a pending machine gets no kits", gate.ok === false, JSON.stringify(gate));

console.log("\n-- approving it lets kits through ---------------------------");
db.machines.get("mac_aaa").status = "active";
gate = await machineAllowed(env, req({ "x-machine": "mac_aaa" }), "lic1");
check("an approved machine gets kits", gate.ok === true, JSON.stringify(gate));

console.log("\n-- a SECOND PC on the same key is visible and refused -------");
r = await registerMachine(env, req(), {
  fingerprint: "mac_bbb", firm: "Bridge Point", hostname: "SPARE-LAPTOP",
}, "lic1", { firm: "Bridge Point", seats: 1 }, "ins_1", NOW);
check("the second machine is a separate row", db.machines.size === 2,
      `${db.machines.size} rows`);
check("it is pending", r.status === "pending", JSON.stringify(r));
check("the reason names the seat limit",
      (r.reason || "").includes("1 machine"), String(r.reason));
gate = await machineAllowed(env, req({ "x-machine": "mac_bbb" }), "lic1");
check("and it gets no kits", gate.ok === false, JSON.stringify(gate));

console.log("\n-- the SAME install_id on two PCs is still two machines -----");
// This is the whole point: install_id lives in settings.json and copying that
// folder makes both PCs claim ins_1. The fingerprint separates them anyway.
const both = [...db.machines.values()].filter((m) => m.install_id === "ins_1");
check("both report the same install_id", both.length === 2, JSON.stringify(both.map(m => m.install_id)));
check("but they are distinct machines",
      both[0].fingerprint !== both[1].fingerprint);
check("and the hostnames tell them apart",
      both.map((m) => m.hostname).sort().join(",") === "RECEPTION-PC,SPARE-LAPTOP",
      JSON.stringify(both.map((m) => m.hostname)));

console.log("\n-- kits fetched before ever saying hello --------------------");
const db2 = new FakeDB(); const env2 = { DB: db2 };
gate = await machineAllowed(env2, req({ "x-machine": "mac_ccc", "x-hostname": "UNKNOWN-PC" }), "lic1");
check("refused", gate.ok === false, JSON.stringify(gate));
// Recorded rather than silently rejected, so it appears for approval instead of
// failing over and over with nobody able to see it.
check("and recorded for approval", db2.machines.has("mac_ccc"));
check("with the hostname it gave",
      db2.machines.get("mac_ccc").hostname === "UNKNOWN-PC");

console.log("\n-- an app that will not identify its machine gets nothing ---");
//
// THIS TEST ASSERTED THE OPPOSITE UNTIL 0.6.0, AND THE OPPOSITE WAS THE BUG.
// The allowance existed so that app versions predating machine registration
// kept working. What it actually did was exempt the least accountable installs
// from the only gate there is: one ran for weeks fetching kits while never
// appearing for approval and never recording which machine it was, which is
// precisely the case the gate exists to catch.
//
// Every supported version sends the header. Anything that does not is either
// too old to support or is not our app.
gate = await machineAllowed(env, req(), "lic1");
check("no fingerprint is refused", gate.ok === false, JSON.stringify(gate));
check("and told plainly why", /update/i.test(gate.reason || ""),
      JSON.stringify(gate));
// Nothing is recorded for it: there is no id to record it under, and inventing
// one would put a row in the panel that no approval could ever match.
check("and nothing is invented to record it", db.machines.has("") === false);

console.log(`\n${PASS.length} passed, ${FAIL.length} failed`);
FAIL.forEach((f) => console.log("  - " + f));
process.exit(FAIL.length ? 1 : 0);
