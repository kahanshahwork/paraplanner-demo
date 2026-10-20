"""
First run — a genuinely blank installation.

Run:  python tests/firstrun_test.py

WHY THIS EXISTS. Every development installation reached its current state
through the teams migration, which built teams out of the advisors that were
already there. So no test had ever started from nothing, and the blank path was
broken in a way that only appeared on a firm's first launch: signing in worked,
and then every attempt to add an advisor, a client or a chat failed with "no
teams exist yet" — a message that appears only in the browser console.
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="ppfirst-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
import app.core.settings as _boot                    # noqa: E402  (loads .env)
import test_activation_support                # noqa: F401,E402  (licenses this install)
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient             # noqa: E402
from app.main import app                               # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name +
          (f"  — {detail}" if detail and not cond else ""))


with TestClient(app) as c:
    print("\n-- a brand-new installation ----------------------------------")
    r = c.post("/api/auth/signup", json={
        "username": "owner", "password": "owner-password-1",
        "display_name": "Owner", "firm_name": "Bridge Point Consultancy"})
    check("signup succeeds", r.status_code == 200, r.text[:200])

    teams = c.get("/api/auth/teams").json()
    check("signup creates the owner's own team", len(teams) == 1, str(teams)[:200])
    # NAMED AFTER THE OWNER, NOT THE FIRM. A firm-named team the owner was not
    # in showed a dash in their team column and filed their cases under a team
    # they did not belong to. An owner is a team of one.
    check("the team is named after the owner",
          teams and teams[0]["name"] == "Owner", str(teams)[:160])
    check("and the owner is in it",
          teams and teams[0]["members"] == 1, str(teams)[:160])

    print("\n-- the owner can actually use the app ------------------------")
    # Each of these returned 400 "no teams exist yet" on a blank install.
    a = c.post("/api/advisors", json={"name": "A. Adviser"})
    check("an advisor can be added", a.status_code == 200, a.text[:200])
    advisor_id = (a.json() or {}).get("advisor_id")

    cl = c.post("/api/clients", json={"display_name": "First Client",
                                      "advisor_id": advisor_id})
    check("a client can be added", cl.status_code == 200, cl.text[:200])
    client_id = (cl.json() or {}).get("client_id")

    cs = c.post(f"/api/clients/{client_id}/cases",
                json={"client_id": client_id, "year": "2026", "name": "Case One"})
    check("a case can be created", cs.status_code == 200, cs.text[:200])

    ch = c.post("/api/chat/sessions", json={"model_id": "openrouter:z-ai/glm-5.2"})
    check("a chat can be created", ch.status_code == 200, ch.text[:200])

    print("\n-- nothing reads as empty-but-broken -------------------------")
    for path in ("/api/advisors", "/api/clients", "/api/chat/sessions",
                 "/api/auth/teams", "/api/auth/me"):
        rr = c.get(path)
        check(f"GET {path} -> {rr.status_code}", rr.status_code == 200, rr.text[:120])

    print("\n-- signup still runs only once -------------------------------")
    again = c.post("/api/auth/signup", json={
        "username": "other", "password": "another-password-1",
        "display_name": "Other", "firm_name": "Someone Else"})
    check("a second signup is refused", again.status_code == 409, again.text[:160])
    check("and no second team was created",
          len(c.get("/api/auth/teams").json()) == 1, "")

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
raise SystemExit(1 if FAIL else 0)
