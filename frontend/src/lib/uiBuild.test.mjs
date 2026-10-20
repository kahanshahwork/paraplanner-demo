// Run: node --test tests/
import test from "node:test";
import assert from "node:assert/strict";
import { decide, bustedUrl, cleanUrl } from "./uiBuild.js";
import { routeLabel, isIgnorable, allow } from "./clientErrors.js";

const base = { mine: "0.7.14+2610191200", serverBuild: "0.7.14+2610191200",
               serverEpoch: "", appliedEpoch: null, reloadedFor: null, atLoad: true };

test("same build, no epoch: nothing to do", () => {
  assert.equal(decide(base).action, "none");
});

test("a stale page reloads itself, once, at load", () => {
  const d = decide({ ...base, mine: "0.7.12+2501010000" });
  assert.deepEqual([d.action, d.reason], ["reload", "build"]);
});

test("…and after that one reload it shows a banner instead of looping", () => {
  const d = decide({ ...base, mine: "0.7.12+2501010000", reloadedFor: base.serverBuild });
  assert.equal(d.action, "banner");
});

test("a difference noticed LATER never reloads under the person's hands", () => {
  const d = decide({ ...base, mine: "0.7.12+2501010000", atLoad: false });
  assert.equal(d.action, "banner");
});

test("a dev server or an unknown server build is never compared", () => {
  assert.equal(decide({ ...base, mine: "0.7.14+dev" }).action, "none");
  assert.equal(decide({ ...base, mine: "dev" }).action, "none");
  assert.equal(decide({ ...base, serverBuild: "" }).action, "none");
});

test("the first epoch a browser ever sees is remembered, not acted on", () => {
  const d = decide({ ...base, serverEpoch: "e1", appliedEpoch: null });
  assert.equal(d.action, "none");
  assert.equal(d.record, "e1");
});

test("a new epoch reloads at load and is recorded first (so it cannot loop)", () => {
  const d = decide({ ...base, serverEpoch: "e2", appliedEpoch: "e1" });
  assert.deepEqual([d.action, d.reason, d.record], ["reload", "epoch", "e2"]);
  // after recording, the same epoch does nothing
  assert.equal(decide({ ...base, serverEpoch: "e2", appliedEpoch: "e2" }).action, "none");
});

test("a new epoch noticed mid-session is a banner", () => {
  assert.equal(decide({ ...base, serverEpoch: "e2", appliedEpoch: "e1", atLoad: false }).action, "banner");
});

test("the reload address differs from the plain one and keeps the path", () => {
  const u = bustedUrl("http://localhost:8000/clients/cli_1?tab=x#top", "0.7.14+1");
  assert.ok(u.includes("ui=0.7.14%2B1"));
  assert.ok(u.startsWith("http://localhost:8000/clients/cli_1?tab=x"));
  assert.ok(u.endsWith("#top"));
});

test("our cache-busting parameter is removed from the address bar afterwards", () => {
  assert.equal(cleanUrl("http://h/?ui=abc"), "/");
  assert.equal(cleanUrl("http://h/clients?x=1&ui=abc#t"), "/clients?x=1#t");
  assert.equal(cleanUrl("http://h/clients"), null);
});

test("routes lose their ids before they are reported", () => {
  assert.equal(routeLabel("/clients/cli_8f3a12bc/cases/cas_77aa01/review"),
               "/clients/{id}/cases/{id}/review");
  assert.equal(routeLabel("/settings"), "/settings");
});

test("browser noise is not reported", () => {
  assert.ok(isIgnorable("ResizeObserver loop completed", "Error"));
  assert.ok(isIgnorable("Script error.", "Error"));
  assert.ok(!isIgnorable("Cannot read properties of undefined", "TypeError"));
});

test("a flood is cut off and a repeat is not sent twice", () => {
  const st = {};
  const t0 = 1_000_000;
  const sent = [];
  for (let i = 0; i < 20; i++) sent.push(allow(st, `k${i}`, t0 + i));
  assert.equal(sent.filter(Boolean).length, 5, "five a minute");
  assert.equal(allow(st, "k0", t0 + 70_000), false, "same error within five minutes");
  assert.equal(allow(st, "k0", t0 + 6 * 60_000), true, "…but again after five");
});
