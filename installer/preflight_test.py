#!/usr/bin/env python3
"""preflight.py must report a failing suite - including the admin panel's.

    python preflight_test.py

WHAT WENT WRONG. The admin panel's suite lives outside the repo. When it failed,
the report tried to print its path relative to the repo, raised ValueError, and
the run died with a traceback instead of saying which suite failed. And a
relative --admin path stopped being found once each suite ran from its own
folder. Both only show up when something is already wrong, which is exactly when
this tool has to work.
"""
import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import preflight  # noqa: E402

PASS, FAIL = [], []


def check(name, got, want=True, detail=""):
    ok = got == want
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"  - got {got!r}, want {want!r} {detail}"))


tmp = Path(tempfile.mkdtemp(prefix="preflight-test-"))
(tmp / "panel" / "backend").mkdir(parents=True)
(tmp / "panel" / "backend" / "admin_test.py").write_text("print('1 passed, 0 failed')\n")

old = os.getcwd()
os.chdir(tmp)
try:
    found = preflight.find_admin("panel")
finally:
    os.chdir(old)
check("a relative --admin path is found", found is not None)
check("and becomes absolute, so it still works from another folder",
      found is not None and found.is_absolute())

# a failing suite that lives OUTSIDE the repo
s = preflight.Suite("admin", "admin_test", [sys.executable, str(tmp / "panel" / "backend" / "admin_test.py")],
                    tmp, True)
s.code, s.failed, s.passed, s.output = 1, 1, 3, "  FAIL something broke\n"
buf = io.StringIO()
try:
    with contextlib.redirect_stdout(buf):
        n = preflight.report([s], [], False, 1.0)
    crashed = False
except Exception as exc:                          # noqa: BLE001
    n, crashed = None, repr(exc)
check("a failing suite outside the repo is reported, not a traceback", crashed, False)
check("and counted as one failure", n, 1)
check("and names the failing check", "something broke" in buf.getvalue())
check("and gives a path to run it by hand", "admin_test.py" in buf.getvalue())

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
