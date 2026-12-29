#!/usr/bin/env python3
"""Each part of a query counts on its own, and a shared question settles every matter it
covers.  python tests/answer_parts_test.py"""
import sys

import _paths  # noqa: F401
from app.services import answers_state as st, drafting

ok = True


def check(name, got, want=True):
    global ok
    ok &= got == want
    print(("ok   " if got == want else f"FAIL got {got!r} want {want!r}: ") + name)


ask = lambda a, kind="fill", **k: {"ask": a, "answer": kind, "options": [], "known": [], **k}
f1 = {"finding_id": "f1", "title": "Balance", "status": "open",
      "asks": [ask("Which balance?", "choose", options=["$10", "$12"]), ask("As at what date?")]}
f2 = {"finding_id": "f2", "title": "Projection", "status": "open", "asks": [], "asked_in": ["f1"], "why": "figures rest on it"}
f3 = {"finding_id": "f3", "title": "Lost link", "status": "open", "asks": [], "asked_in": ["nowhere"]}
rev = {"findings": [f1, f2, f3], "confirmations": []}
st.link(rev)
check("a link to nothing is dropped", "asked_in" in f3, False)

text, done = st.set_parts(f1, {"1": "1 July"})
f1.update(resolution=text, partial=not done)
st.settle(rev)
check("one of two answered leaves it open", (done, st.still_open(f1), f2["status"]), (False, True, "open"))
check("only the unanswered question remains", [a["ask"] for a in st.remaining(f1)], ["Which balance?"])
sent = drafting.review_open(rev)
check("the draft gets the open question in full, with its choices",
      all(x in sent for x in ("OPEN: Balance", "Which balance?", "$10 | $12", "Asked under: Balance")))
check("and not the part already answered as open", "Asked: As at what date?" in sent, False)
check("the part answered still reaches the draft", "1 July" in drafting.review_answers(rev))

text, done = st.set_parts(f1, {"0": "$12"})
f1.update(resolution=text, partial=not done, status="resolved")
st.settle(rev)
check("all answered: the matter and the one leaning on it", (done, st.still_open(f1), f2["status"]), (True, False, "resolved"))
f1.update(status="open", resolution="", parts={})
st.settle(rev)
check("taken back: both open again", (f2["status"], "resolution" in f2), ("open", False))

notes = """### Needs
- **Fee** 
  Ask: What is the fee?
  Answer: fill
  What: No fee is stated.
- **Fee consent**
  Asked in: Fee
  What: Consent cannot be drawn up.
- **Licence**
  Ask: What is your licence number?
  Answer: fill
  Practice: yes
  What: Not held.
"""
got = drafting.parse_notes(notes)
check("a matter may point at the question of an earlier one", got[1].get("asked_in"), [got[0]["id"]])
check("a question about the practice is marked", got[2]["asks"][0].get("practice"), True)
sys.exit(0 if ok else 1)
