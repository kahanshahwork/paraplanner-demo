#!/usr/bin/env python3
"""The two version numbers must agree.

    python version_test.py

WHY THIS FILE EXISTS. The version is written down twice — once in
backend/app/version.py, once in installer/paraplanner.iss — because Inno Setup
cannot import Python. Nothing kept them in step, so they drifted: the installer
built 0.6.0 while every install reported itself to the control plane as 0.4.0.
The admin panel showed a version that had not been true for months, which made
"which build is that firm on?" unanswerable at exactly the moment it mattered —
diagnosing a firm's problem down a phone line.

version.py's own docstring has said "what is new is version_test.py, which reads
both and fails when they disagree" for some time. THE FILE DID NOT EXIST. The
comment described a guard nobody had written, which is worse than no comment: it
reads as a solved problem. This is that file.

TO PROVE IT CATCHES THE BUG, change one of the two numbers and run it again.
"""
from __future__ import annotations

import pathlib
import re
import sys

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


here = pathlib.Path(__file__).resolve().parent
repo = here.parent

py_file = repo / "backend" / "app" / "version.py"
iss_file = here / "paraplanner.iss"

print("\n-- both files are where they are expected to be -----------------")
check("backend/app/version.py exists", py_file.is_file(), True, str(py_file))
check("installer/paraplanner.iss exists", iss_file.is_file(), True, str(iss_file))
if FAIL:
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1)

py_text = py_file.read_text(encoding="utf-8")
iss_text = iss_file.read_text(encoding="utf-8")

# Read, never import. Importing version.py drags in the package and its
# settings, which need a data root — a build gate that needs the app to be
# installable in order to run is not a gate.
py_match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', py_text, re.M)
iss_match = re.search(r'#define\s+AppVersion\s+"([^"]+)"', iss_text)

print("\n-- each file states a version ----------------------------------")
check("version.py declares APP_VERSION", bool(py_match), True,
      "the line must be APP_VERSION = \"x.y.z\" at the top level")
check("paraplanner.iss declares AppVersion", bool(iss_match), True,
      "the line must be #define AppVersion \"x.y.z\"")
if FAIL:
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1)

py_version = py_match.group(1)
iss_version = iss_match.group(1)

print(f"\n-- and they agree ({py_version}) ---------------------------------------")
check("the two numbers are identical", py_version == iss_version, True,
      f"version.py says {py_version}, paraplanner.iss says {iss_version}. "
      f"The installer would be named ParaIQSetup-{iss_version}.exe while every "
      f"install using it reported {py_version} to the control plane.")

check("it looks like a version", bool(re.fullmatch(r"\d+\.\d+\.\d+", py_version)),
      True, f"{py_version!r} — Inno's VersionInfo wants numeric x.y.z")

print("\n-- the installer is named after it -----------------------------")
check("OutputBaseFilename uses the define rather than a typed number",
      # The prefix is the channel's (ParaIQSetup for live, ParaIQSetup-demo for
      # demo); the version part must still come from the define.
      "OutputBaseFilename={#InstallerPrefix}-{#AppVersion}" in iss_text, True,
      "a hardcoded filename is a third place for the number to drift")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
