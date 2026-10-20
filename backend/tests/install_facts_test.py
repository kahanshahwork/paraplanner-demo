"""
"The app is running, but on an older build" - the facts that explain it, the
idle check the update service relies on, the diagnostic mode, and the daily fuse.

Run:  python tests/install_facts_test.py

WHAT THIS GUARDS
 1. /health names the version answering, so the update service can tell the NEW
    code from an old process that is still serving.
 2. /health/idle tells the update service whether anyone is mid-run, and answers
    only to this PC.
 3. A process older than the files on disk is flagged (the classic "updated but
    never restarted"); other ParaIQ folders on the PC are named; the update
    service's last word is carried; none of it is client data.
 4. A supplier-set diagnostic mode lasts at most 72 hours however it is asked for,
    switches off when told, and raises the daily send cap tenfold meanwhile.
 5. The daily cap stops one sick PC from spending the whole fleet's allowance,
    counts what it dropped, and never touches usage (the bill).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="pp-facts-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402
import app.core.settings as _boot  # noqa: E402,F401

for stray in ("PP_OPENROUTER_API_KEY", "PP_KIT_API_KEY", "PP_CONTROL_URL", "PP_INSTALL_ID"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient               # noqa: E402

from app.core import settings as st                      # noqa: E402
from app.main import app                                 # noqa: E402
from app.services import cancel, fleet, install_facts    # noqa: E402
from app.storage import db                               # noqa: E402
from app.version import APP_VERSION                      # noqa: E402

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


c = TestClient(app)

print("\n-- /health and /health/idle -----------------------------------------")
r = c.get("/health").json()
check("health still says ok", r["status"] == "ok")
check("…and names the version that is answering", r["version"] == APP_VERSION, str(r))
check("…and the screens it holds", "ui_build" in r)
check("…and when this process started", abs(r["started_at"] - fleet.START_TIME) < 2)
r = c.get("/health/idle").json()
check("with nobody running anything it is idle", r == {"idle": True, "active_runs": 0}, str(r))
tok = cancel.begin("run_facts_1", "u1", "review")
r = c.get("/health/idle").json()
check("a run in progress makes it not idle", r["idle"] is False and r["active_runs"] == 1, str(r))
cancel.end("run_facts_1")
check("and it is idle again when the run ends", c.get("/health/idle").json()["idle"] is True)
from starlette.requests import Request as _Req           # noqa: E402
from fastapi import HTTPException as _HTTPException      # noqa: E402
import app.main as _main                                  # noqa: E402


def _req(host):
    return _Req({"type": "http", "method": "GET", "path": "/health/idle", "headers": [],
                 "client": (host, 4321), "query_string": b"", "server": ("x", 80)})


try:
    _main.health_idle(_req("203.0.113.9"))
    refused = False
except _HTTPException as e:
    refused = e.status_code == 404
check("a request from another machine is refused", refused)
check("one from this PC is answered", _main.health_idle(_req("127.0.0.1"))["idle"] is True)

print("\n-- a process older than the files on disk --------------------------------")
root = Path(tempfile.mkdtemp(prefix="pp-root-"))
(root / "install_manifest.json").write_text("{}")
now = time.time()
os.utime(root / "install_manifest.json", (now, now))
check("files written long after the process started: STALE", install_facts.stale_process(now - 3600, root) is True)
check("files written just before the process started: not stale", install_facts.stale_process(now + 5, root) is False)
check("files a moment after start (inside the slack): not stale", install_facts.stale_process(now - 60, root) is False)
check("no manifest: unknown, not a guess", install_facts.stale_process(now, Path(tempfile.mkdtemp())) is None)

print("\n-- other ParaIQ folders on the PC ------------------------------------------")
pf = Path(tempfile.mkdtemp(prefix="pp-pf-"))
(pf / "ParaIQ").mkdir(); (pf / "ParaIQ" / "install_manifest.json").write_text("{}")
(pf / "ParaIQ-Demo" / "backend").mkdir(parents=True); (pf / "ParaIQ-Demo" / "backend" / "channel.json").write_text("{}")
(pf / "Paraplanner-old").mkdir()                              # looks like ours by name, is not an install
(pf / "Microsoft Office").mkdir(); (pf / "Microsoft Office" / "install_manifest.json").write_text("{}")
check("a sibling install is named, an empty folder and an unrelated one are not",
      install_facts.other_installs(pf / "ParaIQ") == ["ParaIQ-Demo"], str(install_facts.other_installs(pf / "ParaIQ")))

print("\n-- what the update service last said --------------------------------------")
ud = Path(tempfile.mkdtemp(prefix="pp-upd-"))
check("never run: nothing", install_facts.updater_status(ud) == {})
(ud / "status.json").write_text(json.dumps({"state": "up to date", "installed_version": "0.7.15", "last_outcome": "ok",
    "last_check_at": 1_800_000_000, "detail": "x" * 400, "secret": "should not pass", "updater_version": "1"}))
s = install_facts.updater_status(ud)
check("its state, version and last result are carried", s["state"] == "up to date" and s["installed_version"] == "0.7.15" and s["last_outcome"] == "ok")
check("…trimmed, and only the known fields", len(s["detail"]) <= 120 and "secret" not in s)
(ud / "status.json").write_text("{not json")
check("a damaged file is nothing, not an error", install_facts.updater_status(ud) == {})

print("\n-- ParaIQ processes on the PC (diagnostic mode) -----------------------------")
ps = json.dumps([
    {"ProcessId": 11, "ExecutablePath": r"C:\Program Files\ParaIQ\python\pythonw.exe", "CreationDate": "/Date(1800000000000)/"},
    {"ProcessId": 12, "ExecutablePath": r"C:\Users\x\AppData\Local\Programs\Python\python.exe", "CreationDate": "x"},
    {"ProcessId": 13, "ExecutablePath": r"C:\Program Files\ParaIQ-Demo\python\pythonw.exe", "CreationDate": "/Date(1800000100000)/"},
])
procs = install_facts.parse_processes(ps)
check("only ParaIQ interpreters are kept", [p["pid"] for p in procs] == [11, 13], str(procs))
check("with their start time", procs[0]["started"].startswith("2027-01-15"), procs[0]["started"])
check("a single object (PowerShell's one-result shape) works", len(install_facts.parse_processes(json.dumps(
    {"ProcessId": 5, "ExecutablePath": r"C:\ParaIQ\python\pythonw.exe", "CreationDate": ""}))) == 1)
check("junk and empty give nothing", install_facts.parse_processes("") == [] and install_facts.parse_processes("nope") == [])

print("\n-- the snapshot -------------------------------------------------------------")
snap = fleet.health_snapshot()
check("it says where this process came from", snap["install"]["exe"] and snap["install"]["app_dir"] and "started_at" in snap["install"], str(snap.get("install")))
snap2 = fleet.health_snapshot()
check("and is stable between two looks (it never makes a snapshot 'new' by itself)", snap["install"] == snap2["install"])
check("it carries no client data", "Hollis" not in json.dumps(snap))
h0 = fleet.material_hash(snap)
a = dict(snap); a["install"] = {**snap["install"], "stale": True}
check("a process going stale is worth sending at once", fleet.material_hash(a) != h0)
b = dict(snap); b["updater"] = {"state": "failed", "installed_version": "0.7.15", "last_outcome": "rolled_back"}
check("so is the updater reporting a failure", fleet.material_hash(b) != h0)
b2 = dict(b); b2["updater"] = {**b["updater"], "at": 1, "last_check_at": 99}
check("but its routine check times are not", fleet.material_hash(b2) == fleet.material_hash(b))

print("\n-- diagnostic mode ------------------------------------------------------------")
check("off to begin with", fleet.diag_active() is False and "diag" not in fleet.health_snapshot())
fleet.apply_commands({"telemetry": "full", "ui_epoch": "", "diag_mode": {"until": int(time.time() + 3600)}})
check("the supplier switches it on for an hour", fleet.diag_active() is True)
check("the snapshot then says so", "diag" in fleet.health_snapshot() and fleet.health_snapshot()["diag"]["until"] > time.time())
fleet.apply_commands({"telemetry": "full", "ui_epoch": "", "diag_mode": {"until": int(time.time() + 500 * 3600)}})
check("however long is asked for, it lasts at most 72 hours", fleet.diag_until() <= time.time() + 72 * 3600 + 5, str(fleet.diag_until() - time.time()))
fleet.apply_commands({"telemetry": "full", "ui_epoch": "", "diag_mode": None})
check("a reply with no diagnostic mode switches it off", fleet.diag_active() is False)
fleet.apply_commands({"telemetry": "full", "ui_epoch": "", "diag_mode": {"until": int(time.time() - 10)}})
check("a time already past is off", fleet.diag_active() is False)
fleet.apply_commands({"telemetry": "full", "ui_epoch": "", "diag_mode": {"until": "garbage"}})
check("garbage does not raise and is off", fleet.diag_active() is False)

print("\n-- the daily fuse ----------------------------------------------------------------")
fleet._cap.update(day="", ops=0, errors=0, dropped_ops=0, dropped_errors=0, loaded=True)
items = list(range(fleet.OPS_CAP_PER_DAY + 50))
ok, over = fleet.cap_take("ops", items)
check("a normal day allows the cap and drops the rest", len(ok) == fleet.OPS_CAP_PER_DAY and len(over) == 50, f"{len(ok)} {len(over)}")
ok, over = fleet.cap_take("ops", [1, 2, 3])
check("once the cap is reached nothing more goes", ok == [] and len(over) == 3)
check("and what was dropped is counted for the snapshot", fleet.capped_today() == {"ops": 53}, str(fleet.capped_today()))
check("it is reported in the health snapshot", fleet.health_snapshot().get("capped") == {"ops": 53})
ok, over = fleet.cap_take("errors", list(range(10)))
check("errors have their own allowance", len(ok) == 10 and over == [])
fleet._cap["loaded"] = False
fleet._cap["day"] = ""
fleet._cap_load()
check("the count survives a restart (a crash loop cannot reset its own fuse)", fleet._cap["ops"] == fleet.OPS_CAP_PER_DAY, str(fleet._cap))
fleet.apply_commands({"telemetry": "full", "ui_epoch": "", "diag_mode": {"until": int(time.time() + 3600)}})
ok, over = fleet.cap_take("ops", list(range(100)))
check("diagnostic mode raises the allowance tenfold", len(ok) == 100 and over == [], f"{len(ok)} {len(over)}")
fleet.apply_commands({"telemetry": "full", "ui_epoch": "", "diag_mode": None})
fleet._cap["day"] = "1999-01-01"
ok, over = fleet.cap_take("ops", [1])
check("a new day starts again", ok == [1] and fleet._cap["ops"] == 1 and fleet._cap["dropped_ops"] == 0, str(fleet._cap))

print("\n-- through the real sender ----------------------------------------------------------")
import httpx  # noqa: E402
from app.services import telemetry  # noqa: E402
telemetry._ensure_worker = lambda: None                      # type: ignore
st.set_many({"PP_CONTROL_URL": "https://control.test.invalid", "PP_KIT_API_KEY": "pp1.dGVzdA.testsecret"})
posts = []


class Reply:
    status_code = 200
    text = "{}"
    headers = {"date": "Mon, 19 Oct 2026 12:00:00 GMT"}

    def json(self):
        return {"ok": True, "stored": 0}


httpx.post = lambda url, **kw: (posts.append((str(url), kw.get("json"))) or Reply())    # type: ignore
while telemetry._drain_once():
    pass
with db.tx() as cx:
    cx.execute("DELETE FROM usage_events")
fleet._cap.update(day=fleet._now().strftime("%Y-%m-%d"), ops=0, errors=0, dropped_ops=0, dropped_errors=0, loaded=True)
fleet.OPS_CAP_PER_DAY = 5
for i in range(12):
    fleet.record_ops("session.login", user=None) if False else fleet.record_ops("change.applied", detail={"what": f"t{i}"})
for i in range(3):
    telemetry.record("extraction.run", team_id="t", user_id="u", role="member", model="m", tokens_in=1, tokens_out=1, ms=1)
posts.clear()
telemetry._drain_once()
sent = [p[1] for p in posts if p[0].endswith("/v1/events")]
body = sent[0] if sent else {}
check("only the capped number of operations is sent", len(body.get("ops", [])) == 5, str(len(body.get("ops", []))))
check("usage is never capped - it is the bill", len(body.get("events", [])) == 3, str(len(body.get("events", []))))
rest = db.conn().execute("SELECT COUNT(*) AS n FROM ops_events WHERE sent_at IS NULL").fetchone()["n"]
check("the surplus is dropped rather than queued for tomorrow", rest == 0, str(rest))
check("and the drop is counted", fleet.capped_today().get("ops", 0) >= 1)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
