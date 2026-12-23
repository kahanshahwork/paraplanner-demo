"""go_live.py's gates, and that the checks alone change nothing. No Worker is called."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import go_live as g  # noqa: E402

PASS, FAIL = [], []


def check(name, ok):
    (PASS if ok else FAIL).append(name)
    print(("ok   " if ok else "FAIL ") + name)


f = Path(tempfile.mkdtemp()) / "result.json"
check("no trial, no go-live", "No trial" in g.trial_problem(f, "1.0.0", "abc"))
f.write_text(json.dumps({"passed": False, "drafting_pass": True, "version": "1.0.0", "commit": "abc"}))
check("failed compliance refuses going live with it on", "did not pass" in g.trial_problem(f, "1.0.0", "abc"))
check("and allows going live with it off", g.trial_problem(f, "1.0.0", "abc", compliance=False) == "")
f.write_text(json.dumps({"passed": False, "drafting_pass": False, "version": "1.0.0", "commit": "abc"}))
check("failed drafting always refuses", "drafting" in g.trial_problem(f, "1.0.0", "abc", compliance=False))
f.write_text(json.dumps({"passed": True, "drafting_pass": True, "version": "1.0.0", "commit": "abc"}))
check("a trial of other code refuses", "changed" in g.trial_problem(f, "1.0.0", "def"))
check("a passing trial of this code allows it", g.trial_problem(f, "1.0.0", "abc") == "")
asked = []
g.targets.admin_call = lambda *a, **k: asked.append(a)
check("without a recorded trial nothing is asked of either Worker",
      (g.DEMO / "trial" / "result.json").exists() or (g.main(["--compliance", "off", "--go"]) == 1 and asked == []))
check("it must be told about compliance", g.main([]) == 1)
check("compliance kits and tasks are told apart", g.is_compliance("compliance_chat") and not g.is_compliance("soa"))
print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
