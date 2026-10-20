#!/usr/bin/env python3
"""An owner sees the whole firm; nobody else sees past their own team.

    python tests/team_scope_test.py

WHY. Every list is scoped by _team_of(), which resolves an OWNER to exactly one
team — whichever they last picked. So the person who owns the firm saw one slice
of it with nothing on the page naming that slice, while list_advisors() had
always returned EVERY team's advisors. The Advisors screen therefore counted one
team's clients against all teams' advisors and showed "0 clients" beside
everyone outside the selected team: a wrong number, not a missing one.

THE PART THAT MUST NOT BE WRONG is the boundary. all_teams widens the view for
an owner and must do nothing at all for anybody else. A team admin asking for it
gets their own team back rather than a 403, deliberately — refusing would
confirm to a crafted request that the wider view exists.

TO PROVE THIS TEST CATCHES THE BUG, drop `and user.is_owner` from the all_teams
check in routers/api.py: the boundary checks below fail.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="team-scope-")
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

import test_activation_support                     # noqa: E402
# Licensed before the app is imported, exactly as coverage_test.py does — an
# unactivated install refuses signup, which is correct behaviour and nothing to
# work around anywhere but here.
test_activation_support.license_this_install("Two Team Firm")

for stray in ("PP_OPENROUTER_API_KEY", "PP_KIT_API_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_KIT_API_URL"):
    os.environ.pop(stray, None)

from fastapi.testclient import TestClient          # noqa: E402
from app.main import app                           # noqa: E402

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


def run(c):
    print("\n-- a firm with two teams ---------------------------------------")
    r = c.post("/api/auth/signup", json={
        "username": "owner", "password": "owner-password-1",
        "display_name": "Owner", "firm_name": "Two Team Firm"})
    check("owner created", r.status_code == 200, True, r.text[:160])

    teams = {}
    for name in ("Alpha", "Bravo"):
        t = c.post("/api/auth/teams", json={"name": name}).json()
        teams[name] = t.get("team_id")
    check("two teams exist", all(teams.values()), True, str(teams))

    advisors = {}
    for name, team in (("Ann Alpha", "Alpha"), ("Ben Bravo", "Bravo")):
        r = c.post("/api/advisors", json={"name": name, "team_id": teams[team]})
        advisors[name] = (r.json() or {}).get("advisor_id")
    check("an advisor in each team", all(advisors.values()), True, str(advisors))

    # One client under each advisor, created while the owner is pointed at that
    # advisor's team — which is how they land in the right team folder.
    for name, team in (("Ann Alpha", "Alpha"), ("Ben Bravo", "Bravo")):
        c.post("/api/auth/active-team", json={"team_id": teams[team]})
        c.post("/api/clients", json={"display_name": f"Client of {name}",
                                     "advisor_id": advisors[name]})

    print("\nan advisor row says which team it belongs to")
    rows = c.get("/api/advisors").json()
    check("both teams' advisors are returned", len(rows) >= 2, True, str(rows)[:200])
    check("every row carries a team name",
          all(r.get("team_name") for r in rows), True,
          f"{[(r.get('name'), r.get('team_name')) for r in rows]} — team_id was "
          f"on the row but the NAME was not, so grouping meant a second fetch "
          f"and a join in the browser, which no screen did")

    print("\nthe owner sees the whole firm, not one slice of it")
    scoped = c.get("/api/clients").json()
    every = c.get("/api/clients?all_teams=true").json()
    check("the default is still one team", len(scoped) == 1, True, str(scoped)[:200])
    check("all_teams returns both", len(every) == 2, True, str(every)[:200])
    check("and each client says which team",
          sorted(x.get("team_name") for x in every) == ["Alpha", "Bravo"],
          True, str([x.get("team_name") for x in every]))

    print("\nthe counts that were wrong")
    # This is the actual reported symptom: advisors from every team counted
    # against one team's clients.
    counts = {}
    for cl in every:
        counts[cl["advisor_id"]] = counts.get(cl["advisor_id"], 0) + 1
    check("every advisor has their own client counted",
          all(counts.get(a) == 1 for a in advisors.values()), True,
          f"{counts} vs advisors {list(advisors.values())} — on one team's "
          f"clients this showed 0 for whoever was in the other team")

    print("\n-- THE BOUNDARY: nobody but an owner may widen the scope -------")
    m = c.post("/api/auth/users", json={
        "username": "alpha_admin", "password": "member-password-1",
        "display_name": "Alpha Admin", "role": "team_admin",
        "team_id": teams["Alpha"]})
    check("a team admin exists in Alpha", m.status_code == 200, True, m.text[:200])

    with TestClient(app) as m_c:
        r = m_c.post("/api/auth/login", json={"username": "alpha_admin",
                                              "password": "member-password-1"})
        check("they can log in", r.status_code == 200, True, r.text[:160])

        theirs = m_c.get("/api/clients").json()
        widened = m_c.get("/api/clients?all_teams=true").json()
        check("their own team only", len(theirs) == 1, True, str(theirs)[:200])
        check("ASKING FOR ALL TEAMS CHANGES NOTHING",
              len(widened) == len(theirs), True,
              f"got {len(widened)} rows against {len(theirs)} — a member reached "
              f"another team's client list by adding a query parameter")
        check("and it is still their own team's client",
              all(x.get("display_name") == theirs[0].get("display_name")
                  for x in widened), True, str(widened)[:200])

        adv = m_c.get("/api/advisors").json()
        check("advisors stay scoped for a member too", len(adv) == 1, True,
              str([a.get("name") for a in adv]))

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    with TestClient(app) as client:
        sys.exit(run(client))
