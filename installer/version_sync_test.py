"""The app's kits carry the app's version and match their manifests.

    python installer/version_sync_test.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import version_check as vc  # noqa: E402

PASS = FAIL = 0


def check(name, ok, note=""):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(ok), FAIL + (not ok)
    print(f"  {'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f"  {note}"))


rows = vc.check_app(ROOT)
for part, version, problem in rows:
    check(f"{part} is at {vc.app_version(ROOT)}", not problem, f"{version}: {problem}")

with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp)
    shutil.copytree(ROOT / "backend" / "app" / "res_local", copy / "backend" / "app" / "res_local")
    shutil.copy(ROOT / "backend" / "app" / "version.py", copy / "backend" / "app" / "version.py")
    (copy / "installer").mkdir()
    shutil.copy(ROOT / "installer" / "paraplanner.iss", copy / "installer")
    kit = copy / "backend" / "app" / "res_local" / "comprehension" / "2_guards.md"
    kit.write_bytes(kit.read_bytes() + b"x")
    check("an edited kit file is reported",
          any("edited since" in r[2] for r in vc.check_app(copy)))
    (copy / "backend" / "app" / "version.py").write_text('APP_VERSION = "0.0.1"\n', encoding="utf-8")
    check("a version that was not carried to the kits is reported",
          sum(1 for r in vc.check_app(copy) if r[2]) >= 3)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
