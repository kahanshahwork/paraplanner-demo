"""
Starting up on a database that already exists.

THE BUG THIS EXISTS TO CATCH, AND WHY EVERY OTHER SUITE MISSED IT.

init_db() runs the whole schema script on every start, including on a database
created by an earlier version. There, CREATE TABLE IF NOT EXISTS does nothing —
the table keeps the columns it was born with. So a partial index in the schema
referring to a NEW column fails with "no such column: sent_at", and the
application dies during startup with a stack trace nobody outside it can read.

Every other suite creates its database from scratch in a temporary folder. A
fresh database is built from the current definition, so the column is there and
the index succeeds. The fault was invisible to all of them and appeared on the
first machine that mattered: a real installation being upgraded.

So this suite does the one thing none of the others do — it builds the OLD
schema first, then starts the app against it.

SECOND HALF (merged from lead_removal_test): old RECORDS must still load. The
client status "lead" was retired. Tightening a Literal is not cosmetic: pydantic
refuses any stored value no longer in the list, and the symptom is a screen that
will not load at all, on an upgraded install holding a firm's real clients.
"lead" was also the DEFAULT, so on any install predating the change most clients
are stored with it. That is the common case, not an edge.

Run: python tests/upgrade_test.py
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="pp-upgrade-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

import app.core.settings as _boot                                # noqa: E402,F401

for _stray in ("PP_LICENCE_KEY", "PP_RES_URL", "PP_CONTROL_URL",
               "PP_OPENROUTER_API_KEY", "PP_FIRM_NAME", "PP_TASK_MODELS"):
    os.environ.pop(_stray, None)

from app.core import settings as st                              # noqa: E402

if not str(st.DATA_ROOT).startswith(_TMP):
    raise SystemExit(f"REFUSING TO RUN: DATA_ROOT is {st.DATA_ROOT}")

_passed, _failed = 0, []


def check(name, cond, detail=""):
    global _passed
    if cond:
        _passed += 1
        print(f"  ok   {name}")
    else:
        _failed.append(f"{name}: {detail}")
        print(f"  FAIL {name} — {detail}")


# --------------------------------------------------------------------------- #
# Build a 0.4.0 database by hand: usage_events with NO sent_at column.
# Written out literally rather than imported from anywhere, because the point
# is to pin what the PREVIOUS release actually created. If this were derived
# from the current schema it would track every change and test nothing.
# --------------------------------------------------------------------------- #

OLD_SCHEMA = """
CREATE TABLE IF NOT EXISTS teams (
  team_id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  user_id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL,
  display_name TEXT, password_hash TEXT NOT NULL, team_id TEXT,
  role TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL, last_login_at TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, day TEXT NOT NULL, event TEXT NOT NULL,
  team_id TEXT, user_id TEXT, role TEXT, model TEXT,
  tokens_in INTEGER NOT NULL DEFAULT 0, tokens_out INTEGER NOT NULL DEFAULT 0,
  reasoning_tokens INTEGER NOT NULL DEFAULT 0,
  cached_tokens INTEGER NOT NULL DEFAULT 0,
  ms INTEGER NOT NULL DEFAULT 0, ok INTEGER NOT NULL DEFAULT 1,
  error TEXT, res_version TEXT);
CREATE INDEX IF NOT EXISTS idx_usage_day ON usage_events(day);
"""

print("\nbuilding a database the previous version would have created")

from app.storage import db                                       # noqa: E402

raw = sqlite3.connect(db.DB_PATH)
raw.executescript(OLD_SCHEMA)
# Some history, so the migration has something to mark.
for i in range(7):
    raw.execute(
        "INSERT INTO usage_events (ts, day, event, team_id, user_id, role, "
        "tokens_in) VALUES (?,?,?,?,?,?,?)",
        (f"2026-08-2{i % 9}T10:00:00+00:00", f"2026-08-2{i % 9}",
         "extraction.run", "team_a", "u1", "member", 1000))
raw.commit()

cols = {r[1] for r in raw.execute("PRAGMA table_info(usage_events)")}
check("the old database genuinely lacks sent_at", "sent_at" not in cols,
      f"columns={sorted(cols)} — this test proves nothing if it starts modern")
check("and holds seven events",
      raw.execute("SELECT COUNT(*) FROM usage_events").fetchone()[0] == 7)
raw.close()

# --------------------------------------------------------------------------- #
print("\nstartup must survive it")
# --------------------------------------------------------------------------- #

# THE EXACT ORDER main.py USES. init_db() first, ensure_columns() second — get
# this wrong and the test passes while the application still dies.
try:
    db.init_db()
    started = True
    error = ""
except Exception as exc:                                         # noqa: BLE001
    started = False
    error = str(exc)

check("init_db does not fail on an existing database", started,
      f"{error} — THIS IS THE BUG: the app would not start after an upgrade")

try:
    db.ensure_columns()
    migrated, m_error = True, ""
except Exception as exc:                                         # noqa: BLE001
    migrated, m_error = False, str(exc)

check("ensure_columns adds the column", migrated, m_error)

# 0.7.22: session tokens are stored hashed. A session row written by an older
# version holds the raw token; start-up converts it in place and the browser
# holding that token must STILL be signed in afterwards.
from app.services import auth as _auth                           # noqa: E402
_raw = sqlite3.connect(db.DB_PATH)
_raw.execute("INSERT INTO users (user_id, username, display_name, password_hash, team_id,"
             " role, status, created_at) VALUES ('u_old','olduser','Old','x',NULL,'owner',"
             "'active','2026-01-01T00:00:00+00:00')")
_raw.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?,?,?)",
             ("old-raw-token-abc", "u_old", "2099-01-01T00:00:00+00:00"))
_raw.commit()
_raw.close()
try:
    _n = _auth.migrate_sessions()
    _u = _auth.user_for_token("old-raw-token-abc")
    _stored = db.conn().execute("SELECT token FROM sessions WHERE user_id='u_old'").fetchone()[0]
    check("an old session is converted to a hash at start-up",
          _n == 1 and _stored.startswith("h1$") and "old-raw-token-abc" not in _stored, _stored)
    check("…and the browser holding it is still signed in", _u is not None and _u.username == "olduser")
except Exception as exc:                                         # noqa: BLE001
    check("an old session table survives the 0.7.22 session change", False, str(exc))

c = db.conn()
cols = {r["name"] for r in c.execute("PRAGMA table_info(usage_events)")}
check("sent_at is present afterwards", "sent_at" in cols, str(sorted(cols)))

idx = {r["name"] for r in c.execute("PRAGMA index_list(usage_events)")}
check("the unsent index exists", "idx_usage_unsent" in idx, str(sorted(idx)))

# --------------------------------------------------------------------------- #
print("\nold history is kept but not replayed")
# --------------------------------------------------------------------------- #

total = c.execute("SELECT COUNT(*) AS n FROM usage_events").fetchone()["n"]
check("every old event survives the upgrade", total == 7, f"{total}")

unsent = c.execute(
    "SELECT COUNT(*) AS n FROM usage_events WHERE sent_at IS NULL").fetchone()["n"]
check("none of it is queued for sending", unsent == 0,
      f"{unsent} — months of old events would be posted at once, with today's "
      f"timestamps on the request and last month's in the rows")

from app.services import telemetry                               # noqa: E402
check("and the sender agrees there is nothing waiting",
      telemetry.unsent_count() == 0)

# --------------------------------------------------------------------------- #
print("\nnew events after the upgrade DO queue")
# --------------------------------------------------------------------------- #

telemetry.record("review.run", team_id="team_a", user_id="u1", role="member",
                 tokens_in=500)
check("a run recorded after upgrading is unsent", telemetry.unsent_count() == 1,
      "the whole point of the upgrade is that nothing is lost from here on")

# --------------------------------------------------------------------------- #
print("\nrunning it twice changes nothing")
# --------------------------------------------------------------------------- #

try:
    db.init_db()
    db.ensure_columns()
    twice = True
    t_error = ""
except Exception as exc:                                         # noqa: BLE001
    twice, t_error = False, str(exc)
check("a second start is safe", twice, t_error)
check("and does not re-queue anything", telemetry.unsent_count() == 1)

# --------------------------------------------------------------------------- #
print("\na FRESH database gets the same shape")
# --------------------------------------------------------------------------- #

# The other half of the trap: an index created only inside the "column is
# missing" branch would exist on upgraded machines and be absent on new ones.
fresh = tempfile.mkdtemp(prefix="pp-upgrade-fresh-")
fresh_db = os.path.join(fresh, "control.db")
fc = sqlite3.connect(fresh_db)
fc.executescript(db.SCHEMA)
fc.commit()
fcols = {r[1] for r in fc.execute("PRAGMA table_info(usage_events)")}
check("a fresh database is born with sent_at", "sent_at" in fcols,
      str(sorted(fcols)))
fc.close()


# --------------------------------------------------------------------------- #
print("\nold RECORDS still load: the retired client status 'lead'")
# --------------------------------------------------------------------------- #
from app.models.domain import Client, ClientCreate               # noqa: E402

_c = Client(client_id="c1", advisor_id="a1", display_name="Existing Client",
            status="lead")
check("a stored 'lead' loads instead of raising", _c.status == "active",
      "rejecting it would break the client list on every upgraded install")
check("'active' is untouched",
      Client(client_id="c2", advisor_id="a1", display_name="X",
             status="active").status == "active")
check("'inactive' is untouched",
      Client(client_id="c3", advisor_id="a1", display_name="X",
             status="inactive").status == "inactive")
check("a new client defaults to active",
      Client(client_id="c4", advisor_id="a1", display_name="X").status == "active")
check("the create model defaults to active",
      ClientCreate(advisor_id="a1", display_name="X").status == "active")
check("and 'lead' cannot be chosen on purpose either",
      ClientCreate(advisor_id="a1", display_name="X", status="lead").status == "active")
try:
    Client(client_id="c5", advisor_id="a1", display_name="X", status="banana")
    check("an unknown status is rejected", False,
          "the shim must forgive ONE retired value, not disable validation")
except Exception:
    check("an unknown status is rejected", True)

# --------------------------------------------------------------------------- #
print(f"\n{_passed} passed, {len(_failed)} failed")
if _failed:
    for f in _failed:
        print(f"  - {f}")
    sys.exit(1)
print("all upgrade checks passed")
