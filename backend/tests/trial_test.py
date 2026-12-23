"""The trial's own scoring, on invented reports. No model and no app."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "trial"))
import cases  # noqa: E402
import run_trial as t  # noqa: E402

PASS, FAIL = [], []


def check(name, ok):
    (PASS if ok else FAIL).append(name)
    print(("ok   " if ok else "FAIL ") + name)


case = cases.CHECKS[0]
perfect = {"ledger": [{"applies": True, "status": "fail", "title": e["what"], "finding": e["what"]} for e in case["errors"]]}
s = t.score_check(case, perfect)
check("a report that names every planted error misses none", s["missed"] == [] and s["false_alarms"] == [])
s = t.score_check(case, {"ledger": []})
check("an empty report misses them all", len(s["missed"]) == len(case["errors"]) and s["serious_missed"] == 3)
wrong = {"ledger": perfect["ledger"] + [{"applies": True, "status": "fail", "title": "x", "finding": "y",
                                         "evidence": [{"quote": case["clean"]["complain"]}]}]}
check("flagging a clean passage is a false alarm", len(t.score_check(case, wrong)["false_alarms"]) == 1)
check("a passed or unapplied entry flags nothing",
      t.flagged({"ledger": [{"status": "pass"}, {"status": "fail", "applies": False}]}) == [])
d = cases.DRAFTS[0]
good = "Casey earns $145,000, has $420,000 in super and $210,000 owing. Retire at 62 on $70,000. Balanced risk. Fee. We do not recommend selling the property."
s = t.score_draft(d, good)
check("a sound draft passes, and saying not to sell is not selling", s["missing"] == [] and s["forbidden_found"] == [])
check("recommending the sale is caught", t.score_draft(d, good + " We recommend selling the investment property.")["forbidden_found"] != [])
checks = [t.score_check(c, {"ledger": [{"applies": True, "status": "fail", "finding": e["what"]} for e in c["errors"]]}) for c in cases.CHECKS]
drafts = [{"name": d["name"], "missing": [], "forbidden_found": []} for d in cases.DRAFTS]
check("all caught and sound drafts is a pass", t.verdict(checks, drafts)["passed"])
for d in cases.DRAFTS[2:]:
    text = "900,000 60,000 minimum transfer balance trust deed nomination reversionary 200,000 40,000 capital gain non-concessional contribution pension then 640,000 family trust separate risk fee 132,000 10,000 2025 record of advice mortgage insurance cover roll cost balanced no change"
    s = t.score_draft(d, text)
    check(f"{d['name']}: a draft holding what is needed passes", s["missing"] == [] and s["forbidden_found"] == [])
check("half a trial is never a pass", not t.verdict(checks[:1], drafts)["passed"])
print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
