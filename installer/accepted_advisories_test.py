"""An accepted advisory is accepted only while its reason holds, and only until its date."""
from datetime import date, timedelta
from pathlib import Path

import dependency_audit as audit

HERE = Path(__file__).resolve().parent
PASS = FAIL = 0


def check(name, ok):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(ok), FAIL + (not ok)
    print(("  ok   " if ok else "  FAIL ") + name)


uses = [str(p) for p in (HERE.parent / "backend" / "app").rglob("*.py") if "ImageMath" in p.read_text(encoding="utf-8")]
check(f"the app does not use ImageMath, so the accepted Pillow crash cannot be reached {uses}", not uses)
every = audit.accepted_advisories("2000-01-01")
check("every entry says why and ends within six months",
      all(a["reason"] and a["expires"] <= (date.today() + timedelta(days=183)).isoformat() for a in every))
hit = {"id": "GHSA-rr9w-vmjp-9cg9", "aliases": ["CVE-2026-137940"]}
now = audit.accepted_advisories("2026-12-23")
check("the accepted advisory is accepted", audit.is_accepted(now, "pillow", hit))
check("another advisory on the same package is not", not audit.is_accepted(now, "pillow", {"id": "GHSA-new"}))
check("nor the same one on another package", not audit.is_accepted(now, "pypdf", hit))
check("after its date it fails again", not audit.is_accepted(audit.accepted_advisories("2027-03-23"), "pillow", hit))
print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
