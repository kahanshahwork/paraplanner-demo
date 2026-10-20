#!/usr/bin/env python3
"""Run history, adding documents to an existing picture, and answers returned in Word.

    python tests/history_and_additions_test.py

WHAT THIS PINS (0.7.10).

 1. RUN HISTORY. A re-run used to overwrite extraction.json / review.json, so
    nobody could say a case had been extracted three times. The replaced record
    is now kept whole; the list shows every run, newest first, with exactly one
    marked current. A case from before this existed shows one run, no migration.
 2. ADDING DOCUMENTS. After a model-assisted merge the app repairs what must not
    be wrong: the adviser's own entries and resolved conflicts come back exactly
    as they were, anything the model dropped is put back and reported, ids stay
    unique, and the report says what was added / corroborated / filled / now
    disagrees. Nothing is judged by wording — only by the picture's own fields.
 3. THE NEWER DRAFT IS NEVER HIDDEN. Verify loads the saved picture by default but
    says when a later extraction exists, and loads it on request.
 4. ANSWERS IN WORD. Read by reference not position, refused when unsafe, shown
    for confirmation before anything is written, and refused (409) when the file
    came from an earlier review unless the person says to go ahead.
 5. CHAT BY CLIENT. Each chat says whose it is so the list can be grouped.

TO PROVE THIS TEST CATCHES THE BUGS, mutate (each makes named checks fail):
  run_history.archive_current -> return None            (history checks)
  extension.reconcile: drop the `p.clear(); p.update(bp)` protection (protect checks)
  extension.reconcile: skip the restore loops           (restore checks)
  answers_import: remove the <!doctype refusal          (unsafe-file check)
  routers/readiness.apply_answers: remove the 409       (mismatch check)
"""
from __future__ import annotations

import copy
import io
import os
import tempfile
import zipfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ppadd-")
import _paths  # noqa: F401,E402
import test_activation_support                       # noqa: E402
test_activation_support.license_this_install("History Firm")
for stray in ("PP_OPENROUTER_API_KEY", "PP_KIT_API_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_KIT_API_URL"):
    os.environ.pop(stray, None)

from fastapi.testclient import TestClient            # noqa: E402
from app.main import app                             # noqa: E402
from app.services import extension, run_history, answers_import, readiness   # noqa: E402
from app.storage import disk, paths                  # noqa: E402
from app.storage.repositories import ExtractionRepo, CCMRepo   # noqa: E402
from app.core.config import DEFAULT_FIRM             # noqa: E402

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


# ----------------------------------------------------------------- fixtures ---
def P(pid, label, value=None, status="established", **kw):
    return {"param_id": pid, "label": label, "value": value, "status": status,
            "provenance": [{"doc_id": "d1", "page": 1, "excerpt": "x"}], **kw}


def picture():
    return {
        "subjects": [{"subject_id": "s1", "display_name": "Alex"}],
        "documents": [{"doc_id": "d1", "filename": "fact-find.pdf"}],
        "areas": [{"area_id": "a1", "label": "Income", "parameters": [
            P("p1", "Salary", 90000),
            P("p2", "Bonus", None, "not_disclosed"),
            P("p3", "Super", 12000, authored_by="advisor"),
            P("p4", "Rent", 500, "conflicted",
              conflict={"resolution": "use 520", "candidates": [500, 520]}),
            P("p5", "Dependants", None, "not_held", acknowledged=True),
        ]}],
        "narratives": [{"narrative_id": "n1", "verbatim": "retire at 60"}],
        "observations": [{"observation_id": "o1", "text": "no will", "acknowledged": True}],
    }


def get_p(ccm, pid):
    for a in ccm["areas"]:
        for p in a["parameters"]:
            if p["param_id"] == pid:
                return p


# ===================================================================== 2 ======
print("\n-- adding documents: the repair after the model's merge ----------")
base = picture()

# a careless merge: changes the adviser's value, drops a parameter and a
# narrative, reuses an id, changes an unprotected value silently, fills a blank
merged = copy.deepcopy(base)
get_p(merged, "p3")["value"] = 99999                         # adviser's entry altered
get_p(merged, "p4")["conflict"]["resolution"] = None         # resolved conflict reopened
get_p(merged, "p4")["status"] = "conflicted"
get_p(merged, "p1")["value"] = 95000                         # silent change
get_p(merged, "p2").update(value=5000, status="established")  # blank now filled
merged["areas"][0]["parameters"] = [p for p in merged["areas"][0]["parameters"] if p["param_id"] != "p5"]
merged["narratives"] = []
merged["areas"][0]["parameters"].append(P("p6", "New thing", 1))
merged["areas"][0]["parameters"].append(P("p6", "Another new thing", 2))   # duplicate id
merged["documents"].append({"doc_id": "d2", "filename": "payslip.pdf"})

out, rep = extension.reconcile(base, merged)
c = rep["counts"]
check("the adviser's own entry comes back exactly", get_p(out, "p3"), get_p(base, "p3"))
check("a resolved conflict is not reopened",
      (get_p(out, "p4")["conflict"] or {}).get("resolution"), "use 520")
check("the alteration is reported, not silent", c["kept_as_you_left_it"] >= 2, True, str(c))
check("a dropped parameter is put back", get_p(out, "p5") is not None, True)
check("and it is still acknowledged", get_p(out, "p5").get("acknowledged"), True)
check("a dropped narrative is put back", [n["narrative_id"] for n in out["narratives"]], ["n1"])
check("restored items are counted", c["restored"] >= 2, True, str(c))
ids = [p["param_id"] for a in out["areas"] for p in a["parameters"]]
check("parameter ids are unique after the merge", len(ids) == len(set(ids)), True, str(ids))
check("a blank that now has a value is reported as filled", c["filled_blanks"], 1, str(c))
check("a value changed with no disagreement is flagged", c["changed"] >= 1, True, str(c))
check("the new parameters are counted as added", c["added_parameters"], 2, str(c))
check("added ids are listed so the screen can badge them",
      sorted(rep["added_param_ids"]), sorted(["p6", "p6_2"]))
check("a new document is reported", rep["added_documents"], ["payslip.pdf"])
check("the base is not modified", base, picture())
check("the merged input is not modified", get_p(merged, "p3")["value"], 99999)

print("\n-- adding documents: a faithful merge reports corroboration -------")
m2 = copy.deepcopy(base)
get_p(m2, "p1")["provenance"].append({"doc_id": "d2", "page": 2, "excerpt": "90,000"})
out2, rep2 = extension.reconcile(base, m2)
check("a value restated by a new document counts as corroborated", rep2["counts"]["corroborated"], 1, str(rep2["counts"]))
check("nothing is wrongly restored or kept", (rep2["counts"]["restored"], rep2["counts"]["kept_as_you_left_it"]), (0, 0))

print("\n-- adding documents: model garbage does not crash the repair -----")
out3, rep3 = extension.reconcile(base, {"areas": "oops"})
check("a broken reply is repaired from the base", get_p(out3, "p1") is not None, True)
check("and says so", rep3["counts"]["restored"] >= 5, True, str(rep3["counts"]))

# ===================================================================== 1 ======
print("\n-- run history: extraction ---------------------------------------")
cli = TestClient(app)
cli.__enter__()
r = cli.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                       "display_name": "Owner", "firm_name": "History Firm"})
team = cli.get("/api/auth/me").json()["team_id"]
adv = cli.post("/api/advisors", json={"name": "Ann", "team_id": team}).json()["advisor_id"]
client = cli.post("/api/clients", json={"display_name": "Alex Sample", "advisor_id": adv}).json()["client_id"]
case = cli.post(f"/api/clients/{client}/cases", json={"client_id": client, "year": "2026", "name": "FY26 advice"}).json()["case_id"]

check("no runs before any run", cli.get(f"/api/clients/{client}/cases/{case}/extraction/runs").json()["runs"], [])
repo = ExtractionRepo(team)
repo.save_result(client, case, {"ok": True, "draft_ccm": picture(), "files_read": ["a.pdf"], "tokens_in": 10, "tokens_out": 5})
repo.save_result(client, case, {"ok": False, "error": "boom", "files_read": ["a.pdf"]})
repo.save_result(client, case, {"ok": True, "draft_ccm": picture(), "files_read": ["b.pdf"], "mode": "add",
                                "merge_report": {"counts": {"added_parameters": 3}}})
runs = cli.get(f"/api/clients/{client}/cases/{case}/extraction/runs").json()["runs"]
check("three extractions are three runs", len(runs), 3)
check("newest first", [r["at"] for r in runs], sorted([r["at"] for r in runs], reverse=True))
check("exactly one is current", [r["current"] for r in runs].count(True), 1)
check("current is the newest that finished", runs[0]["current"] and runs[0]["mode"] == "add", True)
check("a failed run is listed but never current", [r["current"] for r in runs if not r["ok"]], [False])
check("an addition says how many it added", runs[0]["added"], 3)
check("each run has a distinct id", len({r["run_id"] for r in runs}), 3)
first = runs[-1]
got = cli.get(f"/api/clients/{client}/cases/{case}/extraction/runs/{first['run_id']}")
check("an earlier run opens as it was", (got.json().get("record") or got.json().get("run") or got.json()).get("files_read"), ["a.pdf"])
check("an id is never a path", cli.get(f"/api/clients/{client}/cases/{case}/extraction/runs/..%2f..%2fx").status_code in (404, 400, 422), True)

print("\n-- run history: a case from before history existed ---------------")
legacy_case = cli.post(f"/api/clients/{client}/cases", json={"client_id": client, "year": "2025", "name": "Legacy"}).json()["case_id"]
disk.write_json(paths.case_extraction(DEFAULT_FIRM, team, client, legacy_case),
                {"ok": True, "saved_at": "2026-01-02T03:04:05+00:00", "draft_ccm": picture(), "files_read": ["z.pdf"]})
lr = run_history.list_runs("extraction", team, client, legacy_case)
check("shows as one run", len(lr), 1)
check("dated from its own timestamp", lr[0]["at"], "2026-01-02T03:04:05+00:00")
check("and is current", lr[0]["current"], True)
check("its id is stable between calls",
      run_history.list_runs("extraction", team, client, legacy_case)[0]["run_id"], lr[0]["run_id"])
repo.save_result(client, legacy_case, {"ok": True, "draft_ccm": picture(), "files_read": ["y.pdf"]})
check("the first re-run after upgrade keeps the old record",
      len(run_history.list_runs("extraction", team, client, legacy_case)), 2)

print("\n-- run history: reviews ------------------------------------------")
def review(rid, at, n=2):
    return {"review_id": rid, "generated_at": at, "ccm_version": 1, "ccm_source": "ccm",
            "findings": [{"finding_id": f"f{i+1}", "kind": "unclear", "severity": "attention",
                          "title": f"T{i+1}", "query": f"Q{i+1}?", "status": "open"} for i in range(n)],
            "confirmations": [{"confirmation_id": "c1", "asked_as": "Is Alex a resident?", "means": "tax", "status": "open"}],
            "candidates": [], "summary": {}}

rv_path = paths.review_file(DEFAULT_FIRM, team, client, case)
disk.write_json(rv_path, review("rev_aaa111", "2026-10-14T09:00:00+00:00"))
check("one review is one run", len(run_history.list_runs("review", team, client, case)), 1)
run_history.archive_current("review", team, client, case)         # what the stream does before saving
disk.write_json(rv_path, review("rev_bbb222", "2026-10-15T09:00:00+00:00", 3))
rr = cli.get(f"/api/clients/{client}/cases/{case}/review/runs").json()["runs"]
check("two reviews are two runs", [r["run_id"] for r in rr], ["rev_bbb222", "rev_aaa111"])
check("the later one is current", [r["current"] for r in rr], [True, False])
check("counts per run", [r["findings"] for r in rr], [3, 2])
old = cli.get(f"/api/clients/{client}/cases/{case}/review/runs/rev_aaa111").json()
check("an earlier review opens, read only", (old["read_only"], old["review"]["review_id"]), (True, "rev_aaa111"))
check("an unknown review is a 404",
      cli.get(f"/api/clients/{client}/cases/{case}/review/runs/rev_zzz999").status_code, 404)

# ===================================================================== 4 ======
print("\n-- answers returned in Word -------------------------------------")
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def para(t):
    return f'<w:p><w:r><w:t xml:space="preserve">{t}</w:t></w:r></w:p>'


def cell(t):
    return f"<w:tc>{para(t)}</w:tc>"


def tbl(rows):
    return "<w:tbl>" + "".join("<w:tr>" + "".join(cell(c) for c in r) + "</w:tr>" for r in rows) + "</w:tbl>"


def docx(body, doctype=""):
    xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>{doctype}'
           f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
    return b.getvalue()


def returned(review_ref="rev_bbb222", f1="Yes, a resident", f2="", conf="Yes"):
    body = para("Initial review") + para(f"Review ref: {review_ref}")
    body += tbl([["Reference", "f1"], ["Question", "Q1?"], ["Adviser's answer", f1]])
    body += tbl([["Reference", "f2"], ["Question", "Q2?"], ["Adviser's answer", f2]])
    body += tbl([["Ref", "Question", "Adviser's answer"], ["c1", "Is Alex a resident?", conf]])
    return docx(body)


x = answers_import.extract_answers(returned())
check("reads the review reference", x["review_id"], "rev_bbb222")
check("takes answered queries by reference",
      sorted((i["ref"], i["kind"]) for i in x["items"]), [("c1", "confirmation"), ("f1", "finding")])
check("an empty answer is no answer, and is counted", x["blank"], 1)
check("the answer text is verbatim", [i["answer"] for i in x["items"] if i["ref"] == "f1"], ["Yes, a resident"])

shuffled = docx(para("Review ref: rev_bbb222")
                + tbl([["Reference", "f2"], ["Adviser's answer", "later"]])
                + tbl([["Reference", "f1"], ["Question", "reworded by the adviser"], ["Adviser's answer", "first"]]))
check("order and wording do not matter — the reference does",
      sorted((i["ref"], i["answer"]) for i in answers_import.extract_answers(shuffled)["items"]),
      [("f1", "first"), ("f2", "later")])
check("a file with no review reference is read, flagged as having none",
      answers_import.extract_answers(docx(tbl([["Reference", "f1"], ["Adviser's answer", "a"]])))["review_id"], None)


def refuses(data):
    try:
        answers_import.extract_answers(data)
        return False
    except answers_import.AnswerFileError:
        return True


check("a file that is not Word is refused", refuses(b"not a zip"), True)
check("an empty file is refused", refuses(b""), True)
_nodoc = io.BytesIO()
with zipfile.ZipFile(_nodoc, "w") as _z:
    _z.writestr("readme.txt", "hi")
check("a zip with no document is refused", refuses(_nodoc.getvalue()), True)
bomb = docx(para("x"), doctype='<!DOCTYPE d [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]>')
check("a file declaring a doctype or entity is refused (entity expansion)", refuses(bomb), True)
check("a bare doctype is refused too", refuses(docx(para("x"), doctype='<!DOCTYPE d>')), True)
check("an oversize file is refused", refuses(b"0" * (answers_import.MAX_BYTES + 1)), True)

print("\n-- answers returned in Word: through the app --------------------")
base_url = f"/api/clients/{client}/cases/{case}/review/answers"
files = lambda d: {"file": ("answers.docx", d, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
pv = cli.post(base_url + "/preview", files=files(returned())).json()
check("the preview recognises the current review", pv["same_review"], True)
check("matches carry what they will attach to", sorted(m["id"] for m in pv["matches"]), ["c1", "f1"])
check("the preview wrote nothing",
      all(not f.get("resolution") for f in readiness.get_review(client, case, team=team)["findings"]), True)
check("a bad file is a 400 with words to act on",
      cli.post(base_url + "/preview", files=files(b"nope")).status_code, 400)

ap = cli.post(base_url + "/apply", json={"items": [{"id": "f1", "answer": "Yes, a resident"},
                                                     {"id": "c1", "answer": "Yes"}],
                                          "file_review_id": "rev_bbb222"})
check("apply succeeds", ap.status_code, 200, ap.text[:200])
rv = readiness.get_review(client, case, team=team)
f1 = next(f for f in rv["findings"] if f["finding_id"] == "f1")
check("the answer is stored on the finding", (f1["resolution"], f1["status"]), ("Yes, a resident", "resolved"))
check("and says it came from a Word file", f1.get("answer_source"), "word")
check("the unanswered one is untouched", next(f for f in rv["findings"] if f["finding_id"] == "f2")["status"], "open")
check("the answered one leaves the outstanding counts", rv["summary"]["counts"]["attention"], 2, str(rv["summary"]))
check("the confirmation answer is stored too", next(c for c in rv["confirmations"] if c["confirmation_id"] == "c1")["resolution"], "Yes")
check("nothing was written into the picture", CCMRepo(team).get_current(client, case), None)

pv2 = cli.post(base_url + "/preview", files=files(returned(review_ref="rev_aaa111", f1="different"))).json()
check("a file from an earlier review is recognised as such", (pv2["same_review"], pv2["file_review_id"]), (False, "rev_aaa111"))
check("and says when that review was made", pv2.get("file_review_at"), "2026-10-14T09:00:00+00:00")
check("an answer that would replace another is marked", [m["will_replace"] for m in pv2["matches"] if m["id"] == "f1"], [True])
bad = cli.post(base_url + "/apply", json={"items": [{"id": "f2", "answer": "x"}], "file_review_id": "rev_aaa111"})
check("applying an earlier review's file is refused (409)", bad.status_code, 409)
check("and nothing was written", next(f for f in readiness.get_review(client, case, team=team)["findings"] if f["finding_id"] == "f2").get("resolution"), None)
forced = cli.post(base_url + "/apply", json={"items": [{"id": "f2", "answer": "x"}], "file_review_id": "rev_aaa111", "force": True})
check("unless the person says to go ahead", forced.status_code, 200)
check("an unknown reference is ignored, not invented",
      cli.post(base_url + "/apply", json={"items": [{"id": "f99", "answer": "x"}]}).json()["applied"], 0)

# ===================================================================== 3 ======
print("\n-- a newer extraction is never hidden in Verify -------------------")
vcase = cli.post(f"/api/clients/{client}/cases", json={"client_id": client, "year": "2026", "name": "Verify"}).json()["case_id"]
vs = lambda q="": cli.get(f"/api/clients/{client}/cases/{vcase}/verify-source{q}").json()
check("nothing yet", vs()["source"], "none")
ExtractionRepo(team).save_result(client, vcase, {"ok": True, "draft_ccm": picture(), "files_read": ["a.pdf"]})
check("a draft with no saved picture is the draft", (vs()["source"], vs()["newer_draft"]), ("draft", None))
CCMRepo(team).save(client, vcase, picture())
check("once saved, the saved picture loads", (vs()["source"], vs()["newer_draft"]), ("ccm", None))
import time; time.sleep(0.01)
newer = picture(); newer["areas"][0]["parameters"].append(P("p9", "Added later", 1))
ExtractionRepo(team).save_result(client, vcase, {"ok": True, "draft_ccm": newer, "files_read": ["b.pdf"], "mode": "add",
                                                  "merge_report": {"counts": {"added_parameters": 1}, "added_param_ids": ["p9"]}})
v = vs()
check("a later extraction is announced, not hidden", v["newer_draft"] is not None and v["source"] == "ccm", True)
check("the saved picture is NOT swapped out unasked", get_p(v["ccm"], "p9"), None)
d = vs("?prefer=draft")
check("prefer=draft loads it", (d["source"], get_p(d["ccm"], "p9") is not None), ("draft", True))
check("and says it would replace the saved one", d.get("replaces_saved"), True)
check("an addition's report rides along for the 'New' badges", d["merge"]["added_param_ids"], ["p9"])
ExtractionRepo(team).save_result(client, vcase, {"ok": False, "error": "timeout", "files_read": ["c.pdf"]})
check("a failed later attempt does not hide the good draft", vs("?prefer=draft")["source"], "draft")

print("\n-- adding needs something to add to -------------------------------")
nc = cli.post(f"/api/clients/{client}/cases", json={"client_id": client, "year": "2026", "name": "Empty"}).json()["case_id"]
up = paths.case_uploads(DEFAULT_FIRM, team, client, nc); up.mkdir(parents=True, exist_ok=True)
(up / "new.pdf").write_bytes(b"%PDF-1.4")
r = cli.get(f"/api/clients/{client}/cases/{nc}/extract-stream?mode=add")
check("add with no picture is a clear 400", (r.status_code, "no existing picture" in r.text), (400, True))
check("an unknown mode is refused", cli.get(f"/api/clients/{client}/cases/{nc}/extract-stream?mode=overwrite").status_code, 400)

from app.routers.extraction import _current_picture   # noqa: E402
ccm, info = _current_picture(team, client, vcase)
check("the picture to add to is the newest of saved and draft", info["source"], "draft")
check("a later (unapproved) addition is built on, not dropped", get_p(ccm, "p9") is not None, True)
CCMRepo(team).save(client, vcase, picture())            # adviser approves/edits afterwards
ccm, info = _current_picture(team, client, vcase)
check("an adviser's later save wins over the older draft", (info["source"], get_p(ccm, "p9")), ("saved", None))

# ===================================================================== 5 ======
print("\n-- chat is grouped by client --------------------------------------")
from app.storage.chat_store import ChatRepo   # noqa: E402
ch = ChatRepo(team)
a = ch.create("m", case_id=case)["chat_id"]
b = ch.create("m")["chat_id"]
g = ch.create("m", case_id="case_gone")["chat_id"]
rows = {r["chat_id"]: r for r in cli.get("/api/chat/sessions").json()}
check("a bound chat names its client and case", (rows[a]["client_name"], rows[a]["client_id"], rows[a]["case_name"]),
      ("Alex Sample", client, "FY26 advice"))
check("an unbound chat is General", (rows[b]["client_name"], rows[b]["client_id"]), ("General", None))
check("a chat whose case was deleted still lists", rows[g]["client_name"], "Deleted case")
check("every row still has its timestamps", all(r.get("created_at") and r.get("updated_at") for r in rows.values()), True)

cli.__exit__(None, None, None)
print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
