#!/usr/bin/env python3
"""A fresh reading, once approved, starts a new round: nothing from before it is used.
python tests/rounds_test.py"""
import io
import os
import sys
import tempfile
import zipfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="rounds-test-")
import _paths  # noqa: F401,E402
from app.services import (compliance, drafting, practice, question_file as qf, readiness, rounds,  # noqa: E402
                          run_history, set_aside)
from app.models.domain import CaseCreate, ClientCreate  # noqa: E402
from app.storage import disk  # noqa: E402
from app.storage.repositories import CaseRepo, CCMRepo, ClientRepo, ExtractionRepo  # noqa: E402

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
ask = lambda a, kind="fill": {"ask": a, "answer": kind, "options": [], "known": []}
words = lambda: [q["ask"] for q in qf.collect(T, client, case)]


def reading(mode):
    ExtractionRepo(T).save_result(client, case, {"ok": True, "mode": mode, "draft_ccm": {"areas": []}})


def approve(ccm):
    rounds.on_save(T, client, case, ccm)
    CCMRepo(T).save(client, case, ccm)
    return CCMRepo(T).get_current(client, case)


def review(rid, title, question):
    run_history.archive_current("review", T, client, case)
    got = readiness._validate({"review_id": rid, "findings": [
        {"finding_id": "f1", "title": title, "severity": "blocking", "asks": [ask(question)]}]})
    got["generated_at"] = readiness._now()
    readiness.save_review(client, case, got, team=T)


# ---- the first round -------------------------------------------------------
reading("fresh")
saved = approve({"areas": []})
review("rev_1", "Smoker", "Is Pat a smoker?")
draft = drafting.create(T, client, case, kind="soa", by="x", user_id="u", instructions="", chat_ids=[], use_plan=False)
draft.update(state="done", issues=drafting.parse_notes(
    "### Needs\n- **Fee consent**\n  Ask: Please send the signed fee consent.\n  Answer: send\n  Level: before issue\n"
    "  What: No consent is in the file.\n"))
drafting._save(T, draft)
rid = "cmp_20260101000000_abc123"
disk.write_json(compliance._file(T, client, case, rid), {
    "review_id": rid, "client_id": client, "case_id": case, "state": "done", "created_at": drafting._now(),
    "documents": [{"doc_id": "D0", "name": "advice.docx"}], "mode": "given", "answers": {},
    "result": {"ledger": [{"entry_id": "e1", "title": "Consent", "applies": True, "status": "not_found",
                           "severity": "major", "finding": "None seen",
                           "asks": [ask("Was consent given?", "confirm")]}],
               "source_trace": [], "cross_checks": [], "best_practice": [], "good_to_have": []}})
set_aside.add(T, client, case, title="Trust deed")
practice.record(T, client, [{"ask": "What is the firm's licence number?", "practice": True}],
                {"0": "123"}, by="x")
kept_practice = practice.block(practice.read(T, client))
old_file = qf.create(T, client, case)
check("before the fresh reading everything open goes out", len(words()), 3)

# adding documents keeps the round
reading("add")
saved = approve({"areas": []})
check("documents added to the picture keep the work", len(words()), 3)

# ---- a fresh reading, not yet approved ------------------------------------
reading("fresh")
check("nothing changes until the fresh reading is approved", len(words()), 3)
# editing the saved picture while a new draft waits is not an approval of it
approve(dict(saved))
check("saving an edit of the old picture keeps the round", len(words()), 3)

# ---- approved ---------------------------------------------------------------
saved = approve({"areas": []})
check("no question from before", words(), [])
check("the old review is not the case's review", readiness.get_review(client, case, team=T), None)
check("it is still in history", [(r["run_id"], r["current"], r["earlier_round"])
                                  for r in run_history.list_runs("review", T, client, case)],
      [("rev_1", False, True)])
check("the old draft is still listed", len(drafting.list_drafts(T, client, case)), 1)
check("the old report is still there, marked", compliance.get(T, client, case, rid)["earlier_round"], True)
check("nothing set aside is carried", set_aside.read(T, client, case), [])
check("nothing is told to a compliance run", compliance._already(T, client, case, None), [])
check("practice answers are kept", bool(kept_practice) and practice.block(practice.read(T, client)) == kept_practice)

review("rev_2", "Waiting period", "Which waiting period?")
check("only the new review's question goes out", words(), ["Which waiting period?"])
got = qf.read(T, client, case, old_file)
check("an old file records nothing", (got["matches"], got["unmatched"]), ([], []))
# the old file is unfilled, so answer it through apply, which is what matters
done = qf.apply(T, client, case, qf.ref_of(qf.paragraphs(old_file)),
                [{"id": "1", "answer": "Yes"}, {"id": "2", "answer": "Sent"}, {"id": "3", "answer": "Yes"}], by="x")
check("an old file fills nothing in the new round", done, 0)
check("the new review is untouched", readiness.get_review(client, case, team=T)["findings"][0]["status"], "open")
set_aside.add(T, client, case, title="Waiting period")
check("set aside now holds for this round", [x["title"] for x in set_aside.read(T, client, case)], ["Waiting period"])
check("and the old one is not deleted", len(set_aside._all(T, client, case)), 2)
set_aside.remove(T, client, case, "Waiting period")

# the initial review's own file
draft2 = drafting.create(T, client, case, kind="soa", by="x", user_id="u", instructions="", chat_ids=[], use_plan=False)
draft2.update(state="done", issues=drafting.parse_notes(
    "### Needs\n- **Fee**\n  Ask: What is the fee?\n  Level: before issue\n  What: No fee is in the file.\n"))
drafting._save(T, draft2)
check("the case's file has both steps", words(), ["Which waiting period?", "What is the fee?"])
check("the review's file has its own alone", [q["ask"] for q in qf.collect(T, client, case, only="review")],
      ["Which waiting period?"])

# ---- a case approved before rounds were recorded --------------------------
rounds._file(T, client, case).unlink()
check("the round is worked out from the readings", words(), ["Which waiting period?", "What is the fee?"])
check("and the old review stays history", compliance.get(T, client, case, rid)["earlier_round"], True)
print(f"{n} passed")
sys.exit(0 if ok else 1)
