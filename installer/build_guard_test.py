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

print("\n-- the update service in the build -------------------------------")
import json as _json                                     # noqa: E402
import os as _os                                         # noqa: E402

check("the manifest says which build it is, which channel, and which libraries",
      isinstance(m["build_seq"], int) and m["build_seq"] > 2_600_000_000
      and "requirements_sha256" in m and "channel" in m, str({k: m.get(k) for k in ("build_seq", "channel", "requirements_sha256")}))
check("…and the update service's folder is one the manifest vouches for", "updater" in build.MANIFEST_INCLUDE)
check("only the runtime files of the update service ship (no tests, no private-key tool, no packer)",
      set(build.UPDATER_SHIPS) == {"ed25519.py", "releasefmt.py", "updater_core.py", "winops.py", "updater.py", "pubkey.txt"})
check("the library fingerprint ignores Windows vs Unix line ends",
      build.requirements_sha256() == __import__("hashlib").sha256(
          (build.REPO / "backend" / "requirements.txt").read_bytes().replace(b"\r\n", b"\n")).hexdigest())

sys.path.insert(0, str(HERE / "updater"))
import ed25519 as _ed                                    # noqa: E402
import releasefmt as _rf                                 # noqa: E402

k_tmp = pathlib.Path(tempfile.mkdtemp())
saved = (build.UPDATER_SRC, build.STAGE, build.BUILD)
try:
    # a stand-in updater folder
    src = k_tmp / "updater_src"
    src.mkdir()
    for n in build.UPDATER_SHIPS:
        (src / n).write_text("x\n")
    build.UPDATER_SRC = src
    stage2 = k_tmp / "Stage"
    build.STAGE = stage2
    build.BUILD = k_tmp / "out"

    def says_fail(fn, *a):
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                fn(*a)
        except SystemExit:
            return err.getvalue()
        return None

    (src / "pubkey.txt").unlink()
    out = says_fail(build.check_signing_public_key)
    check("a build with no public key stops and says how to make one",
          out is not None and "release_keys.py new" in out and "outside the repo" in out, str(out))
    (src / "pubkey.txt").write_text("not a key")
    check("a public key file that is not a key stops the build", says_fail(build.check_signing_public_key) is not None)
    seed, pub = _ed.generate()
    (src / "pubkey.txt").write_text("# test\n" + pub.hex() + "\n")
    with contextlib.redirect_stdout(io.StringIO()):
        build.check_signing_public_key()
    check("a good public key passes", True)

    check("staging copies exactly the update service's files", build.stage_updater() == len(build.UPDATER_SHIPS)
          and sorted(p.name for p in (stage2 / "updater").iterdir()) == sorted(build.UPDATER_SHIPS))
    (src / "updater_core.py").unlink()
    check("a missing file stops the build", says_fail(build.stage_updater) is not None)
    (src / "updater_core.py").write_text("x\n")

    # a staged bundle, then a signed release of it
    (stage2 / "backend" / "app").mkdir(parents=True)
    (stage2 / "backend" / "app" / "main.py").write_text("print(1)\n")
    (stage2 / "backend" / "channel.json").write_text(_json.dumps({"channel": "demo"}))
    (stage2 / "frontend" / "dist").mkdir(parents=True)
    (stage2 / "frontend" / "dist" / "index.html").write_text("<html/>")
    (stage2 / "frontend" / "dist" / "build.json").write_text(_json.dumps({"ui_build": "0.7.15+2610191200"}))
    (stage2 / "launcher.pyw").write_text("pass\n")
    (stage2 / "python").mkdir()
    (stage2 / "python" / "python.exe").write_text("interpreter")
    build.read_app_version = lambda repo=None: "0.7.15"
    with contextlib.redirect_stdout(io.StringIO()):
        mm = build.write_manifest(stage2)
    check("the manifest of the real bundle names the channel", mm["channel"] == "demo")
    check("…and vouches for the update service's files", "updater/updater.py" in mm["files"] and "updater/pubkey.txt" in mm["files"])

    _os.environ.pop(build.SIGNING_KEY_ENV, None)
    with contextlib.redirect_stdout(io.StringIO()):
        check("with no key path given, no package is made and the build carries on", build.make_signed_release() is None)

    keyfile = k_tmp / "signing.key"
    keyfile.write_text("# k\n" + seed.hex() + "\n")
    _os.environ[build.SIGNING_KEY_ENV] = str(keyfile)
    with contextlib.redirect_stdout(io.StringIO()):
        out_dir = build.make_signed_release()
    raw = (out_dir / "release.json").read_bytes()
    doc = _rf.verify_release(pub, raw, (out_dir / "release.sig").read_text())
    check("a signed package is made, and verifies under the shipped public key", doc is not None and doc["version"] == "0.7.15" and doc["channel"] == "demo")
    check("its build number is the manifest's (so 'already on this build' is recognised)", doc["build_seq"] == mm["build_seq"])
    check("it never carries the interpreter", not any(f.startswith("python/") for f in doc["files"]) and "install_manifest.json" in doc["files"])
    check("it carries the update service itself", "updater/updater.py" in doc["files"])
    check("the library fingerprint travels with it", doc["requirements_sha256"] == mm["requirements_sha256"])
    check("the key's PATH, not its contents, is what the build is given", seed.hex() not in _json.dumps(doc))

    other_seed, _ = _ed.generate()
    keyfile.write_text(other_seed.hex() + "\n")
    out = says_fail(build.make_signed_release)
    check("a key that does not match the shipped public key STOPS the build", out is not None and "does not match" in out, str(out))
    keyfile.write_text("garbage")
    check("an unreadable key stops the build", says_fail(build.make_signed_release) is not None)
finally:
    build.UPDATER_SRC, build.STAGE, build.BUILD = saved
    _os.environ.pop(build.SIGNING_KEY_ENV, None)
    shutil.rmtree(k_tmp, ignore_errors=True)
body2 = pathlib.Path(build.__file__).read_text(encoding="utf-8")
check("main() makes the package after the bundle has verified", "release_dir = make_signed_release()" in body2
      and body2.index("verify()\n    release_dir") > 0)
check("and the public key is checked before any slow step", "check_signing_public_key()" in body2[body2.index("def check_preconditions"):body2.index("# 2. Embedded Python")])

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
