"""
Local usage: firm, team and member, with real names.

Run:  python tests/usage_test.py

WHAT WAS WRONG. Every operation already passed through telemetry.record(), and
record() began with `if not enabled(): return` — so with no control plane
configured, which is every dev machine and every install before its licence is
entered, the numbers evaporated. A firm could not answer "what did this month
cost" from their own installation, and the only view that existed showed
`team_8814a57647` cumulatively across every firm on the Worker.
"""
import os
import sys
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ppusage-")
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
import app.core.settings as _boot                     # noqa: E402
import test_activation_support                # noqa: F401,E402  (licenses this install)
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)

from fastapi.testclient import TestClient              # noqa: E402
from app.main import app                                # noqa: E402
from app.services import telemetry, usage               # noqa: E402
from app.storage import db                              # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name +
          (f"  — {detail}" if detail and not cond else ""))


with TestClient(app) as c:
    print("\n-- setup -----------------------------------------------------")
    c.post("/api/auth/signup", json={"username": "owner",
                                     "password": "owner-password-1",
                                     "display_name": "Kahan Shah",
                                     "firm_name": "Bridge Point Consultancy"})
    team_a = c.get("/api/auth/teams").json()[0]["team_id"]
    team_b = c.post("/api/auth/teams", json={"name": "Advice Team B"}).json()["team_id"]
    m = c.post("/api/auth/users", json={"username": "meet", "password": "member-password-1",
                                        "display_name": "Meet Patel",
                                        "role": "team_admin", "team_id": team_a}).json()
    m2 = c.post("/api/auth/users", json={"username": "sam", "password": "member-password-1",
                                         "display_name": "Sam Roy",
                                         "role": "member", "team_id": team_b}).json()
    check("two teams and two members exist", bool(team_a and team_b and m and m2))

    # SWITCHED OFF HERE, ON PURPOSE. This installation has to be licensed for
    # signup to work at all now, and licensing turns reporting on. The subject
    # of the next few checks is that the LOCAL ledger is kept regardless, so
    # reporting is switched off again rather than the checks being softened.
    from app.core import settings as _st
    _st.set_many({"PP_CONTROL_URL": None})
    print("\n-- usage is kept even with reporting OFF ---------------------")
    check("reporting is off", telemetry.enabled() is False)
    telemetry.record("review.run", team_id=team_a, user_id=m["user_id"],
                     role="team_admin", model="openrouter:a/b",
                     tokens_in=160000, tokens_out=6000, ms=577000, ok=True,
                     res_version="1.2.0")
    telemetry.record("extraction.run", team_id=team_a, user_id=m["user_id"],
                     role="team_admin", model="openrouter:a/b",
                     tokens_in=400000, tokens_out=20000, ms=106000, ok=True)
    telemetry.record("chat.message", team_id=team_b, user_id=m2["user_id"],
                     role="member", model="openrouter:c/d",
                     tokens_in=56, tokens_out=300, ms=3000, ok=True)
    telemetry.record("soa.chat", team_id=team_b, user_id=m2["user_id"],
                     role="member", model="openrouter:c/d",
                     tokens_in=172000, tokens_out=4000, ms=319000, ok=False,
                     error="cancelled")
    telemetry.record("prepare.run", team_id=team_a, user_id=m["user_id"],
                     role="team_admin", ms=81000, ok=False, error="Word export failed")

    rows = db.conn().execute("SELECT COUNT(*) n FROM usage_events WHERE event <> 'app.problem'").fetchone()["n"]
    check("all five were written locally", rows == 5, f"{rows} rows")

    print("\n-- no client data reaches the ledger -------------------------")
    telemetry.record("chat.message", team_id=team_a, user_id=m["user_id"],
                     client_name="Jane Client", case_name="SoA 2026",
                     message="the whole conversation", filename="statement.pdf",
                     tokens_in=10, tokens_out=10, ok=True)
    cols = [r[1] for r in db.conn().execute("PRAGMA table_info(usage_events)")]
    blob = str(db.conn().execute("SELECT * FROM usage_events").fetchall())
    for secret in ("Jane Client", "SoA 2026", "statement.pdf",
                   "the whole conversation"):
        check(f"'{secret}' is not in the ledger", secret not in blob)
    check("no client-ish columns exist",
          not any(x in cols for x in ("client_name", "case_name", "filename",
                                      "message")), str(cols))

    print("\n-- names, not ids -------------------------------------------")
    teams = usage.by_team(30)
    names = {t["name"] for t in teams}
    check("teams read by name", "Advice Team B" in names, str(names))
    check("the id is kept alongside for support",
          all(t.get("team_id") for t in teams), str(teams)[:200])
    members = usage.by_member(30)
    who = {x["name"] for x in members}
    check("members read by name", {"Meet Patel", "Sam Roy"} <= who, str(who))
    check("each member carries their team name",
          all(x["team_name"] for x in members), str(members)[:200])

    print("\n-- the numbers are right ------------------------------------")
    totals = usage.firm_totals(30)
    # Summed from the ledger rather than typed in: a hand-added constant tests
    # the arithmetic of whoever wrote the test, not the arithmetic of the code.
    expected = db.conn().execute(
        "SELECT SUM(tokens_in) + SUM(tokens_out) AS t FROM usage_events"
    ).fetchone()["t"]
    check("firm token total is the sum of every row",
          totals["tokens"] == expected, f'{totals["tokens"]} vs {expected}')
    check("and it is the six runs recorded above", expected == 762376,
          f"got {expected}")
    check("both teams counted", totals["teams"] == 2, str(totals))
    check("seconds, not milliseconds", totals["seconds"] == 1086,
          f'got {totals["seconds"]}')
    acts = {a["event"]: a for a in usage.by_activity(30)}
    # A cancelled run is not a failure — it is a choice, and lumping the two
    # together would make a busy afternoon look like a broken install.
    check("a cancelled run counts as cancelled, not failed",
          acts["soa.chat"]["cancelled"] == 1 and acts["soa.chat"]["failed"] == 0,
          str(acts["soa.chat"]))
    check("a real failure counts as failed",
          acts["prepare.run"]["failed"] == 1, str(acts["prepare.run"]))
    check("activities are labelled in plain words",
          acts["soa.chat"]["label"] == "SoA drafting", str(acts["soa.chat"]))
    check("cancelled runs still count their tokens",
          acts["soa.chat"]["tokens"] == 176000, str(acts["soa.chat"]))

    print("\n-- a deleted member's usage does not vanish -----------------")
    before = usage.firm_totals(30)["tokens"]
    c.request("DELETE", f'/api/users/{m2["user_id"]}', params={"confirm": "Sam Roy"})
    after = usage.firm_totals(30)["tokens"]
    check("the firm total is unchanged", before == after, f"{before} -> {after}")
    gone = [x for x in usage.by_member(30) if x["user_id"] == m2["user_id"]]
    check("their line reads 'Removed person'",
          gone and gone[0]["name"] == "Removed person", str(gone)[:160])

    print("\n-- the API, and who may see what ----------------------------")
    r = c.get("/api/usage?days=30").json()
    check("an owner sees the whole firm", r["scope"] == "firm", str(r)[:160])
    check("the firm is named", r["firm_name"] == "Bridge Point Consultancy",
          str(r.get("firm_name")))
    check("teams are listed for the owner", len(r["teams"]) == 2, str(r["teams"])[:200])
    check("the owner can pick a team", r["can_pick_team"] is True)

    r = c.get(f"/api/usage?days=30&team={team_a}").json()
    check("an owner can drill into one team", r["scope"] == "team"
          and r["team_id"] == team_a, str(r)[:160])

    mem = TestClient(app)
    mem.post("/api/auth/login", json={"username": "meet", "password": "member-password-1"})
    r = mem.get("/api/usage?days=30").json()
    check("a team admin is scoped to their team", r["scope"] == "team"
          and r["team_id"] == team_a, str(r)[:200])
    check("and is not offered other teams", r["can_pick_team"] is False)
    rr = mem.get(f"/api/usage?days=30&team={team_b}")
    check("asking for another team is refused", rr.status_code == 403, rr.text[:160])

    print("\n-- the window is fixed, not free-form -----------------------")
    check("an odd window falls back to 30",
          c.get("/api/usage?days=4321").json()["days"] == 30)
    check("7 days is honoured", c.get("/api/usage?days=7").json()["days"] == 7)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
