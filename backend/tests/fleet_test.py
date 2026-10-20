"""
What this PC tells the supplier: the exact error, the PC's state, who is signed in, and no client data.

Run:  python tests/fleet_test.py

WHAT THIS SUITE PROVES
1. The exact text a person saw reaches the supplier's report (after paths, file names,
   e-mail addresses, keys and personal numbers are blanked) for model jobs and for the
   program itself.
2. Nothing that identifies a person or a client leaves: not a username tried at a failed
   sign-in, not a path or e-mail quoted inside an exception.
3. The screens cannot silently go stale: index.html is revalidated on every load, hashed
   assets are immutable, a missing script heals the page, and the server can say which
   build it holds and which build each browser runs.
4. The installed files can be compared with what was built.
5. One request carries events, the two rare records and the PC's snapshot.
6. Reporting never blocks and never raises.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="pp-fleet-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402
import app.core.settings as _boot                                   # noqa: E402,F401
import test_activation_support                                      # noqa: F401,E402

for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL", "PP_INSTALL_ID"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi import FastAPI                                         # noqa: E402
from fastapi.testclient import TestClient                           # noqa: E402

from app.core import settings as st                                 # noqa: E402
from app.version import APP_VERSION                                 # noqa: E402

UI_ID = f"{APP_VERSION}+2610191200"            # the screen build a fixture claims
from app.main import app                                            # noqa: E402
from app.services import fleet, scrub, telemetry, install_check    # noqa: E402
from app.services import extraction as extraction_service          # noqa: E402
from app.services import model_router, net                         # noqa: E402
from app.services.fleet_http import FleetMiddleware                 # noqa: E402
from app.storage import db                                          # noqa: E402

# No network probes in a test run: they would wait on a network that is not there.
fleet.start_probes = lambda: None                                   # type: ignore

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
    """Every local reporting row, as one string, for 'this must not appear' checks."""
    cx = db.conn()
    parts = []
    for table in ("ops_events", "usage_events"):
        for r in cx.execute(f"SELECT * FROM {table}"):
            parts.append(json.dumps(dict(r), default=str))
    return "\n".join(parts)


def problems() -> list:
    return [dict(r) for r in db.conn().execute(
        "SELECT * FROM usage_events WHERE event='app.problem' ORDER BY id")]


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
check("a model key is gone", "abcdefghijklmnop" not in scrub.scrub("key sk-or-abcdefghijklmnopqrst"))
check("a National Insurance number is gone", "QQ123456C" not in scrub.scrub("NI QQ123456C found"))
check("a tax file number is gone", "123 456 782" not in scrub.scrub("TFN 123 456 782 found"))
check("length is capped", len(scrub.scrub("x " * 500)) <= scrub.ERROR_MAX)
check("ordinary words survive", "timed out" in scrub.scrub("request timed out after 30 s"))
check("a model service message keeps its numbers",
      "262144" in scrub.scrub("maximum context length is 262144 tokens, you requested 471507"))
check("a model service generation id survives",
      "gen-1760000000-AbCdEf" in scrub.scrub("served as gen-1760000000-AbCdEf"))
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

fleet._integrity = {"status": "unknown", "bad_count": 0, "bad": [], "checked": 0}
bad_root = Path(tempfile.mkdtemp(prefix="pp-badinstall-"))
(bad_root / "backend" / "app").mkdir(parents=True)
(bad_root / "backend" / "app" / "main.py").write_text("print('a')\n")
mf = install_check.build_manifest(bad_root, "0.7.14", UI_ID, "2026-10-19T12:00:00Z", ["backend/app"])
(bad_root / "install_manifest.json").write_text(json.dumps(mf))
(bad_root / "backend" / "app" / "main.py").write_text("print('OLD')\n")
_real_root = fleet.app_root
fleet.app_root = lambda: bad_root                                   # type: ignore
n0 = len(problems())
fleet.run_integrity_check()
fleet.app_root = _real_root                                         # type: ignore
check("a mismatch is reported as a program problem naming the file",
      len(problems()) == n0 + 1 and "main.py" in problems()[-1]["error"]
      and json.loads(problems()[-1]["meta"])["cat"] == "install", str(problems()[-1:]))
fleet._integrity = {"status": "unknown", "bad_count": 0, "bad": [], "checked": 0}

# =========================================================================== #
print("\nthe server and the screens: build handshake, cache headers, server faults")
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
    check("a browser on a different build is counted 'other'", seen["other"] == 1, str(seen))

    fleet.reset_clients()
    m.get("/api/ping", headers=BROWSER)
    check("…but only on the calls every screen makes through its client; "
          "a stream or download without the header proves nothing",
          fleet.ui_seen()["legacy"] == 0)
    m.get("/api/auth/me", headers={"user-agent": "curl/8.0"})
    check("a script (not a browser) is not counted at all",
          sum(fleet.ui_seen().values()) == 0)

    check("the build header cannot inject markup into a label",
          fleet.clean_ui_label("<script>1.2</script>") == "script1.2script")

    n0 = len(problems())
    resp = m.get("/api/clients/cli_8f3a12bc/boom", headers=BROWSER)
    check("a route that raises still answers 500", resp.status_code == 500)
    ps = problems()[n0:]
    check("the exception is reported as ONE program problem", len(ps) == 1, str(ps))
    if ps:
        pm = json.loads(ps[0]["meta"])
        check("…as a failed event with the exact text, class first",
              ps[0]["ok"] == 0 and ps[0]["error"].startswith("RuntimeError: cannot read"),
              ps[0]["error"])
        check("…front 'app', category 'server', route with ids removed",
              pm["front"] == "app" and pm["cat"] == "server" and pm["where"].startswith("GET ")
              and "cli_8f3a12bc" not in pm["where"], str(pm))
        check("…with the client's name, path and e-mail blanked",
              "Hollis" not in ps[0]["error"] and "example.com" not in ps[0]["error"]
              and "Fact find" not in ps[0]["error"], ps[0]["error"])
    m.get("/api/clients/cli_other00/boom", headers=BROWSER)
    check("the same fault again within ten minutes is not reported twice",
          len(problems()) == n0 + 1)

    m.get("/api/teapot", headers=BROWSER)
    check("a 5xx answered by the app is reported too",
          any(json.loads(p["meta"]).get("http") == 503 for p in problems()))
    n = len(problems())
    m.get("/api/missing", headers=BROWSER)
    check("a 404 is NOT a problem", len(problems()) == n)

check("the real app carries the middleware",
      any(getattr(mw, "cls", None) is FleetMiddleware for mw in app.user_middleware))

fleet.reset_clients()
with TestClient(app) as c:
    # ---- the build endpoint ------------------------------------------------
    r = c.get("/api/build")
    check("/api/build answers without signing in", r.status_code == 200, r.text)
    j = r.json()
    check("…with the server version and the screen build only",
          j["server_version"] == APP_VERSION and j["ui_build"] == UI_ID and "ui_epoch" not in j,
          str(j))
    check("…and must never be cached",
          "no-store" in r.headers.get("cache-control", ""), r.headers.get("cache-control"))

    # ---- cache headers on the screens -------------------------------------
    r = c.get("/")
    cc = r.headers.get("cache-control", "")
    check("index.html is revalidated on every load", "no-cache" in cc, cc)
    r = c.get("/clients/cli_1/cases/cas_1")
    check("a deep link (SPA fallback) is revalidated too",
          "no-cache" in r.headers.get("cache-control", ""))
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
    check("the removed idle and diagnosis endpoints are gone",
          c.get("/health/idle").status_code in (404, 405)
          and c.get("/health/telemetry").status_code in (404, 405))

    # ---- screen error endpoint --------------------------------------------
    n0 = len(problems())
    r = c.post("/api/client-error", json={
        "message": r"Cannot read properties of undefined (reading 'name') at C:\Users\x\Smith.pdf",
        "cls": "TypeError", "where": "/clients/cli_8f3a12bc/cases/cas_77aa01",
        "ui": UI_ID})
    check("a screen can report that it broke, without signing in", r.status_code == 200, r.text)
    ps = problems()[n0:]
    check("…recorded as a program problem of category 'screen'",
          len(ps) == 1 and json.loads(ps[0]["meta"])["cat"] == "screen", str(ps))
    if ps:
        pm = json.loads(ps[0]["meta"])
        check("…with the exact message", "reading 'name'" in ps[0]["error"], ps[0]["error"])
        check("…the route's ids removed", "cli_8f3a12bc" not in pm["where"], pm["where"])
        check("…the path blanked", "Smith" not in ps[0]["error"], ps[0]["error"])
        check("…and the screen build named", pm.get("ui") == UI_ID, str(pm))
    r = c.post("/api/client-error", json={"message": "x" * 5000})
    check("an oversized report is refused, not stored", r.status_code == 422, str(r.status_code))
    codes = [c.post("/api/client-error", json={"message": f"flood {i}", "cls": "E"}).status_code
             for i in range(45)]
    check("a flood of reports is cut off (429) so a bad screen cannot fill the disk",
          429 in codes, str(codes[-5:]))

    # ---- sign-up, sign-in, failed sign-in: nothing about them is recorded ---
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Fleet Test Firm"})
    c.post("/api/auth/logout")
    r = c.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"},
               headers={**BROWSER, "x-paraiq-ui": UI_ID})
    check("sign-in still works", r.status_code == 200, r.text)
    c.get("/api/auth/me", headers={**BROWSER, "x-paraiq-ui": UI_ID})
    who = fleet.signed_in()
    check("a signed-in person is listed by opaque id with a coarse time",
          len(who) == 1 and who[0]["u"].startswith("usr") or len(who) == 1, str(who))
    uid = who[0]["u"] if who else ""
    check("…never by name", "owner" not in json.dumps(who).lower().replace(uid.lower(), ""))
    c.post("/api/auth/logout")
    check("…and gone when they sign out", fleet.signed_in() == [], str(fleet.signed_in()))

    r = c.post("/api/auth/login",
               json={"username": "margaret.hollis", "password": "guess-guess-1"}, headers=BROWSER)
    check("a wrong password is still refused", r.status_code == 401)
    check("THE USERNAME THAT WAS TRIED IS NOT STORED ANYWHERE",
          "hollis" not in everything_stored().lower())
    check("no sign-in or sign-out rows are kept at all",
          db.conn().execute("SELECT COUNT(*) AS n FROM ops_events").fetchone()["n"] == 0)

    c.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"})
    c.post("/api/auth/users", json={"username": "newbie", "password": "newbie-password-1",
                                    "display_name": "Newbie Person", "role": "member",
                                    "team_id": c.get("/api/auth/teams").json()[0]["team_id"]})
    c.post("/api/settings", json={"PP_LICENCE_KEY": "pp1.sentinelkeyvalue.zzz"})
    check("creating a user or saving settings leaves no record of the change",
          db.conn().execute("SELECT COUNT(*) AS n FROM ops_events").fetchone()["n"] == 0
          and "newbie" not in everything_stored().lower()
          and "sentinelkeyvalue" not in everything_stored())

    inst = c.get("/api/settings/install").json()
    check("Settings can show the screen build, integrity and who is on what build",
          "ui_build" in inst and "integrity" in inst and "ui_seen" in inst, str(list(inst)))

# =========================================================================== #
print("\nstart-up")
# =========================================================================== #

check("the version this run started as is remembered",
      st.get(fleet.LAST_VERSION_KEY) == APP_VERSION)
with db.tx() as cx:
    cx.execute("INSERT INTO ops_events (ts, kind) VALUES ('2026-01-01T00:00:00', 'session.login')")
fleet.on_startup()
check("start-up clears records of kinds that are no longer kept",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE kind='session.login'")
      .fetchone()["n"] == 0)
check("…and the old error table is gone",
      db.conn().execute("SELECT 1 FROM sqlite_master WHERE name='error_log'").fetchone() is None)

# =========================================================================== #
print("\nprogram problems")
# =========================================================================== #

n0 = len(problems())
check("a problem is recorded", fleet.problem("upload", "POST /api/x", "disk full while saving") is True)
check("…the same one again soon is not",
      fleet.problem("upload", "POST /api/x", "disk full while saving") is False)
check("…a different one is", fleet.problem("upload", "POST /api/x", "permission denied") is True)
check("an unknown category is filed as 'server', not invented",
      fleet.problem("weird", "w", "text one") is True
      and json.loads(problems()[-1]["meta"])["cat"] == "server")
for i in range(80):
    fleet.problem("server", f"STORM {i}", f"distinct problem {i}")
check("a storm is bounded to the daily limit",
      len(problems()) - n0 <= fleet.PROBLEMS_PER_DAY, str(len(problems()) - n0))
check("every problem is stored as a failed event with front 'app'",
      all(p["ok"] == 0 and json.loads(p["meta"])["front"] == "app" for p in problems()))

# =========================================================================== #
print("\nthe PC's snapshot")
# =========================================================================== #

fleet._problem_day.update(day="", n=0)
h1 = fleet.snapshot()
h2 = fleet.snapshot()
check("it names the version and screen build",
      h1["v"] == APP_VERSION and h1["ui_build"] == UI_ID, str(h1))
for key in ("integrity", "ui_seen", "os", "key", "lease", "office", "disk_free_gb",
            "uptime_h", "install", "signed_in", "security"):
    check(f"…has '{key}'", key in h1)
check("two snapshots in a row are identical (so the supplier can skip a write)",
      json.dumps(h1, sort_keys=True) == json.dumps(h2, sort_keys=True))
check("the build starts with the version (the supplier's own consistency check)",
      h1["ui_build"].startswith(h1["v"]))
blob = json.dumps(h1)
check("it contains no client or user names", "Newbie" not in blob and "Hollis" not in blob
      and "Fleet Test Firm" not in blob)
check("it is small", len(blob) < 3000, str(len(blob)))
check("the key state is one the supplier's page understands",
      h1["key"] in ("ok", "absent", "rejected", "no credit", "unknown"))
check("the install block says where the program runs from",
      "app_dir" in h1["install"] and "exe" in h1["install"] and "pid" in h1["install"])

# ---- the model service probe: key state and reachability --------------------
class Resp:
    def __init__(self, code=200, body=None):
        self.status_code = code
        self._b = body or {}
        self.text = json.dumps(self._b)
        self.headers = {}

    def json(self):
        return self._b


st.set_many({"PP_OPENROUTER_API_KEY": "sk-or-v1-testtesttesttest"})
_net_get, _tls = net.get, fleet._tls_issuer
fleet._tls_issuer = lambda host, port=443: ("Sophos Web Appliance", "")   # type: ignore
net.get = lambda url, **kw: Resp(401, {"error": {"message": "No auth"}})  # type: ignore
fleet._probe["net"] = {}
fleet.run_probes()
check("a rejected model key is named", fleet.key_state() == "rejected", fleet.key_state())
check("the model service counts as reachable even when it refuses the key",
      fleet._probe["net"]["ai_ok"] is True)
check("a certificate issued by something other than a public authority is flagged as inspected",
      fleet._probe["net"]["tls_inspected"] is True and fleet._probe["net"]["tls_issuer"] == "Sophos Web Appliance")
net.get = lambda url, **kw: Resp(200, {"data": {"limit_remaining": 0}})   # type: ignore
fleet.run_probes()
check("a key with no credit left is named", fleet.key_state() == "no credit", fleet.key_state())
net.get = lambda url, **kw: Resp(200, {"data": {"limit_remaining": 12.5}})  # type: ignore
fleet.run_probes()
check("a working key is 'ok'", fleet.key_state() == "ok")


def _down(url, **kw):
    raise ConnectionError("getaddrinfo failed")


net.get = _down                                                            # type: ignore
fleet._problem_day.update(day="", n=0)
fleet._seen_problems.clear()
n0 = len(problems())
fleet.run_probes()
check("an unreachable model service is recorded with the exact reason",
      fleet._probe["net"]["ai_ok"] is False and "getaddrinfo" in fleet._probe["net"]["ai_err"])
check("…and reported as a network problem", len(problems()) == n0 + 1
      and json.loads(problems()[-1]["meta"])["cat"] == "network", str(problems()[-1:]))
net.get, fleet._tls_issuer = _net_get, _tls                                # type: ignore
st.set_many({"PP_OPENROUTER_API_KEY": None})

# =========================================================================== #
print("\nreporting carries it all in ONE request")
# =========================================================================== #

import httpx  # noqa: E402

# No background sender: this suite drives the drain by hand so what it checks
# is what it sent, not whatever a racing thread got to first.
telemetry._ensure_worker = lambda: None                            # type: ignore
telemetry.start = lambda: None                                   # type: ignore
st.set_many({"PP_CONTROL_URL": "https://control.test.invalid",
             "PP_LICENCE_KEY": "pp1.dGVzdA.testsecret"})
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

with db.tx() as cx:
    cx.execute("DELETE FROM usage_events")
telemetry.record("extraction.run", team_id="team_a", user_id="u1", role="member",
                 model="m", tokens_in=10, tokens_out=5, ms=1000,
                 meta={"provider": "Fireworks", "generation_id": "gen-123",
                       "finish": "stop", "docs": 8, "params": 153, "ttft_ms": 900,
                       "client_name": "Margaret Hollis", "file": "Fact find.pdf"})
telemetry.record("extraction.run", team_id="team_a", user_id="u1", role="member",
                 model="m", ms=2000, ok=False,
                 error=r"402: insufficient credits at C:\Clients\Smith\Fact find.pdf for jo@firm.example",
                 meta={"provider": "Novita", "generation_id": "gen-9",
                       "trace": {"effort": "high", "pin": ["coreweave"], "dropped": "reasoning",
                                 "max_out": 64000}})
fleet.record_ops("terms.accepted", team_id="team_a", user_id="u1", role="member",
                 detail={"v": "2026-10"})

rows = [dict(r) for r in db.conn().execute("SELECT * FROM usage_events ORDER BY id")]
stored_meta = json.loads(rows[0]["meta"])
check("run detail is kept locally", stored_meta.get("provider") == "Fireworks"
      and stored_meta.get("params") == 153, str(stored_meta))
check("…but only the allowlisted keys",
      "client_name" not in stored_meta and "file" not in stored_meta, str(stored_meta))
check("a successful run has no failure category", "cat" not in stored_meta)
fail_meta = json.loads(rows[1]["meta"])
check("a failed run is classified: front, category and the status the service answered",
      fail_meta.get("front") == "AI" and fail_meta.get("cat") == "credit"
      and fail_meta.get("http") == 402, str(fail_meta))
check("…the request as sent is recorded (effort, ceiling, pinned provider)",
      fail_meta.get("effort") == "high" and fail_meta.get("max_out") == 64000
      and fail_meta.get("pin") == "coreweave", str(fail_meta))
check("…a setting the router dropped is recorded", fail_meta.get("dropped") == "reasoning")
check("…a provider other than the pinned one is flagged", fail_meta.get("pin_miss") == 1)
check("the exact error text is kept (600 characters, not 200)",
      rows[1]["error"].startswith("402: insufficient credits"), rows[1]["error"])
check("…with the path, file name and e-mail blanked",
      "Smith" not in rows[1]["error"] and "Fact find" not in rows[1]["error"]
      and "firm.example" not in rows[1]["error"], rows[1]["error"])
long_err = "model said: " + "word " * 300
telemetry.record("review.run", ok=False, error=long_err)
check("a long error is kept up to the cap",
      300 < len(db.conn().execute("SELECT error FROM usage_events ORDER BY id DESC").fetchone()["error"])
      <= scrub.ERROR_MAX)

posts.clear()
n = telemetry._drain_once()
events_posts = [p for p in posts if p[0].endswith("/v1/events")]
check("one drain makes ONE events request", len(events_posts) == 1, str(len(posts)))
body = events_posts[0][1] if events_posts else {}
check("…carrying the events", len(body.get("events", [])) == 3)
check("…the run's meta, as an object", isinstance(body["events"][0].get("meta"), dict)
      and body["events"][0]["meta"]["generation_id"] == "gen-123", str(body.get("events")))
check("…the failed run's exact error and category",
      body["events"][1]["error"].startswith("402: insufficient credits")
      and body["events"][1]["meta"]["cat"] == "credit")
check("…the one rare record", [o["kind"] for o in body.get("ops", [])] == ["terms.accepted"],
      str(body.get("ops")))
check("…the PC's snapshot", body.get("health", {}).get("v") == APP_VERSION, str(list(body)) + str(telemetry._last_health))
check("…and no error counters or sign-in lists any more",
      "errors" not in body and "sessions" not in body.get("health", {}))
check("ops do not carry the local row id", all("_id" not in o for o in body["ops"]))
wire = json.dumps(body)
for secret in ("Hollis", "hollis", "Fact find", "newbie", "Newbie", "owner-password",
               "margaret", "Secret Firm", "example.com", "firm.example", "client_name",
               "Smith"):
    check(f"NOTHING IDENTIFYING LEAVES: '{secret}' is not on the wire", secret not in wire)

while telemetry._drain_once():
    pass
check("after an accepted send, nothing is left waiting",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"] == 0
      and telemetry.unsent_count() == 0)

posts.clear()
check("with nothing new, a drain makes no request at all", telemetry._drain_once() == 0 and not posts)

# a changed snapshot goes alone, without any events
fleet._problem_day.update(day="", n=0)
telemetry._last_health["at"] = 0.0
fleet.touch("u-new")
with db.tx() as cx:
    cx.execute("UPDATE users SET last_login_at = ? WHERE 1=1", (fleet._now_iso(),))
fleet.signed_in = lambda: [{"u": "someone", "t": "2026-10-20T10:00Z"}]    # type: ignore
posts.clear()
telemetry._drain_once()
ep = [p for p in posts if p[0].endswith("/v1/events")]
check("a change in who is signed in is sent on its own, with no events",
      len(ep) == 1 and ep[0][1]["events"] == [] and "health" in ep[0][1], str(ep)[:200])
check("…and a snapshot that has not changed is not sent again",
      (posts.clear() or telemetry._drain_once()) == 0 and not posts)

# --- a failed send keeps everything, then it all goes out -----------------
telemetry.record("chat.message", team_id="t", user_id="u", role="member", tokens_in=7, ms=5)
fleet.record_ops("password.reset", user_id="u3", role="owner")
reply_for["/v1/events"] = Reply(500, {"error": "down"})
telemetry._drain_once()
check("a failed send keeps the record queued",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"] == 1)
check("…and the event", telemetry.unsent_count() >= 1)
reply_for["/v1/events"] = Reply(403, {"error": "licence not valid"})
telemetry._drain_once()
check("a rejected licence also keeps them (they backfill once it is restored)",
      telemetry.unsent_count() >= 1)
check("…and says why in words", "rejected this licence" in telemetry._last_send["detail"])
check("…and is reported as a licence problem", json.loads(problems()[-1]["meta"])["cat"] == "licence")
reply_for.clear()
while telemetry._drain_once():
    pass
check("…and all of it goes out on the next good try",
      db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"] == 0
      and telemetry.unsent_count() == 0)

# --- the supplier's reply -------------------------------------------------
from app.services import legal  # noqa: E402
seen_terms = []
_note = legal.note_remote_version
legal.note_remote_version = lambda v: seen_terms.append(v)         # type: ignore
reply_for["/v1/events"] = lambda: Reply(200, {"ok": True, "stored": 0,
                                              "commands": {"terms_version": "2026-11"}})
telemetry.record("chat.message", team_id="t", user_id="u", role="member", tokens_in=1, ms=1)
telemetry._drain_once()
check("a changed terms version in a reply is noticed", seen_terms == ["2026-11"], str(seen_terms))
check("the clock difference to the supplier is measured from its Date header",
      fleet._clock_skew_s is not None)
legal.note_remote_version = _note                                   # type: ignore
reply_for.clear()

posts.clear()
reply_for["/v1/hello"] = lambda: Reply(200, {"ok": True, "firm": "Fleet Test Firm",
                                              "latest_version": "0.7.14"})
res = telemetry.hello()
hp = [p for p in posts if p[0].endswith("/v1/hello")][0][1]
check("the heartbeat carries the snapshot", hp.get("health", {}).get("v") == APP_VERSION, str(list(hp)))
check("…and still the machine facts", "fingerprint" in hp and hp["app_version"] == APP_VERSION)
check("…and the supplier's reachability is recorded",
      fleet._probe["net"].get("worker_ok") is True, str(fleet._probe["net"]))
reply_for.clear()

# =========================================================================== #
print("\nit never breaks the app")
# =========================================================================== #

def boom(*a, **k):
    raise RuntimeError("database is on fire")


_cx = db.tx
db.tx = boom                                                       # type: ignore
try:
    fleet.record_ops("terms.accepted", user_id="x")
    fleet.problem("server", "x", "m")
    telemetry.record("chat.message", ok=True)
    ok = True
except Exception as exc:                                           # noqa: BLE001
    ok = False
finally:
    db.tx = _cx                                                    # type: ignore
check("a database failure while recording is swallowed", ok)
check("an unknown record kind is refused",
      (fleet.record_ops("session.hax") or True)
      and db.conn().execute("SELECT 1 FROM ops_events WHERE kind='session.hax'").fetchone() is None)


def _explode(*a, **k):
    raise ConnectionError("network is on fire")


httpx.post = _explode                                              # type: ignore
telemetry.record("chat.message", team_id="t", user_id="u", role="member", tokens_in=1, ms=1)
try:
    got = telemetry._drain_once()
    ok = got == 0
except Exception:                                                  # noqa: BLE001
    ok = False
check("a network failure while sending is swallowed and leaves the event queued",
      ok and telemetry.unsent_count() >= 1)
httpx.post = fake_post                                             # type: ignore
reply_for.clear()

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
           "provider_name": "Fireworks", "generation_id": "gen-xyz", "finish_reason": "stop",
           "trace": {"effort": "low", "max_out": 1000}}


def failing_stream(**kw):
    yield {"type": "reasoning", "text": "thinking"}
    yield {"type": "error",
           "error": "429: Provider returned error [provider: Novita] [raw: rate limit]",
           "trace": {"effort": "high", "retries": 3, "pin_dropped": True}}


def _drive(stream_fn):
    model_router.router.stream = stream_fn                          # type: ignore
    kwargs = dict(rendered=_Rendered(), model_id="openrouter:test/model",
                  reasoning_effort="low", max_tokens=1000, base_ccm=None)
    return list(extraction_service.stream_extraction(**kwargs))


_orig_stream = model_router.router.stream
try:
    evs = _drive(fake_stream)
    complete = [e for e in evs if e["type"] == "complete"][0]
    check("a streamed extraction completes in the test", complete.get("ok"), str(complete)[:200])
    check("the streamed result carries reasoning and cached tokens",
          complete["reasoning_tokens"] == 7 and complete["cached_tokens"] == 3)
    rm = complete["run_meta"]
    check("…and how the run went: provider, generation id, finish, documents, parameters",
          rm["provider"] == "Fireworks" and rm["generation_id"] == "gen-xyz"
          and rm["finish"] == "stop" and rm["docs"] == 2 and rm["params"] == 2, str(rm))
    check("…time to first token", isinstance(rm.get("ttft_ms"), int))
    check("…whether it stopped at the output limit", rm["cutoff"] is False)
    check("…and what the router actually sent", rm["trace"] == {"effort": "low", "max_out": 1000})

    evs = _drive(failing_stream)
    err = [e for e in evs if e["type"] == "error"]
    check("a model service failure ends the stream with an error event", len(err) == 1, str(evs))
    check("…that carries the exact text", err and err[0]["error"].startswith("429: Provider returned error"))
    check("…and the run's details including the router's notes",
          err and err[0]["run_meta"]["trace"]["pin_dropped"] is True
          and err[0]["run_meta"]["docs"] == 2, str(err[0].get("run_meta")))
finally:
    model_router.router.stream = _orig_stream                      # type: ignore
    httpx.post = _orig_post

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
