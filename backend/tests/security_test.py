"""The 0.7.22 security hardening, attacked the way an attacker would.

    python tests/security_test.py

Each section names the weakness it closes. Every check either makes the request an
attacker would make and asserts it fails, or makes the request a firm makes every
day and asserts it still works exactly as before -- both halves matter: a fix that
breaks the app is not a fix.

TO PROVE THIS SUITE CATCHES THE BUGS, put any one fix back the way it was:
  * main.py spa(): `candidate = _FRONTEND / full_path` with only is_file()  -> the
    file-read checks fail (settings.json and control.db come back)
  * render_layer._unzip_recursive(): `target = dest / member`              -> Zip Slip fails
  * routers/auth.login(): drop the login_guard lines                       -> lockout fails
  * services/auth._session_key(): return the token unchanged               -> session checks fail
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

_ROOT = tempfile.mkdtemp(prefix="pp-security-")
os.environ["PP_DATA_ROOT"] = _ROOT
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

import test_activation_support                     # noqa: E402,F401  (licenses this install)

for stray in ("PP_OPENROUTER_API_KEY", "PP_CONTROL_URL", "PP_RES_URL", "PP_ALLOWED_HOSTS"):
    os.environ.pop(stray, None)

import httpx                                       # noqa: E402
# Newer Starlette sends the test client's requests with httpx2 when it is installed,
# and that raises its own InvalidURL.
INVALID_URL = [httpx.InvalidURL]
try:
    import httpx2                                    # noqa: E402
    INVALID_URL.append(httpx2.InvalidURL)
except ImportError:
    pass
from fastapi.testclient import TestClient          # noqa: E402
from app.main import app, _FRONTEND                # noqa: E402
from app.core import security, settings as st      # noqa: E402
from app.services import auth                      # noqa: E402
from app.storage import db, paths                  # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f"\n         {str(detail)[:300]}" if detail else ""))


def from_ip(ip: str):
    """The app as it is seen from another address (a PC on the office network)."""
    async def asgi(scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            scope = dict(scope)
            scope["client"] = (ip, 50123)
        await app(scope, receive, send)
    return asgi


LAN = "192.168.1.50"

# A secret on disk where the file-read hole could reach it.
SECRET = "sk-SECRET-must-never-leave-" + os.urandom(4).hex()
st.set_many({"PP_TEST_CANARY": SECRET})

with TestClient(app) as boot:                       # runs the start-up events once
    pass

c = TestClient(app)
r = c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner"})
check("setup: the owner signs up", r.status_code == 200, r.text)
me = c.get("/api/auth/me").json()
OWNER_ID, OWNER_TEAM = me["user_id"], me["team_id"]

# =========================================================================== #
print("\n-- 1. the file-read hole (unauthenticated, any file on the PC) -------------")
# =========================================================================== #
anon = TestClient(app)
lan = TestClient(from_ip(LAN))
settings_file = str(st.SETTINGS_FILE)
control_db = str(db.DB_PATH)
if not _FRONTEND.is_dir():
    print("  (frontend/dist is not built: the file-serving checks need it -- npm run build)")
else:
    attempts = [
        "/" + settings_file.lstrip("/"),
        "//" + settings_file.lstrip("/"),
        "/" + control_db.lstrip("/"),
        "//" + control_db.lstrip("/"),
        "/../../backend/app/main.py",
        "/%2e%2e/%2e%2e/backend/app/main.py",
        "/..%2f..%2fbackend%2fapp%2fmain.py",
        "/assets/..%2f..%2f..%2fbackend%2fapp%2fmain.py",
        "/assets/%2e%2e/%2e%2e/%2e%2e/backend/app/main.py",
        "/etc/passwd", "//etc/passwd", "//etc/hostname",
        "/C:/Windows/win.ini", "/C:%5cWindows%5cwin.ini",
        "/%5c%5cattacker%5cshare%5cx", "//attacker/share/x",
        "/favicon.svg%00.txt",
    ]
    leaked = []
    sent_any = 0
    for a in attempts:
        for client in (anon, lan):
            try:
                rr = client.get(a)
            except tuple(INVALID_URL):
                # "//C:\Users\..." (a Windows path made into a protocol-relative
                # address) is not a request any browser can send: the HTTP client
                # refuses it before the app is reached. Nothing to defend against.
                continue
            sent_any += 1
            body = rr.content
            if (SECRET.encode() in body or b"SQLite format 3" in body
                    or b"APP_VERSION" in body or b"root:" in body
                    or b"def spa(" in body):
                leaked.append((a, rr.status_code))
    check("no path reaches settings.json, control.db, the app's code or system files",
          not leaked and sent_any >= len(attempts), (leaked, sent_any))
    # The same attempts made straight at the file finder, past the request gate:
    # each layer must hold on its own.
    from app import main as _main
    direct = ["/etc/passwd", settings_file, control_db, "../../backend/app/main.py",
              "..", "assets/../../backend/app/main.py", "C:/Windows/win.ini",
              "C:\\Windows\\win.ini", "\\\\attacker\\share\\x", "//attacker/share/x",
              "favicon.svg\x00.txt", ".env", "assets/.hidden"]
    got = [d for d in direct if _main._frontend_file(d) is not None]
    check("the file finder itself refuses every path outside the build", not got, got)
    check("…and finds a real built file", _main._frontend_file("favicon.svg") is not None)
    rr = anon.get("/favicon.svg")
    check("a real built file is still served", rr.status_code == 200 and b"<svg" in rr.content[:400],
          rr.status_code)
    rr = anon.get("/clients/cli_123/cases/case_9")
    check("a deep app address still opens the app (React Router owns it)",
          rr.status_code == 200 and b'<div id="root">' in rr.content)
    asset = next((_FRONTEND / "assets").glob("*.js"), None)
    if asset:
        rr = anon.get("/assets/" + asset.name)
        check("built scripts are still served, cached for a year",
              rr.status_code == 200 and "immutable" in rr.headers.get("cache-control", ""))
    rr = anon.get("/assets/index-doesnotexist.js")
    check("a stale page's missing script still gets the self-heal script",
          rr.status_code == 200 and b"pp_heal" in rr.content)

# =========================================================================== #
print("\n-- 2. ids that would leave their folder ------------------------------------")
# =========================================================================== #
# Names Windows cannot hold (0.7.22 round 4): on Linux they were legal, so a route
# given one answered 404 there and crashed (500) on the owner's PC.
WINDOWS_BAD = ('"', "<", ">", "|", "?", "*", 'a"b', "a<b", "a>b", "a|b", "a?b", "a*b",
               '" ; DROP TABLE users; --', "cli_1.", "con", "NUL", "nul.zip", "COM1",
               "lpt9.json", "Aux.txt", "prn")
for bad in ("..", ".", "", "a/b", "a\\b", "C:", "x\x00y", " lead", "trail ") + WINDOWS_BAD:
    try:
        security.safe_segment(bad)
        check(f"safe_segment refuses {bad!r}", False)
    except security.UnsafeName:
        check(f"safe_segment refuses {bad!r}", True)
for good in ("cli_1a2b3c4d5e", "case_0f9e8d7c6b", "team_ab12cd34ef", "chat_0123456789",
             "firm", "Default", "manual_backup_20260101-2", "rev_20261201120000_ab12",
             "console_1", "nullable", "com10", "a.b", "my case 2026"):
    check(f"safe_segment keeps a real id {good!r}", security.safe_segment(good) == good)
try:
    paths.case_dir("firm", OWNER_TEAM, "..", "..")
    check("paths refuse to build a client path from '..'", False)
except ValueError:
    check("paths refuse to build a client path from '..'", True)
rr = c.get("/api/clients/%2e%2e/cases")
check("a client id of '..' in a URL is a plain 404 (or refused), never a 500",
      rr.status_code in (400, 404), rr.status_code)
rr = c.get("/api/clients", params={"team": "../../.."})
check("an owner's team=../.. is refused, never a 500", rr.status_code in (400, 404), rr.status_code)
rr = c.get("/api/chat/sessions/..")
check("a chat id of '..' is refused, never a 500", rr.status_code in (400, 404, 405), rr.status_code)

# =========================================================================== #
print("\n-- 3. uploads -----------------------------------------------------------")
# =========================================================================== #
adv = c.post("/api/advisors", json={"name": "Ann"}).json()["advisor_id"]
cid = c.post("/api/clients", json={"display_name": "Alex", "advisor_id": adv}).json()["client_id"]
case = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "FY"}).json()["case_id"]
up_url = f"/api/clients/{cid}/cases/{case}/upload"
up_dir = paths.case_uploads(st.get("PP_FIRM", "firm"), OWNER_TEAM, cid, case)

rr = c.post(up_url, files=[("files", ("Fact find 2024.pdf", b"%PDF-1.4 x", "application/pdf"))])
check("an ordinary file uploads under its own name",
      rr.status_code == 200 and rr.json()["uploaded"] == ["Fact find 2024.pdf"], rr.text)
rr = c.post(up_url, files=[("files", ("../../../../escape.txt", b"x", "text/plain"))])
check("a name with ../ is saved INSIDE the case, as its bare name",
      rr.status_code == 200 and (up_dir / "escape.txt").is_file()
      and not (Path(_ROOT) / "escape.txt").exists(), rr.text)
rr = c.post(up_url, files=[("files", ("..\\..\\win.txt", b"x", "text/plain"))])
check("a Windows-style ..\\ name is saved inside the case too",
      rr.status_code == 200 and rr.json()["uploaded"] == ["win.txt"], rr.text)
rr = c.post(up_url, files=[("files", ("CON.pdf", b"x", "application/pdf"))])
check("a Windows device name is made safe (CON.pdf -> _CON.pdf)",
      rr.status_code == 200 and rr.json()["uploaded"] == ["_CON.pdf"], rr.text)
rr = c.post(up_url, files=[("files", ("notes 10:30.txt", b"x", "text/plain"))])
check("a ':' (a hidden NTFS stream) is made safe",
      rr.status_code == 200 and rr.json()["uploaded"] == ["notes 10_30.txt"], rr.text)
before = sorted(p.name for p in up_dir.iterdir())
rr = c.post(up_url, files=[("files", ("ok.pdf", b"x", "application/pdf")),
                           ("files", ("setup.exe", b"MZ", "application/octet-stream"))])
check("a program is refused", rr.status_code == 400 and "program" in rr.text, rr.text)
check("…and nothing in that batch was saved", sorted(p.name for p in up_dir.iterdir()) == before)
_real_max = security.MAX_UPLOAD_BYTES
security.MAX_UPLOAD_BYTES = 1500
rr = c.post(up_url, files=[("files", ("big.pdf", b"x" * 5000, "application/pdf"))])
security.MAX_UPLOAD_BYTES = _real_max
check("a file over the size limit is refused (413)", rr.status_code == 413, rr.status_code)
check("…and leaves no partial file behind",
      not any(p.name.startswith("big.pdf") for p in up_dir.iterdir()),
      [p.name for p in up_dir.iterdir()])

# =========================================================================== #
print("\n-- 4. Zip Slip and zip bombs -----------------------------------------------")
# =========================================================================== #
from app.services import render_layer                # noqa: E402

work = Path(tempfile.mkdtemp(prefix="pp-zip-"))
outside = work / "OUTSIDE.txt"
dest = work / "a" / "b" / "pack"
dest.mkdir(parents=True)
inner = io.BytesIO()
with zipfile.ZipFile(inner, "w") as z:
    z.writestr("../../../inner-escape.txt", "x")
    z.writestr("nested ok.txt", "fine")
zp = work / "pack.zip"
with zipfile.ZipFile(zp, "w") as z:
    z.writestr("../../../OUTSIDE.txt", "pwned")
    z.writestr("/abs-escape.txt", "pwned")
    z.writestr("C:/drive-escape.txt", "pwned")
    z.writestr("..\\..\\..\\win-escape.txt", "pwned")
    z.writestr("folder/Fact find.pdf", "%PDF")
    z.writestr("folder/./sub/../sub2/x.txt", "dots")
    z.writestr("CON.txt", "device")
    z.writestr("inner.zip", inner.getvalue())
render_layer._unzip_recursive(zp, dest)
escaped = [p for p in work.rglob("*") if p.is_file() and dest not in p.parents
           and p != zp]
check("nothing from the zip was written outside its folder", not escaped and not outside.exists(),
      escaped)
check("ordinary entries unpack exactly as before",
      (dest / "folder" / "Fact find.pdf").read_text() == "%PDF")
check("a nested zip still unpacks (its safe entries)", (dest / "inner" / "nested ok.txt").is_file())
check("a device name inside a zip is made safe", (dest / "_CON.txt").is_file(),
      sorted(p.name for p in dest.rglob("*")))

bomb = work / "bomb.zip"
with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as z:
    z.writestr("zeros.bin", b"\0" * (3 * 1024 * 1024))
_real = render_layer.UNZIP_MAX_BYTES
render_layer.UNZIP_MAX_BYTES = 1024 * 1024
try:
    render_layer._unzip_recursive(bomb, work / "bomb-out")
    check("a zip that unpacks past the limit is stopped", False)
except render_layer.ArchiveTooLarge as e:
    check("a zip that unpacks past the limit is stopped, with a sentence for the adviser",
          "GB" in str(e) and "bomb.zip" in str(e), str(e))
finally:
    render_layer.UNZIP_MAX_BYTES = _real
deep = b""
leaf = io.BytesIO()
with zipfile.ZipFile(leaf, "w") as z:
    z.writestr("leaf.txt", "x")
deep = leaf.getvalue()
for i in range(render_layer.UNZIP_MAX_DEPTH + 2):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(f"level{i}.zip", deep)
    deep = b.getvalue()
(work / "deep.zip").write_bytes(deep)
try:
    render_layer._unzip_recursive(work / "deep.zip", work / "deep-out")
    check("zips nested too deep are stopped", False)
except render_layer.ArchiveTooLarge:
    check("zips nested too deep are stopped", True)

# =========================================================================== #
print("\n-- 5. guessing passwords ------------------------------------------------")
# =========================================================================== #
security.login_guard.reset()
c.post("/api/auth/users", json={"username": "maya", "password": "maya-first-pw1",
                                "display_name": "Maya", "role": "member", "team_id": OWNER_TEAM})
g = TestClient(from_ip("10.0.0.9"))
codes = [g.post("/api/auth/login", json={"username": "maya", "password": f"wrong-guess-{i}"}).status_code
         for i in range(5)]
check("five wrong passwords are each refused (401)", codes == [401] * 5, codes)
rr = g.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"})
check("the sixth try is paused (429) -- even with the right password",
      rr.status_code == 429 and "paused" in rr.json()["detail"] and rr.headers.get("retry-after"),
      rr.text)

def quickest(send, tries=3):
    """The fastest of a few, so a busy PC (other suites, a virus scanner) is not measured."""
    times = []
    for _ in range(tries):
        t0 = time.perf_counter()
        send()
        times.append(time.perf_counter() - t0)
    return min(times)


check("a paused guess costs no password hashing (answers at once)",
      quickest(lambda: g.post("/api/auth/login", json={"username": "maya", "password": "x" * 20})) < 0.15)
rr = TestClient(from_ip("10.0.0.10")).post("/api/auth/login",
                                            json={"username": "maya", "password": "maya-first-pw1"})
check("…but Maya on another PC signs in normally (a guesser cannot lock her out)",
      rr.status_code == 200, rr.text)
rr = TestClient(from_ip("10.0.0.9")).post("/api/auth/login",
                                           json={"username": "owner", "password": "owner-password-1"})
check("…and another user ID on the guesser's PC is unaffected", rr.status_code == 200, rr.text)
for k in list(security.login_guard._locked):
    security.login_guard._locked[k] = time.monotonic() - 1      # fifteen minutes pass
rr = g.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"})
check("the pause ends by itself", rr.status_code == 200, rr.text)
security.login_guard.reset()
spray = TestClient(from_ip("10.0.0.11"))
for i in range(30):
    spray.post("/api/auth/login", json={"username": f"user{i}", "password": "Winter2026!"})
rr = spray.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"})
check("thirty wrong sign-ins across many user IDs pause that PC", rr.status_code == 429, rr.text)
security.login_guard.reset()
t_unknown = quickest(lambda: anon.post("/api/auth/login", json={"username": "nobody-here", "password": "whatever-123"}))
t_known = quickest(lambda: anon.post("/api/auth/login", json={"username": "maya", "password": "whatever-123"}))
check("an unknown user ID takes as long as a wrong password (names cannot be probed)",
      t_unknown > t_known * 0.5, f"{t_unknown:.3f}s vs {t_known:.3f}s")
security.login_guard.reset()

# =========================================================================== #
print("\n-- 6. stored passwords --------------------------------------------------")
# =========================================================================== #
row = db.conn().execute("SELECT password_hash FROM users WHERE username='maya'").fetchone()
check("new passwords are hashed with 600,000 rounds", row["password_hash"].split("$")[1] == "600000")
import hashlib, secrets as _s                        # noqa: E401,E402
salt = _s.token_bytes(16)
old = "pbkdf2_sha256$260000$" + salt.hex() + "$" + hashlib.pbkdf2_hmac(
    "sha256", b"an-old-short", salt, 260000).hex()
with db.tx() as cx:
    cx.execute("INSERT INTO users (user_id, username, display_name, password_hash, team_id, role,"
               " status, created_at) VALUES ('usr_legacy','legacy','Legacy',?,?,'member','active',?)",
               (old, OWNER_TEAM, db.now_iso()))
rr = TestClient(app).post("/api/auth/login", json={"username": "legacy", "password": "an-old-short"})
check("a password stored the old way (260,000 rounds, 12 chars) still signs in", rr.status_code == 200, rr.text)
row = db.conn().execute("SELECT password_hash FROM users WHERE username='legacy'").fetchone()
check("…and is quietly re-hashed at 600,000", row["password_hash"].split("$")[1] == "600000")
rr = TestClient(app).post("/api/auth/login", json={"username": "legacy", "password": "an-old-short"})
check("…and still signs in afterwards", rr.status_code == 200, rr.text)

print("\n-- 7. choosing a password -------------------------------------------------")
for pw, why in (("short-pw1", "fewer than 10 characters"), ("password123", "a common password"),
                ("1234567890", "a run of keys"), ("aaaaaaaaaaaa", "one character"),
                ("newperson1", "the user ID plus a digit"), ("x" * 300, "longer than 256")):
    rr = c.post("/api/auth/users", json={"username": "newperson", "password": pw,
                                          "display_name": "N", "role": "member", "team_id": OWNER_TEAM})
    check(f"refused: {why}", rr.status_code == 400, rr.text)
rr = c.post("/api/auth/users", json={"username": "newperson", "password": "harbour-lights-42",
                                      "display_name": "N", "role": "member", "team_id": OWNER_TEAM})
check("accepted: an ordinary passphrase", rr.status_code == 200, rr.text)
check("the policy explains itself in a sentence",
      auth.password_problem("password123") and "guess" in auth.password_problem("password123"))

# =========================================================================== #
print("\n-- 8. sessions -----------------------------------------------------------")
# =========================================================================== #
s1 = TestClient(app)
s1.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"})
from app.routers.auth import COOKIE_NAME            # noqa: E402
tok = s1.cookies.get(COOKIE_NAME)
stored = [r["token"] for r in db.conn().execute("SELECT token FROM sessions").fetchall()]
check("the database holds no session token, only hashes",
      tok not in stored and all(t.startswith("h1$") for t in stored), stored[:3])
check("the session works", s1.get("/api/auth/me").status_code == 200)
thief = TestClient(app)
thief.cookies.set(COOKIE_NAME, auth._session_key(tok))
check("a stored hash, copied out of control.db, does not sign anyone in",
      thief.get("/api/auth/me").status_code == 401)

legacy_tok = "legacy-raw-token-" + _s.token_urlsafe(16)
with db.tx() as cx:
    cx.execute("INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
               (legacy_tok, OWNER_ID, db.now_iso(), db.session_expiry()))
n = auth.migrate_sessions()
check("start-up converts a session stored the old way", n == 1 and
      db.conn().execute("SELECT 1 FROM sessions WHERE token=?", (legacy_tok,)).fetchone() is None)
old_browser = TestClient(app)
old_browser.cookies.set(COOKIE_NAME, legacy_tok)
check("…and the browser that held it is STILL signed in (nobody is signed out by the update)",
      old_browser.get("/api/auth/me").status_code == 200)

key = auth._session_key(tok)
seen_before = db.conn().execute("SELECT last_seen FROM sessions WHERE token=?", (key,)).fetchone()[0]
for _ in range(5):
    s1.get("/api/auth/me")
seen_after = db.conn().execute("SELECT last_seen FROM sessions WHERE token=?", (key,)).fetchone()[0]
check("ordinary requests do not write to the database each time", seen_before == seen_after)
with db.tx() as cx:
    cx.execute("UPDATE sessions SET last_seen=? WHERE token=?",
               ((datetime.now(timezone.utc) - timedelta(hours=11)).isoformat(), key))
check("eleven quiet hours: still signed in", s1.get("/api/auth/me").status_code == 200)
with db.tx() as cx:
    cx.execute("UPDATE sessions SET last_seen=? WHERE token=?",
               ((datetime.now(timezone.utc) - timedelta(hours=13)).isoformat(), key))
check("thirteen quiet hours: signed out", s1.get("/api/auth/me").status_code == 401)
check("…and the session row is gone", db.conn().execute(
    "SELECT 1 FROM sessions WHERE token=?", (key,)).fetchone() is None)

planted = TestClient(app)
planted.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"})
first = planted.cookies.get(COOKIE_NAME)
other = TestClient(app)
other.cookies.set(COOKIE_NAME, first)
planted.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"})
check("signing in again issues a new session", planted.cookies.get(COOKIE_NAME) != first)
check("…and the one held before stops working everywhere",
      other.get("/api/auth/me").status_code == 401)

# =========================================================================== #
print("\n-- 9. who may manage whom ------------------------------------------------")
# =========================================================================== #
team2 = c.post("/api/auth/teams", json={"name": "Team Two"}).json()["team_id"]
c.post("/api/auth/users", json={"username": "tadmin", "password": "team-admin-pw-1",
                                "display_name": "TA", "role": "team_admin", "team_id": team2})
c.post("/api/auth/users", json={"username": "tadmin2", "password": "team-admin-pw-2",
                                "display_name": "TA2", "role": "team_admin", "team_id": team2})
c.post("/api/auth/users", json={"username": "tmember", "password": "team-member-pw-1",
                                "display_name": "TM", "role": "member", "team_id": team2})
ids = {u["username"]: u["user_id"] for u in c.get("/api/auth/users").json()}
auth.set_user_team(OWNER_ID, team2)                  # the owner working inside Team Two
ta = TestClient(app)
ta.post("/api/auth/login", json={"username": "tadmin", "password": "team-admin-pw-1"})
rr = ta.post(f"/api/auth/users/{OWNER_ID}/password", json={"password": "hijacked-owner-1"})
check("a team admin cannot reset the OWNER's password, even in the same team", rr.status_code == 403, rr.text)
rr = ta.post(f"/api/auth/users/{OWNER_ID}/status", params={"status": "disabled"})
check("…or disable the owner", rr.status_code == 403, rr.text)
rr = ta.post(f"/api/auth/users/{ids['tadmin2']}/password", json={"password": "hijacked-admin-1"})
check("…or reset another team admin", rr.status_code == 403, rr.text)
rr = ta.post(f"/api/auth/users/{ids['tmember']}/password", json={"password": "temporary-pw-99"})
check("a team admin still resets a member of their team", rr.status_code == 200, rr.text)
rr = ta.post(f"/api/auth/users/{ids['tmember']}/status", params={"status": "disabled"})
check("…and still disables one", rr.status_code == 200, rr.text)
rr = ta.post(f"/api/auth/users/{ids['tadmin']}/password", json={"password": "my-own-new-pw-1"})
check("your own password is not changed without the current one", rr.status_code == 400, rr.text)
rr = c.post(f"/api/auth/users/{ids['tadmin']}/password", json={"password": "owner-sets-this-1"})
check("the owner still resets a team admin", rr.status_code == 200, rr.text)
auth.set_user_team(OWNER_ID, OWNER_TEAM)

# =========================================================================== #
print("\n-- 10. what answers without signing in ---------------------------------")
# =========================================================================== #
rr = lan.get("/config")
check("/config is refused to the network", rr.status_code == 401, rr.status_code)
check("…and names no folder", "data_root" not in rr.text and _ROOT not in rr.text)
check("/config still answers on this PC", anon.get("/config").status_code == 200)
rr = lan.get("/health")
check("/health tells the network only that the app is up", rr.json() == {"status": "ok"}, rr.text)
rr = anon.get("/health").json()
check("…and still tells this PC the version (the updater needs it)", rr.get("version") and "ui_build" in rr)
check("/health/res is refused to the network", lan.get("/health/res").status_code == 401)
check("/health/conversion is refused to the network", lan.get("/health/conversion").status_code == 401)
check("/api/models needs a sign-in", anon.get("/api/models").status_code == 401)
check("/api/auth/state still answers (the sign-in screen needs it)",
      lan.get("/api/auth/state").status_code == 200)
check("/api/activation/state still answers", lan.get("/api/activation/state").status_code == 200)
codes = [lan.post("/api/client-error", json={"message": "x", "cls": "E"}).status_code for _ in range(12)]
check("/api/client-error takes at most ten a minute from one PC", codes.count(429) == 2, codes)
security.forgot_limiter.reset()
codes = [lan.post("/api/auth/forgot/request").status_code for _ in range(4)]
check("a PC may ask for an owner reset at most three times an hour", codes[3] == 429, codes)
from app.services import activation as _act       # noqa: E402
res = _act.activate("pp1.x.y", "http://evil.example.com")
check("activation refuses a plain-http address (the licence key is a credential)",
      res.get("ok") is False and "https" in res.get("detail", ""), res)
check("…but allows https and this PC's own http (a developer's service)",
      _act._secure_address("https://control.example.com") and _act._secure_address("http://127.0.0.1:9"))

# =========================================================================== #
print("\n-- 11. other websites, and other names for this PC --------------------")
# =========================================================================== #
rr = anon.get("/api/auth/state", headers={"host": "attacker.example.com"})
check("a request for an internet name this PC does not have is refused (DNS rebinding)",
      rr.status_code == 421, rr.status_code)
for h in ("localhost:8000", "127.0.0.1:8000", "192.168.1.20:8000", "[::1]:8000",
          "reception-pc:8000", "reception-pc.local:8000", "pc01.firm.lan", "testserver"):
    rr = anon.get("/api/auth/state", headers={"host": h})
    check(f"the PC's ordinary addresses still work: {h}", rr.status_code == 200, rr.status_code)
st.set_many({"PP_ALLOWED_HOSTS": "paraiq.firm.co.uk"})
rr = anon.get("/api/auth/state", headers={"host": "paraiq.firm.co.uk:8000"})
check("a name the owner adds under Network names works", rr.status_code == 200, rr.status_code)
rr = c.post("/api/settings/network", json={"names": "http://bad"})
check("Network names refuses an address in place of a name", rr.status_code == 400, rr.text)
rr = c.post("/api/settings/network", json={"names": "paraiq.firm.co.uk, office-pc"})
check("Network names saves names", rr.status_code == 200 and rr.json()["names"] == ["paraiq.firm.co.uk", "office-pc"], rr.text)
member = TestClient(app)
member.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"})
check("Network names is owner-only", member.get("/api/settings/network").status_code == 403)
st.set_many({"PP_ALLOWED_HOSTS": None})

rr = anon.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"},
               headers={"origin": "https://evil.example"})
check("a sign-in posted from another website is refused (CSRF)", rr.status_code == 403, rr.text)
rr = c.post("/api/advisors", json={"name": "Planted"}, headers={"origin": "https://evil.example"})
check("…so is any change posted from another website with a signed-in cookie", rr.status_code == 403)
rr = c.post("/api/advisors", json={"name": "Planted"}, headers={"origin": "null"})
check("…and from a sandboxed frame (Origin: null)", rr.status_code == 403)
rr = c.post("/api/advisors", json={"name": "Legit"}, headers={"origin": "http://testserver"})
check("the app's own page still changes things", rr.status_code == 200, rr.text)
rr = c.post("/api/advisors", json={"name": "Legit 2"})
check("a request with no Origin (the desktop pets, a script on this PC) still works", rr.status_code == 200)
rr = c.post("/api/advisors", json={"name": "Dev"}, headers={"origin": "http://localhost:5173"})
check("the Vite dev server is still allowed", rr.status_code == 200, rr.text)
rr = c.get("/api/auth/me", headers={"origin": "https://evil.example"})
check("reading is not blocked by the Origin rule (CORS already covers reads)", rr.status_code == 200)

# =========================================================================== #
print("\n-- 12. what the browser is told -----------------------------------------")
# =========================================================================== #
rr = anon.get("/api/auth/state")
check("every response says nosniff", rr.headers.get("x-content-type-options") == "nosniff")
check("…and may be framed only by this app", rr.headers.get("x-frame-options") == "SAMEORIGIN")
check("…and sends no address to other sites", rr.headers.get("referrer-policy") == "same-origin")
check("…and has no camera, microphone or location", "microphone=()" in rr.headers.get("permissions-policy", ""))
if _FRONTEND.is_dir():
    rr = anon.get("/")
    csp = rr.headers.get("content-security-policy", "")
    check("the page carries a Content-Security-Policy", "default-src 'self'" in csp, csp)
    check("…that loads no image from another site", "img-src 'self' data: blob:" in csp, csp)
    check("…that connects to nowhere else", "connect-src 'self'" in csp, csp)
    check("…that runs no inline script except the page's own start-up check, by hash",
          "'unsafe-inline'" not in csp.split("script-src", 1)[1].split(";", 1)[0]
          and "'sha256-" in csp, csp)
    import base64, re as _re                          # noqa: E401,E402
    page = (_FRONTEND / "index.html").read_text(encoding="utf-8")
    inline = _re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", page, _re.S)
    want = ["'sha256-" + base64.b64encode(hashlib.sha256(b.encode()).digest()).decode() + "'" for b in inline]
    check("…and that hash is the hash of the script actually in the page",
          inline and all(w in csp for w in want), (want, csp))
    check("JSON answers carry no page policy (it would mean nothing there)",
          "content-security-policy" not in anon.get("/api/auth/state").headers)

# =========================================================================== #
print("\n-- 12b. oversized and malformed requests ----------------------------------")
# =========================================================================== #
security.login_guard.reset()
big = json.dumps({"username": "a", "password": "b" * (30 * 1024 * 1024)})
t0 = time.perf_counter()
rr = anon.post("/api/auth/login", content=big, headers={"content-type": "application/json"})
check("a 30 MB request is refused at the door (413), not read", rr.status_code == 413
      and time.perf_counter() - t0 < 3, (rr.status_code, rr.text[:120]))
check("…with a sentence, not code", "larger than ParaIQ accepts" in rr.text, rr.text[:200])


def _chunks():
    for _ in range(30):
        yield b"x" * (1024 * 1024)


rr = anon.post("/api/auth/login", content=_chunks(), headers={"content-type": "application/json"})
check("…and so is one that does not say its size (sent in pieces)", rr.status_code == 413,
      (rr.status_code, rr.text[:120]))
rr = anon.post(up_url, files=[("files", ("a.pdf", b"x" * (200 * 1024), "application/pdf"))])
check("a file upload from someone not signed in is refused before it is written", rr.status_code == 413,
      (rr.status_code, rr.text[:120]))
rr = c.post(up_url, files=[("files", ("ok2.pdf", b"x" * (200 * 1024), "application/pdf"))])
check("…while a signed-in upload of the same file works", rr.status_code == 200, rr.text[:120])
rr = anon.post("/api/auth/login", json={"username": "a" * 1000, "password": "x"})
check("an over-long user ID gets a sentence, not '422'",
      rr.status_code == 422 and rr.json()["detail"].startswith("The user ID is too long"), rr.text[:200])
rr = anon.post("/api/auth/login", json={"username": "a", "password": "SENTINEL" + "p" * 5000})
check("…and the value sent is never echoed back", "SENTINEL" not in rr.text, rr.text[:200])
rr = anon.post("/api/auth/login", content=b"{{{not json", headers={"content-type": "application/json"})
check("a body that is not JSON gets a sentence", rr.status_code == 422 and "could not be read" in rr.text,
      rr.text[:200])
rr = c.patch(f"/api/clients/{cid}", json={"status": ""})
check("a client change with an impossible status is refused", rr.status_code == 422, rr.status_code)
rr = c.get(f"/api/clients/{cid}")
check("…and the client still opens (it used to be saved and break every screen)",
      rr.status_code == 200 and rr.json().get("status") == "active", rr.text[:160])
rr = c.get("/api/clients", params={"team": "team_doesnotexist"})
check("an owner naming a team that does not exist gets 404, not a server error", rr.status_code == 404)
rr = c.post("/api/advisors", params={"team": "team_doesnotexist"}, json={"name": "x"})
check("…on every route that takes a team", rr.status_code == 404, rr.status_code)

# =========================================================================== #
print("\n-- 13. nothing on screen is an estimate ---------------------------------")
# =========================================================================== #
src = (Path(_paths.__file__).resolve().parent.parent / "app" / "services" / "readiness.py").read_text(encoding="utf-8")
code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
check("the review's status line no longer says 'tokens est'", "tokens est" not in code)
check("…it still names what is being reviewed",
      "Preparing the review with the" in code)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
