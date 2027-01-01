#!/usr/bin/env python3
"""A backup file inside the app folders must not ship, and must stop the build.

    python build_guard_test.py

WHAT WENT WRONG. build.py copies whole directories (backend\\app), and .bak was
on no list. Three model_router.py backups therefore sat inside the 0.7.5 bundle
and went out to firms inside ParaIQSetup. Nothing complained: the build was
green.

TWO LAYERS ARE CHECKED, because they fail differently:
  1. the copy guard never carries a backup into the bundle;
  2. the build refuses to start while one sits in a folder that ships, so the
     person moves it out instead of it being skipped quietly.

TO PROVE IT CATCHES THE BUG, run it against the old build.py: the suffix and
guard checks fail, and the build-stops check cannot even find the function.
"""
import contextlib
import io
import pathlib
import shutil
import sys
import tempfile

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name +
          (f"  — {detail}" if detail and not cond else ""))


HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

print("\n-- the copy guard ------------------------------------------------")
for name in ("model_router.py.bak",
             "model_router.py.20260831-160424.bak",
             "settings.orig", "patch.rej"):
    check(f"{name} is refused", not build._guard(pathlib.Path("app/services") / name))
check("a normal module is still copied", build._guard(pathlib.Path("app/services/model_router.py")))
check("an upper-case .BAK is refused too", not build._guard(pathlib.Path("app/x.BAK")))

tmp = pathlib.Path(tempfile.mkdtemp(prefix="buildguard-"))
src, dst = tmp / "src", tmp / "dst"
(src / "services").mkdir(parents=True)
(src / "services" / "a.py").write_text("x = 1\n")
(src / "services" / "a.py.bak").write_text("x = 0\n")
n = build.copy_tree(src, dst)
check("copy_tree carries the module and not its backup",
      n == 1 and (dst / "services" / "a.py").exists()
      and not (dst / "services" / "a.py.bak").exists())

print("\n-- the build stops on a backup -----------------------------------")
check("find_backups exists", hasattr(build, "find_backups") and hasattr(build, "check_no_backups"))
if hasattr(build, "find_backups"):
    tree = tmp / "tree"
    (tree / "app").mkdir(parents=True)
    (tree / "app" / "ok.py").write_text("1\n")
    check("a clean tree reports nothing", build.find_backups([tree]) == [])
    (tree / "app" / "m.py.20260904-120634.bak").write_text("old\n")
    (tree / "app" / "__pycache__").mkdir()
    (tree / "app" / "__pycache__" / "skipped.bak").write_text("x\n")
    found = build.find_backups([tree])
    check("a dated backup is found", [f.name for f in found] == ["m.py.20260904-120634.bak"],
          str([f.name for f in found]))
    check("a missing folder is not an error", build.find_backups([tmp / "nope"]) == [])

    repo = tmp / "repo"
    (repo / "backend" / "app").mkdir(parents=True)
    (repo / "backend" / "scripts").mkdir(parents=True)
    (repo / "frontend" / "dist").mkdir(parents=True)
    saved = build.REPO
    build.REPO = repo
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            build.check_no_backups()
        check("a clean repo passes", True)

        (repo / "backend" / "app" / "r.py.bak").write_text("old\n")
        err = io.StringIO()
        code = None
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                build.check_no_backups()
        except SystemExit as exc:
            code = exc.code
        check("a backup stops the build", code == 1, f"exit code {code}")
        check("and the message names the file", "r.py.bak" in err.getvalue())
        check("and says where to put it", "paraiq-archive" in err.getvalue())
    finally:
        build.REPO = saved

print("\n-- wired into the build ------------------------------------------")
main_src = pathlib.Path(build.__file__).read_text(encoding="utf-8")
body = main_src[main_src.index("def main()"):]
check("main() runs the check before anything is cleared",
      "check_no_backups()" in body
      and body.index("check_no_backups()") < body.index("clear_previous()"))

check("main() runs the tests before anything is cleared",
      "run_preflight()" in body
      and body.index("run_preflight()") < body.index("clear_previous()"))
check("and --skip-tests is the only way past them",
      '"--skip-tests" in sys.argv' in main_src and "preflight.py" in main_src)

print("\n-- the screens must match the app --------------------------------")
import json  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402

fe = tmp / "fe"
(fe / "src").mkdir(parents=True)
(fe / "dist").mkdir()
(fe / "src" / "App.jsx").write_text("a\n")
(fe / "dist" / "index.html").write_text("<html></html>")
check("no build.json is refused",
      any("build.json" in p for p in build.dist_problems(fe / "dist", "0.7.14", fe)))
(fe / "dist" / "build.json").write_text(json.dumps({"ui_build": "0.7.13+2601010000"}))
check("screens built for another version are refused",
      any("0.7.13+2601010000" in p for p in build.dist_problems(fe / "dist", "0.7.14", fe)))
(fe / "dist" / "build.json").write_text(json.dumps({"ui_build": "0.7.14+2610191200"}))
now = time.time()
os.utime(fe / "src" / "App.jsx", (now - 100, now - 100))
os.utime(fe / "dist" / "build.json", (now, now))
check("fresh screens for this version pass", build.dist_problems(fe / "dist", "0.7.14", fe) == [])
os.utime(fe / "src" / "App.jsx", (now + 600, now + 600))
probs = build.dist_problems(fe / "dist", "0.7.14", fe)
check("a source file newer than the build is refused (OLD SCREENS WOULD SHIP)",
      len(probs) == 1 and "App.jsx" in probs[0] and "npm run build" in probs[0], str(probs))
(fe / "dist" / "build.json").write_text(json.dumps({"ui_build": "0.7.14x"}))
check("a build id that does not start with '<version>+' is refused",
      any("built as" in p for p in build.dist_problems(fe / "dist", "0.7.14", fe)))

print("\n-- the install manifest ------------------------------------------")
stage = tmp / "stage"
(stage / "backend" / "app").mkdir(parents=True)
(stage / "frontend" / "dist").mkdir(parents=True)
(stage / "backend" / "app" / "main.py").write_text("print(1)\n")
(stage / "backend" / "channel.json").write_text("{}")
(stage / "frontend" / "dist" / "index.html").write_text("<html/>")
(stage / "frontend" / "dist" / "build.json").write_text(json.dumps({"ui_build": "0.7.14+2610191200"}))
(stage / "launcher.pyw").write_text("pass\n")
(stage / "python").mkdir()
(stage / "python" / "python.exe").write_text("not in the manifest")
m = build.write_manifest(stage)
check("the manifest lists the app, the screens, the channel file and the launcher",
      set(m["files"]) == {"backend/app/main.py", "backend/channel.json",
                          "frontend/dist/index.html", "frontend/dist/build.json",
                          "launcher.pyw"}, str(sorted(m["files"])))
check("the interpreter is not in it (it is not ours to vouch for)",
      not any(k.startswith("python/") for k in m["files"]))
check("it records the screen build", m["ui_build"] == "0.7.14+2610191200")
ic = build.load_install_check()
check("a freshly written manifest verifies", ic.verify(stage)["status"] == "ok")
(stage / "frontend" / "dist" / "index.html").write_text("<html>old</html>")
check("…and a file left at the old version fails it", ic.verify(stage)["status"] == "bad")
check("main() writes the manifest, and verify() checks it",
      "write_manifest()" in pathlib.Path(build.__file__).read_text(encoding="utf-8")
      and "ic.verify(STAGE)" in pathlib.Path(build.__file__).read_text(encoding="utf-8"))

print("\n-- the copyright notice and terms reach the setup screen ----------")
lic_tmp = pathlib.Path(tempfile.mkdtemp())
saved_build = build.BUILD
build.BUILD = lic_tmp
try:
    lic = build.write_license()
    raw_lic = lic.read_bytes()
    text_lic = raw_lic.decode("utf-8-sig")
    check("license.txt has a byte-order mark and Windows line ends",
          raw_lic.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw_lic
          and b"\n" not in raw_lic.replace(b"\r\n", b""))
    check("it opens with the copyright notice",
          text_lic.lstrip().startswith(("\u00a9", "ParaIQ", "COPYRIGHT", "Copyright"))
          or "All rights reserved" in text_lic[:400])
    for word in ["reverse engineer", "rebrand", "decompile", "copy"]:
        check(f"and it prohibits: {word}", word in text_lic.lower())
    check("and it carries the whole policy, not a summary",
          "4. Prohibited acts".upper() in text_lic.upper() and "5.3 Infringement" in text_lic
          and "Grievance Officer" in text_lic and len(text_lic) > 20000)
    check("with no markup left in it", "**" not in text_lic and "| ---" not in text_lic
          and "\n## " not in text_lic)
    check("and it names the owners", "Kahan Shah and Meet Patel" in text_lic)
    inc = (lic_tmp / "legal.iss").read_bytes().decode("utf-8-sig")
    check("legal.iss defines the copyright line Inno reads",
          inc.startswith('#define AppCopyright "') and "All rights reserved" in inc)
    check("and a quote in the holder's name could not break the define",
          inc.count('"') == 2)
finally:
    build.BUILD = saved_build
    shutil.rmtree(lic_tmp, ignore_errors=True)
check("main() writes the notice before the tests and before anything is cleared",
      "write_license()" in body
      and body.index("write_license()") < body.index("clear_previous()"))

print("\n-- no update service in the build --------------------------------")
body2 = pathlib.Path(build.__file__).read_text(encoding="utf-8")
check("the manifest vouches for the app, the screens and the launcher",
      set(build.MANIFEST_INCLUDE) == {"backend/app", "backend/bin", "backend/channel.json", "frontend/dist", "launcher.pyw"},
      str(build.MANIFEST_INCLUDE))
check("nothing about an update service or a signing key is left in the build script",
      not any(w in body2 for w in ("UPDATER", "updater", "SIGNING_KEY", "make_signed_release", "releasetool")))
check("the manifest carries no update-order fields", "build_seq" not in m and "requirements_sha256" not in m, str(sorted(m)))
check("no updater folder exists in the installer folder", not (HERE / "updater").exists())

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
