"""Set-aside queries stay set aside, date checks compare like with like, and every run is
told how to word what it writes."""
import datetime as dt
import os
import sys
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp()
import _paths  # noqa: F401,E402

from app.services import date_checks, set_aside, writing  # noqa: E402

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


def ccm(age, born, as_at):
    prov = [{"doc_id": "d", "as_at": as_at}] if as_at else []
    one = lambda i, label, value, unit: {"param_id": i, "owner": "s1", "label": label, "value": value,  # noqa: E731
                                         "unit": unit, "status": "established", "provenance": prov}
    return {"subjects": [{"subject_id": "s1", "display_name": "Pat Example"}],
            "areas": [{"area_id": "a", "parameters": [one("p1", "Date of birth", born, "date"),
                                                      one("p2", "Age", age, "years")]}]}


today = dt.date(2026, 6, 1)
ids = lambda c: [f["finding_id"] for f in date_checks.findings(c, today)]  # noqa: E731
check("the age on the day of the fact find is right", ids(ccm(50, "1970-01-01", "2020-03-01")) == [] or
      ids(ccm(50, "1970-01-01", "2020-03-01")) == ["chk_stale"])
check("an age wrong for that day is raised", "chk_age_p2" in ids(ccm(44, "1970-01-01", "2020-03-01")))
check("with no date, a possible past age is not raised", "chk_age_p2" not in ids(ccm(50, "1970-01-01", None)))

msgs = [{"role": "system", "content": "KIT"}, {"role": "user", "content": "file"}]
out = writing.with_standard(msgs)
check("the standard is added to the instruction", out[0]["content"].startswith("KIT") and "HOW ORIN SPEAKS" in out[0]["content"]
      and "does not govern the text of a Statement of Advice" in out[0]["content"])
check("the caller's messages are not changed", msgs[0]["content"] == "KIT")
check("a call with no instruction is left alone", writing.with_standard(msgs[1:]) == msgs[1:])

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
