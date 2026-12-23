#!/usr/bin/env python3
"""Are any of the libraries ParaIQ ships known to be unsafe? preflight.py runs this.

    python installer/dependency_audit.py

WHY. Most of ParaIQ is other people's code: FastAPI, Starlette, Pillow, pypdf,
React and the rest. When one of them publishes a security fix, the app is exposed
until the pin is moved -- and nobody reads every advisory. In 0.7.22 the pins were
found to be behind 59 published Python advisories and 6 JavaScript ones; this check
is what stops that building up again.

  * Python: `pip-audit -r backend/requirements.txt` -- every pinned package and
    everything it pulls in, checked against the Python advisory database.
  * Screens: `npm audit --omit=dev` -- only what is shipped to the browser, not
    the build tools.

Needs the internet (both look the advisories up) and, for the Python half,
`pip install pip-audit` once. Prints "N passed, M failed" like every suite, so a
known-vulnerable library fails preflight and the build refuses to start. A part
that cannot run says so plainly and is not counted as a pass.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PASSED = FAILED = 0


def result(name: str, ok: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  ok   {name}")
    else:
        FAILED += 1
        print(f"  FAIL {name}" + (f"\n         {detail}" if detail else ""))


ACCEPTED = Path(__file__).with_name("accepted_advisories.json")


def accepted_advisories(today: str = "") -> list[dict]:
    """Advisories looked at and accepted for now, each with its reason. Past its date,
    an entry stops counting and the advisory fails the build again."""
    today = today or date.today().isoformat()
    return [a for a in json.loads(ACCEPTED.read_text(encoding="utf-8")) if a["expires"] > today]


def is_accepted(accepted: list[dict], package: str, vuln: dict) -> bool:
    ids = {vuln.get("id"), *(vuln.get("aliases") or [])}
    return any(a["package"] == package.lower() and ids & set(a["ids"]) for a in accepted)


def python_half() -> None:
    # The exact versions that are installed and shipped, transitive ones included.
    req = REPO / "backend" / "constraints.txt"
    mine = importlib.util.find_spec("pip_audit") is not None
    exe = None if mine else shutil.which("pip-audit")
    cmd = [exe] if exe else [sys.executable, "-m", "pip_audit"]
    try:
        p = subprocess.run(cmd + ["-r", str(req), "--no-deps", "--disable-pip", "--progress-spinner", "off", "-f", "json"],
                           capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        result("Python libraries checked", False, f"could not run pip-audit: {exc}")
        return
    if "No module named pip_audit" in (p.stderr or "") and not exe:
        result("Python libraries checked", False,
               "pip-audit is not installed. Run:  pip install pip-audit")
        return
    try:
        data = json.loads(p.stdout or "{}")
    except json.JSONDecodeError:
        last = ((p.stderr or p.stdout or "").strip().splitlines() or [""])[-1][:200]
        result("Python libraries checked", False,
               f"pip-audit gave no answer (is the internet reachable?) {last}")
        return
    deps = data.get("dependencies", data if isinstance(data, list) else [])
    accepted = accepted_advisories()
    for d in deps:
        d["vulns"] = [v for v in d.get("vulns") or [] if not is_accepted(accepted, d["name"], v)]
    bad = [d for d in deps if d.get("vulns")]
    result(f"Python libraries checked ({len(deps)})", True)
    for d in bad:
        fixes = sorted({v for x in d["vulns"] for v in x.get("fix_versions", [])})
        result(f"{d['name']} {d['version']} has no known advisory", False,
               f"{len(d['vulns'])} advisories ({', '.join(x['id'] for x in d['vulns'][:4])}"
               f"{'…' if len(d['vulns']) > 4 else ''}); fixed in {', '.join(fixes[-2:]) or 'no release yet'}")
    if not bad:
        result("no Python library has a known advisory", True)


def npm_half() -> None:
    npm = shutil.which("npm")
    if not npm:
        result("screen libraries checked", False, "npm was not found on PATH")
        return
    try:
        p = subprocess.run([npm, "audit", "--omit=dev", "--json"], cwd=str(REPO / "frontend"),
                           capture_output=True, text=True, timeout=300)
        data = json.loads(p.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        result("screen libraries checked", False, f"npm audit did not answer: {exc}")
        return
    if "error" in data:
        result("screen libraries checked", False,
               f"npm audit could not run: {str(data['error'].get('summary', data['error']))[:200]}")
        return
    vulns = data.get("vulnerabilities", {})
    result("screen libraries checked", True)
    for name, v in sorted(vulns.items()):
        result(f"{name} has no known advisory", False,
               f"{v.get('severity')} — affected {v.get('range')}; run `npm audit fix` in frontend")
    if not vulns:
        result("no screen library has a known advisory", True)


if __name__ == "__main__":
    print("\n-- Python libraries (backend/requirements.txt) --")
    python_half()
    print("\n-- screen libraries (frontend, shipped code only) --")
    npm_half()
    print(f"\n{PASSED} passed, {FAILED} failed")
    sys.exit(1 if FAILED else 0)
