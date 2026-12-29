#!/usr/bin/env python3
"""One Word file for every open question, and the answers read back from it.
python tests/question_file_test.py"""
import io
import os
import re
import sys
import tempfile
import zipfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="questions-test-")
import _paths  # noqa: F401,E402
from app.services import compliance, drafting, question_file as qf, readiness  # noqa: E402
from app.models.domain import CaseCreate, ClientCreate  # noqa: E402
from app.storage import disk  # noqa: E402
from app.storage.repositories import CaseRepo, ClientRepo  # noqa: E402

ok = True


def check(name, got, want=True):
    global ok
    ok &= got == want
    print(("ok   " if got == want else f"FAIL got {got!r} want {want!r}: ") + name)


T = "team1"
client = ClientRepo(T).create(ClientCreate(display_name="Pat Example", advisor_id="adv1")).client_id
case = CaseRepo(T).create(CaseCreate(client_id=client, year="2026", name="Cover review")).case_id
ask = lambda a, kind="fill", **k: {"ask": a, "answer": kind, "options": [], "known": [], **k}
readiness.save_review(client, case, readiness._validate({"review_id": "rev_1", "findings": [
    {"finding_id": "f1", "title": "Waiting period", "severity": "blocking", "why": "Premiums depend on it",
     "holds": ["Policy shows 30 days"], "asks": [ask("Which waiting period?", "choose", options=["30 days", "90 days"],
                                                     known=["30 days (schedule, 2026)"]),
                                                 ask("How many days of sick leave are held?")]},
    {"finding_id": "f2", "title": "Smoker", "asks": [ask("Is Pat still a non-smoker?", "confirm")]},
    {"finding_id": "f3", "title": "Same again", "asks": [], "asked_in": ["f2"]},
]}), team=T)
draft = drafting.create(T, client, case, kind="soa", by="x", user_id="u", instructions="", chat_ids=[], use_plan=False)
draft.update(state="done", issues=drafting.parse_notes(
    "### Needs\n- **Fee consent**\n  Ask: Please send the signed fee consent.\n  Answer: send\n  Level: before issue\n"
    "  What: No consent is in the file.\n"))
drafting._save(T, draft)

data = qf.create(T, client, case)
xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
lines = qf.paragraphs(data)
ref = qf.ref_of(lines)
questions = qf.collect(T, client, case)
check("every open question, from the review and the draft, once", len(questions), 4)
check("tick boxes and typing spaces are Word's own", "w14:checkbox" in xml and "<w:text " in xml)
check("the detail is all at the end", "\n".join(lines).index("Full detail\n") < "\n".join(lines).rindex("Premiums depend on it"))
untouched = qf.read(T, client, case, data)
check("an untouched file has no answers", (untouched["matches"], untouched["blank"]), ([], 4))


def edit(xml, question, change):
    """Change the answer lines of the question whose words are given, as a person would."""
    at = xml.index(question)
    head, tail = xml[:at], xml[at:]
    return head + change(tail)


def tick(n):
    def go(tail):
        parts = tail.split("<w:t>☐</w:t>", n + 1)
        return "<w:t>☐</w:t>".join(parts[:n + 1]) + "<w:t>☒</w:t>" + parts[n + 1]
    return go


type_in = lambda words: lambda tail: tail.replace(" type here ", words, 1)


def saved(x):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as a, zipfile.ZipFile(out, "w") as b:
        for n in a.namelist():
            b.writestr(n, x if n == "word/document.xml" else a.read(n))
    return out.getvalue()


x = edit(xml, "Which waiting period?", tick(1))
x = edit(x, "Is Pat still a non-smoker?", tick(1))
x = edit(x, "Is Pat still a non-smoker?", type_in("Started again in May"))
back = saved(x)
got = qf.read(T, client, case, back)
answers = {m["query"]: m["answer"] for m in got["matches"]}
check("ticked and typed answers are read", answers,
      {"Which waiting period?": "90 days", "Is Pat still a non-smoker?": "No: Started again in May"})
two = qf.read(T, client, case, saved(edit(edit(xml, "Which waiting period?", tick(0)), "Which waiting period?", tick(1))))
check("two boxes where one is wanted is reported, not chosen", (two["matches"], len(two["unmatched"])), ([], 1))

done = qf.apply(T, client, case, ref, [{"id": m["id"], "answer": m["answer"]} for m in got["matches"]], by="Sam")
rev = readiness.get_review(client, case, team=T)
f = {i["finding_id"]: i for i in rev["findings"]}
check("both recorded", done, 2)
check("one part of two keeps the query open", (f["f1"]["status"], f["f1"]["partial"]), ("open", True))
check("the other question still goes out", [q["ask"] for q in qf.collect(T, client, case)],
      ["How many days of sick leave are held?", "Please send the signed fee consent."])
check("and what leaned on an answered one is answered", f["f3"]["status"], "resolved")

second = qf.create(T, client, case)
x2 = zipfile.ZipFile(io.BytesIO(second)).read("word/document.xml").decode()
data = second
y = edit(edit(x2, "How many days of sick leave are held?", type_in("20")), "Please send the signed fee consent.", tick(0))
got = qf.read(T, client, case, saved(y))
qf.apply(T, client, case, got["file_review_id"], [{"id": m["id"], "answer": m["answer"]} for m in got["matches"]], by="Sam")
f1 = readiness.get_review(client, case, team=T)["findings"][0]
issue = drafting.get(T, client, case, draft["draft_id"])["issues"][0]
check("the second part closes the query", (f1["status"], f1["partial"]), ("resolved", False))
check("the draft's own query is answered too", (issue["status"], issue["answer"]), ("answered", "Sent"))
check("nothing left to ask", qf.create(T, client, case), None)

# a compliance report of an uploaded document, with a suggestion
rid = "cmp_20260101000000_abc123"
disk.write_json(compliance._file(T, client, case, rid), {
    "review_id": rid, "client_id": client, "case_id": case, "state": "done", "created_at": "2026-01-01",
    "documents": [{"doc_id": "D0", "name": "advice.docx"}], "mode": "given", "result": {
        "ledger": [{"entry_id": "e1", "title": "Consent", "applies": True, "status": "not_found", "severity": "major",
                    "finding": "None seen", "asks": [ask("Was consent given?", "confirm")]},
                   {"entry_id": "e2", "title": "Raised", "applies": True, "status": "not_found", "severity": "major",
                    "already_raised": "Consent", "asks": [ask("Never asked")]}],
        "source_trace": [], "cross_checks": [], "best_practice": [],
        "good_to_have": [{"practice": "Keep a file note", "what_it_would_add": "Shows what was discussed"}]}})
data = qf.create(T, client, case)
x3 = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
check("compliance questions and suggestions go out, what was already raised does not",
      [q["ask"] for q in qf.collect(T, client, case)], ["Was consent given?", "Keep a file note"])
x3 = edit(x3, "Was consent given?", tick(0))
x3 = edit(x3, "S1.", tick(1))
got = qf.read(T, client, case, saved(x3))
qf.apply(T, client, case, got["file_review_id"], [{"id": m["id"], "answer": m["answer"]} for m in got["matches"]], by="Sam")
rec = compliance.get(T, client, case, rid)
check("the answer and the decision are kept with the report",
      (rec["answers"]["e1"]["text"], rec["suggestions"]["Keep a file note"]["choice"]), ("Yes", "rejected"))
sys.exit(0 if ok else 1)
