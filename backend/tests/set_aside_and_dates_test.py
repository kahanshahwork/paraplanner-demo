"""Set-aside queries stay set aside, date checks compare like with like, and every run is
told how to word what it writes."""
import os
import sys
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp()
import _paths  # noqa: F401,E402

from app.services import question_list, readiness, set_aside, writing  # noqa: E402

PASS = FAIL = 0


def check(name, ok):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(ok), FAIL + (not ok)
    print(("  ok   " if ok else "  FAIL ") + name)


set_aside.add("t", "c", "k", title="Trust deed not signed!", what="No signed copy.", reason="=== on the way ===")
rows = set_aside.read("t", "c", "k")
check("it is kept on the case", len(rows) == 1 and rows[0]["reason"])
block = set_aside.block(rows)
check("a later run is told, with the rule", "Trust deed not signed" in block and "Changed: " in block)
check("the reason cannot open a block", block.count("===") == 2)
items = [{"title": "trust deed not signed", "status": "open"}, {"title": "Changed: trust deed not signed", "status": "open"}]
set_aside.apply(rows, items)
check("the same query comes back set aside", items[0]["status"] == "dismissed")
check("a changed one comes back open", items[1]["status"] == "open")
check("raise again removes it", set_aside.remove("t", "c", "k", "Trust deed not signed") == [])


# The app raises no query of its own, and one an earlier build saved is no longer asked.
own = {"finding_id": "chk_age_p1", "checked_by": "app", "status": "open", "severity": "blocking", "title": "Age", "query": "Which?"}
model = {"finding_id": "f1", "status": "open", "severity": "blocking", "title": "Fund", "query": "Which fund?"}
check("an unanswered check of an earlier build is not asked",
      [i["item"] for i in question_list.review_items({"findings": [own, model]})] == ["f1"])
check("one that was answered is kept", not question_list.unasked({**own, "resolution": "46"}))
check("the date checks are gone", not hasattr(readiness, "date_checks") and not hasattr(readiness, "check_dates"))

msgs = [{"role": "system", "content": "KIT"}, {"role": "user", "content": "file"}]
out = writing.with_standard(msgs)
check("the standard is added to the instruction", out[0]["content"].startswith("KIT") and "HOW ORIN SPEAKS" in out[0]["content"]
      and "does not govern the text of a Statement of Advice" in out[0]["content"])
check("the caller's messages are not changed", msgs[0]["content"] == "KIT")
check("a call with no instruction is left alone", writing.with_standard(msgs[1:]) == msgs[1:])

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
