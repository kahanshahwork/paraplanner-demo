"""
Settings API — real requests against a real app, not an ast.parse.

Run:  PP_DATA_ROOT=/tmp/ppdata-settings python tests/settings_test.py

Covers what actually broke things before:
  - only the owner can read or write settings
  - a blank secret leaves the stored value alone (loading the page and pressing
    Save must not wipe the firm's keys)
  - an environment-supplied value is refused rather than silently overridden
  - saving a model key clears the catalog cache, so dropdowns repopulate
  - the reporting diagnosis names the failing link instead of just "off"
"""
import os
import sys
import tempfile

# A throwaway data root, set BEFORE anything imports settings — DATA_ROOT is
# resolved at import time, so exporting it afterwards would silently write into
# the real folder. python-dotenv does not override an existing variable, so this
# also wins over a PP_DATA_ROOT in a developer's .env.
_TMP_ROOT = tempfile.mkdtemp(prefix="pptest-")
os.environ["PP_DATA_ROOT"] = _TMP_ROOT

# IMPORT THE SETTINGS MODULE FIRST, THEN CLEAR THE ENVIRONMENT. ORDER MATTERS.
#
# app.core.settings calls load_dotenv() at import time, which is correct for the
# app and a trap for a test: popping these variables before that import achieves
# nothing, because dotenv puts them straight back. The test then runs against
# the developer's REAL keys, every field reads as locked-by-environment, every
# save is correctly refused, and seven assertions fail while the app is behaving
# perfectly. That is a genuinely misleading failure, so it is worth the comment.
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
import app.core.settings as _boot                 # noqa: E402  (loads .env)
import test_activation_support                # noqa: E402
# The first team is named from the LICENCE now, not from the signup form,
# so the licensed firm name has to be the one this suite asserts against.
test_activation_support.license_this_install("Test Firm")

for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL", "PP_OPENAI_API_KEY",
              "PP_NVIDIA_API_KEY"):
    os.environ.pop(stray, None)

# A hard stop rather than a warning. If DATA_ROOT ever resolves somewhere real,
# this test writes users, teams and settings into a firm's folder.
if str(_boot.DATA_ROOT) != _TMP_ROOT:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}, "
                     f"not the temporary {_TMP_ROOT}")

from fastapi.testclient import TestClient          # noqa: E402
from app.main import app                            # noqa: E402
from app.core import settings as st                 # noqa: E402

PASS, FAIL = [], []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    mark = "ok  " if condition else "FAIL"
    print(f"  {mark} {name}" + (f"  — {detail}" if detail and not condition else ""))


def main():
    # A CONTEXT MANAGER, not a bare TestClient. Startup events only fire on
    # __enter__, and _init_control_db is where the users table is created — a
    # plain TestClient reaches signup with no schema at all.
    with TestClient(app) as client:
        return run(client)


def run(client):
    print("\n-- setup ------------------------------------------------------")
    r = client.post("/api/auth/signup", json={
        "username": "owner", "password": "owner-password-1",
        "display_name": "Owner", "firm_name": "Test Firm"})
    check("first signup creates the owner", r.status_code == 200, r.text)

    # A team, then a plain member inside it — the member is the one who must be
    # refused everywhere below.
    t = client.post("/api/auth/teams", json={"name": "Team One"})
    team_id = t.json().get("team_id") if t.status_code == 200 else None
    check("owner can create a team", t.status_code == 200, t.text)
    m = client.post("/api/auth/users", json={
        "username": "member", "password": "member-password-1",
        "display_name": "Member", "role": "member", "team_id": team_id})
    check("owner can create a member", m.status_code == 200, m.text)

    print("\n-- permissions ------------------------------------------------")
    r = client.get("/api/settings")
    check("owner can read settings", r.status_code == 200, r.text)

    member = TestClient(app)
    lr = member.post("/api/auth/login", json={"username": "member",
                                              "password": "member-password-1"})
    check("member can sign in", lr.status_code == 200, lr.text)
    r = member.get("/api/settings")
    check("member is refused settings (403)", r.status_code == 403, r.text)
    r = member.post("/api/settings", json={"PP_OPENROUTER_API_KEY": "sk-nope"})
    check("member cannot write settings (403)", r.status_code == 403, r.text)
    r = member.post("/api/settings/test-reporting")
    check("member cannot run the reporting test (403)", r.status_code == 403, r.text)

    anon = TestClient(app)
    r = anon.get("/api/settings")
    check("signed-out is refused (401)", r.status_code == 401, r.text)

    print("\n-- the supplier's fields are no longer the firm's to set ------")
    # WHAT CHANGED AND WHY. The settings page used to accept five values, four
    # of which are ours: firm name, model key, kit address, reporting address.
    # Whoever can type a model key decides whose account pays, and the reporting
    # address carried the words "leave blank to switch reporting off entirely" —
    # which a firm could, and which is how a live run came to be discovered on
    # an invoice rather than on the dashboard. They arrive with activation now.
    secret = "sk-or-v1-abcdef0123456789abcdef0123456789"
    st.set_many({"PP_OPENROUTER_API_KEY": secret})

    for managed in ("PP_OPENROUTER_API_KEY", "PP_RES_URL",
                    "PP_CONTROL_URL", "PP_FIRM_NAME"):
        r = client.post("/api/settings", json={managed: "hijacked"})
        check(f"{managed} cannot be written through the settings page",
              r.status_code == 200 and st.get(managed) != "hijacked",
              f"{r.status_code}: a firm could substitute this value")

    check("the model key survived every attempt",
          st.get("PP_OPENROUTER_API_KEY") == secret)

    body = client.get("/api/settings").json()
    check("the key never appears in the GET response", secret not in str(body))
    check("exactly one field is offered for editing",
          [f["key"] for f in body["fields"]] == ["PP_LICENCE_KEY"],
          str([f["key"] for f in body["fields"]]))

    print("\n-- but the owner can still SEE what they were given -----------")
    managed = body["managed"]
    check("the model key is reported as present",
          managed["PP_OPENROUTER_API_KEY"]["set"] is True, str(managed))
    check("and never described, not even as a fingerprint",
          managed["PP_OPENROUTER_API_KEY"]["value"] is None,
          "a supplier credential was disclosed to the page")
    check("the addresses are shown in full, being ours and not secret",
          managed["PP_CONTROL_URL"]["value"] == st.get("PP_CONTROL_URL"),
          str(managed["PP_CONTROL_URL"]))
    check("activation state travels with the page",
          body["activation"]["activated"] is True, str(body["activation"]))

    print("\n-- the licence key IS still the firm's to set -----------------")
    r = client.post("/api/settings", json={"PP_LICENCE_KEY": "pp1.dGVzdA.rotated"})
    check("a new licence key saves", r.status_code == 200 and
          st.get("PP_LICENCE_KEY") == "pp1.dGVzdA.rotated", r.text[:200])
    r = client.post("/api/settings", json={"PP_LICENCE_KEY": ""})
    check("blank still means leave it alone",
          st.get("PP_LICENCE_KEY") == "pp1.dGVzdA.rotated",
          "loading the page and pressing Save would have cleared the licence")
    client.post("/api/settings", json={"PP_LICENCE_KEY": "__clear__"})
    check("clearing is still explicit and still works",
          not st.get("PP_LICENCE_KEY"))
    st.set_many({"PP_LICENCE_KEY": "pp1.dGVzdA.testsecret"})

    print("\n-- the environment wins, and says so -------------------------")
    os.environ["PP_LICENCE_KEY"] = "pp1.dGVzdA.fromenv"
    r = client.post("/api/settings", json={"PP_LICENCE_KEY": "pp1.dGVzdA.typed"})
    payload = r.json()
    check("an env-supplied field is refused, not silently ignored",
          "PP_LICENCE_KEY" in payload.get("ignored_environment", []), r.text)
    check("the env value still wins",
          st.get("PP_LICENCE_KEY") == "pp1.dGVzdA.fromenv")
    locked = client.get("/api/settings").json()["values"]["PP_LICENCE_KEY"]
    check("the page is told the field is locked", locked.get("locked") is True,
          str(locked))
    del os.environ["PP_LICENCE_KEY"]

    print("\n-- saving a key invalidates the model catalog -----------------")
    from app.services import model_catalog
    STALE = 9e18                    # far future: this entry would never expire
    model_catalog._catalog_cache["openrouter"] = {
        "ids": None, "error": "No API key set",
        "fetched_at": STALE}
    # WRITTEN THE WAY ACTIVATION WRITES IT, not through the settings page —
    # that page no longer accepts a model key, and a test posting one would be
    # asserting a route that is now deliberately closed. The subject is
    # unchanged: a key that arrived from anywhere other than os.environ must
    # still be visible to the catalog, which is the empty-dropdown bug.
    st.set_many({"PP_OPENROUTER_API_KEY": secret + "2"})
    entry = model_catalog._catalog_cache.get("openrouter")
    # The entry is expected to be PRESENT again, not absent: saving runs the
    # status check, which re-fetches with the new key and caches that result.
    # What must not survive is the STALE one — that is the 15-minute
    # empty-dropdown window.
    check("the stale 'no key' cache entry is gone",
          entry is None or entry.get("fetched_at") != STALE,
          "dropdowns would stay empty for 15 minutes")
    check("any replacement entry is a fresh read",
          entry is None or entry.get("fetched_at") < 1e12,
          str(entry)[:120])

    print("\n-- the catalog reads the settings layer, not just os.environ --")
    from app.core.config import PROVIDERS
    from app.core import settings as _st
    key_seen = _st.get(PROVIDERS["openrouter"]["api_key_env"], "")
    check("a settings-file key is visible to the catalog", key_seen == secret + "2",
          f"saw {key_seen!r} — this is the empty-dropdown bug")

    # UNCONFIGURED ON PURPOSE, FOR THIS BLOCK ONLY.
    #
    # Everything from here to the end of the status checks is about what an
    # install says when it has NOT been given its configuration: which link is
    # broken, and in words a firm can act on. Signup now requires a licence, so
    # this suite has to be licensed to get this far at all — and being licensed
    # makes the very state these checks describe impossible to reach.
    #
    # Cleared here and restored below, rather than the checks being softened to
    # match. "Reporting is on but the address does not resolve" is a different
    # sentence from "reporting is off because nothing was set", and the second
    # one is what a half-installed machine shows its owner.
    _restore_after_diagnosis = {k: st.get(k) for k in
                                ("PP_LICENCE_KEY", "PP_RES_URL", "PP_CONTROL_URL")}
    st.set_many({"PP_LICENCE_KEY": None, "PP_RES_URL": None,
                 "PP_CONTROL_URL": None})

    print("\n-- reporting diagnosis names the broken link -----------------")
    d = client.get("/api/settings/status").json()["reporting"]["diagnosis"]
    check("diagnosis lists per-condition checks", isinstance(d.get("checks"), list)
          and len(d["checks"]) >= 3, str(d)[:200])
    off = [c for c in d["checks"] if c["ok"] is False]
    check("it says WHY reporting is off", bool(off), str(d.get("checks")))
    check("the reason mentions the missing licence key",
          any("licence key" in (c.get("detail") or "").lower() for c in d["checks"]),
          str(d.get("checks")))
    check("no client-data fields are ever listed as sent",
          all(f not in d["fields_sent"] for f in
              ("client_name", "case_name", "message", "prompt", "filename")))

    r = client.post("/api/settings/test-reporting")
    check("the test button reports the stage it stopped at",
          r.status_code == 200 and r.json().get("stage") == "configuration",
          r.text[:200])

    print("\n-- status block ----------------------------------------------")
    s = client.get("/api/settings/status").json()
    check("status covers models, resources and reporting",
          {"model_access", "res", "reporting"} <= set(s), str(s)[:200])
    # NOT "local files work". This product ships no bundled kits, so with the
    # kit service address cleared (which this test does, to isolate itself from
    # .env) the correct answer is a clear refusal naming the missing address —
    # not a missing-filename error a firm could do nothing with.
    check("no resource service reads as a fault, not a fallback",
          s["res"]["ok"] is False, str(s["res"]))
    check("the message names the missing address, not a filename",
          "resource service address" in s["res"]["detail"]
          and ".md" not in s["res"]["detail"], str(s["res"]))
    check("reporting reads as off, not broken", s["reporting"].get("off") is True,
          str(s["reporting"]))

    # HANDED BACK. Everything after this point runs against a licensed install
    # again, which is what every other suite and every real machine looks like.
    st.set_many(_restore_after_diagnosis)

    print("\n-- install facts ---------------------------------------------")
    i = client.get("/api/settings/install").json()
    check("install reports the data root", bool(i.get("data_root")), str(i))
    # TWO: the team signup creates for the firm, plus the one this test adds.
    # This asserted 1 back when a blank install had no team at all — which
    # was the first-run bug, not the intended state.
    check("install reports the team count", i.get("teams") == 2, str(i))

    print("\n-- nothing else broke ----------------------------------------")
    for path in ("/health", "/config", "/health/res", "/api/auth/me",
                 "/api/auth/teams", "/api/auth/users", "/api/advisors",
                 "/api/clients", "/api/chat/sessions", "/api/models"):
        rr = client.get(path)
        check(f"GET {path} -> {rr.status_code}", rr.status_code < 500, rr.text[:120])

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failures:")
        for f in FAIL:
            print("  -", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
