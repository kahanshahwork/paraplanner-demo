"""
Forgotten passwords and user IDs, the terms of use, and the copyright notice.

Run:  python tests/recovery_test.py

WHAT THIS SUITE EXISTS TO PROVE
1. STAFF are reset by their owner or team admin; the password the owner types is
   TEMPORARY - the person must choose their own before the app opens - and the
   reset ends their open sessions.
2. The OWNER is reset only with the supplier's approval: nothing completes
   without it, an approval is useless without the secret held by the browser
   that asked, it works once, only for an owner account, and a flood is stopped.
3. No password, secret or user name is ever stored in the clear or sent to the
   control plane by any of this.
4. The TERMS: the bundled text is used until the supplier's is fetched, a new
   version asks everybody again, acceptance is per person per version and is
   reported by anonymous id, and a failure to fetch never locks anyone out.
5. The copyright notice is public (before sign-in) and says what must not be done.
"""
from __future__ import annotations

import json
import os
import tempfile
import time

_TMP = tempfile.mkdtemp(prefix="pp-recovery-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402
import app.core.settings as _boot                                   # noqa: E402,F401
import test_activation_support                                      # noqa: F401,E402

for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL", "PP_INSTALL_ID"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

import httpx                                                        # noqa: E402
from fastapi.testclient import TestClient                           # noqa: E402

from app.core import settings as st                                 # noqa: E402
from app.main import app                                            # noqa: E402
from app.services import fleet, legal, recovery, telemetry          # noqa: E402
from app.storage import db                                          # noqa: E402

db.init_db()
db.ensure_columns()
telemetry._ensure_worker = lambda: None                            # type: ignore

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} — {detail}")


def stored() -> str:
    cx = db.conn()
    parts = []
    for table in ("ops_events", "password_resets", "terms_acceptance"):
        for r in cx.execute(f"SELECT * FROM {table}"):
            parts.append(json.dumps(dict(r), default=str))
    return "\n".join(parts)


# --------------------------------------------------------------------------- #
# A stand-in for the Worker, with the same rules as the real one
# --------------------------------------------------------------------------- #

class Reply:
    def __init__(self, code=200, payload=None):
        self.status_code = code
        self._p = payload if payload is not None else {"ok": True}
        self.text = str(self._p)
        self.headers = {"date": "Mon, 19 Oct 2026 12:00:00 GMT"}

    def json(self):
        return self._p


W = {"status": "pending", "id": "rst_0123456789abcdef", "code": "4821",
     "terms": {"version": "", "title": "", "text": ""}, "down": False, "reject": None}
calls: list = []
_orig_post = httpx.post


def fake_post(url, **kw):
    url = str(url)
    body = kw.get("json") or {}
    calls.append((url, body))
    if W["down"]:
        raise httpx.ConnectError("network is down")
    if url.endswith("/v1/reset/request"):
        if W["reject"]:
            return Reply(W["reject"], {"error": "no"})
        W["status"] = "pending"
        W["n"] = W.get("n", 0) + 1
        W["id"] = "rst_%016x" % (0x0123456789abcdef + W["n"])   # a fresh id each time, like the Worker
        return Reply(200, {"ok": True, "id": W["id"], "code": W["code"],
                           "expires_at": "2099-01-01T00:00:00.000Z"})
    if url.endswith("/v1/reset/status"):
        return Reply(200, {"ok": True, "status": W["status"] if body.get("id") == W["id"] else "unknown"})
    if url.endswith("/v1/reset/used"):
        if W["status"] == "approved":
            W["status"] = "used"
        return Reply(200, {"ok": True})
    if url.endswith("/v1/terms"):
        return Reply(200, {"ok": True, **W["terms"]})
    return Reply()


httpx.post = fake_post
st.set_many({"PP_CONTROL_URL": "https://control.test.invalid",
             "PP_LICENCE_KEY": "pp1.dGVzdA.testsecret"})

OWNER_PW = "owner-password-1"
BROWSER = {"user-agent": "Mozilla/5.0 Chrome/130"}

# =========================================================================== #
print("\nthe copyright notice (before anybody signs in)")
# =========================================================================== #
anon = TestClient(app)
r = anon.get("/api/legal/notice")
check("the notice is public", r.status_code == 200, r.text)
n = r.json()
check("it carries a copyright line", "©" in n["copyright"] and "All rights reserved" in n["copyright"], n["copyright"])
body = n["body"].lower()
check("it forbids copying, dissecting, rebranding and reverse engineering",
      all(w in body for w in ("copied", "dissected", "rebranded", "reverse engineered", "decompiled")), body)
check("…and breaking or tampering, for any part", "break" in body and "in whole or in part" in body)
check("/api/auth/state shows the copyright line to a signed-out visitor",
      "©" in anon.get("/api/auth/state").json()["copyright"])
check("the build-time notice text is available for the installer",
      "reverse engineered" in legal.notice_text() and "©" in legal.notice_text())

# =========================================================================== #
print("\nthe terms: bundled until the supplier's arrive")
# =========================================================================== #
t = n["terms"]
check("the bundled terms are served, with a version", t["version"] == "bundled-2" and len(t["text"]) > 500, t["version"])
check("the title is the first line, the text does not repeat it",
      t["title"] == "ParaIQ Copyright and Privacy Policy" and not t["text"].startswith("ParaIQ Copyright and Privacy Policy"))
check("the bundled text carries the prohibitions", "reverse engineer" in t["text"].lower() and "rebrand" in t["text"].lower())
check("…and the penalties and the owners", "Section 63" in t["text"] or "| 63 |" in t["text"] and "Kahan Shah and Meet Patel" in t["text"])

# sign up the owner
c = TestClient(app)
r = c.post("/api/auth/signup", json={"username": "owner", "password": OWNER_PW, "display_name": "Olive Owner"})
check("owner signs up", r.status_code == 200, r.text)
s = c.get("/api/auth/state").json()
check("a signed-in person has not accepted yet", s["terms"] and s["terms"]["accepted"] is False, str(s["terms"]))
check("…and is not on a temporary password", s["must_change_password"] is False)
check("a signed-out visitor gets no per-person terms status", anon.get("/api/auth/state").json()["terms"] is None)

r = c.post("/api/legal/accept", json={"version": "not-the-version"})
check("accepting a version that is not in force is refused", r.status_code == 409, r.text)
r = c.post("/api/legal/accept", json={"version": "bundled-2"})
check("accepting the version in force works", r.status_code == 200 and r.json()["accepted"] is True, r.text)
check("…and is remembered", c.get("/api/auth/state").json()["terms"]["accepted"] is True)
check("accepting twice is harmless", c.post("/api/legal/accept", json={"version": "bundled-2"}).status_code == 200)
check("one row per person per version",
      db.conn().execute("SELECT COUNT(*) AS n FROM terms_acceptance").fetchone()["n"] == 1)
check("signed-out visitors cannot accept for anyone", anon.post("/api/legal/accept", json={"version": "bundled-2"}).status_code == 401)
row = db.conn().execute("SELECT * FROM ops_events WHERE kind = 'terms.accepted'").fetchone()
check("acceptance is queued for the supplier, by anonymous id", row is not None and row["user_id"]
      and json.loads(row["detail"]).get("v") == "bundled-2", str(dict(row) if row else None))
check("…without the person's name", "Olive" not in stored() and "owner\"" not in (row["detail"] or ""))

# =========================================================================== #
print("\nthe supplier's terms replace the bundled ones")
# =========================================================================== #
W["terms"] = {"version": "7", "title": "ParaIQ licence terms", "text": "Seven. " * 80}
check("fetching returns True when something changed", legal.sync_from_supplier() is True)
cur = legal.current_terms()
check("the supplier's text is now in force", cur["version"] == "7" and cur["source"] == "supplier"
      and cur["title"] == "ParaIQ licence terms", str(cur)[:120])
check("it is kept in a file in the data folder", (legal._CACHE_FILE).exists())
check("fetching again with nothing changed is quiet", legal.sync_from_supplier() is False)
check("a NEW version asks everybody again",
      c.get("/api/auth/state").json()["terms"]["accepted"] is False)
check("the old version can no longer be accepted", c.post("/api/legal/accept", json={"version": "bundled-2"}).status_code == 409)
check("the new one can", c.post("/api/legal/accept", json={"version": "7"}).status_code == 200)
check("both acceptances stay on record",
      db.conn().execute("SELECT COUNT(*) AS n FROM terms_acceptance").fetchone()["n"] == 2)
check("the public notice now serves the supplier's text", anon.get("/api/legal/notice").json()["terms"]["version"] == "7")

W["terms"] = {"version": "7", "title": "ParaIQ licence terms", "text": "Seven, typo fixed. " * 80}
check("a typo fix (same version, new words) is picked up", legal.sync_from_supplier() is True)
check("…and nobody is asked again", c.get("/api/auth/state").json()["terms"]["accepted"] is True)

W["terms"] = {"version": "", "title": "", "text": ""}
check("a Worker with no terms set does not wipe the ones we hold",
      legal.sync_from_supplier() is False and legal.current_terms()["version"] == "7")
W["down"] = True
check("an unreachable Worker is not an error and changes nothing",
      legal.sync_from_supplier() is False and legal.current_terms()["version"] == "7")
W["down"] = False
legal._CACHE_FILE.write_text("{ not json", encoding="utf-8")
check("a damaged cache file falls back to the bundled terms, never a crash",
      legal.current_terms()["version"] == "bundled-2")
check("…and the app still answers", anon.get("/api/legal/notice").status_code == 200)
W["terms"] = {"version": "7", "title": "ParaIQ licence terms", "text": "Seven. " * 80}
legal.sync_from_supplier()

seen = []
_real_sync = legal.sync_from_supplier
legal.sync_from_supplier = lambda: seen.append(1) or False           # type: ignore
legal.note_remote_version("7"); time.sleep(0.1)
check("a reply carrying the version we already hold fetches nothing", not seen)
legal.note_remote_version(""); time.sleep(0.1)
check("a reply with no version fetches nothing", not seen)
legal.note_remote_version("8"); time.sleep(0.2)
check("a reply carrying a newer version triggers one fetch", len(seen) == 1, str(seen))
legal.sync_from_supplier = _real_sync                                # type: ignore

# =========================================================================== #
print("\nstaff: the owner resets them, and the password is temporary")
# =========================================================================== #
me = c.get("/api/auth/me").json()
r = c.post("/api/auth/users", json={"username": "maya", "password": "maya-first-pw1", "display_name": "Maya",
                                    "role": "member", "team_id": me["team_id"]})
check("owner adds a member", r.status_code == 200, r.text)
maya_id = r.json()["user_id"]
m = TestClient(app)
r = m.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"})
check("the member signs in with the password they were given", r.status_code == 200 and r.json()["must_change_password"] is False)
second = TestClient(app)
second.post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"})

r = c.post(f"/api/auth/users/{maya_id}/password", json={"password": "short"})
check("a too-short temporary password is refused", r.status_code == 400)
r = c.post(f"/api/auth/users/{maya_id}/password", json={"password": "temporary-pw-9"})
check("owner resets the member's password", r.status_code == 200 and r.json()["temporary"] is True, r.text)
check("the member's open sessions ended", m.get("/api/auth/me").status_code == 401
      and second.get("/api/auth/me").status_code == 401)
check("the old password no longer works",
      TestClient(app).post("/api/auth/login", json={"username": "maya", "password": "maya-first-pw1"}).status_code == 401)
m = TestClient(app)
r = m.post("/api/auth/login", json={"username": "maya", "password": "temporary-pw-9"})
check("the temporary one does, and says it is temporary", r.status_code == 200 and r.json()["must_change_password"] is True, r.text)
check("the screen is told to hold her at 'choose your own'", m.get("/api/auth/state").json()["must_change_password"] is True)
r = m.post("/api/auth/password/change", json={"current_password": "wrong-one-123", "new_password": "maya-own-pw-77"})
check("choosing a new password needs the current one", r.status_code == 400, r.text)
r = m.post("/api/auth/password/change", json={"current_password": "temporary-pw-9", "new_password": "short"})
check("…and the new one must be long enough", r.status_code == 400)
r = m.post("/api/auth/password/change", json={"current_password": "temporary-pw-9", "new_password": "temporary-pw-9"})
check("…and different from the temporary one", r.status_code == 400)
third = TestClient(app)
third.post("/api/auth/login", json={"username": "maya", "password": "temporary-pw-9"})
r = m.post("/api/auth/password/change", json={"current_password": "temporary-pw-9", "new_password": "maya-own-pw-77"})
check("she chooses her own", r.status_code == 200, r.text)
check("this browser stays signed in", m.get("/api/auth/me").status_code == 200)
check("her other sessions end", third.get("/api/auth/me").status_code == 401)
check("she is no longer held", m.get("/api/auth/state").json()["must_change_password"] is False)
check("the temporary password is dead",
      TestClient(app).post("/api/auth/login", json={"username": "maya", "password": "temporary-pw-9"}).status_code == 401)
check("her own works",
      TestClient(app).post("/api/auth/login", json={"username": "maya", "password": "maya-own-pw-77"}).status_code == 200)
r = m.post(f"/api/auth/users/{maya_id}/password", json={"password": "maya-again-pw-1"})
# 0.7.22: the older route no longer changes your OWN password. It asked for no
# current password, so a PC left signed in was enough to take the account over.
# Change password (which asks for the current one) is the only way, and the only
# way any screen ever used.
check("your OWN password cannot be changed through the older route (no current password)",
      r.status_code == 400, r.text)
check("…and the password you had still works",
      TestClient(app).post("/api/auth/login", json={"username": "maya", "password": "maya-own-pw-77"}).status_code == 200)
m = TestClient(app)
m.post("/api/auth/login", json={"username": "maya", "password": "maya-own-pw-77"})
r = m.post("/api/auth/users/" + me["user_id"] + "/password", json={"password": "hijack-the-owner"})
check("a member cannot reset the owner", r.status_code == 403)
check("a signed-out visitor cannot change a password", anon.post("/api/auth/password/change",
      json={"current_password": "x" * 8, "new_password": "y" * 9}).status_code == 401)

# =========================================================================== #
print("\nthe owner: only with the supplier's approval")
# =========================================================================== #
calls.clear()
forgot = TestClient(app)
r = forgot.post("/api/auth/forgot/request")
check("the owner asks, without signing in", r.status_code == 200, r.text)
req = r.json()
check("they get a request id, a secret, and the number to read out",
      req["request_id"] == W["id"] and len(req["nonce"]) >= 40 and req["code"] == "4821", str(req)[:150])
check("the request went to the control plane's reset endpoint, naming only the PC",
      calls and calls[-1][0].endswith("/v1/reset/request") and set(calls[-1][1]) <= {"install_id", "hostname"}, str(calls[-1:]))
check("the secret is NOT stored in the clear", req["nonce"] not in stored() and req["nonce"] not in json.dumps(calls))
check("…only its hash is", db.conn().execute("SELECT nonce_hash FROM password_resets").fetchone()["nonce_hash"] != req["nonce"])

R = {"request_id": req["request_id"], "nonce": req["nonce"]}
r = forgot.post("/api/auth/forgot/status", json=R)
check("until the supplier decides it is pending", r.status_code == 200 and r.json()["status"] == "pending", r.text)
check("…and no account names are shown yet", "owners" not in r.json() and "owner" not in json.dumps(r.json()).replace('"code"', ""))
r = forgot.post("/api/auth/forgot/status", json={**R, "nonce": "x" * 43})
check("a wrong secret is told nothing (404)", r.status_code == 404)
r = forgot.post("/api/auth/forgot/status", json={**R, "request_id": "rst_ffffffffffffffff"})
check("an unknown request is the same 404", r.status_code == 404)
r = forgot.post("/api/auth/forgot/complete", json={**R, "user_id": me["user_id"], "password": "brand-new-owner-1"})
check("completing before approval is refused", r.status_code == 403, r.text)
check("…and changes nothing",
      TestClient(app).post("/api/auth/login", json={"username": "owner", "password": OWNER_PW}).status_code == 200)

W["status"] = "approved"
r = forgot.post("/api/auth/forgot/status", json=R)
j = r.json()
check("once approved, the owner's screen is told", j["status"] == "approved", r.text)
check("…and shows the owner account(s): this is the forgotten user ID",
      j.get("owners") and j["owners"][0]["username"] == "owner" and j["owners"][0]["user_id"] == me["user_id"], str(j))
check("…never a password hash", "hash" not in json.dumps(j))

r = forgot.post("/api/auth/forgot/complete", json={**R, "user_id": maya_id, "password": "brand-new-owner-1"})
check("a member account cannot be reset this way", r.status_code == 403, r.text)
r = forgot.post("/api/auth/forgot/complete", json={**R, "user_id": me["user_id"], "password": "short"})
check("a too-short new password is refused and the approval is NOT spent", r.status_code == 400, r.text)
r = forgot.post("/api/auth/forgot/complete", json={"request_id": R["request_id"], "nonce": "y" * 43,
                                                    "user_id": me["user_id"], "password": "brand-new-owner-1"})
check("approval without the asking browser's secret is useless (a stranger on the LAN)", r.status_code == 404, r.text)
check("…and the owner's password is unchanged",
      TestClient(app).post("/api/auth/login", json={"username": "owner", "password": OWNER_PW}).status_code == 200)

old_session = TestClient(app)
old_session.post("/api/auth/login", json={"username": "owner", "password": OWNER_PW})
calls.clear()
r = forgot.post("/api/auth/forgot/complete", json={**R, "user_id": me["user_id"], "password": "brand-new-owner-1"})
check("the owner chooses a new password", r.status_code == 200 and r.json()["username"] == "owner", r.text)
check("the Worker was told the approval is used", any(u.endswith("/v1/reset/used") for u, _ in calls))
check("no password went to the control plane", "brand-new-owner-1" not in json.dumps(calls)
      and OWNER_PW not in json.dumps(calls))
check("the old password is dead",
      TestClient(app).post("/api/auth/login", json={"username": "owner", "password": OWNER_PW}).status_code == 401)
check("the new one works",
      TestClient(app).post("/api/auth/login", json={"username": "owner", "password": "brand-new-owner-1"}).status_code == 200)
check("every old session of the owner ended", old_session.get("/api/auth/me").status_code == 401)
check("the new password is not temporary",
      TestClient(app).get("/api/auth/state").json()["must_change_password"] is False
      and db.conn().execute("SELECT must_change FROM users WHERE username='owner'").fetchone()["must_change"] == 0)
r = forgot.post("/api/auth/forgot/complete", json={**R, "user_id": me["user_id"], "password": "another-owner-pw-2"})
check("an approval works once", r.status_code == 409, r.text)
check("…and then reads as used", forgot.post("/api/auth/forgot/status", json=R).json()["status"] == "used")
row = db.conn().execute("SELECT * FROM ops_events WHERE kind = 'password.reset'").fetchone()
check("the reset is recorded for the supplier: who (anonymous id) and how, never a password",
      row is not None and json.loads(row["detail"]).get("what") == "supplier" and row["role"] == "owner")
check("nothing stored locally holds a password or the secret",
      "brand-new-owner-1" not in stored() and OWNER_PW not in stored() and req["nonce"] not in stored())

print("\nthe owner: limits and failures")
# a second request replaces the first on the Worker, and the old secret is useless
r2 = forgot.post("/api/auth/forgot/request")
check("a new request can be made", r2.status_code == 200)
check("the used request cannot be revived", forgot.post("/api/auth/forgot/status", json=R).json()["status"] == "used")
other = r2.json()
W["status"] = "approved"
r = forgot.post("/api/auth/forgot/complete", json={"request_id": other["request_id"], "nonce": R["nonce"],
                                                    "user_id": me["user_id"], "password": "swap-secret-pw-1"})
check("one request's secret does not open another's approval", r.status_code in (404, 409), f"{r.status_code} {r.text}")

W["status"] = "expired"
r = forgot.post("/api/auth/forgot/complete", json={"request_id": other["request_id"], "nonce": other["nonce"],
                                                    "user_id": me["user_id"], "password": "late-pw-owner-1"})
check("an expired approval is refused", r.status_code == 403, r.text)
W["status"] = "denied"
r = forgot.post("/api/auth/forgot/complete", json={"request_id": other["request_id"], "nonce": other["nonce"],
                                                    "user_id": me["user_id"], "password": "denied-pw-owner-1"})
check("a refused request stays refused", r.status_code == 403)
check("…and the status says so", forgot.post("/api/auth/forgot/status",
      json={"request_id": other["request_id"], "nonce": other["nonce"]}).json()["status"] == "denied")

W["down"] = True
r = forgot.post("/api/auth/forgot/status", json={"request_id": other["request_id"], "nonce": other["nonce"]})
check("if support cannot be reached the owner is told so, plainly (503)", r.status_code == 503 and "internet" in r.text, r.text)
r = forgot.post("/api/auth/forgot/request")
check("…also when asking", r.status_code == 503)
W["down"] = False
W["reject"] = 429
r = forgot.post("/api/auth/forgot/request")
check("a Worker that says 'too many' is passed on (429)", r.status_code == 429, r.text)
W["reject"] = 500
r = forgot.post("/api/auth/forgot/request")
check("a Worker error is a clean 502, not a crash", r.status_code == 502, r.text)
W["reject"] = None

with db.tx() as cx:
    cx.execute("DELETE FROM password_resets")
n_before = len(calls)
ok = [forgot.post("/api/auth/forgot/request").status_code for _ in range(6)]
check("this install allows 5 requests an hour and refuses the rest", ok == [200] * 5 + [429], str(ok))
check("the 6th never reached the Worker", sum(1 for u, _ in calls[n_before:] if u.endswith("/v1/reset/request")) == 5)

with db.tx() as cx:
    cx.execute("DELETE FROM password_resets")
saved = st.get("PP_CONTROL_URL")
st.set_many({"PP_CONTROL_URL": ""})
r = forgot.post("/api/auth/forgot/request")
check("an install that is not connected to support says so (503)", r.status_code == 503 and "not connected" in r.text, r.text)
st.set_many({"PP_CONTROL_URL": saved})

with db.tx() as cx:
    cx.execute("UPDATE users SET status = 'disabled' WHERE username = 'owner'")
rr = forgot.post("/api/auth/forgot/request")
check("with no ACTIVE owner there is nothing to reset", rr.status_code == 409, rr.text)
with db.tx() as cx:
    cx.execute("UPDATE users SET status = 'active' WHERE username = 'owner'")

fresh = TestClient(app)
check("the reset endpoints need no session (the owner cannot sign in)",
      fresh.post("/api/auth/forgot/request").status_code in (200, 429))

# =========================================================================== #
print("\nit all reaches the supplier in the usual batch")
# =========================================================================== #
kinds = {r["kind"] for r in db.conn().execute("SELECT kind FROM ops_events")}
check("terms.accepted and password.reset are queued like any other ops event",
      {"terms.accepted", "password.reset"} <= kinds, str(kinds))
posts: list = []


def batch_post(url, **kw):
    posts.append((str(url), kw.get("json")))
    return Reply(200, {"ok": True, "stored": 0, "commands": {"terms_version": "7"}})


httpx.post = batch_post
n = telemetry._drain_once()
sent = [b for u, b in posts if u.endswith("/v1/events")]
ops = (sent[0] or {}).get("ops", []) if sent else []
check("one request carried them", len(sent) == 1 and any(o["kind"] == "terms.accepted" for o in ops), str(len(sent)))
check("…without a username, a password or a secret",
      "owner" not in json.dumps(ops).replace('"role": "owner"', "").replace('"role":"owner"', "")
      and "brand-new" not in json.dumps(ops) and req["nonce"] not in json.dumps(ops), json.dumps(ops)[:300])
httpx.post = _orig_post

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
