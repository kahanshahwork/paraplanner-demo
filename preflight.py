#!/usr/bin/env python3
"""preflight.py - one command that says whether it is safe to build.

    python preflight.py                  everything
    python preflight.py --only backend   one group: backend, installer, worker, frontend, admin
    python preflight.py -k lease         only suites whose name contains "lease"
    python preflight.py --serial         one at a time (easier to read when debugging)
    python preflight.py -v               show the full output of every failing suite
    python preflight.py --admin D:\\paraiq-admin    where the admin panel lives
    python preflight.py --strict         a skipped group counts as a failure

build.py runs this first and refuses to build if it fails (build.py --skip-tests
to override).

WHAT IT RUNS
  backend    backend/tests/*_test.py        the app: pipeline, accounts, licensing,
                                            routing, usage, backups
  installer  installer/*_test.py            both version numbers agree, the Inno
                                            script is sane, no backup file ships
  worker     kit-service/*_test.mjs + *_test.py   the control plane (the .mjs need Node)
  frontend   frontend/src/**/*.test.mjs   the screen's own logic (table repair, chart JSON); needs Node
  admin      <admin>/backend/admin_test.py  the admin panel (a separate folder)
  audit      installer/dependency_audit.py  every shipped library checked for published
                                            security advisories (pip-audit + npm audit;
                                            needs `pip install pip-audit` and internet)

WHY IT EXISTS. Thirty-odd test files across four folders, each run by hand, meant
"are we fine?" had no answer unless someone remembered every one. A suite nobody
runs finds nothing, so the only test that matters before a build is the one that
is certain to be run.

HOW EACH SUITE IS RUN
  * In its OWN process, so no suite can leak state into another.
  * Against its own throwaway data folder (PP_DATA_ROOT), never the real one.
  * With every PP_* variable removed from the environment first, so a developer's
    PP_OPENROUTER_API_KEY or PP_CONTROL_URL can never point a test at a live
    service. (The suites also clear these themselves after importing settings,
    which calls load_dotenv(); this is the second line of defence.)
  * In parallel, because they are independent: about 20 seconds instead of 60.

Exit code 0 means every suite that ran passed. Anything else means do not build.
Standard library only.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent
TIMEOUT = 900          # seconds per suite: route_abuse sends 11,000 requests, minutes on a busy Windows PC

# Run after the rest, by themselves: thousands of requests, so sharing the processor with
# every other suite can push them past the time limit.
ALONE = {"route_abuse_test"}

_COUNTS = re.compile(r"(\d+)\s+passed,\s*(\d+)\s+failed")


class Suite:
    def __init__(self, group: str, name: str, cmd: list[str], cwd: Path, python: bool):
        self.group, self.name, self.cmd, self.cwd, self.python = group, name, cmd, cwd, python
        self.passed = 0
        self.failed = 0
        self.code: int | None = None
        self.seconds = 0.0
        self.output = ""
        self.note = ""

    @property
    def ok(self) -> bool:
        return self.code == 0 and self.failed == 0


# --------------------------------------------------------------------------- #
# Finding the suites
# --------------------------------------------------------------------------- #

def find_admin(arg: str | None) -> Path | None:
    cands = [arg, os.environ.get("PARAIQ_ADMIN"), str(REPO.parent / "paraiq-admin"),
             r"C:\paraiq-admin"]
    for c in cands:
        # Resolved to an absolute path: a relative one would be looked up again
        # from each suite's own working directory and not be found.
        if c and (Path(c) / "backend" / "admin_test.py").is_file():
            return Path(c).resolve()
    return None


def collect(admin_arg: str | None) -> tuple[list[Suite], list[str]]:
    suites: list[Suite] = []
    skipped: list[str] = []
    py = sys.executable

    for f in sorted((REPO / "backend" / "tests").glob("*_test.py")):
        suites.append(Suite("backend", f.stem, [py, str(f)], REPO / "backend", True))

    for f in sorted((REPO / "installer").glob("*_test.py")):
        suites.append(Suite("installer", f.stem, [py, str(f)], REPO / "installer", True))

    # The control plane's own Python tools (publish_kits, promote, the schema
    # check) are tested here too; they need no Node.
    for f in sorted((REPO / "kit-service").glob("*_test.py")):
        suites.append(Suite("worker", f.stem, [py, str(f)], REPO / "kit-service", True))

    node = shutil.which("node")
    worker_tests = sorted((REPO / "kit-service").glob("*_test.mjs"))
    if worker_tests and not node:
        skipped.append("worker: Node.js was not found on PATH, so the control-plane "
                       "tests did not run")
    elif node:
        for f in worker_tests:
            suites.append(Suite("worker", f.stem, [node, str(f)], REPO / "kit-service", False))

    front_tests = sorted((REPO / "frontend" / "src").rglob("*.test.mjs"))
    if front_tests and not node:
        skipped.append("frontend: Node.js was not found on PATH, so the table-repair and "
                       "chart tests did not run")
    elif front_tests and not (REPO / "frontend" / "node_modules" / "marked").exists():
        skipped.append("frontend: run `npm install` in frontend/ first - the tests import "
                       "the same libraries the app does")
    elif node:
        for f in front_tests:
            suites.append(Suite("frontend", f.stem, [node, str(f)], REPO / "frontend", False))

    audit = REPO / "installer" / "dependency_audit.py"
    if audit.is_file():
        if shutil.which("pip-audit") or importlib.util.find_spec("pip_audit"):
            suites.append(Suite("audit", "dependency_audit", [py, str(audit)], REPO, True))
        else:
            skipped.append("audit: pip-audit is not installed, so the shipped libraries were "
                           "not checked for published security fixes (pip install pip-audit)")

    admin = find_admin(admin_arg)
    if admin:
        # The admin panel is its own program, with its own packages: it keeps the PC's
        # Python even when the app's tests run in the app's environment.
        suites.append(Suite("admin", "admin_test",
                            [getattr(sys, "_base_executable", "") or py, str(admin / "backend" / "admin_test.py")],
                            admin / "backend", True))
    else:
        skipped.append("admin: the admin panel folder was not found (looked in "
                       "--admin, PARAIQ_ADMIN, next to this repo, C:\\paraiq-admin)")
    return suites, skipped


# --------------------------------------------------------------------------- #
# Running them
# --------------------------------------------------------------------------- #

def clean_env(data_root: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PP_")}
    env["PP_DATA_ROOT"] = data_root
    env["PYTHONDONTWRITEBYTECODE"] = "1"      # no __pycache__ left behind by a test run
    env["PYTHONIOENCODING"] = "utf-8"         # the suites print dashes; a Windows pipe is cp1252
    env["PYTHONUTF8"] = "1"
    return env


def run(s: Suite) -> Suite:
    tmp = tempfile.mkdtemp(prefix=f"preflight-{s.name}-")
    start = time.time()
    try:
        p = subprocess.run(s.cmd, cwd=str(s.cwd), env=clean_env(tmp), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
        s.code, s.output = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as exc:
        s.code, s.output = -1, ((exc.stdout or b"").decode("utf-8", "replace")
                                if isinstance(exc.stdout, bytes) else (exc.stdout or ""))
        s.note = f"timed out after {TIMEOUT}s"
    except OSError as exc:
        s.code, s.output, s.note = -1, "", f"could not start: {exc}"
    finally:
        s.seconds = time.time() - start
        shutil.rmtree(tmp, ignore_errors=True)

    m = _COUNTS.findall(s.output)
    if m:
        s.passed, s.failed = int(m[-1][0]), int(m[-1][1])
    elif s.code == 0:
        s.note = s.note or "passed, but printed no 'N passed' line"
    if s.code not in (0, None) and not s.failed and not s.note:
        s.note = "crashed before reporting (see output)"
    return s


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #

def failing_lines(s: Suite, limit: int = 12) -> list[str]:
    lines = s.output.splitlines()
    out: list[str] = []
    for i, line in enumerate(lines):
        if "FAIL" in line and "passed" not in line:
            out.append(line.rstrip())
            for extra in lines[i + 1:i + 4]:          # the got/want/note lines
                if extra.startswith("         "):
                    out.append(extra.rstrip())
                else:
                    break
        if len(out) >= limit:
            break
    if not out:                                        # a crash: show the tail
        out = [l.rstrip() for l in lines[-14:]]
    return out


def _shown(path: Path) -> str:
    """A path relative to the repo when it is inside it, absolute otherwise.

    The admin panel's suite lives in a different folder. Asking for its path
    relative to the repo raised ValueError - in the one place that must not fail,
    the report of a failing suite.
    """
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def report(done: list[Suite], skipped: list[str], verbose: bool, wall: float) -> int:
    width = max([len(s.name) for s in done] + [10])
    print("\n" + "=" * (width + 44))
    print(f"{'group':<10} {'suite':<{width}} {'checks':>7} {'time':>6}  result")
    print("-" * (width + 44))
    for s in sorted(done, key=lambda x: (x.group, x.name)):
        checks = f"{s.passed + s.failed}" if (s.passed + s.failed) else "?"
        res = "PASS" if s.ok else "FAIL"
        extra = f"  ({s.failed} failed)" if s.failed else ""
        extra += f"  [{s.note}]" if s.note else ""
        print(f"{s.group:<10} {s.name:<{width}} {checks:>7} {s.seconds:>5.1f}s  {res}{extra}")
    print("=" * (width + 44))

    bad = [s for s in done if not s.ok]
    total = sum(s.passed + s.failed for s in done)
    print(f"{len(done) - len(bad)} of {len(done)} suites passed, {total} checks, "
          f"{wall:.0f}s")

    for s in bad:
        print(f"\n--- {s.group}/{s.name} " + "-" * 40)
        if s.note:
            print(f"  {s.note}")
        if verbose:
            print(s.output.rstrip())
        else:
            for line in failing_lines(s):
                print("  " + line)
            print(f"  (full output:  python {_shown(Path(s.cmd[-1]))})")

    for note in skipped:
        print(f"\nSKIPPED  {note}")
    return len(bad)


LOG = REPO / "preflight-log.txt"


def save_log(done: list[Suite]) -> None:
    """Every suite's whole output in one file, and in CI one annotation per failure."""
    parts = []
    for s in sorted(done, key=lambda x: (x.ok, x.group, x.name)):
        parts.append(f"===== {'ok  ' if s.ok else 'FAIL'} {s.group}/{s.name} (exit {s.code}) =====\n{s.output.rstrip()}\n")
        if not s.ok and os.environ.get("GITHUB_ACTIONS"):
            why = "%0A".join(line.replace("%", "%25").strip() for line in failing_lines(s))
            print(f"::error title={s.group}/{s.name}::{why[:3500]}")
    head = f"python {sys.version.split()[0]} on {sys.platform}, repo {REPO}\n\n"
    LOG.write_text(head + "\n".join(parts), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Run every test suite; say whether it is safe to build.")
    ap.add_argument("--only", choices=["backend", "installer", "worker", "frontend", "admin", "audit"])
    ap.add_argument("-k", dest="match", help="only suites whose name contains this")
    ap.add_argument("--serial", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--admin", help="path to the paraiq-admin folder")
    ap.add_argument("--strict", action="store_true", help="a skipped group is a failure")
    args = ap.parse_args()

    suites, skipped = collect(args.admin)
    if args.only:
        suites = [s for s in suites if s.group == args.only]
        skipped = [n for n in skipped if n.startswith(args.only)]
    if args.match:
        suites = [s for s in suites if args.match in s.name]
        skipped = []                       # a filtered run is about named suites only
    if not suites:
        print("preflight: no test suites found. Is this the repo root?", file=sys.stderr)
        return 2

    print(f"preflight: {len(suites)} suites, "
          f"{'one at a time' if args.serial else 'in parallel'}\n")
    start = time.time()
    done: list[Suite] = []
    workers = 1 if args.serial else min(6, (os.cpu_count() or 2) + 1)
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run, s) for s in suites if s.name not in ALONE]
        for fut in cf.as_completed(futures):
            s = fut.result()
            print(f"  {'ok  ' if s.ok else 'FAIL'} {s.group}/{s.name}", flush=True)
            done.append(s)
    for s in suites:
        if s.name in ALONE:
            run(s)
            print(f"  {'ok  ' if s.ok else 'FAIL'} {s.group}/{s.name}", flush=True)
            done.append(s)

    failures = report(done, skipped, args.verbose, time.time() - start)
    save_log(done)
    if failures:
        print(f"\nPREFLIGHT FAILED - {failures} suite(s) failing. Do not build.")
        print(f"Send this one file:  {LOG}")
        return 1
    if skipped and args.strict:
        print("\nPREFLIGHT FAILED - a group was skipped and --strict is on.")
        return 1
    print("\nPREFLIGHT PASSED" + (" (some groups were skipped, see above)" if skipped
                                  else " - safe to build."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
