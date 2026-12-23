"""A finding resting only on an unmatched rule is one to confirm, never a mandatory fix."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import compliance, compliance_confirm as cc

KIT = '''{"id": "DR-SUP-001", "topic": "Concessional cap", "source_ids": ["A10"], "mark": "PRIMARY-SNIPPET"}
{"id": "DR-SUP-006", "topic": "Carry forward", "source_ids": ["A10"], "mark": "PRIMARY-MATCHED (automated)"}
{"id": "CO-AC-001", "title": "Aged care fees", "sources": [{"source_id": "A39"}], "status": "SOURCED_PARTLY"}
{"id": "CO-SOA-001", "title": "Basis", "sources": [], "status": "SOURCED"}'''
n = 0
def check(name, ok):
    global n
    n += 1
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: sys.exit(1)

held = cc.unsettled(KIT)
check("only the unmatched rule and the partly sourced requirement are held", set(held) == {"DR-SUP-001", "CO-AC-001"})
check("each has an official place", all(v["places"] for v in held.values()))
fix = compliance.TO_FIX[0]
def run(entry): return cc.apply({"ledger": [entry]}, KIT, compliance.TO_FIX)["ledger"][0]
e = run({"obligation_id": "CO-SOA-001", "status": fix, "rules_used": [{"rule_id": "DR-SUP-001"}]})
check("resting on it alone: to confirm", e["status"] == "adviser_to_confirm" and e["confirm"][0]["id"] == "DR-SUP-001")
e = run({"obligation_id": "CO-SOA-001", "status": fix, "rules_used": [{"rule_id": "DR-SUP-001"}, {"rule_id": "DR-SUP-006"}]})
check("resting also on a matched rule: stays, with the note", e["status"] == fix and e["confirm"])
e = run({"obligation_id": "CO-AC-001", "status": fix, "rules_used": []})
check("a partly sourced requirement: to confirm", e["status"] == "adviser_to_confirm")
e = run({"obligation_id": "CO-SOA-001", "status": fix, "rules_used": []})
check("nothing unmatched: untouched", e["status"] == fix and "confirm" not in e)
print(f"{n} checks passed")
