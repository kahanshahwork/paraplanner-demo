#!/usr/bin/env python3
"""Adding documents to an existing picture, end to end through the stream.

    python tests/add_documents_e2e_test.py

A stand-in model replaces the provider (no key, no network). What is real: the
upload, preparation and selection, the route, the message the model would be sent,
the merge repair, the saved record, the run history and the pointer sources.

WHAT THIS PINS.
  * A FRESH run sends the documents and no picture (exactly as before).
  * An ADD run sends the existing picture AND only the selected new documents,
    with the extension instruction; the picture is marked as context, not source.
  * The model's careless reply is repaired: what it dropped is put back, the
    adviser's resolved conflict is not reopened, and the report says so.
  * The saved record says it was an addition, what it was built on, and what changed.
  * Both runs are in the history, the later one current.
  * The value checks shown after extraction carry their sources (document, page,
    quoted excerpt), and say so plainly when the picture records none.

MUTATION CHECK: remove `base_ccm=base_ccm` from the stream_extraction call in
routers/extraction.py -> the 'sends the picture' checks fail; remove
`extension.reconcile` in services/extraction.py -> the repair checks fail.
"""
import json
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="ppadde2e-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                       # noqa: E402
import test_activation_support                           # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient                # noqa: E402
from app.main import app                                  # noqa: E402
from app.services import model_router, extraction as xs   # noqa: E402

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


def P(pid, label, value=None, status="established", **kw):
    return {"param_id": pid, "label": label, "value": value, "status": status,
            "provenance": [{"doc_id": "d1", "page": 3, "excerpt": "Salary $90,000"}], **kw}


FIRST = {
    "subjects": [{"subject_id": "s1", "display_name": "Alex"}],
    "documents": [{"doc_id": "d1", "filename": "factfind.xlsx"}],
    "areas": [{"area_id": "a1", "label": "Income", "parameters": [
        P("p1", "Salary", 90000, unit="AUD"),
        P("p2", "Bonus", None, "not_disclosed"),
        P("p4", "Rent", 500, "conflicted", conflict={"resolution": "use 520", "values": [
            {"doc_id": "d1", "page": 2, "excerpt": "500"}]}),
        P("p7", "Hours", "lots", unit="AUD"),                       # a value check will flag this
    ]}],
    "narratives": [{"narrative_id": "n1", "verbatim": "retire at 60"}],
    "observations": [],
}
# a careless extension: drops the narrative and p4, fills the blank
SECOND = json.loads(json.dumps(FIRST))
SECOND["documents"].append({"doc_id": "d2", "filename": "payslip.xlsx"})
SECOND["areas"][0]["parameters"] = [p for p in SECOND["areas"][0]["parameters"] if p["param_id"] != "p4"]
SECOND["areas"][0]["parameters"][1].update(value=5000, status="established",
                                             provenance=[{"doc_id": "d2", "page": 1, "excerpt": "Bonus 5,000"}])
SECOND["areas"][0]["parameters"].append(P("p8", "Tax withheld", 22000))
SECOND["narratives"] = []

sent = []
reply = {"text": json.dumps(FIRST)}


def fake_stream(**kw):
    sent.append(kw["messages"])
    yield {"type": "delta", "text": reply["text"]}
    yield {"type": "done", "text": reply["text"], "tokens_in": 100, "tokens_out": 50}


xs.comprehension_system_prompt = lambda: "test system prompt"
model_router.router.stream = fake_stream


def flatten(content):
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))


def run(c, base, qs=""):
    r = c.get(f"{base}/extract-stream{qs}")
    events = [json.loads(f[5:]) for f in r.text.split("\n\n") if f.startswith("data:")]
    if not any(e.get("type") == "complete" for e in events):
        print("   (no complete event) status", r.status_code, r.text[:600])
    return r, events


with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Add Firm"})
    adv = c.post("/api/advisors", json={"name": "Ann"}).json()["advisor_id"]
    cid = c.post("/api/clients", json={"display_name": "Alex", "advisor_id": adv}).json()["client_id"]
    case = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "FY"}).json()["case_id"]
    base = f"/api/clients/{cid}/cases/{case}"

    def upload(name, text):
        import io
        from openpyxl import Workbook
        wb = Workbook(); wb.active["A1"] = text
        buf = io.BytesIO(); wb.save(buf)
        return c.post(f"{base}/upload", files={"files": (name, buf.getvalue(),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})

    def select_only(names):
        prep = c.post(f"{base}/prepare").json()
        ids = [it["id"] for it in prep.get("items", []) if it.get("name") in names or it.get("filename") in names]
        if not ids:                                            # fall back: match on any name-like field
            ids = [it["id"] for it in prep.get("items", []) if any(n in json.dumps(it) for n in names)]
        pr = c.put(f"{base}/selection", json={"selected": ids})
        if pr.status_code != 200 or pr.json().get("count") != len(ids):
            print("   (selection) ", pr.status_code, pr.text[:300], json.dumps(prep)[:500])
        return ids

    print("\n-- a fresh run: documents only, no picture --------------------")
    upload("factfind.xlsx", "Fact find. Salary $90,000. Rent 500.")
    check("the first file is selected", len(select_only(["factfind.xlsx"])), 1)
    r, ev = run(c, base)
    done = next(e for e in ev if e["type"] == "complete")
    check("the run completes", done["ok"], True, r.text[:300])
    text = flatten(sent[-1][1]["content"])
    check("a fresh run sends no picture", "EXISTING PICTURE" in text, False)
    check("a fresh run has no merge report", done.get("merge_report"), None)
    rec = c.get(f"{base}/extraction").json()
    check("the record says it was a fresh picture", (rec["mode"], rec["base"]), ("fresh", None))

    print("\n-- the pointers after extraction say where they come from ------")
    chk = next(x for x in done["output_checks"] if x["param_id"] == "p7")
    check("a value check carries its source document", chk["sources"][0]["document"], "factfind.xlsx")
    check("and the page", chk["sources"][0]["page"], 3)
    check("and the quoted excerpt", chk["sources"][0]["excerpt"], "Salary $90,000")
    check("and the value it is about", chk["value"], "lots")
    bare = xs.check_ccm({"areas": [{"label": "A", "parameters": [
        {"param_id": "z", "label": "Z", "value": "x", "status": "established", "unit": "AUD"}]}]})
    check("with no recorded source it says so, with an empty list", bare[0]["sources"], [])

    dup = xs.check_ccm({"documents": [{"doc_id": "d1", "filename": "a.xlsx"}], "areas": [{"label": "A", "parameters": [
        {"param_id": "c", "label": "C", "value": 5, "status": "conflicted", "unit": "AUD",
         "provenance": [{"doc_id": "d1", "page": 2, "excerpt": "500"}],
         "conflict": {"values": [{"doc_id": "d1", "page": 2, "excerpt": "500"}, {"doc_id": "d1", "page": 9, "excerpt": "520"}]}}]}]})
    check("the same place named twice is listed once", [(x["page"], x["excerpt"]) for x in dup[0]["sources"]], [(2, "500"), (9, "520")])

    print("\n-- adding: the model is sent the picture and only the new files ---")
    upload("payslip.xlsx", "Payslip. Bonus 5,000. Tax withheld 22,000.")
    select_only(["payslip.xlsx"])
    reply["text"] = json.dumps(SECOND)
    r, ev = run(c, base, "?mode=add")
    done = next(e for e in ev if e["type"] == "complete")
    check("the add run completes", done["ok"], True, r.text[:300])
    text = flatten(sent[-1][1]["content"])
    check("the existing picture is sent, marked as context", "EXISTING PICTURE" in text and "not a source" in text, True)
    check("the picture carries what was there", "Salary" in text and "retire at 60" in text, True)
    check("the new document is sent", "Bonus 5,000" in text, True)
    check("the old document is not re-sent", "Fact find. Salary $90,000. Rent 500." in text, False)
    check("the extension instruction is sent", "EXISTING PICTURE" in text and "extending" in text.lower(), True)

    print("\n-- adding: the careless reply is repaired -----------------------")
    pic = done["ccm"]
    pids = [p["param_id"] for a in pic["areas"] for p in a["parameters"]]
    check("a dropped parameter is put back", "p4" in pids, True, str(pids))
    p4 = next(p for a in pic["areas"] for p in a["parameters"] if p["param_id"] == "p4")
    check("with the adviser's resolution intact", p4["conflict"]["resolution"], "use 520")
    check("a dropped narrative is put back", [n["narrative_id"] for n in pic["narratives"]], ["n1"])
    rep = done["merge_report"]
    check("the report counts what was added", rep["counts"]["added_parameters"], 1)
    check("and what was filled", rep["counts"]["filled_blanks"], 1)
    check("and what had to be put back", rep["counts"]["restored"] >= 2, True, str(rep["counts"]))
    check("the new document is named", rep["added_documents"], ["payslip.xlsx"])

    print("\n-- adding: what is saved and listed -----------------------------")
    rec = c.get(f"{base}/extraction").json()
    check("the record is an addition", rec["mode"], "add")
    check("it records what it was built on", (rec["base"] or {}).get("source") in ("draft", "saved"), True, str(rec.get("base")))
    check("it only lists the files it read this time", rec["files_read"], ["payslip.md"])
    check("and the ids of the documents it read, for the 'already read' marks", rec["read_ids"], ["payslip.xlsx"])
    runs = c.get(f"{base}/extraction/runs").json()["runs"]
    check("both runs are in the history", [r_["mode"] for r_ in runs], ["add", "fresh"])
    check("each run lists which documents it read", [r_["read_ids"] for r_ in runs], [["payslip.xlsx"], ["factfind.xlsx"]])
    check("the addition is current", [r_["current"] for r_ in runs], [True, False])
    vs = c.get(f"{base}/verify-source").json()
    check("Verify opens the extended picture, with the badges' ids",
          (vs["source"], vs["merge"]["added_param_ids"]), ("draft", ["p8"]))

    print("\n-- a model that returns rubbish does not wipe the picture --------")
    reply["text"] = "I am sorry, I cannot do that."
    r, ev = run(c, base, "?mode=add")
    done = next(e for e in ev if e["type"] == "complete")
    check("the run reports failure", done["ok"], False)
    check("the earlier good picture is still what Verify opens",
          c.get(f"{base}/verify-source").json()["ccm"] is not None, True)
    check("the failed attempt is in the history and is not current",
          [x["current"] for x in c.get(f"{base}/extraction/runs").json()["runs"] if not x["ok"]], [False])

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
