"""
The case pipeline, end to end, on disk.

Run:  python tests/pipeline_test.py

WHY THIS EXISTS. Approving a CCM wrote current.json and pointer.json correctly
and then failed, silently, to update the case record — because CCMRepo.save
called CaseRepo(self.firm), and CaseRepo takes (team, firm). The firm was
passed as the team, the path did not exist, and update() returned None with no
error. The visible result was a fully approved CCM sitting on disk while the
Client information step and the SoA chat both stayed locked, with nothing
anywhere to explain why. ExtractionRepo.save_result had the identical bug,
which is why a finished extraction left the case reading "extracting".

Every check below reads the CASE RECORD, not the return value of the call that
was supposed to change it. That distinction is the whole point: the old code
returned a perfectly good version number while writing nothing.
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="pppipe-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
import app.core.settings as _boot                     # noqa: E402
import test_activation_support                # noqa: F401,E402  (licenses this install)
for stray in ("PP_OPENROUTER_API_KEY", "PP_KIT_API_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_KIT_API_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient              # noqa: E402
from app.main import app                                # noqa: E402
from app.storage.repositories import CaseRepo, CCMRepo, ExtractionRepo  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name +
          (f"  — {detail}" if detail and not cond else ""))


with TestClient(app) as c:
    print("\n-- setup -----------------------------------------------------")
    c.post("/api/auth/signup", json={"username": "owner",
                                     "password": "owner-password-1",
                                     "display_name": "Owner",
                                     "firm_name": "Pipeline Firm"})
    teams = c.get("/api/auth/teams").json()
    team_id = teams[0]["team_id"]
    adv = c.post("/api/advisors", json={"name": "A. Adviser"}).json()
    cl = c.post("/api/clients", json={"display_name": "Pipeline Client",
                                      "advisor_id": adv["advisor_id"]}).json()
    cid = cl["client_id"]
    cs = c.post(f"/api/clients/{cid}/cases",
                json={"client_id": cid, "year": "2026", "name": "SoA 2026"}).json()
    case_id = cs["case_id"]
    check("a case was created", bool(case_id), str(cs)[:160])
    check("it starts as 'created'", cs.get("status") == "created", str(cs)[:160])
    check("with no CCM", cs.get("ccm_version") == 0, str(cs)[:160])

    print("\n-- extraction marks the case extracted -----------------------")
    ExtractionRepo(team_id).save_result(cid, case_id, {
        "ok": True, "model_id": "test", "tokens_in": 1, "tokens_out": 1,
        "error": None, "render_notes": [], "files_read": [], "draft_ccm": {"a": 1},
        "raw_text": ""})
    case = CaseRepo(team_id).get(cid, case_id)
    check("the case record says 'extracted', not 'extracting'",
          case and case.status == "extracted",
          f"status is {case.status if case else 'MISSING'}")

    print("\n-- approving a CCM unlocks the rest --------------------------")
    version = CCMRepo(team_id).save(cid, case_id, {"areas": [], "client": {}})
    check("save reports version 1", version == 1, str(version))
    # THE CHECK THAT MATTERED. save() returned 1 even when nothing was written.
    check("the CCM is readable back",
          CCMRepo(team_id).get_current(cid, case_id) is not None)
    case = CaseRepo(team_id).get(cid, case_id)
    check("the CASE RECORD carries the version",
          case and case.ccm_version == 1,
          f"ccm_version is {case.ccm_version if case else 'MISSING'} — "
          f"this is what keeps CCM and chat locked")
    check("the case record says 'verified'",
          case and case.status == "verified",
          f"status is {case.status if case else 'MISSING'}")

    print("\n-- and the app agrees ----------------------------------------")
    api_case = c.get(f"/api/clients/{cid}/cases/{case_id}").json()
    check("the API reports the version", api_case.get("ccm_version") == 1,
          str(api_case)[:200])
    check("the API reports 'verified'", api_case.get("status") == "verified",
          str(api_case)[:200])
    listed = c.get(f"/api/clients/{cid}/cases").json()
    check("the case list agrees too",
          any(x.get("ccm_version") == 1 for x in listed), str(listed)[:200])

    print("\n-- a second approval bumps the version -----------------------")
    v2 = CCMRepo(team_id).save(cid, case_id, {"areas": [], "client": {"x": 1}})
    case = CaseRepo(team_id).get(cid, case_id)
    check("version 2 is recorded on the case", v2 == 2 and case.ccm_version == 2,
          f"save said {v2}, case says {case.ccm_version if case else 'MISSING'}")

    print("\n-- the case is now selectable for SoA chat -------------------")
    # Locked until the case record shows an approved CCM — the symptom that
    # started all this.
    cases = c.get("/api/chat/cases").json()
    # The picker returns each entry keyed 'id', not 'case_id'.
    rows = cases if isinstance(cases, list) else cases.get("cases", [])
    ids = [x.get("id") or x.get("case_id") for x in rows]
    check("an approved case appears in the chat picker", case_id in ids,
          str(cases)[:200])

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
raise SystemExit(1 if FAIL else 0)
