"""
"The app is running, but on an older build": the facts that explain it.

Run:  python tests/install_facts_test.py

WHAT THIS GUARDS
 1. /health names the version answering, the screens it holds and when the process
    started, so a launcher can tell new code from an old process still serving.
 2. A process older than the files on disk is flagged (the classic "updated but never
    restarted"); other ParaIQ folders on the PC are named; none of it is client data.
 3. The snapshot carries where the program runs from.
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

for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL", "PP_INSTALL_ID"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient               # noqa: E402

from app.main import app                                 # noqa: E402
from app.services import fleet, install_facts            # noqa: E402
from app.storage import db                               # noqa: E402
from app.version import APP_VERSION                      # noqa: E402

fleet.start_probes = lambda: None                        # type: ignore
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

print("\n-- /health ----------------------------------------------------------------")
r = c.get("/health").json()
check("health still says ok", r["status"] == "ok")
check("…and names the version that is answering", r["version"] == APP_VERSION, str(r))
check("…and the screens it holds", "ui_build" in r)
check("…and when this process started", abs(r["started_at"] - fleet.START_TIME) < 2)
check("there is no remote 'idle' or update endpoint any more",
      c.get("/health/idle").status_code in (404, 405))

print("\n-- a process older than the files on disk --------------------------------")
root = Path(tempfile.mkdtemp(prefix="pp-root-"))
(root / "install_manifest.json").write_text("{}")
now = time.time()
os.utime(root / "install_manifest.json", (now, now))
check("files written long after the process started: STALE",
      install_facts.stale_process(now - 3600, root) is True)
check("files written just before the process started: not stale",
      install_facts.stale_process(now + 5, root) is False)
check("files a moment after start (inside the slack): not stale",
      install_facts.stale_process(now - 60, root) is False)
check("no manifest: unknown, not a guess",
      install_facts.stale_process(now, Path(tempfile.mkdtemp())) is None)

print("\n-- other ParaIQ folders on the PC ------------------------------------------")
pf = Path(tempfile.mkdtemp(prefix="pp-pf-"))
(pf / "ParaIQ").mkdir(); (pf / "ParaIQ" / "install_manifest.json").write_text("{}")
(pf / "ParaIQ-Demo" / "backend").mkdir(parents=True)
(pf / "ParaIQ-Demo" / "backend" / "channel.json").write_text("{}")
(pf / "Paraplanner-old").mkdir()                    # looks like ours by name, is not an install
(pf / "Microsoft Office").mkdir(); (pf / "Microsoft Office" / "install_manifest.json").write_text("{}")
check("a sibling install is named, an empty folder and an unrelated one are not",
      install_facts.other_installs(pf / "ParaIQ") == ["ParaIQ-Demo"],
      str(install_facts.other_installs(pf / "ParaIQ")))

print("\n-- the snapshot -------------------------------------------------------------")
snap = fleet.snapshot()
inst = snap["install"]
check("it says where this process came from", inst["exe"] and inst["app_dir"] and inst["pid"],
      str(inst))
snap2 = fleet.snapshot()
check("and is stable between two looks (it never makes a snapshot 'new' by itself)",
      snap["install"] == snap2["install"])
check("it carries no client data", "Hollis" not in json.dumps(snap))
h0 = fleet.material_hash(snap)
a = dict(snap); a["install"] = {**snap["install"], "stale": True}
check("a process going stale is worth sending at once", fleet.material_hash(a) != h0)
b = dict(snap); b["install"] = {**snap["install"], "pid": 99999, "started_at": "later"}
check("but a new process id on its own is not", fleet.material_hash(b) == h0)
check("none of the removed update or diagnostic fields are present",
      not any(k in snap for k in ("updater", "diag", "capped", "sessions")))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
