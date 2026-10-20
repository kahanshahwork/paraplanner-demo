#!/usr/bin/env python3
"""The proprietary notice must be in the repo, intact, and in every build.

    python notice_test.py

WHAT THIS PROTECTS. ParaIQ ships a long copyright and no-copying notice in several
nested places. Nothing about a notice makes it survive on its own: a tidy-up, a
careless merge or a build from a stale `frontend\\dist` can drop or shorten a copy
without any other test noticing. This suite fails when:
  1. a source copy is missing, or differs from the master copy;
  2. the master no longer has its key sections (a shortened notice is a failed one);
  3. build.py stops requiring the copies, or stops checking the bundle;
  4. the build guard accepts a missing, changed or shortened copy.

TO PROVE IT CATCHES THE BUG: delete one copy, add a character to one, or remove the
"## 4. Workarounds are covered" heading from the master; this fails.
"""
import pathlib
import sys
import tempfile

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

print("\n-- the source copies ---------------------------------------------")
master = REPO / build.NOTICE_MASTER
check("the master notice exists", master.is_file(), str(master))
mb = master.read_bytes() if master.is_file() else b""
check("the master notice is substantial", len(mb) > 6000, f"{len(mb)} bytes")
check("the master keeps every required section", build.notice_master_problems(mb) == [],
      str(build.notice_master_problems(mb)))
check("there are at least four copies planned", len(build.NOTICE_SOURCE_COPIES) >= 4)
check("every planned copy sits at least three folders below the root",
      all(len(pathlib.PurePosixPath(p).parts) >= 5 for p in build.NOTICE_SOURCE_COPIES))
check("no copy is at the root of the repo",
      all(len(pathlib.PurePosixPath(p).parts) > 2 for p in build.NOTICE_SOURCE_COPIES))
for rel in build.NOTICE_SOURCE_COPIES:
    f = REPO / rel
    check(f"present and identical: {rel}", f.is_file() and build._same(f.read_bytes(), mb))
check("the source copies and the bundle copies match one for one",
      len(build.NOTICE_SOURCE_COPIES) == len(build.NOTICE_BUNDLE_COPIES))
check("the notice names no model or provider",
      not any(w in mb.decode("utf-8").lower() for w in ("openrouter", "gpt", "claude", "anthropic", "openai")))

print("\n-- the build guard -----------------------------------------------")
check("build.py exposes the checks",
      all(hasattr(build, n) for n in ("check_notice_sources", "verify_notice_in_bundle",
                                       "_notice_problems", "notice_master_problems")))
src = (HERE / "build.py").read_text(encoding="utf-8")
check("main() runs the source check", "check_notice_sources()" in src.split("def main()")[1])
check("verify() checks the staged bundle", "verify_notice_in_bundle()" in src.split("def verify()")[1].split("def clear_previous")[0])

tmp = pathlib.Path(tempfile.mkdtemp(prefix="notice-"))
for rel in build.NOTICE_SOURCE_COPIES:
    f = tmp / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(mb)
check("a complete set passes", build._notice_problems(build.NOTICE_SOURCE_COPIES, tmp, mb) == [])
(tmp / build.NOTICE_SOURCE_COPIES[1]).unlink()
check("a missing copy is reported",
      any("missing" in p for p in build._notice_problems(build.NOTICE_SOURCE_COPIES, tmp, mb)))
(tmp / build.NOTICE_SOURCE_COPIES[1]).write_bytes(mb + b"x")
check("a changed copy is reported",
      any("differs" in p for p in build._notice_problems(build.NOTICE_SOURCE_COPIES, tmp, mb)))
(tmp / build.NOTICE_SOURCE_COPIES[1]).write_bytes(mb.replace(b"\n", b"\r\n"))
check("Windows line endings alone are not a difference",
      build._notice_problems(build.NOTICE_SOURCE_COPIES, tmp, mb) == [])
short = mb.replace(b"## 4. Workarounds are covered", b"## 4.")
check("a shortened master is reported", build.notice_master_problems(short) != [])

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
