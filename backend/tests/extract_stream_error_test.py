"""
extract-stream must never die silently.

Run:  python tests/extract_stream_error_test.py

WHAT BROKE. A paraplanner prepared a case (two .xlsx files converted to the
new sheet_grid Markdown path, several others through Office) and pressed
"Review & send". The browser showed "Stream connection lost" — a dead
EventSource with no explanation — while plain, document-free chat kept
working fine on the same install.

The real cause: extract_stream's generator had a `try: ... finally:` around
the whole render-filter-call-persist sequence with NO `except` clause at all.
Any exception raised in there — reading a prepared file, building the model
payload, anything, whatever it turns out to be on a given machine — escaped
the generator entirely. FastAPI/Starlette can only respond to that by
dropping the connection outright; the browser's EventSource sees a bare
network failure, not a message, and shows the generic text above. The actual
exception went to a server console nobody was watching.

THIS TEST PROVES THE SAFETY NET, NOT ONE HYPOTHESIS. It forces a plain,
unrelated exception deep in the call chain (model_router.router.stream) —
deliberately NOT the specific xlsx code path, because the fix has to catch
ANY failure here, not just the one that happened to be reported. A case with
a real sheet_grid-converted file is prepared first, so the content list
genuinely mixes a "sheet" text part with other parts, matching the real
report as closely as a test without a live model key can.

MUTATION CHECK: with the `except Exception` clause in
routers/extraction.py's extract_stream removed, the first check below fails
with the TestClient raising the forced exception instead of the stream
completing — confirmed by hand before trusting this test.
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="ppxstream-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                      # noqa: E402
import test_activation_support                 # noqa: F401,E402  (licenses this install)
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from pathlib import Path                                # noqa: E402
from openpyxl import Workbook                           # noqa: E402
from fastapi.testclient import TestClient               # noqa: E402

from app.main import app                                 # noqa: E402
from app.services import model_router                    # noqa: E402
from app.services import extraction as extraction_service  # noqa: E402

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


xlsx_path = Path(_TMP) / "projection.xlsx"
wb = Workbook()
ws = wb.active
ws.title = "CashAccount"
ws["A18"] = "Financial Year"
ws["B18"] = "2022/2023"
wb.save(xlsx_path)

with TestClient(app) as c:
    print("\n-- set up a case with a sheet_grid-converted document ---------")
    c.post("/api/auth/signup", json={"username": "owner",
                                     "password": "owner-password-1",
                                     "display_name": "Owner",
                                     "firm_name": "Stream Test Firm"})
    adv = c.post("/api/advisors", json={"name": "A. Adviser"}).json()
    cl = c.post("/api/clients", json={"display_name": "Stream Client",
                                      "advisor_id": adv["advisor_id"]}).json()
    cid = cl["client_id"]
    cs = c.post(f"/api/clients/{cid}/cases",
               json={"client_id": cid, "year": "2026", "name": "SoA 2026"}).json()
    case_id = cs["case_id"]

    with open(xlsx_path, "rb") as f:
        up = c.post(f"/api/clients/{cid}/cases/{case_id}/upload",
                   files={"files": ("projection.xlsx", f,
                                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    check("upload accepted", up.status_code, 200)

    prep = c.post(f"/api/clients/{cid}/cases/{case_id}/prepare").json()
    item = next((it for it in prep.get("items", []) if it.get("kind") == "sheet"), None)
    check("the xlsx converted via sheet_grid, not Office", item is not None,
          note=f"manifest items: {prep.get('items')}")

    sel = c.put(f"/api/clients/{cid}/cases/{case_id}/selection",
               json={"selected": [item["id"]]})
    check("the sheet document is selected to send", sel.status_code, 200)

    print("\n-- a deep, unrelated exception must surface, not kill the stream")
    # No kit service is reachable from this test box, so the real failure
    # point (model_router.router.stream) is patched past the kit fetch too —
    # a fixed system prompt stands in for it, which is a FIXTURE concern, not
    # the thing under test here.
    orig_prompt = extraction_service.comprehension_system_prompt
    orig_stream = model_router.router.stream

    def _boom(*a, **k):
        raise RuntimeError("simulated provider-layer failure — not an xlsx bug")
        yield  # pragma: no cover — makes this a generator, matching the real signature

    extraction_service.comprehension_system_prompt = lambda: "test system prompt"
    model_router.router.stream = _boom
    try:
        resp = c.get(f"/api/clients/{cid}/cases/{case_id}/extract-stream")
    finally:
        extraction_service.comprehension_system_prompt = orig_prompt
        model_router.router.stream = orig_stream

    check("the request completes rather than raising out of the stream",
          resp.status_code, 200)
    body = resp.text
    check("an error event reached the stream",
          '"type": "error"' in body or '"type":"error"' in body, True,
          note=body[:500])
    check("the real exception text reached the browser, not a generic message",
          "simulated provider-layer failure" in body, True, note=body[:500])

    case_after = c.get(f"/api/clients/{cid}/cases").json()
    this_case = next((x for x in case_after if x["case_id"] == case_id), None)
    check("the case was put back to 'created', not left stuck 'extracting'",
          (this_case or {}).get("status"), "created")

print(f"\n{PASS} passed, {FAIL} failed")
import sys
sys.exit(1 if FAIL else 0)
