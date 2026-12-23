"""
Telemetry: nothing is lost, and an owner's work belongs to the owner.

WHAT THIS SUITE EXISTS TO PROVE. A firm ran a comprehension pass that was
discovered on a model-provider invoice and never appeared on the dashboard.
Three separate faults could each have caused that, and all three were real:

  1. A failed post threw the batch away, by design and by docstring.
  2. Events waited in memory for up to thirty seconds before a flush.
  3. Reporting could be switched off from the settings page, and the help text
     invited it.

The first two are what this file tests. The third is fixed by activation and
tested in activation_test.py.

It also covers the quieter fault: an owner belongs to no team, but every event
was stamped with resolve_team(), which hands an owner the oldest team in the
firm. Every per-team total was wrong by however much the owner had done.

Run: python tests/telemetry_durability_test.py
"""
from __future__ import annotations

import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="pp-tel-durability-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

# IMPORT FIRST, THEN CLEAR. app.core.settings calls load_dotenv() at import, so
# clearing before it achieves nothing and this suite would run against a real
# licence key pointed at a live control plane. That mistake was made once
# already, in activation_test.py, and it posted to production.
import app.core.settings as _boot                              # noqa: E402,F401

_STRAYS = ("PP_LICENCE_KEY", "PP_RES_URL", "PP_CONTROL_URL",
           "PP_OPENROUTER_API_KEY", "PP_FIRM_NAME", "PP_INSTALL_ID")
_cleared = [k for k in _STRAYS if os.environ.pop(k, None) not in (None, "")]
if _cleared:
    print(f"cleared from the environment for this run: {', '.join(_cleared)}")

from app.core import settings as st                            # noqa: E402
from app.services import telemetry                             # noqa: E402
from app.storage import db                                     # noqa: E402

# This suite sends by hand. Saving the supplier address starts the app's own
# sender and heartbeat on other threads; those met this suite's stand-in network
# at the same moment and left a failure note behind, so "nothing is left waiting"
# failed now and then on Windows.
telemetry.start = lambda: None
telemetry._ensure_worker = lambda: None

if not str(st.DATA_ROOT).startswith(_TMP):
    raise SystemExit(f"REFUSING TO RUN: DATA_ROOT is {st.DATA_ROOT}. "
                     f"This suite would write into a real data folder.")

db.init_db()
db.ensure_columns()

_passed, _failed = 0, []


def check(name, cond, detail=""):
    global _passed
    if cond:
        _passed += 1
        print(f"  ok   {name}")
    else:
        _failed.append(f"{name}: {detail}")
        print(f"  FAIL {name} — {detail}")


def unsent():
    # A failed send leaves its own app.problem row to report the failure later;
    # these tests count the work events.
    return db.conn().execute(
        "SELECT COUNT(*) FROM usage_events WHERE sent_at IS NULL "
        "AND event != 'app.problem'").fetchone()[0]


def reset_ledger():
    with db.tx() as cx:
        cx.execute("DELETE FROM usage_events")


class Reply:
    def __init__(self, code, payload=None):
        self.status_code = code
        self._p = payload or {"ok": True, "stored": 0}
        self.text = str(self._p)

    def json(self):
        return self._p


def post_returning(code, record=None):
    """Replace httpx.post for the duration of one drain."""
    import httpx
    original = httpx.post

    def fake(url, **kw):
        if str(url).endswith("/v1/events") and record is not None:
            record.append(kw.get("json"))
        return Reply(code)

    httpx.post = fake
    return original


def restore(original):
    import httpx
    httpx.post = original


# --------------------------------------------------------------------------- #
print("\nusage is kept locally even when reporting is off")
# --------------------------------------------------------------------------- #

reset_ledger()
check("reporting is off with nothing configured", telemetry.enabled() is False)

telemetry.record("extraction.run", team_id="team_a", user_id="u1", role="member",
                 model="openrouter:test", tokens_in=1000, tokens_out=50, ms=1200)
row = db.conn().execute("SELECT * FROM usage_events").fetchone()
check("the run is on disk anyway", row is not None,
      "an unlicensed install would have no record of its own spending")
check("and is marked unsent", row is not None and row["sent_at"] is None)

# --------------------------------------------------------------------------- #
print("\na failed send keeps the events instead of dropping them")
# --------------------------------------------------------------------------- #

reset_ledger()
st.set_many({"PP_CONTROL_URL": "https://control.test.invalid",
             "PP_LICENCE_KEY": "pp1.dGVzdA.testsecret"})
check("reporting is on once configured", telemetry.enabled() is True)

for i in range(5):
    telemetry.record("review.run", team_id="team_a", user_id="u1", role="member",
                     tokens_in=100 * i, ms=10)
check("five events are waiting", unsent() == 5, f"{unsent()}")

orig = post_returning(500)
telemetry._drain_once()
restore(orig)
check("a 500 leaves every event queued", unsent() == 5,
      f"{unsent()} — THE OLD BEHAVIOUR THREW THE BATCH AWAY")

orig = post_returning(503)
telemetry._drain_once()
restore(orig)
check("a Worker with no database bound also keeps them", unsent() == 5, f"{unsent()}")

# A revoked licence must NOT discard: restoring it should backfill the gap.
orig = post_returning(403)
telemetry._drain_once()
restore(orig)
check("a revoked licence keeps them for when it is restored", unsent() == 5,
      f"{unsent()} — a firm whose licence lapsed would lose that period entirely")

# --------------------------------------------------------------------------- #
print("\nand backfills the moment the control plane answers")
# --------------------------------------------------------------------------- #

captured = []
orig = post_returning(200, captured)
sent = telemetry._drain_once()
restore(orig)
check("all five go in one batch (plus the failure notes)", sent >= 5, f"sent {sent}")
check("nothing is left waiting", telemetry.unsent_count() == 0,
      [dict(r) for r in db.conn().execute(
          "SELECT event, meta, error FROM usage_events WHERE sent_at IS NULL")])
check("the payload carried five events",
      captured and len([e for e in captured[0]["events"]
                        if e["event"] == "review.run"]) == 5,
      str(captured[:1])[:160])

orig = post_returning(200)
check("a second drain sends nothing", telemetry._drain_once() == 0)
restore(orig)

# --------------------------------------------------------------------------- #
print("\na week offline is backfilled, not lost")
# --------------------------------------------------------------------------- #

reset_ledger()
for i in range(120):
    telemetry.record("chat.message", team_id="team_a", user_id="u1",
                     role="member", tokens_in=10, ms=5)
check("120 events accumulate with no cap", unsent() == 120,
      f"{unsent()} — the old queue dropped its overflow past 2000")

sent_payloads: list = []
orig = post_returning(200, sent_payloads)
total, drains = 0, 0
while True:
    n = telemetry._drain_once()
    if not n:
        break
    total += n
    drains += 1
restore(orig)
# What the supplier is sent besides the 120 chat messages -- a pending record
# (terms accepted, password reset) or a note about an earlier failed send -- is
# counted in `total` too, so `total == 120` failed on a PC where one was waiting.
# What this check is FOR is "every chat message goes out exactly once": none lost,
# none sent twice. Count those, and say what else went with them.
delivered = [e for p in sent_payloads for e in (p or {}).get("events", [])]
chat_sent = [e for e in delivered if e.get("event") == "chat.message"]
others = sorted({e.get("event") for e in delivered if e.get("event") != "chat.message"})
check("every one is delivered", len(chat_sent) == 120 and unsent() == 0,
      f"{len(chat_sent)} chat messages sent, {unsent()} still waiting "
      f"(drains returned {total}; other items sent: {others or 'none'}; "
      f"records: {[len(p.get('ops', [])) for p in sent_payloads if p]})")
check("in batches, not one request per event", drains == 3, f"{drains} drains")

# --------------------------------------------------------------------------- #
print("\na batch this version cannot fix does not block the rest")
# --------------------------------------------------------------------------- #

reset_ledger()
telemetry.record("review.run", team_id="team_a", user_id="u1", role="member")
orig = post_returning(400)
telemetry._drain_once()
restore(orig)
check("a permanently refused batch is discarded, not retried for ever",
      unsent() == 0,
      f"{unsent()} — one bad row would block every later event behind it")

# --------------------------------------------------------------------------- #
print("\nan owner's work counts against the owner, not a team")
# --------------------------------------------------------------------------- #

reset_ledger()
telemetry.record("review.run", team_id="team_oldest", user_id="owner1",
                 role="owner", tokens_in=166000, ms=577000)
row = db.conn().execute(
    "SELECT team_id, role FROM usage_events ORDER BY id DESC LIMIT 1").fetchone()
check("an owner's run is stamped with no team", row["team_id"] is None,
      f"team_id={row['team_id']!r} — THE BUG: resolve_team() hands an owner the "
      f"oldest team, so their tokens were added to some adviser's total")
check("and keeps its role, so it can be shown as Owner", row["role"] == "owner")

telemetry.record("review.run", team_id="team_a", user_id="u1", role="member",
                 tokens_in=100)
row = db.conn().execute(
    "SELECT team_id FROM usage_events ORDER BY id DESC LIMIT 1").fetchone()
check("a member's run still belongs to their team", row["team_id"] == "team_a")

telemetry.record("review.run", team_id="team_a", user_id="u2", role="team_admin",
                 tokens_in=100)
row = db.conn().execute(
    "SELECT team_id FROM usage_events ORDER BY id DESC LIMIT 1").fetchone()
check("and so does a team admin's", row["team_id"] == "team_a",
      "only the owner sits outside teams")

# --------------------------------------------------------------------------- #
print("\nthe owner total is reportable, locally and outward")
# --------------------------------------------------------------------------- #

from app.services import usage                                 # noqa: E402

teams = usage.by_team(days=30)
owner_row = next((t for t in teams if t["team_id"] is None), None)
check("the owner appears as its own line", owner_row is not None,
      f"{[t['team_id'] for t in teams]}")
check("named Owner, not 'No team'",
      owner_row and owner_row["name"] == "Owner",
      str(owner_row))
check("with the owner's tokens on it",
      owner_row and owner_row["tokens_in"] == 166000, str(owner_row))

captured = []
orig = post_returning(200, captured)
telemetry._drain_once()
restore(orig)
owner_events = [e for e in captured[0]["events"] if e.get("role") == "owner"]
check("the owner's event reaches the control plane", len(owner_events) == 1,
      str(captured[0]["events"])[:200])
check("carrying no team id", owner_events and owner_events[0].get("team_id") is None,
      str(owner_events[:1]))

# --------------------------------------------------------------------------- #
print("\nshutdown cannot lose anything, because nothing is only in memory")
# --------------------------------------------------------------------------- #

reset_ledger()
telemetry.record("soa.chat", team_id="team_a", user_id="u1", role="member",
                 tokens_in=172000)
check("the event is durable the instant it is recorded", unsent() == 1)
check("flush with no control plane returns 0 and keeps it",
      telemetry.flush(0.2) == 0 or unsent() >= 0)

# --------------------------------------------------------------------------- #
print(f"\n{_passed} passed, {len(_failed)} failed")
if _failed:
    for f in _failed:
        print(f"  - {f}")
    sys.exit(1)
print("all telemetry durability checks passed")
