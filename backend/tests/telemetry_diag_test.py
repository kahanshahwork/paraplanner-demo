"""
Telemetry diagnosis — proves each way of failing now NAMES itself.

Run:  python tests/telemetry_diag_test.py

Stands up a fake control plane on localhost and makes it misbehave in each of
the ways the real one can: accepting, rejecting the licence, reporting no
database, being at the wrong path, and being unreachable. Before this change
every one of those looked identical from the app's side — silence — which is
why an empty dashboard was impossible to diagnose.
"""
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

_TMP_ROOT = tempfile.mkdtemp(prefix="pptel-")
os.environ["PP_DATA_ROOT"] = _TMP_ROOT

# Settings module first, environment cleared second — app.core.settings calls
# load_dotenv() on import, so clearing before it runs is undone immediately. Get
# this backwards and the test runs with a real licence key from .env, "reporting
# is off" never happens, and the two checks that prove the OFF path fail while
# nothing is actually wrong.
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
import app.core.settings as _boot                 # noqa: E402  (loads .env)

for stray in ("PP_CONTROL_URL", "PP_KIT_API_KEY", "PP_FIRM_NAME",
              "PP_KIT_API_URL", "PP_OPENROUTER_API_KEY"):
    os.environ.pop(stray, None)

if str(_boot.DATA_ROOT) != _TMP_ROOT:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}, "
                     f"not the temporary {_TMP_ROOT}")

from app.core import settings as st            # noqa: E402
from app.services import telemetry            # noqa: E402

PASS, FAIL = [], []
MODE = {"value": "ok"}
RECEIVED = []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print(("  ok   " if condition else "  FAIL ") + name +
          (f"  — {detail}" if detail and not condition else ""))


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass                                    # keep the test output readable

    def do_POST(self):
        mode = MODE["value"]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"

        if mode == "revoked":
            return self._json(403, {"error": "licence not valid"})
        if mode == "edge":
            # Cloudflare-style block: 403 that is NOT JSON from the Worker.
            body = b"<html>error code: 1010</html>"
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if mode == "no_db":
            return self._json(503, {"error": "control plane is not configured"})
        if mode == "wrong_path":
            return self._json(404, {"error": "not found"})

        if self.path == "/v1/hello":
            return self._json(200, {"ok": True, "firm": "Fake Firm",
                                    "latest_version": "0.4.0"})
        if self.path == "/v1/events":
            payload = json.loads(raw or b"{}")
            events = payload.get("events") or []
            RECEIVED.extend(events)
            return self._json(200, {"ok": True, "stored": len(events)})
        return self._json(404, {"error": "not found"})

    def _json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    server = HTTPServer(("127.0.0.1", 0), Fake)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"

    print("\n-- reporting off, and it says why ----------------------------")
    d = telemetry.diagnose()
    check("off with no control URL", d["enabled"] is False)
    check("the missing control URL is named",
          any("PP_CONTROL_URL" in (c["detail"] or "") for c in d["checks"]),
          str(d["checks"]))

    st.set_many({"PP_CONTROL_URL": url})
    d = telemetry.diagnose()
    check("still off with no licence key", d["enabled"] is False)
    check("the missing licence key is named, with the reason a dev machine "
          "reports nothing",
          any("PP_KIT_API_KEY" in (c["detail"] or "") and "local files" in (c["detail"] or "")
              for c in d["checks"]), str(d["checks"]))

    print("\n-- the happy path -------------------------------------------")
    MODE["value"] = "ok"
    st.set_many({"PP_KIT_API_KEY": "pp_" + "a" * 43, "PP_FIRM_NAME": "Fake Firm"})
    check("reporting switches on once both are set", telemetry.enabled() is True)

    result = telemetry.test_connection()
    check("the connection test passes", result.get("ok") is True, str(result)[:200])
    check("it reports the completed stage", result.get("stage") == "complete",
          str(result)[:200])
    check("the Worker's firm name comes back", result.get("firm") == "Fake Firm",
          str(result)[:200])
    check("a test event actually arrived",
          any(e.get("event") == "telemetry.test" for e in RECEIVED),
          f"received {RECEIVED}")

    d = telemetry.diagnose()
    check("diagnosis shows every check passing",
          all(c["ok"] for c in d["checks"]), str(d["checks"]))
    check("accepted batches are counted", d["batches_accepted"] >= 1, str(d))

    print("\n-- saving the key registers WITHOUT a restart ----------------")
    # This is the bug from the handoff: start() ran once at boot and returned
    # early when the key was missing, so a key saved on the settings page never
    # produced a heartbeat.
    before = dict(telemetry._last_hello)
    st.set_many({"PP_FIRM_NAME": "Renamed Firm"})
    # hello runs on its own thread. Wait for it, up to 15 s, rather than a fixed 1.5 s:
    # on a busy PC (72 suites at once; Windows adds about a second to a "localhost" connect)
    # a fixed wait failed although the app was right (seen on the owner's laptop, 0.7.17).
    _until = time.time() + 15
    while time.time() < _until and not (telemetry._last_hello.get("at", 0) > before.get("at", 0)
                                        and telemetry._last_hello.get("ok") is True):
        time.sleep(0.1)
    after = telemetry._last_hello
    check("a settings save triggers a fresh heartbeat",
          after.get("at", 0) > before.get("at", 0) and after.get("ok") is True,
          f"before={before.get('at')} after={after.get('at')}")

    print("\n-- a revoked licence says so --------------------------------")
    MODE["value"] = "revoked"
    r = telemetry.test_connection()
    check("the test fails at the heartbeat", r.get("ok") is False and
          r.get("stage") == "heartbeat", str(r)[:200])
    check("the message says the licence was rejected",
          "licence" in (r.get("detail") or "").lower(), str(r.get("detail")))

    print("\n-- a Cloudflare edge block is NOT read as a revocation -------")
    MODE["value"] = "edge"
    r = telemetry.test_connection()
    check("it fails, but distinguishes the cause", r.get("ok") is False)
    check("error 1010 is called out by name",
          "1010" in (r.get("detail") or ""), str(r.get("detail")))
    check("it does not blame the licence",
          "revoked" not in (r.get("detail") or "").lower(), str(r.get("detail")))

    print("\n-- an unbound database says so ------------------------------")
    MODE["value"] = "no_db"
    r = telemetry.test_connection()
    check("the unbound database is identified",
          "database is not bound" in (r.get("detail") or ""), str(r.get("detail")))
    check("it names the fix", "schema.sql" in (r.get("detail") or ""),
          str(r.get("detail")))

    print("\n-- a wrong address says so ----------------------------------")
    MODE["value"] = "wrong_path"
    r = telemetry.test_connection()
    check("a 404 is explained as a wrong control URL",
          "PP_CONTROL_URL" in (r.get("detail") or ""), str(r.get("detail")))

    print("\n-- unreachable: still never raises, never blocks -------------")
    server.shutdown()
    MODE["value"] = "ok"
    started = time.time()
    for i in range(200):
        telemetry.record("chat.message", team_id="t", user_id="u",
                         tokens_in=1, tokens_out=1, ok=True)
    elapsed = (time.time() - started) * 1000
    check("200 events recorded against a dead endpoint in under 100ms",
          elapsed < 100, f"took {elapsed:.1f}ms")
    r = telemetry.test_connection()
    check("the failure is reported, not raised", r.get("ok") is False)
    check("it says the control plane could not be reached",
          "could not reach" in (r.get("detail") or "").lower(), str(r.get("detail")))

    print("\n-- the allowlist still holds --------------------------------")
    RECEIVED.clear()
    telemetry.record("chat.message", team_id="t1", user_id="u1",
                     client_name="Mr Smith", case_name="Retirement 2026",
                     message="here is my whole conversation",
                     filename="statement.pdf", tokens_in=5)
    # READ FROM THE LEDGER, NOT A MEMORY QUEUE. The queue is gone: events are
    # written to usage_events with sent_at NULL and the sender reads from
    # there. The subject of this check is unchanged and still the important
    # one — a client name, a case name or a message body must never travel —
    # but now it also proves the allowlist holds on the DISK copy, which is
    # stronger. A leak into the local ledger would reach a backup, a support
    # export and every screenshot of the usage page.
    from app.storage import db as _db
    # This suite never starts the app, so the tables have not been created.
    # record() writes the local row inside a try/except and swallows the
    # failure — correct for production, and it means the ledger is silently
    # empty here unless the schema is made first.
    _db.init_db(); _db.ensure_columns()
    RECEIVED.clear()
    telemetry.record("chat.message", team_id="t1", user_id="u1",
                     client_name="Mr Smith", case_name="Retirement 2026",
                     message="here is my whole conversation",
                     filename="statement.pdf", tokens_in=5)
    rows = _db.conn().execute(
        "SELECT * FROM usage_events WHERE sent_at IS NULL ORDER BY id").fetchall()
    queued = [dict(r) for r in rows]
    columns = set(telemetry.EVENT_FIELDS) | {"id", "ts", "day", "event", "sent_at"}
    leaked = [k for e in queued for k in e if k not in columns]
    check("nothing outside the allowlist reaches the ledger", not leaked, str(leaked))
    for forbidden in ("Mr Smith", "Retirement 2026", "statement.pdf",
                      "here is my whole conversation"):
        check(f"{forbidden!r} is nowhere on disk",
              forbidden not in str(queued), str(queued)[:200])
    check("the fields that ARE allowed survived",
          any(e.get("team_id") == "t1" and e.get("tokens_in") == 5 for e in queued),
          str(queued)[:200])

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        for f in FAIL:
            print("  -", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
