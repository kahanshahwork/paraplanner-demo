#!/usr/bin/env python3
"""One list of questions across the steps of a case. Each check is a way an answer used to be
lost, asked again, landed on the wrong question or counted differently.
python tests/handover_test.py"""
import os
import sys
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="handover-test-")
import _paths  # noqa: F401,E402
from app.services import (compliance, drafting, question_file as qf, question_list as ql,  # noqa: E402
                          readiness, run_history, set_aside)
from app.models.domain import CaseCreate, ClientCreate  # noqa: E402
from app.storage import disk  # noqa: E402
from app.storage.repositories import CaseRepo, CCMRepo, ClientRepo  # noqa: E402

ok = True
n = 0


def check(name, got, want=True):
    global ok, n
    ok &= got == want
    n += got == want
    print(("ok   " if got == want else f"FAIL got {got!r} want {want!r}: ") + name)


T = "team1"
client = ClientRepo(T).create(ClientCreate(display_name="Pat Example", advisor_id="adv1")).client_id
case = CaseRepo(T).create(CaseCreate(client_id=client, year="2026", name="Cover review")).case_id
ask = lambda a: {"ask": a, "answer": "fill", "options": [], "known": []}
words = lambda only="": sorted(q["ask"] for q in qf.collect(T, client, case, only=only))
review_of = lambda: readiness.get_review(client, case, team=T)


def review(rid, rows):
    run_history.archive_current("review", T, client, case)
    got = readiness._validate({"review_id": rid, "findings": [
        {"finding_id": f"f{i + 1}", "title": t, "severity": "blocking", "asks": [ask(q) for q in asks], **more}
        for i, (t, asks, more) in enumerate((r + ({},))[:3] for r in rows)]})
    got["generated_at"] = readiness._now()
    readiness.save_review(client, case, got, team=T)


def draft(state, notes):
    d = drafting.create(T, client, case, kind="soa", by="x", user_id="u", instructions="", chat_ids=[],
                        use_plan=False)
    d.update(state=state, issues=drafting.parse_notes(notes))
    drafting._save(T, d)
    return d


def note(title, asked, more=""):
    return f"### Needs\n- **{title}**\n  Ask: {asked}\n  Level: before issue\n  What: not held\n{more}"


def file_answer(number_of, answer, only=""):
    data = qf.create(T, client, case, only=only)
    ref = qf.ref_of(qf.paragraphs(data))
    held = disk.read_json(qf._dir(T, client, case) / f"{ref}.json")
    q = next(q for q in held["questions"] if q["ask"] == number_of)
    return ref, q["number"], lambda: qf.apply(T, client, case, ref, [{"id": q["number"], "answer": answer}], by="x")


# 1. an older file writes to the question it was made for, wherever the review has moved to
review("rev_1", [("Retirement age", ["When will Pat retire?"])])
_ref, _num, later = file_answer("When will Pat retire?", "At 67")
review("rev_2", [("Salary", ["What is Pat's salary?"])])
later()
check("1 an older file never writes to another question",
      [(f["title"], f.get("resolution")) for f in review_of()["findings"]], [("Salary", None)])
check("1 and its answer is kept on the question it belongs to",
      "When will Pat retire?\n  Answered: At 67" in ql.answers_text(T, client, case))

# 2. running the review again keeps what was answered
review("rev_3", [("Smoker", ["Is Pat a smoker?"])])
readiness.patch_finding(client, case, "f1", {"parts": {"0": "No"}}, team=T)
review("rev_4", [("Smoking status", ["Does Pat smoke?"], {"same_as": f"Q{review_of()['findings'][0]['number']}"})])
check("2 the next run sees the answer", "ANSWERED: No" in ql.block(T, client, case))
review("rev_5", [("Smoker", ["Is Pat a smoker?"])])
check("2 the same question comes back answered", (review_of()["findings"][0]["status"],
                                                  review_of()["findings"][0]["resolution"]), ("resolved", "No"))

# 3. a new draft is told what was answered on an earlier one
d1 = draft("done", note("Fee", "What is the fee?"))
drafting.set_issue(T, client, case, d1["draft_id"], d1["issues"][0]["id"], status=None, answer="3300")
check("3 a later run is told the draft's answers", "What is the fee?\n  Answered: 3300" in
      ql.answers_text(T, client, case))
d2 = draft("done", note("Adviser fee", "What is the fee?"))
check("3 the same question on a new draft is already answered",
      drafting.get(T, client, case, d2["draft_id"])["issues"][0]["answer"], "3300")

# 4. a later draft that failed hides nothing
d3 = draft("done", note("Consent", "Send the consent."))
draft("failed", "")
check("4 open queries stay after a failed draft", "Send the consent." in words())

# 6. one question under two matters is answered once
review("rev_6", [("Cover", ["What is the sum insured?"]), ("Premium", ["What is the sum insured?"])])
_ref, _num, go = file_answer("What is the sum insured?", "500000")
go()
check("6 one answer closes both", [f["status"] for f in review_of()["findings"]], ["resolved", "resolved"])

# 5, 7, 9, 10. compliance
rid = "cmp_20270101000000_def456"
entry = lambda eid, sev, q: {"entry_id": eid, "title": q, "applies": True, "status": "fail", "severity": sev,
                             "finding": "", "asks": [ask(q)]}
disk.write_json(compliance._file(T, client, case, rid), {
    "review_id": rid, "client_id": client, "case_id": case, "state": "done", "draft_id": d3["draft_id"],
    "created_at": drafting._now(), "documents": [{"doc_id": "D0", "name": "d.md"}], "mode": "draft",
    "result": {"ledger": [entry("e1", "material", "Was consent given?"), entry("e2", "minor", "Minor thing?")],
               "source_trace": [], "cross_checks": [], "best_practice": [], "good_to_have": []}})
compliance.answer(T, client, case, rid, "e1", {"0": "Yes"}, by_user="x")
check("5 answered on the report, closed in the file", "Was consent given?" not in words())
check("5 and on the draft's page", drafting.get(T, client, case, d3["draft_id"])["inputs"][
    ql.draft_key(rid, "e1")], "Yes")
check("7 a minor finding is a quick check", [q["group"] for q in qf.collect(T, client, case)
                                             if q["ask"] == "Minor thing?"], ["quick"])
check("10 the report's file holds the report's own", words(f"compliance:{rid}"), ["Minor thing?"])
check("10 the draft's file holds the draft's own", words(f"draft:{d3['draft_id']}"), ["Send the consent."])

# 11. one count
found = ql.open_matters(T, client, case)
check("11 the file and the count agree", ql.count(found)["questions"],
      len([q for q in qf.collect(T, client, case) if q["group"] != "suggestion"]))
review("rev_7", [("Cover need", ["How much cover?", "For how long?"])])
q = [q["number"] for q in qf.collect(T, client, case, only="review")]
check("11 one matter is one number with parts", [x[-1] for x in q], ["a", "b"])
check("11 counted as one matter of two questions", review_of()["summary"]["list"],
      {"matters": 1, "questions": 2, "needed": 1})

# 12. set aside stays set aside under other words
number = review_of()["findings"][0]["number"]
set_aside.add(T, client, case, title="Cover need")
review("rev_8", [("How much insurance", ["How much insurance?"], {"same_as": f"Q{number}"})])
check("12 a reworded matter stays set aside", review_of()["findings"][0]["status"], "dismissed")
ql.unaside(T, client, case, "review", "rev_8", "f1")
check("12 and can be brought back", review_of()["findings"][0]["status"], "open")

# acknowledged on the picture
CCMRepo(T).save(client, case, {"areas": [{"label": "Work", "parameters": [
    {"param_id": "p1", "label": "Salary", "acknowledged": True}]}], "observations": []})
review("rev_9", [("Salary not held", ["What is the salary now?"], {"refers_to": {"parameters": ["p1"]}})])
f = review_of()["findings"][0]
check("an acknowledged item is not asked", (f["status"], words("review")), ("dismissed", []))
check("it is listed as acknowledged", f["set_aside_reason"], ql.ACKNOWLEDGED)
check("every run is told", "Work: Salary" in ql.block(T, client, case))
readiness.patch_finding(client, case, "f1", {"status": "open"}, team=T)
check("the person can ask it after all", words("review"), ["What is the salary now?"])

got = ql.draft_items({"issues": [{"id": "m1", "title": "Fee not stated", "what": "No yearly fee is stated.",
                                             "do": "State the fee.", "level": "must"}]})[0]["asks"]
check("a matter with no question is listed in the model's words, and none is written for it",
      got == [{"ask": "Fee not stated", "answer": "fill", "known": ["No yearly fee is stated."]}])

print(f"{n} passed")
sys.exit(0 if ok else 1)
