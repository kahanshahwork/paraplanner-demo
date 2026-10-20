"""
The other three kinds of run give the pet the right name and the right ending.

Run:  python tests/pets_runs_test.py

pets_test.py proves the tracker and the chat reply. This proves the call sites in
the case screens: Prepare, Extraction and Initial review each start a pet named
for the case, and end it as done / failed / stopped according to how the run
really ended. A pet that says "done" over a failed extraction would be worse than
no pet at all.
"""
import os
import sys
import tempfile
import threading
import time

_TMP = tempfile.mkdtemp(prefix="pppetruns-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                       # noqa: E402
import test_activation_support                           # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL", "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from pathlib import Path                                 # noqa: E402
from openpyxl import Workbook                            # noqa: E402
from fastapi.testclient import TestClient                # noqa: E402
from app.main import app                                  # noqa: E402
from app.services import activity                         # noqa: E402
import app.routers.extraction as ex_mod                   # noqa: E402
import app.services.extraction as ex_service              # noqa: E402
import app.services.readiness as rd_service               # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


activity.is_local_host = lambda h: True        # the test client stands in for this PC
NAME = "Okafor — SoA 2026"

xlsx = Path(_TMP) / "projection.xlsx"
wb = Workbook(); wb.active.title = "Cash"; wb.active["A1"] = "Year"; wb.active["B1"] = "2026"; wb.save(xlsx)

with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Pet Runs Firm"})
    adv = c.post("/api/advisors", json={"name": "A. Adviser"}).json()
    cid = c.post("/api/clients", json={"display_name": "Okafor", "advisor_id": adv["advisor_id"]}).json()["client_id"]
    case_id = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "SoA 2026"}).json()["case_id"]
    base = f"/api/clients/{cid}/cases/{case_id}"
    with open(xlsx, "rb") as f:
        c.post(f"{base}/upload", files={"files": ("projection.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})

    def pets():
        return activity.snapshot()

    print("\n-- Prepare -----------------------------------------------------")
    activity.reset()
    with c.stream("GET", f"{base}/prepare/stream?mode=fresh") as s:
        "".join(s.iter_text())
    p = pets()
    check("a prepare run made a pet named for the case", len(p) == 1 and p[0]["name"] == NAME and p[0]["task"] == "Prepare", str(p))
    check("a prepare that finished is done", p and p[0]["state"] == "done", str(p))
    check("a click goes to the documents screen", p and p[0]["page"] == f"/clients/{cid}/cases/{case_id}/extract", str(p))

    real_render = ex_mod.render
    ex_mod.render = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Word is not installed"))
    activity.reset()
    try:
        with c.stream("GET", f"{base}/prepare/stream?mode=fresh") as s:
            "".join(s.iter_text())
    finally:
        ex_mod.render = real_render
    check("a prepare that errored is failed", [x["state"] for x in pets()] == ["failed"], str(pets()))

    # make the case extractable for the rest
    prep = c.post(f"{base}/prepare").json()
    ids = [it["id"] for it in prep.get("items", []) if it.get("id")]
    c.put(f"{base}/selection", json={"selected": ids})

    print("\n-- Extraction -------------------------------------------------")
    real_stream, real_prompt = ex_service.stream_extraction, ex_service.comprehension_system_prompt
    ex_service.comprehension_system_prompt = lambda: "test"

    def ok_stream(rendered, **kw):
        yield {"type": "status", "message": "reading"}
        yield {"type": "complete", "ok": True, "model_id": "m", "tokens_in": 1, "tokens_out": 1,
               "ccm": {}, "files_read": [], "output_checks": []}
    ex_service.stream_extraction = ok_stream
    activity.reset()
    try:
        with c.stream("GET", f"{base}/extract-stream") as s:
            "".join(s.iter_text())
    finally:
        pass
    p = pets()
    check("an extraction made a pet named for the case", len(p) == 1 and p[0]["name"] == NAME and p[0]["task"] == "Extraction", str(p))
    check("a good extraction is done", p and p[0]["state"] == "done", str(p))

    def bad_stream(rendered, **kw):
        yield {"type": "complete", "ok": False, "error": "model refused", "tokens_in": 1, "tokens_out": 0}
    ex_service.stream_extraction = bad_stream
    activity.reset()
    with c.stream("GET", f"{base}/extract-stream") as s:
        "".join(s.iter_text())
    check("an extraction the model failed is failed", [x["state"] for x in pets()] == ["failed"], str(pets()))

    def exploding(rendered, **kw):
        raise RuntimeError("provider fell over")
        yield
    ex_service.stream_extraction = exploding
    activity.reset()
    with c.stream("GET", f"{base}/extract-stream") as s:
        "".join(s.iter_text())
    check("an extraction that raised is failed", [x["state"] for x in pets()] == ["failed"], str(pets()))

    def slow_stream(rendered, **kw):
        for i in range(80):
            yield {"type": "status", "message": f"step {i}"}
            time.sleep(0.05)
    ex_service.stream_extraction = slow_stream
    activity.reset()
    threading.Timer(0.5, lambda: c.post("/api/chat/runs/ex-run-1/cancel")).start()
    with c.stream("GET", f"{base}/extract-stream?run_id=ex-run-1") as s:
        "".join(s.iter_text())
    check("pressing Stop on an extraction ends the pet as stopped", [x["state"] for x in pets()] == ["stopped"], str(pets()))
    ex_service.stream_extraction, ex_service.comprehension_system_prompt = real_stream, real_prompt

    print("\n-- Initial review ------------------------------------------------")
    real_review = rd_service.stream_review

    def good_review(*a, **k):
        yield {"type": "status", "message": "reviewing"}
        yield {"type": "complete", "tokens_in": 1, "tokens_out": 1}
    rd_service.stream_review = good_review
    activity.reset()
    with c.stream("GET", f"{base}/review/stream") as s:
        "".join(s.iter_text())
    p = pets()
    check("a review made a pet named for the case", len(p) == 1 and p[0]["name"] == NAME and p[0]["task"] == "Initial review", str(p))
    check("a good review is done", p and p[0]["state"] == "done", str(p))
    check("a click goes to the review screen", p and p[0]["page"] == f"/clients/{cid}/cases/{case_id}/review", str(p))

    def bad_review(*a, **k):
        yield {"type": "error", "error": "no key"}
    rd_service.stream_review = bad_review
    activity.reset()
    with c.stream("GET", f"{base}/review/stream") as s:
        "".join(s.iter_text())
    check("a review that errored is failed", [x["state"] for x in pets()] == ["failed"], str(pets()))

    def slow_review(*a, **k):
        for i in range(80):
            yield {"type": "status", "message": f"step {i}"}
            time.sleep(0.05)
    rd_service.stream_review = slow_review
    activity.reset()
    threading.Timer(0.5, lambda: c.post("/api/chat/runs/rv-run-1/cancel")).start()
    with c.stream("GET", f"{base}/review/stream?run_id=rv-run-1") as s:
        "".join(s.iter_text())
    check("pressing Stop on a review ends the pet as stopped", [x["state"] for x in pets()] == ["stopped"], str(pets()))
    rd_service.stream_review = real_review

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
