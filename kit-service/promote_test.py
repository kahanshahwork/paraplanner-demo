#!/usr/bin/env python3
"""Promoting from the demo Worker to the live one.

    python promote_test.py

WHAT THIS GUARDS. There are two Workers: demo (yours) and live (clients'). The
whole value of the second one is that a change is tried there first and then
brought across - and the whole risk is that the bringing-across touches clients.
So these tests drive the real tools against two fake Workers over real HTTP and
check, above all, what does NOT happen:

  * a dry run writes nothing, to either Worker;
  * the source is never written to;
  * the live Worker is not written without typing LIVE;
  * kits that were not what you tested are refused;
  * the release (which tells every client to upgrade) is never copied by default;
  * licences, machines and usage are never in the picture at all.

The fake Workers are small HTTP servers holding state in memory; no network.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# The sandbox or a firm's proxy must not intercept calls to this machine.
for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(k, None)
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

import publish_kits   # noqa: E402
import promote        # noqa: E402
import targets        # noqa: E402

PASS, FAIL = [], []


def check(name, got, want=True, detail=""):
    """check(name, condition)  or  check(name, got, want). A wrong value FAILS;
    an earlier version took the second argument as a bare condition, so an empty
    list compared to [] reported failure and a non-empty tuple always passed."""
    ok = (got == want)
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name
          + (f"  - {detail}" if not ok else ""))
    if not ok and not detail:
        print(f"         got  {got!r}\n         want {want!r}")


# --------------------------------------------------------------------------- #
# A fake Worker: the admin endpoints promote.py and publish_kits.py use
# --------------------------------------------------------------------------- #

class FakeWorker:
    def __init__(self, secret, build=""):
        self.secret = secret
        self.writes = []                      # every state-changing call, in order
        self.models, self.providers, self.rates = {}, {}, {}
        self.release = None
        self.kits = {}
        self.build = build
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):        # quiet
                pass

            def _send(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}")

            def _auth(self):
                if self.headers.get("X-Admin-Secret") != outer.secret:
                    self._send(403, {"error": "admin secret rejected"})
                    return False
                return True

            def do_GET(self):
                if not self._auth():
                    return
                p = self.path
                if p == "/admin/status":
                    kits = {n: outer.kits.get(n, {"published": False})
                            for n in ("comprehension", "readiness", "soa", "roa")}
                    body = {"kits": kits, "tokens": [{"firm": "SECRET FIRM"}]}
                    if outer.build:
                        body["worker_build"] = outer.build
                    return self._send(200, body)
                if p == "/admin/models":
                    return self._send(200, {"ok": True, "models": outer.models,
                                            "tasks": ["extraction", "review", "soa", "chat"],
                                            "efforts": ["auto", "low"], "release": outer.release})
                if p == "/admin/model-providers":
                    return self._send(200, {"ok": True, "providers": outer.providers})
                if p == "/admin/rates":
                    return self._send(200, {"ok": True, "rates": outer.rates})
                self._send(404, {"error": "not found"})

            def do_POST(self):
                if not self._auth():
                    return
                b = self._body()
                if self.path == "/admin/models":
                    if not b.get("models"):
                        return self._send(400, {"error": "no valid task models were supplied"})
                    outer.models = b["models"]
                elif self.path == "/admin/model-providers":
                    outer.providers = b.get("providers") or {}
                elif self.path == "/admin/rates":
                    outer.rates = b.get("rates") or {}
                elif self.path == "/admin/release":
                    outer.release = {"app_version": b["app_version"], "notes": b.get("notes", ""),
                                     "updated_at": "now"}
                else:
                    return self._send(404, {"error": "not found"})
                outer.writes.append(self.path)
                self._send(200, {"ok": True})

            def do_PUT(self):
                if not self._auth():
                    return
                b = self._body()
                name = self.path.rsplit("/", 1)[-1]
                actual = hashlib.sha256(b["text"].encode()).hexdigest()
                if b["meta"].get("sha256") != actual:
                    return self._send(400, {"error": "checksum mismatch"})
                meta = dict(b["meta"], sha256=actual)
                outer.kits[name] = meta
                outer.writes.append(self.path)
                self._send(200, {"ok": True, "kit": name, "meta": meta})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


TMP = Path(tempfile.mkdtemp(prefix="promote-test-"))
demo, live = FakeWorker("demo-secret", build="2026-10-13"), FakeWorker("live-secret", build="2026-09-01")
TFILE = TMP / "targets.json"
TFILE.write_text(json.dumps({"demo": {"url": demo.url, "secret": "demo-secret"},
                             "live": {"url": live.url, "secret": "live-secret"}}))
os.environ["PARAIQ_TARGETS"] = str(TFILE)
if TMP not in targets.targets_path().parents:
    sys.exit("REFUSING TO RUN: the targets file is not the temporary one - "
             "a test must never be able to reach a real Worker")

MODELS = {"extraction": {"model": "openai/gpt-5.6-terra", "effort": "auto"},
          "review": {"model": "z-ai/glm-5.2", "effort": "low"},
          "soa": {"model": "z-ai/glm-5.2", "effort": "low"},
          "chat": {"model": "z-ai/glm-5.2", "effort": "auto"}}
PROVIDERS = {"glm-5.2": ["novita/fp8", "deepinfra/fp4"]}
RATES = {"soa": {"input": 1.0, "output": 2.0, "cached": 0.1}, "currency": "USD"}


def args(**kw):
    base = dict(src="demo", dst="live", apply=False, only=None, all=False, yes=False)
    base.update(kw)
    return argparse.Namespace(**base)


def go(**kw):
    ask = kw.pop("ask", lambda prompt: "")
    buf = io.StringIO()
    asked = []

    def _ask(prompt):
        asked.append(prompt)
        return ask(prompt)
    rc = promote.run(args(**kw), out=lambda s="": buf.write(s + "\n"), ask=_ask)
    return rc, buf.getvalue(), asked


# --------------------------------------------------------------------------- #
print("\n-- the targets file ----------------------------------------------")
# --------------------------------------------------------------------------- #
ts = targets.load_targets()
check("both Workers load by name", sorted(ts), ["demo", "live"])
check("live is protected by default", ts["live"].protected, True)
check("demo is not", ts["demo"].protected, False)
check("the secret is not in the repr", "secret" not in repr(ts["live"]).lower().replace("protected", ""))

P = TMP / "t2.json"
P.write_text(json.dumps({"a": {"url": "https://x.example", "secret": "s"},
                         "b": {"url": "https://x.example/", "secret": "s"}}))
try:
    targets.load_targets(P); same = False
except targets.TargetError as e:
    same = "same url" in str(e)
check("two names for one Worker are refused", same)

P.write_text(json.dumps({"a": {"url": "http://evil.example", "secret": "s"}}))
try:
    targets.load_targets(P); plain = False
except targets.TargetError as e:
    plain = "https" in str(e)
check("a plain-http address is refused (the secret must not travel unencrypted)", plain)

P.write_text(json.dumps({"live": {"url": "https://x.example", "secret": "s", "protected": False}}))
check("protection can be switched off explicitly",
      targets.load_targets(P)["live"].protected, False)
try:
    targets.load_targets(TMP / "missing.json"); msg = ""
except targets.TargetError as e:
    msg = str(e)
check("a missing file says how to create it", "DEMO-ENVIRONMENT.md" in msg, detail=msg)

check("demo needs no confirmation", targets.confirm_protected(ts["demo"], "x", False, lambda p: ""), True)
check("live: the wrong word stops it", targets.confirm_protected(ts["live"], "x", False, lambda p: "yes"), False)
check("live: the right word passes", targets.confirm_protected(ts["live"], "x", False, lambda p: "LIVE"), True)
check("live: --yes skips the question", targets.confirm_protected(ts["live"], "x", True, lambda p: "no"), True)

try:
    targets.admin_call(targets.Target("demo", demo.url, "wrong", False), "GET", "/admin/status")
    wrong = ""
except targets.TargetError as e:
    wrong = str(e)
check("a wrong secret is explained", "rejected the admin secret" in wrong, detail=wrong)

# --------------------------------------------------------------------------- #
print("\n-- set up: the demo holds what you tested ------------------------")
# --------------------------------------------------------------------------- #
demo.models, demo.providers, demo.rates = MODELS, PROVIDERS, RATES
demo.release = {"app_version": "0.7.6", "notes": "new build", "updated_at": "t"}
live.models = {**MODELS, "soa": {"model": "z-ai/glm-5.1", "effort": "high"}}
live.providers = {}
live.rates = {"soa": {"input": 9.0, "output": 9.0, "cached": 9.0}, "currency": "USD"}
live.release = {"app_version": "0.7.5", "notes": "old", "updated_at": "t"}
for n in ("comprehension", "readiness", "soa", "roa"):
    publish_kits.publish_one(n, demo.url, "demo-secret")
check("publish_one stores each kit on the target and confirms the checksum",
      sorted(demo.kits) == ["comprehension", "readiness", "roa", "soa"] and not live.kits)
local = publish_kits.local_digests()
check("what the demo holds equals what the kit files assemble to",
      all(demo.kits[n]["sha256"] == local[n] for n in local))
demo.writes.clear(); live.writes.clear()

# --------------------------------------------------------------------------- #
print("\n-- a dry run changes nothing -------------------------------------")
# --------------------------------------------------------------------------- #
rc, text, asked = go()
check("it exits 0", rc == 0, detail=text)
check("it shows the model that differs", "~ soa" in text and "glm-5.1" in text, detail=text)
check("it shows the missing pins", "providers" in text and "DIFFERENT" in text)
check("it says it was a dry run", "Dry run" in text)
check("neither Worker was written to", (demo.writes, live.writes), ([], []))
check("it never asked a question", asked, [])
check("the release is shown but marked not selected", "(not selected)" in text and "release" in text)
check("it reports the worker.js builds differ",
      "2026-10-13" in text and "2026-09-01" in text and "paste the newer file" in text, detail=text)
check("no licence or firm detail from either Worker is printed", "SECRET FIRM" not in text)

# --------------------------------------------------------------------------- #
print("\n-- applying to live needs the word LIVE --------------------------")
# --------------------------------------------------------------------------- #
rc, text, asked = go(apply=True, ask=lambda p: "yes")
check("the wrong answer stops it (exit 1)", rc == 1, detail=text)
check("so nothing was written", live.writes, [])
check("it asked once and named the Worker", len(asked) == 1 and "'live'" in asked[0])

rc, text, asked = go(apply=True, ask=lambda p: "LIVE")
check("typing LIVE lets it through (exit 0)", rc == 0, detail=text)
check("live now has the demo's models", live.models == MODELS)
check("live now has the demo's pins", live.providers == PROVIDERS)
check("live now has the demo's rates", live.rates == RATES)
check("live now holds the same kits", all(live.kits[n]["sha256"] == local[n] for n in local))
check("the release was NOT copied", live.release["app_version"] == "0.7.5", detail=str(live.release))
check("the source was never written to", demo.writes, [])
check("it says installs pick settings up at check-in", "check-in" in text)

rc, text, _ = go()
check("running it again finds nothing to do", rc == 0 and "Nothing to change" in text, detail=text)

# --------------------------------------------------------------------------- #
print("\n-- kits that were not what you tested are refused ----------------")
# --------------------------------------------------------------------------- #
demo.kits["soa"] = dict(demo.kits["soa"], sha256="0" * 64)      # demo drifted from the files
live.writes.clear()
rc, text, _ = go(apply=True, ask=lambda p: "LIVE")
check("promotion stops (exit 3)", rc == 3, detail=text)
check("and offers the ways out (publish to the source, publish to the target, skip kits)",
      all(w in text for w in ("--target demo", "--target live", "--only models,providers,rates")), True, text)
check("and wrote nothing", live.writes, [])
rc, text, _ = go(only="models,providers,rates")
check("but a settings-only promotion does not care about kits", rc == 0)
demo.kits["soa"] = dict(demo.kits["soa"], sha256=local["soa"])

# --------------------------------------------------------------------------- #
print("\n-- release is explicit -------------------------------------------")
# --------------------------------------------------------------------------- #
rc, text, _ = go(only="release")
check("a dry run shows the version change", "0.7.5" in text and "0.7.6" in text)
check("and changes nothing", live.release["app_version"] == "0.7.5")
rc, text, _ = go(only="release", apply=True, ask=lambda p: "LIVE")
check("--only release copies it", live.release["app_version"] == "0.7.6" and live.release["notes"] == "new build", detail=str(live.release))

demo.release = {"app_version": "0.7.7", "notes": "next", "updated_at": "t"}
live.release = {"app_version": "0.7.6", "notes": "new build", "updated_at": "t"}
rc, text, _ = go(all=True, apply=True, yes=True)
check("--all includes the release (and --yes skips the question)",
      live.release["app_version"] == "0.7.7", detail=str(live.release))

# --------------------------------------------------------------------------- #
print("\n-- refusals ------------------------------------------------------")
# --------------------------------------------------------------------------- #
rc, text, _ = go(src="demo", dst="demo")
check("the same Worker on both sides is refused", rc == 2 and "same Worker" in text, detail=text)
rc, text, _ = go(src="demo", dst="nowhere")
check("an unknown target is refused", rc == 2 and "No target named 'nowhere'" in text, detail=text)
rc, text, _ = go(only="models,licences")
check("an unknown item is refused", rc == 2 and "licences" in text, detail=text)
check("licences, machines and usage are not items at all",
      not any(w in promote.ITEMS for w in ("licences", "machines", "usage", "firms")))

demo.models = {}
live.writes.clear()
rc, text, _ = go(only="models", apply=True, yes=True)
check("an empty source model table is not copied over a working one",
      (live.models != {}, "nothing to copy" in text, live.writes, rc),
      (True, True, [], 0), detail=text)

# --------------------------------------------------------------------------- #
print("\n-- publish_kits --target -----------------------------------------")
# --------------------------------------------------------------------------- #
env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
env.pop("PP_KIT_ADMIN_URL", None)
env.pop("PP_KIT_ADMIN_SECRET", None)
demo.kits.clear(); live.kits.clear(); demo.writes.clear(); live.writes.clear()

r = subprocess.run([sys.executable, str(HERE / "publish_kits.py"), "--target", "demo"],
                   capture_output=True, text=True, env=env, timeout=120)
check("--target demo publishes to the demo Worker only",
      r.returncode == 0 and len(demo.kits) == 4 and not live.kits, detail=r.stdout[-300:] + r.stderr[-300:])

r = subprocess.run([sys.executable, str(HERE / "publish_kits.py"), "--target", "live"],
                   capture_output=True, text=True, env=env, input="no\n", timeout=120)
check("--target live asks first, and 'no' publishes nothing",
      r.returncode != 0 and not live.kits and "LIVE" in r.stdout, detail=r.stdout[-300:] + r.stderr[-300:])

r = subprocess.run([sys.executable, str(HERE / "publish_kits.py"), "--target", "live", "--yes"],
                   capture_output=True, text=True, env=env, timeout=120)
check("--yes publishes to live", r.returncode == 0 and len(live.kits) == 4, detail=r.stdout[-300:] + r.stderr[-300:])

r = subprocess.run([sys.executable, str(HERE / "publish_kits.py"), "--target", "nope"],
                   capture_output=True, text=True, env=env, timeout=60)
check("an unknown --target is explained", r.returncode != 0 and "No target named" in (r.stderr + r.stdout))

r = subprocess.run([sys.executable, str(HERE / "publish_kits.py"), "--dry-run"],
                   capture_output=True, text=True, env=env, timeout=120)
check("without --target the original behaviour is unchanged (dry run)",
      r.returncode == 0 and "Dry run" in r.stdout)

demo.close(); live.close()
print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
