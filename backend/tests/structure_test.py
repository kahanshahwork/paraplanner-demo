#!/usr/bin/env python3
"""The firm's shape: an owner is a team of one, and the tree is served as a tree.

WHAT THIS GUARDS
1. Signup creates the OWNER'S team and puts them in it. It used to create a team
   named after the FIRM which the owner was deliberately not a member of, so the
   owner's team column showed a dash and their clients and cases were filed
   under a team they did not belong to.
2. /structure returns teams with their people nested inside, so the screen that
   renders a tree is not left joining two flat lists by eye.
3. An owner's usage is attributed to their own team — but an owner from before
   this change, who was handed the oldest team by resolve_team(), is still
   reported with no team so their work does not land on an adviser's total.

RUN AGAINST A TEMP DATA ROOT. Imports first, environment cleared second: the
settings module calls load_dotenv() at import time, so clearing first lets the
.env put everything back — which once sent a whole test run at the live control
plane with the real licence key.

    python tests/structure_test.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="structure-test-")
os.environ["PP_DATA_ROOT"] = _TMP

import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

from app.core import settings as _settings           # noqa: E402

_CLEARED = []
for _k in ("PP_CONTROL_URL", "PP_KIT_API_KEY", "PP_KIT_API_URL",
           "PP_OPENROUTER_API_KEY"):
    if os.environ.pop(_k, None) is not None:
        _CLEARED.append(_k)
if _CLEARED:
    print("  cleared from environment: " + ", ".join(_CLEARED))

if _settings.DATA_ROOT != Path(_TMP):
    sys.exit(f"REFUSING TO RUN: data root is {_settings.DATA_ROOT}, not {_TMP}")

# Activation is a precondition of signup, so satisfy it locally.
_settings.set_many({
    "PP_FIRM_NAME": "Testworth Financial",
    "PP_KIT_API_KEY": "pp1.local.test",
    "PP_KIT_API_URL": "http://127.0.0.1:9/kits",
    "PP_CONTROL_URL": "http://127.0.0.1:9",
    "PP_OPENROUTER_API_KEY": "sk-test",
})

from fastapi.testclient import TestClient             # noqa: E402
from app.main import app                              # noqa: E402
from app.services import auth as _auth                # noqa: E402
from app.services import telemetry as _tel            # noqa: E402

PASS = FAIL = 0


def check(name, got, want=True, note="") -> None:
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


# TestClient only fires startup events when used as a context manager, and
# init_db() runs on startup. Without the `with`, the very first query fails
# with "no such table: users".
_ctx = TestClient(app)
c = _ctx.__enter__()

# --------------------------------------------------------------------------- #
print("\nsignup makes the owner a team of one")
# --------------------------------------------------------------------------- #

r = c.post("/api/auth/signup", json={
    "username": "prin", "password": "correct-horse-battery",
    "display_name": "Priya Nair"})
check("signup succeeds", r.status_code, 200, r.text[:200])

teams = c.get("/api/auth/teams").json()
check("exactly one team exists", len(teams), 1, str(teams)[:200])
check("named after the OWNER, not the firm", teams[0]["name"], "Priya Nair",
      "a firm-named team the owner was not in showed a dash in their team "
      "column and filed their cases under a team they did not belong to")
check("and the owner is in it", teams[0]["members"], 1)

me = c.get("/api/auth/me").json()
check("the owner's role is unchanged", me["role"], "owner")

# --------------------------------------------------------------------------- #
print("\nthe structure endpoint returns a tree, not two lists")
# --------------------------------------------------------------------------- #

s = c.get("/api/auth/structure").json()
check("the firm is named once at the top", s["firm"], "Testworth Financial")
check("teams are returned", len(s["teams"]), 1)
check("people are nested inside their team",
      len(s["teams"][0]["people"]), 1, str(s["teams"][0])[:200])
check("the owner's team is marked as such", s["teams"][0]["is_owner_team"], True)
check("nobody is stranded outside a team", s["unassigned"], [])
check("usage is present even when empty",
      isinstance(s["teams"][0]["usage"], dict), True)

# --------------------------------------------------------------------------- #
print("\nadding a team and a person keeps the nesting right")
# --------------------------------------------------------------------------- #

r = c.post("/api/auth/teams", json={"name": "Paraplanning"})
check("a second team is created", r.status_code, 200, r.text[:200])
para = r.json()["team_id"]

r = c.post("/api/auth/users", json={
    "username": "sam", "password": "another-good-one", "display_name": "Sam Vale",
    "role": "member", "team_id": para})
check("a member is added to it", r.status_code, 200, r.text[:200])

s = c.get("/api/auth/structure").json()
by_name = {t["name"]: t for t in s["teams"]}
check("both teams appear", sorted(by_name), ["Paraplanning", "Priya Nair"])
check("the new member is inside the new team",
      [p["username"] for p in by_name["Paraplanning"]["people"]], ["sam"])
check("and not inside the owner's team",
      [p["username"] for p in by_name["Priya Nair"]["people"]], ["prin"])
check("the ordinary team is not marked as the owner's",
      by_name["Paraplanning"]["is_owner_team"], False)

# --------------------------------------------------------------------------- #
print("\nan owner's work counts against their OWN team")
# --------------------------------------------------------------------------- #

owner = _auth.get_user(me["user_id"])
own_team = owner.team_id
check("the owner really holds a team", bool(own_team), True)
check("and resolve_team hands back that team, not a guess",
      _auth.resolve_team(owner), own_team)

_tel.record("review.run", team_id=own_team, user_id=owner.user_id,
            role="owner", tokens_in=1000, tokens_out=10, ms=500)

from app.services import usage as _usage              # noqa: E402
rows = {r_["team_id"]: r_ for r_ in _usage.by_team(days=1)}
check("the owner's tokens land on the owner's team",
      own_team in rows, True, str(list(rows))[:160])
check("and not on a NULL 'Owner' line", None in rows, False,
      "an owner with a team is reported like anybody else")

# The legacy shape: an owner who holds NO team, handed the oldest one by
# resolve_team(). That must still be nulled out, or their work lands on an
# adviser's total — the bug this whole area exists to prevent.
_auth.set_user_team(owner.user_id, None)
_tel.record("review.run", team_id=para, user_id=owner.user_id,
            role="owner", tokens_in=7777, tokens_out=1, ms=100)
rows = {r_["team_id"]: r_ for r_ in _usage.by_team(days=1)}
check("a team-less owner is still reported with no team", None in rows, True)
check("named Owner rather than looking like broken data",
      rows.get(None, {}).get("name"), "Owner")
check("and their tokens did not land on the adviser's team",
      rows[para]["tokens_in"] if para in rows else 0, 0,
      "resolve_team() hands a team-less owner the oldest team; attributing "
      "that would inflate whichever team happened to be first")

# --------------------------------------------------------------------------- #
print("\nper-team usage is broken down by task")
# --------------------------------------------------------------------------- #

_auth.set_user_team(owner.user_id, own_team)
_tel.record("chat.message", team_id=own_team, user_id=owner.user_id,
            role="owner", tokens_in=56, tokens_out=20, ms=90)

split = _usage.by_team_and_task(days=1)
check("the owner's team has two tasks recorded",
      sorted(split.get(own_team, {})), ["chat.message", "review.run"])
check("each carries a readable label",
      split[own_team]["chat.message"]["label"], "Chat")
check("and its own token totals",
      split[own_team]["chat.message"]["tokens_in"], 56)

_ctx.__exit__(None, None, None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
