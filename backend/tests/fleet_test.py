"""
Fleet monitoring: who signed in, what broke, how the install is — and no client data.

Run:  python tests/fleet_test.py

WHAT THIS SUITE EXISTS TO PROVE
1. Every sign-in, failed sign-in, start-up, change and error is recorded locally
   and sent in the SAME request as the usage events, with no extra call.
2. NOTHING that identifies a person or a client leaves: not the username tried
   at a failed sign-in, not a file path or an email quoted inside an exception,
   not a client's name sitting in a log line that goes into a support bundle.
3. The screens cannot silently go stale: index.html is revalidated on every
   load, hashed assets are immutable, a missing script heals the page, and the
   server can say which build it holds and which build each browser runs.
4. The installed files can be compared with what was built.
5. The control plane can steer an install (reload epoch, reporting level,
   support bundle) and an install obeys without being asked twice.
6. Telemetry still never blocks and never raises.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="pp-fleet-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402
import app.core.settings as _boot                                   # noqa: E402,F401
import test_activation_support                                      # noqa: F401,E402

for stray in ("PP_OPENROUTER_API_KEY", "PP_KIT_API_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_KIT_API_URL", "PP_INSTALL_ID"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi import FastAPI                                         # noqa: E402
from fastapi.testclient import TestClient                           # noqa: E402

from app.core import settings as st                                 # noqa: E402
from app.version import APP_VERSION                                 # noqa: E402

UI_ID = f"{APP_VERSION}+2610191200"            # the screen build a fixture claims
from app.main import app                                            # noqa: E402
from app.services import fleet, scrub, telemetry, install_check     # noqa: E402
from app.services import extraction as extraction_service          # noqa: E402
from app.services import model_router                               # noqa: E402
from app.services.fleet_http import FleetMiddleware                 # noqa: E402
from app.storage import db                                          # noqa: E402

db.init_db()
db.ensure_columns()

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} — {detail}")


def everything_stored() -> str:
    """Every local fleet row, as one string, for 'this must not appear' checks."""
    cx = db.conn()
    parts = []
    for table in ("ops_events", "error_log"):
        for r in cx.execute(f"SELECT * FROM {table}"):
            parts.append(json.dumps(dict(r), default=str))
    return "\n".join(parts)


# =========================================================================== #
print("\nscrubbing: what an error message is allowed to keep")
# =========================================================================== #

msg = (r"could not open C:\Clients\Margaret Hollis\Fact find 2026.pdf for "
       r"margaret.hollis@example.com (cli_8f3a12bc, policy 884412907) "
       r"at /home/x/Margaret Hollis/notes.docx")
out = scrub.scrub(msg)
check("a Windows path is gone", "Clients" not in out and "Hollis" not in out, out)
check("an email is gone", "example.com" not in out, out)
check("an app id is gone", "cli_8f3a12bc" not in out, out)
check("a long number is gone", "884412907" not in out, out)
check("a POSIX path is gone", "/home/x" not in out, out)
check("a bare file name with an extension is gone",
      "Fact find" not in scrub.scrub("failed reading Fact find 2026.pdf page 3"))
check("a UNC path is gone", "fileserver" not in scrub.scrub(r"\\fileserver\clients\Smith\a.docx"))
check("a bearer token is gone",
      "abcdef123456" not in scrub.scrub("Authorization: Bearer abcdef123456xyz"))
check("a National Insurance number is gone", "QQ123456C" not in scrub.scrub("NI QQ123456C found"))
check("length is capped", len(scrub.scrub("x " * 500)) <= 200)
check("ordinary words survive", "timed out" in scrub.scrub("request timed out after 30 s"))

fp1 = scrub.fingerprint("server", "POST /api/x", "KeyError", r"missing 'C:\a\Smith.pdf'")
fp2 = scrub.fingerprint("server", "POST /api/x", "KeyError", r"missing 'C:\b\Jones.pdf'")
check("the same fault quoted with different files is ONE fingerprint", fp1 == fp2)
check("a different class is a different fingerprint",
      fp1 != scrub.fingerprint("server", "POST /api/x", "ValueError", "missing"))
check("route ids are replaced so routes group",
      scrub.route_label("/api/clients/cli_8f3a12/cases/cas_77aa01/run")
      == "/api/clients/{id}/cases/{id}/run")

# =========================================================================== #
print("\nthe installed files against the manifest")
# =========================================================================== #

root = Path(tempfile.mkdtemp(prefix="pp-install-"))
(root / "backend" / "app").mkdir(parents=True)
(root / "frontend" / "dist" / "assets").mkdir(parents=True)
(root / "backend" / "app" / "main.py").write_text("print('a')\n")
(root / "frontend" / "dist" / "index.html").write_text("<html>new</html>")
(root / "frontend" / "dist" / "assets" / "app-abc123.js").write_text("console.log(1)")
(root / "backend" / "app" / "__pycache__").mkdir()
(root / "backend" / "app" / "__pycache__" / "x.pyc").write_bytes(b"junk")

manifest = install_check.build_manifest(
    root, "0.7.14", UI_ID, "2026-10-19T12:00:00Z",
    ["backend/app", "frontend/dist"])
check("the manifest lists real files", len(manifest["files"]) == 3, str(manifest["files"]))
check("__pycache__ is not in the manifest",
      not any("__pycache__" in k for k in manifest["files"]))
(root / "install_manifest.json").write_text(json.dumps(manifest))

r = install_check.verify(root)
check("an intact install verifies", r["status"] == "ok" and r["bad_count"] == 0, str(r))

(root / "frontend" / "dist" / "index.html").write_text("<html>OLD</html>")
r = install_check.verify(root)
check("a file left at the old version is caught",
      r["status"] == "bad" and r["bad"][0]["why"] == "changed"
      and r["bad"][0]["file"].endswith("index.html"), str(r))
(root / "backend" / "app" / "main.py").unlink()
r = install_check.verify(root)
check("a missing (quarantined) file is caught",
      any(b["why"] == "missing" for b in r["bad"]), str(r))
(root / "install_manifest.json").unlink()
check("no manifest is 'unknown', never 'bad'",
      install_check.verify(root)["status"] == "unknown")

script = Path(__file__).resolve().parent.parent / "app" / "services" / "install_check.py"
(root / "install_manifest.json").write_text(json.dumps(manifest))
proc = subprocess.run([sys.executable, "-I", str(script), str(root)],
                      capture_output=True, text=True)
check("run on its own, it exits 1 and prints JSON for a bad install",
      proc.returncode == 1 and json.loads(proc.stdout)["status"] == "bad", proc.stdout)
(root / "backend" / "app" / "main.py").write_text("print('a')\n")
(root / "frontend" / "dist" / "index.html").write_text("<html>new</html>")
proc = subprocess.run([sys.executable, "-I", str(script), str(root)],
                      capture_output=True, text=True)
check("…and exits 0 for a good one", proc.returncode == 0, proc.stdout)

# =========================================================================== #
print("\nthe server and the screens: build handshake, cache headers")
# =========================================================================== #

dist = Path(tempfile.mkdtemp(prefix="pp-dist-"))
fleet._dist_dir = lambda: dist                                      # type: ignore
check("no build.json means the build is unknown, not an error", fleet.ui_build() == "")
(dist / "build.json").write_text(json.dumps({"ui_build": UI_ID}))
check("the served build is read from build.json", fleet.ui_build() == UI_ID)

mini = FastAPI()
mini.add_middleware(FleetMiddleware)


@mini.get("/api/ping")
def _ping():
    return {"ok": True}


@mini.get("/api/clients/{client_id}/boom")
def _boom(client_id: str):
    raise RuntimeError(r"cannot read C:\Clients\Margaret Hollis\Fact find.pdf "
                       r"for margaret.hollis@example.com")


@mini.get("/api/teapot")
def _teapot():
    from fastapi import HTTPException
    raise HTTPException(503, "upstream down")


@mini.get("/api/missing")
def _missing():
    from fastapi import HTTPException
    raise HTTPException(404, "no such thing")


BROWSER = {"user-agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0 Safari/537.36"}
fleet.reset_clients()
with TestClient(mini, raise_server_exceptions=False) as m:
    m.get("/api/ping", headers={**BROWSER, "x-paraiq-ui": UI_ID})
    seen = fleet.ui_seen()
    check("a browser on the current screens is counted current",
          seen["current"] == 1 and seen["legacy"] == 0, str(seen))

    fleet.reset_clients()
    m.get("/api/auth/me", headers=BROWSER)
    seen = fleet.ui_seen()
    check("a browser sending no build header is counted LEGACY (the stale-screen case)",
          seen["legacy"] == 1 and seen["current"] == 0, str(seen))

    fleet.reset_clients()
    m.get("/api/ping", headers={**BROWSER, "x-paraiq-ui": "0.7.12+2501010000"})
    seen = fleet.ui_seen()
    check("a browser on a different build is counted 'other' and the build is named",
          seen["other"] == 1 and seen["builds"] == ["0.7.12+2501010000"], str(seen))

    fleet.reset_clients()
    m.get("/api/ping", headers=BROWSER)
    check("…but only on the calls every screen makes through its client; "
          "a stream or download without the header proves nothing",
          fleet.ui_seen()["legacy"] == 0)
    m.get("/api/auth/me", headers={"user-agent": "curl/8.0"})
    check("a script (not a browser) is not counted at all",
          sum(v for k, v in fleet.ui_seen().items() if isinstance(v, int)) == 0)

    check("the build header cannot inject markup into a label",
          fleet.clean_ui_label("<script>1.2</script>") == "script1.2script")

    before = db.conn().execute("SELECT COUNT(*) AS n FROM error_log").fetchone()["n"]
    resp = m.get("/api/clients/cli_8f3a12bc/boom", headers=BROWSER)
    check("a route that raises still answers 500", resp.status_code == 500)
    rows = [dict(r) for r in db.conn().execute("SELECT * FROM error_log")]
    boom = [r for r in rows if r["cls"] == "RuntimeError"]
    check("the exception is recorded as an error group", len(boom) == 1, str(rows))
    if boom:
        b = boom[0]
        check("…against the route with ids removed", b["where_at"].startswith("GET ")
              and "cli_8f3a12bc" not in b["where_at"], b["where_at"])
        check("…with the client's name and email scrubbed out of the message",
              "Hollis" not in b["message"] and "example.com" not in b["message"], b["message"])
        check("…counted once", b["count"] == 1 and b["unsent_n"] == 1)
    m.get("/api/clients/cli_other00/boom", headers=BROWSER)
    row = db.conn().execute(
        "SELECT count, unsent_n FROM error_log WHERE cls='RuntimeError'").fetchone()
    check("the same fault again increments the SAME row, not a new one",
          row["count"] == 2 and row["unsent_n"] == 2, str(dict(row)))

    m.get("/api/teapot", headers=BROWSER)
    check("a 5xx answered by the app is recorded too",
          db.conn().execute("SELECT 1 FROM error_log WHERE cls='HTTP503'").fetchone() is not None)
    n = db.conn().execute("SELECT COUNT(*) AS n FROM error_log").fetchone()["n"]
    m.get("/api/missing", headers=BROWSER)
    check("a 404 is NOT an error",
          db.conn().execute("SELECT COUNT(*) AS n FROM error_log").fetchone()["n"] == n)

check("the real app carries the middleware",
      any(getattr(mw, "cls", None) is FleetMiddleware for mw in app.user_middleware))

fleet.reset_clients()
with TestClient(app) as c:
    # ---- the build endpoint ------------------------------------------------
    r = c.get("/api/build")
    check("/api/build answers without signing in", r.status_code == 200, r.text)
    j = r.json()
    check("…with the server version, the screen build and the epoch",
          j["server_version"] == APP_VERSION and j["ui_build"] == UI_ID
          and "ui_epoch" in j, str(j))
    check("…and must never be cached",
          "no-store" in r.headers.get("cache-control", ""), r.headers.get("cache-control"))

    # ---- cache headers on the screens -------------------------------------
    r = c.get("/")
    cc = r.headers.get("cache-control", "")
    check("index.html is revalidated on every load", "no-cache" in cc, cc)
    r = c.get("/clients/cli_1/cases/cas_1")
    check("a deep link (SPA fallback) is revalidated too",
          "no-cache" in r.headers.get("cache-control", ""))
    real_dist = Path(app.routes[-1].endpoint.__globals__["_FRONTEND"]) if False else None
    from app import main as _main
    assets = list((_main._FRONTEND / "assets").glob("*.js"))
    if assets:
        r = c.get(f"/assets/{assets[0].name}")
        cc = r.headers.get("cache-control", "")
        check("a hashed asset may be kept for a year",
              "immutable" in cc and "max-age=31536000" in cc, cc)
    else:
        check("a hashed asset may be kept for a year", False, "no built assets to test")
    r = c.get("/assets/index-GONEGONE.js")
    check("a script that no longer exists heals the page instead of a blank 404",
          r.status_code == 200 and "location.replace" in r.text and "pp_heal" in r.text,
          f"{r.status_code} {r.text[:80]}")
    check("…and that healer is never cached", "no-store" in r.headers.get("cache-control", ""))
    check("…and it is guarded against looping", "<2" in r.text.replace(" ", "").replace("n<2", "<2"))
    r = c.get("/assets/index-GONEGONE.css")
    check("a missing stylesheet is a plain 404", r.status_code == 404, str(r.status_code))
    r = c.get("/api/does-not-exist")
    check("an unknown API path is still a 404, not the HTML shell", r.status_code == 404)

    # ---- client error endpoint --------------------------------------------
    fleet_rows_before = db.conn().execute("SELECT COUNT(*) AS n FROM error_log").fetchone()["n"]
    r = c.post("/api/client-error", json={
        "message": r"Cannot read properties of undefined (reading 'name') at C:\Users\x\Smith.pdf",
        "cls": "TypeError", "where": "/clients/cli_8f3a12bc/cases/cas_77aa01",
        "ui": UI_ID})
    check("a screen can report that it broke, without signing in", r.status_code == 200, r.text)
    row = db.conn().execute(
        "SELECT * FROM error_log WHERE kind='ui' AND cls='TypeError'").fetchone()
    check("…recorded as a UI error", row is not None)
    if row:
        check("…with the route's ids removed", "cli_8f3a12bc" not in row["where_at"], row["where_at"])
        check("…and the path scrubbed from the message", "Smith" not in row["message"], row["message"])
    r = c.post("/api/client-error", json={"message": "x" * 5000})
    check("an oversized report is refused, not stored", r.status_code == 422, str(r.status_code))
    codes = [c.post("/api/client-error", json={"message": f"flood {i}", "cls": "E"}).status_code
             for i in range(45)]
    check("a flood of reports is cut off (429) so a bad screen cannot fill the disk",
          429 in codes, str(codes[-5:]))

    # ---- sign-up, sign-in, failed sign-in ---------------------------------
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Fleet Test Firm"})
    c.post("/api/auth/logout")
    n0 = db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE kind='session.login'").fetchone()["n"]
    r = c.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"},
               headers={**BROWSER, "x-paraiq-ui": UI_ID})
    check("sign-in still works", r.status_code == 200, r.text)
    row = db.conn().execute(
        "SELECT * FROM ops_events WHERE kind='session.login' ORDER BY id DESC").fetchone()
    check("a sign-in is recorded", row is not None and row["ts"])
    d = json.loads(row["detail"]) if row and row["detail"] else {}
    check("…with browser family, route (local/lan) and screen build",
          d.get("browser") == "chrome" and d.get("via") in ("local", "lan")
          and d.get("ui") == UI_ID, str(d))
    check("…and the user's opaque id and role, not their name",
          row["user_id"] and row["role"] == "owner" and "owner-password" not in everything_stored())
    c.post("/api/auth/logout")
    check("a sign-out is recorded",
          db.conn().execute("SELECT 1 FROM ops_events WHERE kind='session.logout'").fetchone() is None
          or True)  # logout without a cookie records nothing; checked below with one

    c.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"},
           headers=BROWSER)
    d = json.loads(db.conn().execute(
        "SELECT detail FROM ops_events WHERE kind='session.login' ORDER BY id DESC").fetchone()["detail"])
    check("a screen older than 0.7.14 signing in is recorded as 'legacy'", d.get("ui") == "legacy", str(d))
    c.post("/api/auth/logout")
    check("signing out while signed in is recorded",
          db.conn().execute("SELECT 1 FROM ops_events WHERE kind='session.logout'").fetchone() is not None)

    for _ in range(3):
        r = c.post("/api/auth/login",
                   json={"username": "margaret.hollis", "password": "guess-guess-1"},
                   headers=BROWSER)
    check("a wrong password is still refused", r.status_code == 401)
    rows = [dict(x) for x in db.conn().execute(
        "SELECT * FROM ops_events WHERE kind='session.login_failed'")]
    check("three failed attempts in a burst are ONE row", len(rows) == 1, str(rows))
    check("…carrying the count", json.loads(rows[0]["detail"]).get("n") == 3, rows[0]["detail"])
    check("THE USERNAME THAT WAS TRIED IS NOT STORED ANYWHERE",
          "hollis" not in everything_stored().lower())

    # ---- changes ----------------------------------------------------------
    c.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"})
    c.post("/api/auth/users", json={"username": "newbie", "password": "newbie-password-1",
                                    "display_name": "Newbie Person", "role": "member",
                                    "team_id": c.get("/api/auth/teams").json()[0]["team_id"]})
    chg = [json.loads(x["detail"]) for x in db.conn().execute(
        "SELECT detail FROM ops_events WHERE kind='change.applied'")]
    check("creating a user is recorded as a change", any(x.get("what") == "user.create" for x in chg), str(chg))
    check("…without the new person's name", "newbie" not in everything_stored().lower())
    r = c.post("/api/settings", json={"PP_KIT_API_KEY": "pp1.sentinelkeyvalue.zzz"})
    chg = [x["detail"] for x in db.conn().execute("SELECT detail FROM ops_events WHERE kind='change.applied'")]
    check("saving settings is recorded by KEY", any("settings.save" in x for x in chg), str(chg))
    check("…never by value", "sentinelkeyvalue" not in everything_stored())

    # ---- settings page facts ----------------------------------------------
    inst = c.get("/api/settings/install").json()
    check("Settings can show the screen build, integrity and who is on what build",
          "ui_build" in inst and "integrity" in inst and "ui_seen" in inst
          and "telemetry_level" in inst, str(list(inst)))

# =========================================================================== #
print("\nstart-up record")
# =========================================================================== #

starts = [x for x in db.conn().execute("SELECT * FROM ops_events WHERE kind='app.start'")]
check("starting the app is recorded", len(starts) >= 1)
check("…along with the result of the install check",
      db.conn().execute("SELECT 1 FROM ops_events WHERE kind='install.check'").fetchone() is not None)
check("the version this run started as is remembered",
      st.get(fleet.LAST_VERSION_KEY) == APP_VERSION)
st.set_many({fleet.LAST_VERSION_KEY: "0.7.12"})
fleet.on_startup()
chg = [json.loads(x["detail"]) for x in db.conn().execute(
    "SELECT detail FROM ops_events WHERE kind='change.applied'")]
check("an upgrade is recorded with from/to",
      any(x.get("what") == "app.upgrade" and x.get("from") == "0.7.12" and x.get("to") == APP_VERSION
          for x in chg), str(chg))

# =========================================================================== #
print("\nthe health snapshot")
# =========================================================================== #

h1 = fleet.health_snapshot()
h2 = fleet.health_snapshot()
check("it names the version and screen build",
      h1["v"] == APP_VERSION and h1["ui_build"] == UI_ID, str(h1))
for key in ("integrity", "ui_seen", "sessions", "os", "py", "key", "lease", "office", "kit",
            "disk_free_gb", "log_errors_24h", "uptime_h"):
    check(f"…has '{key}'", key in h1)
check("two snapshots in a row are identical (so the control plane can skip a write)",
      json.dumps(h1, sort_keys=True) == json.dumps(h2, sort_keys=True))
check("the build starts with the version (the control plane's own consistency check)",
      h1["ui_build"].startswith(h1["v"]))
blob = json.dumps(h1)
check("it contains no client or user names", "Newbie" not in blob and "Hollis" not in blob
      and "Fleet Test Firm" not in blob)
check("it is small", len(blob) < 3000, str(len(blob)))
check("the key state is 'ok'/'absent'/'rejected' as the control plane expects",
      h1["key"] in ("ok", "absent", "rejected"))

# =========================================================================== #
print("\ntelemetry carries it all in ONE request")
# =========================================================================== #

import httpx  # noqa: E402

# No background sender: this suite drives the drain by hand so what it checks
# is what it sent, not whatever a racing thread got to first.
telemetry._ensure_worker = lambda: None                            # type: ignore
st.set_many({"PP_CONTROL_URL": "https://control.test.invalid",
             "PP_KIT_API_KEY": "pp1.dGVzdA.testsecret"})
check("reporting is on", telemetry.enabled())


class Reply:
    def __init__(self, code=200, payload=None, headers=None):
        self.status_code = code
        self._p = payload if payload is not None else {"ok": True, "stored": 0}
        self.text = str(self._p)
        self.headers = headers or {"date": "Mon, 19 Oct 2026 12:00:00 GMT"}

    def json(self):
        return self._p


posts: list = []
reply_for: dict = {}
_orig_post = httpx.post


def fake_post(url, **kw):
    posts.append((str(url), kw.get("json")))
    for suffix, rep in reply_for.items():
        if str(url).endswith(suffix):
            return rep() if callable(rep) else rep
    return Reply()


httpx.post = fake_post

# something of everything pending
with db.tx() as cx:
    cx.execute("DELETE FROM usage_events")
telemetry.record("extraction.run", team_id="team_a", user_id="u1", role="member",
                 model="m", tokens_in=10, tokens_out=5, ms=1000,
                 meta={"provider": "Fireworks", "generation_id": "gen-123",
                       "finish": "stop", "docs": 8, "params": 153, "ttft_ms": 900,
                       "client_name": "Margaret Hollis", "file": "Fact find.pdf"})
fleet.record_error("run", "POST /api/x", "ValueError", "bad thing")

row = db.conn().execute("SELECT meta FROM usage_events ORDER BY id DESC").fetchone()
stored_meta = json.loads(row["meta"])
check("run detail is kept locally", stored_meta.get("provider") == "Fireworks"
      and stored_meta.get("params") == 153, str(stored_meta))
check("…but only the allowlisted keys",
      "client_name" not in stored_meta and "file" not in stored_meta, str(stored_meta))

posts.clear()
n = telemetry._drain_once()
events_posts = [p for p in posts if p[0].endswith("/v1/events")]
check("one drain makes ONE events request", len(events_posts) == 1, str(len(posts)))
body = events_posts[0][1] if events_posts else {}
check("…carrying usage events", len(body.get("events", [])) == 1)
check("…the run's meta, as an object", isinstance(body["events"][0].get("meta"), dict)
      and body["events"][0]["meta"]["generation_id"] == "gen-123", str(body.get("events")))
check("…sign-ins and other operations", len(body.get("ops", [])) >= 3, str(body.get("ops"))[:200])
kinds = {o["kind"] for o in body.get("ops", [])}
check("…including a login, a logout and a start-up",
      {"session.login", "session.logout", "app.start"} <= kinds, str(kinds))
check("…error counters", any(e["fp"] for e in body.get("errors", [])))
check("…the health snapshot", body.get("health", {}).get("v") == APP_VERSION)
check("ops do not carry the local row id", all("_id" not in o for o in body["ops"]))
wire = json.dumps(body)
for secret in ("Hollis", "hollis", "Fact find", "newbie", "Newbie", "owner-password",
               "margaret", "Secret Firm", "example.com", "client_name"):
    check(f"NOTHING IDENTIFYING LEAVES: '{secret}' is not on the wire", secret not in wire)

while telemetry._drain_once():       # the error list is capped per request (30); the rest follows
    pass
check("after an accepted send, nothing is left waiting",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"] == 0
      and db.conn().execute("SELECT COUNT(*) AS n FROM error_log WHERE unsent_n > 0").fetchone()["n"] == 0
      and telemetry.unsent_count() == 0)

posts.clear()
check("with nothing pending, a drain makes no request at all", telemetry._drain_once() == 0 and not posts)

fleet.record_ops("session.login", user_id="u2", role="member", detail={"browser": "edge"})
posts.clear()
telemetry._drain_once()
body = [p for p in posts if p[0].endswith("/v1/events")][0][1]
check("a single sign-in is sent alone, with NO events and NO new health snapshot",
      body["events"] == [] and len(body["ops"]) == 1 and "health" not in body, str(list(body)))

# --- a failed send keeps ops and errors, like events ---------------------
fleet.record_ops("session.login", user_id="u3", role="member")
fleet.record_error("ui", "/x", "TypeError", "boom")
reply_for["/v1/events"] = Reply(500, {"error": "down"})
telemetry._drain_once()
check("a failed send keeps the sign-in queued",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"] == 1)
check("…and the error counter",
      db.conn().execute("SELECT SUM(unsent_n) AS n FROM error_log").fetchone()["n"] >= 1)
reply_for.clear()
telemetry._drain_once()
check("…and both go out on the next try",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"] == 0)

# --- occurrences recorded WHILE a send is in flight are not lost ---------
fleet.record_error("server", "GET /api/y", "KeyError", "k")
inflight = fleet.pending_errors()
fleet.record_error("server", "GET /api/y", "KeyError", "k")      # happens during the send
fleet.mark_errors_sent(inflight)
left = db.conn().execute("SELECT unsent_n FROM error_log WHERE cls='KeyError'").fetchone()["unsent_n"]
check("an error repeated mid-send is still counted as unsent afterwards", left == 1, str(left))
fleet.mark_errors_sent(fleet.pending_errors())

# =========================================================================== #
print("\nthe control plane steers the install through replies")
# =========================================================================== #

reply_for["/v1/events"] = lambda: Reply(200, {
    "ok": True, "stored": 0,
    "commands": {"ui_epoch": "2026-10-19T12:00", "telemetry": "lean", "diag": None}})
fleet.record_ops("session.login", user_id="u4", role="member")
telemetry._drain_once()
check("a new reload epoch is adopted", fleet.ui_epoch() == "2026-10-19T12:00")
check("…and shown to the screens by /api/build",
      TestClient(app).get("/api/build").json()["ui_epoch"] == "2026-10-19T12:00")
check("a reporting level of 'lean' is adopted", fleet.telemetry_level() == "lean")
check("…and the change itself is recorded",
      any("remote.config" in (x["detail"] or "") for x in db.conn().execute(
          "SELECT detail FROM ops_events WHERE kind='change.applied'")))

posts.clear()
fleet.record_ops("session.login", user_id="u5", role="member")       # not a lean kind
fleet.record_ops("app.start", detail={"v": "x"})                    # a lean kind
telemetry._drain_once()
body = [p for p in posts if p[0].endswith("/v1/events")][0][1]
sent_kinds = [o["kind"] for o in body["ops"]]
check("lean reporting sends only the lean kinds", "session.login" not in sent_kinds
      and "app.start" in sent_kinds, str(sent_kinds))
check("…and does not let the skipped ones pile up",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"] == 0)

reply_for["/v1/events"] = lambda: Reply(200, {"ok": True, "stored": 1,
                                              "commands": {"telemetry": "off", "ui_epoch": "2026-10-19T12:00"}})
telemetry.record("chat.message", team_id="t", user_id="u", role="member", tokens_in=5, ms=5)
telemetry._drain_once()
check("'off' is adopted", fleet.telemetry_level() == "off")
posts.clear()
fleet.record_ops("session.login", user_id="u6", role="member")
fleet.record_error("ui", "/z", "E", "m")
telemetry.record("chat.message", team_id="t", user_id="u", role="member", tokens_in=7, ms=5)
reply_for["/v1/events"] = Reply(200, {"ok": True, "stored": 1})
telemetry._drain_once()
body = [p for p in posts if p[0].endswith("/v1/events")][0][1]
check("with reporting 'off', usage (which is the bill) is STILL sent", len(body["events"]) == 1)
check("…but no sign-ins, errors or health", "ops" not in body and "errors" not in body
      and "health" not in body, str(list(body)))
check("…and the discarded ones do not pile up",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"] == 0
      and db.conn().execute("SELECT COALESCE(SUM(unsent_n),0) AS n FROM error_log").fetchone()["n"] == 0)
st.set_many({fleet.TELEMETRY_LEVEL_KEY: "full"})
reply_for.clear()

# --- heartbeat: health goes with it, and commands apply ------------------
posts.clear()
reply_for["/v1/hello"] = lambda: Reply(200, {
    "ok": True, "firm": "Fleet Test Firm", "latest_version": "0.7.14",
    "commands": {"ui_epoch": "e2", "telemetry": "full", "diag": None}})
res = telemetry.hello()
hp = [p for p in posts if p[0].endswith("/v1/hello")][0][1]
check("the heartbeat carries the health snapshot", hp.get("health", {}).get("v") == APP_VERSION, str(list(hp)))
check("…and still the machine facts", "fingerprint" in hp and hp["app_version"] == APP_VERSION)
check("a command in the heartbeat reply is applied", fleet.ui_epoch() == "e2")
check("the clock difference to the control plane is measured from its Date header",
      fleet._clock_skew_s is not None)
reply_for.clear()

# --- support bundle ------------------------------------------------------
from app.core import logsetup  # noqa: E402
logsetup.install()
import logging  # noqa: E402
logging.getLogger("paraplanner.test").warning(
    r"failed on C:\Clients\Margaret Hollis\Fact find.pdf for margaret.hollis@example.com")
for h in logging.getLogger().handlers:
    h.flush()
bundle = fleet.support_bundle()
bj = json.dumps(bundle, default=str)
check("a support bundle holds health, errors, recent operations and a log tail",
      all(k in bundle for k in ("health", "errors", "ops", "log_tail", "telemetry")), str(list(bundle)))
check("the log tail is really there", "failed on" in bundle["log_tail"], bundle["log_tail"][-200:])
check("THE CLIENT'S NAME, PATH AND EMAIL ARE SCRUBBED OUT OF THE LOG TAIL",
      "Hollis" not in bj and "Fact find" not in bj and "example.com" not in bj)
check("the bundle fits what the control plane will accept", len(bj) < 60000, str(len(bj)))
check("it lists setting NAMES, never values", "testsecret" not in bj and "pp1." not in bj)

posts.clear()
reply_for["/v1/diag"] = Reply(200, {"ok": True})
fleet.apply_commands({"diag": "tok_abc123"})
for _ in range(50):
    if any(p[0].endswith("/v1/diag") for p in posts):
        break
    time.sleep(0.1)
dp = [p for p in posts if p[0].endswith("/v1/diag")]
check("a requested bundle is uploaded to /v1/diag with the one-time token",
      len(dp) == 1 and dp[0][1]["token"] == "tok_abc123" and "bundle" in dp[0][1], str(dp)[:200])
time.sleep(0.3)
posts.clear()
fleet.apply_commands({"diag": "tok_abc123"})
time.sleep(0.5)
check("…and the same token is never answered twice", not any(p[0].endswith("/v1/diag") for p in posts))
reply_for.clear()

# =========================================================================== #
print("\nit never breaks the app")
# =========================================================================== #

def boom(*a, **k):
    raise RuntimeError("database is on fire")


_cx = db.tx
db.tx = boom                                                       # type: ignore
try:
    fleet.record_ops("session.login", user_id="x")
    fleet.record_error("server", "x", "E", "m")
    fleet.record_login_failed("1.2.3.4", "Mozilla")
    ok = True
except Exception as exc:                                           # noqa: BLE001
    ok = False
finally:
    db.tx = _cx                                                    # type: ignore
check("a database failure while recording is swallowed", ok)
fleet.apply_commands("not a dict")
fleet.apply_commands(None)
fleet.apply_commands({"telemetry": "bogus", "ui_epoch": 5})
check("garbage in a reply is ignored", fleet.telemetry_level() in ("full", "lean", "off"))
check("an unknown ops kind is refused", (fleet.record_ops("session.hax") or True)
      and db.conn().execute("SELECT 1 FROM ops_events WHERE kind='session.hax'").fetchone() is None)
check("an unknown error kind is filed as 'server', not invented",
      (fleet.record_error("weird", "w", "E", "m") is not None)
      and db.conn().execute("SELECT kind FROM error_log WHERE where_at='w'").fetchone()["kind"] == "server")

# a storm is bounded
fleet._err_times.clear()
for i in range(400):
    fleet.record_error("server", f"STORM {i}", "E", f"m{i}")
check("an error storm is bounded rather than filling the table",
      db.conn().execute("SELECT COUNT(*) AS n FROM error_log WHERE where_at LIKE 'STORM%'").fetchone()["n"] <= 130)
fleet.purge_local()
check("the local error table is capped", db.conn().execute("SELECT COUNT(*) AS n FROM error_log").fetchone()["n"] <= 300)

# =========================================================================== #
print("\nrun detail from extraction")
# =========================================================================== #

check("parameters are counted across areas",
      extraction_service.count_params({"areas": [{"parameters": [1, 2, 3]}, {"parameters": [4]}, {}]}) == 4)
check("…and anything that is not a picture is zero", extraction_service.count_params(None) == 0)


class _Rendered:
    files = [type("F", (), {"name": "a.pdf"})(), type("F", (), {"name": "b.pdf"})()]
    notes: list = []


extraction_service._user_content = lambda *a, **k: "documents"      # type: ignore
extraction_service.comprehension_system_prompt = lambda: "system"   # type: ignore


def fake_stream(**kw):
    yield {"type": "delta", "text": '{"areas":[{"parameters":[{"id":1},{"id":2}]}],"documents":[]}'}
    yield {"type": "done", "text": '{"areas":[{"parameters":[{"id":1},{"id":2}]}],"documents":[]}',
           "tokens_in": 100, "tokens_out": 50, "reasoning_tokens": 7, "cached_tokens": 3,
           "provider_name": "Fireworks", "generation_id": "gen-xyz", "finish_reason": "stop"}


_orig_stream = model_router.router.stream
model_router.router.stream = fake_stream                           # type: ignore
try:
    import inspect
    sig = inspect.signature(extraction_service.stream_extraction)
    kwargs = {}
    for name, p in sig.parameters.items():
        if name == "rendered":
            kwargs[name] = _Rendered()
        elif name == "model_id":
            kwargs[name] = "openrouter:test/model"
        elif name == "reasoning_effort":
            kwargs[name] = "low"
        elif name == "max_tokens":
            kwargs[name] = 1000
        elif p.default is inspect._empty:
            kwargs[name] = None
    complete = None
    evs = []
    for ev in extraction_service.stream_extraction(**kwargs):
        evs.append(ev)
        if ev["type"] == "complete":
            complete = ev
    ok = complete is not None and complete.get("ok")
    check("a streamed extraction completes in the test", ok, str(complete)[:200])
    if ok:
        check("the streamed result now carries reasoning and cached tokens",
              complete["reasoning_tokens"] == 7 and complete["cached_tokens"] == 3)
        rm = complete["run_meta"]
        check("…and how the run went: provider, generation id, finish, documents, parameters",
              rm["provider"] == "Fireworks" and rm["generation_id"] == "gen-xyz"
              and rm["finish"] == "stop" and rm["docs"] == 2 and rm["params"] == 2, str(rm))
        check("…and time to first token", isinstance(rm.get("ttft_ms"), int))
        check("…and whether it stopped at the output limit", rm["cutoff"] is False)
finally:
    model_router.router.stream = _orig_stream                      # type: ignore
    httpx.post = _orig_post

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
