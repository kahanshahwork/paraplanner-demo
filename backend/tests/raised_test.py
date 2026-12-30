#!/usr/bin/env python3
"""The compliance review is told what was already asked or decided, and marks a match.
python tests/raised_test.py"""
import os
import sys
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="raised-test-")
import _paths  # noqa: F401,E402
from app.services import practice, raised  # noqa: E402

ok = True


def check(name, got, want=True):
    global ok
    ok &= got == want
    print(("ok   " if got == want else f"FAIL got {got!r} want {want!r}: ") + name)


ask = {"ask": "What is the fee?", "answer": "fill", "options": [], "known": []}
review = {"findings": [{"finding_id": "f1", "title": "Fee", "status": "open", "asks": [ask]},
                       {"finding_id": "f2", "title": "Done", "status": "resolved", "resolution": "yes"}]}
drafts = [{"issues": [{"id": "n1", "title": "Estate", "status": "answered", "answer": "Not included"}]}]
found = raised.matters(review, drafts, [{"title": "Old nomination", "reason": "renewed"}],
                       {"Keep a file note": {"choice": "rejected", "text": ""}}, [])
text = raised.block(found)
check("open, answered, set aside and decided all go",
      all(x in text for x in ("Fee", "What is the fee?", "Not included", "set aside", "rejected")))
check("an answered review query is listed with its answer",
      "Done" in text and "answered by the adviser: yes" in text)
again = {"ledger": [{"asks": [{"ask": "What is the fee ?"}]}, {"asks": [ask, {"ask": "Who pays it?"}]}]}
raised.mark(again, found)
check("a question repeated word for word is held back even when the review did not say so",
      again["ledger"][0].get("already_raised"), "Fee")
check("a row that also asks something new is left to be asked", "already_raised" in again["ledger"][1], False)
check("it says the whole document is still tested", "never changes what is tested" in text)
result = {"ledger": [{"already_raised": found[0]["mark"]}, {"already_raised": "Z9"}]}
raised.mark(result, found)
check("a mark becomes the matter's words; an unknown one is dropped",
      result["ledger"], [{"already_raised": "Fee"}, {}])

about = {**ask, "ask": "What is your tax agent registration number?", "practice": True}
practice.record("t1", "nobody", [about, ask], {"0": "123", "1": "$5"}, by="Sam")
rows = practice.read("t1", "nobody")
check("only the question about the practice is held", [r["answer"] for r in rows], ["123"])
check("it is told to later runs with its date", "123 (answered 20" in practice.block(rows))
practice.remove("t1", rows[0]["key"])
check("and can be removed", practice.read("t1", "nobody"), [])
who = {"a1": "adv1", "a2": "adv1", "b1": "adv2"}
practice.whose = lambda team, cid: who[cid]
practice.record("t1", "a1", [about], {"0": "123"}, by="Sam")
check("it holds for another client of the same adviser", [r["answer"] for r in practice.read("t1", "a2")], ["123"])
check("and never for another adviser's client", practice.read("t1", "b1"), [])
sys.exit(0 if ok else 1)
