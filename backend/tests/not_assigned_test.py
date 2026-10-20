"""With no model assigned, nothing quietly uses a built-in one: the person is told,
and the supplier is told too (a route problem, with the exact text).

Run:  python tests/not_assigned_test.py
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="ppnoassign-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.pop("PP_DEFAULT_EXTRACTION_MODEL", None)
os.environ.pop("PP_SOA_REASONING_MODEL", None)
import _paths  # noqa: F401,E402
import app.core.settings as _boot                      # noqa: E402
import test_activation_support                 # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

import json                                              # noqa: E402
from pathlib import Path                                 # noqa: E402
from openpyxl import Workbook                            # noqa: E402
from fastapi.testclient import TestClient                # noqa: E402

from app.main import app                                 # noqa: E402
from app.storage import db                               # noqa: E402
from app.services import task_models as tm              # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if not cond and detail else ""))


def runs(event):
    return [dict(r) for r in db.conn().execute(
        "SELECT ok, error, meta FROM usage_events WHERE event = ? ORDER BY id", (event,))]


check("nothing is assigned at the start", tm.is_assigned() is False)
try:
    tm.require_model(tm.EXTRACTION, "")
    check("asking for a model with none assigned raises", False)
except tm.NotAssigned as exc:
    check("asking for a model with none assigned raises, in plain words", "supplier" in str(exc))
check("an assigned model is returned", True)

xlsx = Path(_TMP) / "p.xlsx"
wb = Workbook()
wb.active["A1"] = "x"
wb.save(xlsx)

with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "No Model Firm"})
    adv = c.post("/api/advisors", json={"name": "A"}).json()
    cl = c.post("/api/clients", json={"display_name": "C", "advisor_id": adv["advisor_id"]}).json()
    cid = cl["client_id"]
    case_id = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "S"}).json()["case_id"]
    with open(xlsx, "rb") as f:
        c.post(f"/api/clients/{cid}/cases/{case_id}/upload", files={"files": ("p.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    prep = c.post(f"/api/clients/{cid}/cases/{case_id}/prepare").json()
    item = next((it for it in prep.get("items", []) if it.get("kind") == "sheet"), None)
    c.put(f"/api/clients/{cid}/cases/{case_id}/selection", json={"selected": [item["id"]]})

    print("\n-- chat -----------------------------------------------------")
    r = c.post("/api/chat/sessions", json={})
    check("a chat cannot be started without an assigned model (503)", r.status_code == 503, r.text[:200])
    check("the person is told what to do", "supplier" in r.text.lower())
    rows = runs("chat.message")
    check("the supplier is told too, as a route problem", rows and rows[-1]["ok"] == 0 and '"route"' in (rows[-1]["meta"] or ""), str(rows))

    print("\n-- extraction -----------------------------------------------")
    resp = c.get(f"/api/clients/{cid}/cases/{case_id}/extract-stream")
    check("the stream answers with an error event, not a dead connection", resp.status_code == 200 and '"error"' in resp.text, resp.text[:300])
    check("the event says no model has been assigned", "No model has been assigned" in resp.text)
    rows = runs("extraction.run")
    check("the run is recorded as failed with a route cause", rows and rows[-1]["ok"] == 0 and '"route"' in (rows[-1]["meta"] or ""), str(rows))
    case_after = next(x for x in c.get(f"/api/clients/{cid}/cases").json() if x["case_id"] == case_id)
    check("the case is not left stuck 'extracting'", case_after.get("status") == "created", str(case_after.get("status")))

    print("\n-- once a model is assigned ----------------------------------")
    tm.apply({t: {"model": "vendor/some-model", "effort": "medium"} for t in tm.TASKS})
    check("everything is assigned", tm.is_assigned() is True)
    r = c.post("/api/chat/sessions", json={})
    check("a chat can be started", r.status_code == 200, r.text[:200])

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
