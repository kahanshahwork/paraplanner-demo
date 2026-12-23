"""
A record of advice case made from the case the advice was written on.

Run:  python tests/roa_case_test.py

What is checked:
  1. The new case starts from a copy of the approved picture, with no model called, and
     the source case is left as it was.
  2. What was recorded as issued comes across as earlier advice; the review, plan and
     chats do not.
  3. Carried values are marked not_rechecked and carried goals earlier. Only the code
     sets or clears those marks.
  4. The new case cannot be read afresh, and the writer and reviewer are told what differs.
  5. Reasons reach a draft only once accepted.
"""
import json
import os
import tempfile

_TMP_ROOT = tempfile.mkdtemp(prefix="pproacase-")
os.environ["PP_DATA_ROOT"] = _TMP_ROOT
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")

import _paths  # noqa: F401,E402
import app.core.settings as _boot                  # noqa: E402
import test_activation_support                # noqa: E402
test_activation_support.license_this_install("RoA Firm")
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL", "PP_RUN_MODE"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP_ROOT:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient           # noqa: E402
from app.main import app                             # noqa: E402
from app.routers import chat as chat_router_mod      # noqa: E402
from app.services import drafting, extension, extraction, readiness, roa_case  # noqa: E402
from app.services import run_gateway                # noqa: E402

PASS, FAIL = [], []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print(("  ok   " if condition else "  FAIL ") + name + (f"  - {detail}" if detail and not condition else ""))


def _param(pid, label, value):
    return {"param_id": pid, "label": label, "value": value, "status": "established",
            "provenance": [{"doc_id": "doc_1", "excerpt": "x"}]}


PICTURE = {
    "subjects": [{"subject_id": "sub_1", "display_name": "Test Person"}],
    "areas": [{"area_id": "a1", "label": "Position",
               "parameters": [_param("p1", "Balance", "100"), _param("p2", "Fund", "Alpha")]}],
    "narratives": [{"narrative_id": "n1", "kind": "adviser_instruction", "verbatim": "OLD-DIRECTION",
                    "provenance": [{"doc_id": "doc_1"}]}],
    "observations": [], "documents": [{"doc_id": "doc_1", "filename": "notes.txt"}],
}


def run(client):
    r = client.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                              "display_name": "Owner", "firm_name": "RoA Firm"})
    check("owner created", r.status_code == 200, r.text)
    client.post("/api/auth/teams", json={"name": "Team One"})
    adv = client.post("/api/advisors", json={"name": "A. Adviser"}).json()
    cl = client.post("/api/clients", json={"display_name": "Test Client", "advisor_id": adv.get("advisor_id")}).json()
    cid = cl["client_id"]
    soa = client.post(f"/api/clients/{cid}/cases",
                      json={"client_id": cid, "year": "2025", "name": "SoA"}).json()["case_id"]
    make = lambda src, name="RoA": client.post(f"/api/roa/cases/{src}/record-of-advice-case",
                                               json={"name": name, "year": "2026"})
    check("nothing is made before the client information is approved", make(soa).status_code == 409)
    client.put(f"/api/clients/{cid}/cases/{soa}/ccm", json={"ccm": PICTURE})

    def issue(text, dated="2025-03-01", case=soa):
        return client.post(f"/api/roa/cases/{case}/issued", files={"document": ("soa.txt", text)},
                           data={"kind": "soa", "dated": dated})

    check("a future date is refused", issue(b"words", "2999-01-01").status_code == 409)
    r = issue(b"ISSUED-ADVICE-BODY")
    check("the signed copy is recorded as issued", r.status_code == 200, r.text[:200])
    # The source picture moves on after issue: the new case starts from what was relied on.
    later = json.loads(json.dumps(PICTURE))
    later["areas"][0]["parameters"][0]["value"] = "999"
    client.put(f"/api/clients/{cid}/cases/{soa}/ccm", json={"ccm": later})

    print("\n-- the new case --------------------------------------------------")
    r = make(soa)
    check("the case is made", r.status_code == 200, r.text[:200])
    roa = r.json()["case_id"]
    check("and linked to the one it came from", r.json()["parent_case_id"] == soa)
    got = client.get(f"/api/clients/{cid}/cases/{roa}/ccm").json()["ccm"]
    params = {p["param_id"]: p for p in got["areas"][0]["parameters"]}
    check("it holds the picture the advice relied on", params["p1"]["value"] == "100")
    check("carried values are not rechecked, as at the issue date",
          params["p1"].get("not_rechecked") == "2025-03-01")
    check("carried directions are marked earlier", got["narratives"][0].get("earlier") == "2025-03-01")
    source = client.get(f"/api/clients/{cid}/cases/{soa}/ccm").json()["ccm"]
    check("the source case is untouched", "not_rechecked" not in json.dumps(source)
          and source["areas"][0]["parameters"][0]["value"] == "999")
    docs = client.get(f"/api/roa/cases/{roa}").json()["documents"]
    check("the issued advice came across", len(docs) == 1 and docs[0]["from_case"] == soa, str(docs))
    client.delete(f"/api/roa/cases/{roa}/documents/{docs[0]['doc_id']}")
    check("one removed here is not brought back", client.get(f"/api/roa/cases/{roa}").json()["documents"] == [])
    issue(b"SECOND-ISSUE", "2025-09-01")
    docs = client.get(f"/api/roa/cases/{roa}").json()["documents"]
    check("advice issued later on the source is brought across", [d["dated"] for d in docs] == ["2025-09-01"])

    r = client.get(f"/api/clients/{cid}/cases/{roa}/extract-stream?mode=fresh")
    check("it cannot be read afresh", r.status_code == 400, r.text[:200])

    print("\n-- the marks after an update ------------------------------------")
    proposed = json.loads(json.dumps(got))
    pp = proposed["areas"][0]["parameters"]
    pp[0]["value"] = "150"                                    # changed
    pp[1].pop("not_rechecked")                                # the model may not clear a mark
    proposed["narratives"][0].pop("earlier")
    proposed["areas"][0]["parameters"].append(_param("p3", "Debt", "5"))
    merged, _ = extraction._merge(got, proposed)
    params = {p["param_id"]: p for p in merged["areas"][0]["parameters"]}
    check("a changed value is no longer unchecked", "not_rechecked" not in params["p1"])
    check("an untouched one stays unchecked, whatever the model sent", params["p2"].get("not_rechecked") == "2025-03-01")
    check("a new one carries no mark", "not_rechecked" not in params["p3"])
    check("an earlier direction stays earlier", merged["narratives"][0].get("earlier") == "2025-03-01")
    again = json.loads(json.dumps(got))
    again["areas"][0]["parameters"][1]["provenance"].append({"doc_id": "doc_2", "excerpt": "Alpha"})
    merged2, _ = extraction._merge(got, again)
    check("a value restated by a new document is checked",
          "not_rechecked" not in merged2["areas"][0]["parameters"][1])
    check("a dated update is asked for",
          extraction._user_content(type("R", (), {"files": []})(), "x", got)[0]["text"] == extension.DATED_INSTRUCTION)
    check("an ordinary picture is extended as before",
          extraction._user_content(type("R", (), {"files": []})(), "x", PICTURE)[0]["text"]
          == extension.EXTEND_INSTRUCTION)

    saved = json.loads(json.dumps(merged))
    client.put(f"/api/clients/{cid}/cases/{roa}/ccm", json={"ccm": saved})
    saved["areas"][0]["parameters"][1]["value"] = "Beta"
    client.put(f"/api/clients/{cid}/cases/{roa}/ccm", json={"ccm": saved})
    got = client.get(f"/api/clients/{cid}/cases/{roa}/ccm").json()["ccm"]
    check("a value edited by hand is no longer unchecked",
          "not_rechecked" not in got["areas"][0]["parameters"][1])

    found = client.get(f"/api/roa/cases/{roa}/changes").json()["changes"]
    check("the changes are worked out by the app",
          {r["param_id"] for r in found["changed"]} == {"p1", "p2"}
          and [r["param_id"] for r in found["added"]] == ["p3"] and found["unchecked"] == [], str(found))

    print("\n-- what the writer and the reviewer are sent ---------------------")
    run_gateway.system_prompt = lambda purpose: f"{purpose.upper()}-KIT-TEXT"
    client.put(f"/api/roa/cases/{roa}/check",
               json={"status": "unchanged", "checked_on": "2026-01-05", "how": "by email", "changes": ""})
    team_id = next(p.name for p in _boot.DATA_ROOT.rglob("teams/*") if p.is_dir() and any(p.iterdir()))
    _, block = chat_router_mod._case_context(roa, team_id, "roa")
    check("the writer is told what differs", "WHAT DIFFERS" in block and "was 100, now 150" in block, block[-400:])
    check("and given the earlier advice", "SECOND-ISSUE" in block)
    _, plain = chat_router_mod._case_context(soa, team_id, "soa")
    check("an ordinary SoA case is sent nothing new", roa_case.LEGEND not in plain and "WHAT DIFFERS" not in plain)
    said = readiness._record_of_advice_run(cid, roa, team_id, got)
    check("the reviewer is told this is a record of advice", "=== RUN: RECORD OF ADVICE ===" in said
          and "SECOND-ISSUE" in said)
    check("and an ordinary case is reviewed as before",
          readiness._record_of_advice_run(cid, soa, team_id, PICTURE) == "")

    print("\n-- reasons -------------------------------------------------------")
    path = drafting._reasons_file(team_id, cid, roa)
    path.write_text(json.dumps({"state": "done", "directions": drafting.tidy_reasons(json.dumps(
        {"directions": [{"direction": "Move the fund", "state": "proposed", "reason": "Lower cost",
                         "switch": True}]}))}), encoding="utf-8")
    check("an unaccepted reason reaches no draft", drafting.confirmed_reasons(team_id, cid, roa) == "")
    rid = drafting.get_reasons(team_id, cid, roa)["directions"][0]["id"]
    r = client.put(f"/api/drafting/cases/{roa}/reasons/{rid}", json={"text": "Lower cost"})
    check("an accepted one does", r.status_code == 200
          and "Lower cost" in drafting.confirmed_reasons(team_id, cid, roa), r.text[:200])
    check("with none confirmed the instruction is as before",
          drafting.instruction_text("soa", "", None, "", "")
          == drafting.instruction_text("soa", "", None, "", "", reasons=""))


def main():
    with TestClient(app) as client:
        run(client)
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
