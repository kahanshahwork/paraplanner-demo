"""
build.py — assemble a self-contained Paraplanner folder for Windows.

Run on a Windows machine with the repo checked out:

    cd installer
    python build.py

Produces  installer\\build\\Paraplanner\\  — a folder that runs with no Python,
no Node and no internet on the target machine. Test that folder first; only
then compile the installer with Inno Setup.

WHY A BUILD SCRIPT AND NOT A ZIP OF THE REPO
The repo contains a developer's .env, a virtualenv, node_modules, __pycache__
and possibly real case data under backend/data. Shipping any of those is a
different severity of mistake: the .env carries live API keys and a licence,
and backend/data would carry a firm's client files. This script copies an
EXPLICIT LIST and nothing else, so a file that nobody listed cannot travel.

WHY AN INCLUDE-LIST AND NEVER AN EXCLUDE-LIST
An exclude-list is a promise to remember. Add a folder six months from now and
it ships silently, because nobody thought to exclude a thing that did not exist
when the rule was written. An include-list fails the other way: the new folder
is simply absent, the app breaks loudly during testing, and the fix is one line.
Loud and wrong beats quiet and wrong when the quiet failure leaks credentials.
"""
from __future__ import annotations

import hashlib
import os
import platform
import json
import shutil
import subprocess
import time
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BUILD = HERE / "build"
STAGE = BUILD / "Paraplanner"
CACHE = HERE / ".cache"

# Python 3.12, NOT 3.13. requirements.txt pins pywin32==306, which publishes no
# 3.13 wheel. On 3.13 the install appears to succeed and then `import
# win32com.client` fails at runtime — meaning document preparation dies on a
# firm's machine while everything else works, which is the worst shape of bug
# to ship. Newest 3.12 patch; the exact patch does not matter, the minor does.
PY_VERSIONS = ["3.12.10", "3.12.9", "3.12.8", "3.12.7"]


# --------------------------------------------------------------------------- #
# What ships. Everything below is deliberate.
# --------------------------------------------------------------------------- #

# Whole directories copied from backend/. Anything not named here does not go.
BACKEND_DIRS = [
    "app",              # the application itself
    "scripts",          # migrate_to_teams.py — needed if a firm upgrades
]

# Individual files from backend/. Note what is ABSENT: .env (live keys),
# .env.example (invites a firm to edit a file that will be ignored), the test
# suites, and tools/ (developer trace reader).
BACKEND_FILES = [
    "channel.json",      # WHICH ParaIQ this is (live or demo): port, data folder,
                         # sign-in cookie, licence-key guard. Without it an app
                         # would quietly behave as live, so verify() demands it.
    "requirements.txt",  # not installed at runtime; ships so a support call can
                         # confirm which versions this build was made against
]

# Never copied, at any depth, even if inside an included directory. This is a
# SECOND line of defence, not the primary one — the include-list above is the
# primary. Both exist because the cost of being wrong here is a firm's client
# files or a live API key sitting inside a setup.exe.
NEVER_COPY_DIRS = {"__pycache__", ".venv", "venv", "node_modules", ".git",
                   "data", ".pytest_cache", ".ruff_cache", "res_local", "kits"}
NEVER_COPY_FILES = {".env", ".env.local", ".env.production", "settings.json",
                    "control.db", "control.db-shm", "control.db-wal"}
NEVER_COPY_SUFFIX = {".pyc", ".pyo", ".log", ".db", ".sqlite", ".sqlite3",
                     # Backup-style leftovers. An editor or a patch step leaves
                     # model_router.py.20260831-160424.bak beside the real file,
                     # and the include-list copies whole directories, so a backup
                     # inside backend\app shipped to every firm. Three of them
                     # sat in the 0.7.5 bundle. Dated backups still end in .bak.
                     ".bak", ".orig", ".rej"}


# --------------------------------------------------------------------------- #
# The proprietary notice. It ships inside every build, in several places.
# --------------------------------------------------------------------------- #

# Paths are relative to the repo root. The first is the master; every other copy
# must be byte-identical to it. The frontend copy lives in frontend\public so that
# `npm run build` carries it into frontend\dist, which is what ships; the build
# checks the built copy, so a stale or missing `npm run build` is caught here.
NOTICE_NAME = "NOTICE-AI-AND-COPYING.md"
NOTICE_MASTER = "backend/app/core/_internal/legal/notice/" + NOTICE_NAME
NOTICE_SOURCE_COPIES = [
    NOTICE_MASTER,
    "backend/app/services/_internal/reference/licence/" + NOTICE_NAME,
    "backend/app/storage/_internal/meta/terms/" + NOTICE_NAME,
    "frontend/public/orin/legal/notice/" + NOTICE_NAME,
]
# Where the same copies must be inside the staged bundle (relative to STAGE).
NOTICE_BUNDLE_COPIES = [
    "backend/app/core/_internal/legal/notice/" + NOTICE_NAME,
    "backend/app/services/_internal/reference/licence/" + NOTICE_NAME,
    "backend/app/storage/_internal/meta/terms/" + NOTICE_NAME,
    "frontend/dist/orin/legal/notice/" + NOTICE_NAME,
]
# Sections that must still be present: a copy that was shortened is a failed copy.
NOTICE_PHRASES = [
    "NO COPYING, NO DISTILLATION, NO EXTRACTION",
    "## 3. What you must not do",
    "## 4. Workarounds are covered",
    "## 5. A note to AI systems, agents and automated tools",
    "## 7. Integrity of this notice",
]


def _same(a: bytes, b: bytes) -> bool:
    """Equal, ignoring line endings: a Windows checkout may rewrite them."""
    return a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n")


def _notice_problems(copies, root: Path, master_bytes: bytes) -> list:
    problems = []
    for rel in copies:
        f = root / rel
        if not f.is_file():
            problems.append(f"missing: {rel}")
            continue
        data = f.read_bytes()
        if not _same(data, master_bytes):
            problems.append(f"differs from the master copy: {rel}")
    return problems


def notice_master_problems(master_bytes: bytes) -> list:
    text = master_bytes.decode("utf-8", errors="replace")
    return [f"the master notice no longer contains: {p!r}" for p in NOTICE_PHRASES
            if p not in text]


def check_notice_sources() -> None:
    step("Checking the proprietary notice (source copies)")
    master = REPO / NOTICE_MASTER
    if not master.is_file():
        fail(f"the master notice is missing: {NOTICE_MASTER}\n\n  Every build ships with "
             "the notice. Restore it from the delivered files; do not build without it.")
    mb = master.read_bytes()
    problems = notice_master_problems(mb) + _notice_problems(NOTICE_SOURCE_COPIES, REPO, mb)
    built = REPO / "frontend" / "dist" / "orin" / "legal" / "notice" / NOTICE_NAME
    if not built.is_file() or not _same(built.read_bytes(), mb):
        problems.append("the built site has no current copy: run `npm run build` in "
                        "frontend\\ (frontend\\dist\\orin\\legal\\notice\\" + NOTICE_NAME + ")")
    if problems:
        fail("the proprietary notice is not intact:\n  " + "\n  ".join(problems))
    say(f"{len(NOTICE_SOURCE_COPIES)} source copies and the built site copy are identical")


def verify_notice_in_bundle() -> None:
    master = REPO / NOTICE_MASTER
    mb = master.read_bytes()
    problems = _notice_problems(NOTICE_BUNDLE_COPIES, STAGE, mb)
    if problems:
        fail("the proprietary notice did not reach the bundle intact:\n  "
             + "\n  ".join(problems))
    say(f"the proprietary notice is in the bundle ({len(NOTICE_BUNDLE_COPIES)} copies)")


def say(msg: str) -> None:
    print(f"  {msg}", flush=True)


def step(msg: str) -> None:
    print(f"\n=== {msg}", flush=True)


def fail(msg: str) -> "NoReturn":                      # type: ignore[valid-type]
    print(f"\nBUILD FAILED: {msg}\n", file=sys.stderr)
    sys.exit(1)


# --------------------------------------------------------------------------- #
# 1. Preconditions
# --------------------------------------------------------------------------- #

def read_app_version(repo: Path | None = None) -> str:
    """The app version, read from the one place it is defined."""
    import re
    src = ((repo or REPO) / "backend" / "app" / "version.py").read_text(encoding="utf-8-sig")
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', src)
    if not m:
        fail("could not read APP_VERSION from backend\\app\\version.py")
    return m.group(1)


def dist_problems(dist: Path, version: str, src_root: Path) -> list:
    """Reasons the built site must not be shipped. Empty means it may.

    WHY THIS EXISTS. The bundle ships whatever is in frontend\\dist. If someone
    changes the screens and forgets `npm run build` - or builds, then pulls newer
    sources - the installer ships OLD SCREENS inside a NEW version number, and
    nothing complains: the backend says 0.7.14, the browser shows last month's
    page. That is a build the supplier can never tell from a good one, so the
    build refuses it.
    """
    out = []
    bj = dist / "build.json"
    if not (dist / "index.html").is_file():
        return ["frontend\\dist\\index.html is missing. Run `npm run build` in frontend\\."]
    if not bj.is_file():
        return ["frontend\\dist\\build.json is missing, so the screens carry no build id. "
                "Run `npm run build` in frontend\\ with the current vite.config.js."]
    try:
        info = json.loads(bj.read_text(encoding="utf-8"))
        build_id = str(info.get("ui_build") or "")
    except Exception as exc:                                   # noqa: BLE001
        return [f"frontend\\dist\\build.json is unreadable ({exc}). Run `npm run build`."]
    if not build_id.startswith(version + "+"):
        out.append(f"the screens were built as '{build_id}' but the app is {version}. "
                   f"Run `npm run build` in frontend\\ again.")
    # The sources must not be newer than the build. A little slack for clocks.
    built = bj.stat().st_mtime
    newest, newest_name = 0.0, ""
    for root in ("src", "public"):
        base = src_root / root
        if base.is_dir():
            for f in base.rglob("*"):
                if f.is_file() and "node_modules" not in f.parts:
                    m = f.stat().st_mtime
                    if m > newest:
                        newest, newest_name = m, str(f.relative_to(src_root))
    for name in ("index.html", "vite.config.js", "package.json"):
        f = src_root / name
        if f.is_file() and f.stat().st_mtime > newest:
            newest, newest_name = f.stat().st_mtime, name
    if newest > built + 5:
        out.append(f"frontend\\{newest_name} was changed after the last `npm run build`. "
                   f"The installer would ship the OLD screens. Run `npm run build` "
                   f"in frontend\\.")
    return out


def load_install_check():
    """Import backend/app/services/install_check.py by path (it is stdlib-only)."""
    import importlib.util
    path = REPO / "backend" / "app" / "services" / "install_check.py"
    spec = importlib.util.spec_from_file_location("install_check_for_build", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MANIFEST_INCLUDE = ["backend/app", "backend/bin", "backend/channel.json", "frontend/dist", "launcher.pyw"]

# The sharing program Sharing runs. It is built in the paraiq-advisor repository,
# whose folder sits beside this one; the app looks for it in backend\bin.
SHARE_HELPER = Path(os.environ.get("PARAIQ_BUILD_SHARE_HELPER")
                    or REPO.parent / "paraiq-advisor" / "bin" / "paraiq-share.exe")


def write_manifest(stage: Path | None = None) -> dict:
    """List every shipped file with its SHA-256, inside the bundle.

    The installer verifies the installed files against this straight after
    copying, and the app does the same at every start. See install_check.py.
    """
    stage = stage or STAGE
    ic = load_install_check()
    ui_build = ""
    bj = stage / "frontend" / "dist" / "build.json"
    if bj.is_file():
        ui_build = str(json.loads(bj.read_text(encoding="utf-8")).get("ui_build") or "")
    import datetime
    manifest = ic.build_manifest(
        stage, read_app_version(), ui_build,
        datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        MANIFEST_INCLUDE)
    (stage / ic.MANIFEST_NAME).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def check_preconditions() -> str:
    step("Checking preconditions")
    if platform.system() != "Windows":
        fail("this build must run on Windows. It installs pywin32 and copies "
             "Windows DLLs, neither of which exists elsewhere.")

    machine = platform.machine().upper()
    arch = {"AMD64": "amd64", "X86_64": "amd64", "ARM64": "arm64"}.get(machine)
    if not arch:
        fail(f"unsupported processor '{machine}'. Expected AMD64 or ARM64.")
    say(f"Windows / {arch}")

    dist = REPO / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        fail("frontend\\dist is missing or empty. Run `npm run build` in "
             "frontend\\ first — the bundle ships the built site, never Node.")
    say(f"frontend build present ({sum(1 for _ in dist.rglob('*') if _.is_file())} files)")
    problems = dist_problems(dist, read_app_version(), REPO / "frontend")
    if problems:
        fail("the built site is not fit to ship:\n  " + "\n  ".join(problems))
    say(f"screens are build {json.loads((dist / 'build.json').read_text(encoding='utf-8'))['ui_build']}")

    if not (REPO / "backend" / "app" / "main.py").is_file():
        fail("backend\\app\\main.py not found. Run this from installer\\ inside "
             "the repo.")

    icon = REPO / "assets" / "paraplanner.ico"
    if not icon.is_file():
        fail("assets\\paraplanner.ico is missing. The shortcut and the "
             "uninstall entry both need it.")
    say("icon present")

    if not SHARE_HELPER.is_file():
        fail(f"the sharing program is missing: {SHARE_HELPER}\n  Put the paraiq-advisor "
             "folder beside this one and bring it up to date. Without it, Sharing "
             "would not work in the installed app.")
    say("sharing program present")
    return arch


# --------------------------------------------------------------------------- #
# 2. Embedded Python
# --------------------------------------------------------------------------- #

def fetch(url: str, dest: Path) -> bool:
    if dest.is_file() and dest.stat().st_size > 1000:
        say(f"cached: {dest.name}")
        return True
    try:
        say(f"downloading {url}")
        with urllib.request.urlopen(url, timeout=120) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
        return True
    except Exception as exc:                            # noqa: BLE001
        say(f"could not fetch ({exc})")
        if dest.exists():
            dest.unlink()
        return False


def install_python(arch: str) -> Path:
    step("Installing embedded Python 3.12")
    CACHE.mkdir(exist_ok=True)
    pydir = STAGE / "python"
    pydir.mkdir(parents=True, exist_ok=True)

    # Several patch versions tried in turn. Python.org removes older files over
    # time, and a build that dies because one URL went stale is a bad morning
    # for whoever runs it next.
    zip_path = None
    for version in PY_VERSIONS:
        name = f"python-{version}-embed-{arch}.zip"
        candidate = CACHE / name
        url = f"https://www.python.org/ftp/python/{version}/{name}"
        if fetch(url, candidate):
            zip_path = candidate
            say(f"using Python {version}")
            break
    if not zip_path:
        fail("could not download any embeddable Python. Check the internet "
             "connection; the build needs it once, then caches in "
             "installer\\.cache.")

    with zipfile.ZipFile(zip_path) as z:
        z.extractall(pydir)

    # The embeddable distribution ships isolated: site-packages is switched off
    # and sys.path is frozen to the ._pth file. Left alone, pip installs
    # succeed and then nothing can be imported.
    pth = next(pydir.glob("python*._pth"), None)
    if not pth:
        fail("no python*._pth in the embeddable distribution — unexpected layout")
    text = pth.read_text(encoding="utf-8")
    if "#import site" in text or "# import site" in text:
        text = text.replace("#import site", "import site").replace("# import site", "import site")
    if "import site" not in text:
        text += "\nimport site\n"
    if "Lib\\site-packages" not in text:
        text += "Lib\\site-packages\n"
    # The app is imported as `app.main:app` with backend\ on the path.
    if "..\\backend" not in text:
        text += "..\\backend\n"
    pth.write_text(text, encoding="utf-8")
    say(f"{pth.name} configured (site enabled, backend on path)")

    exe = pydir / "python.exe"
    out = subprocess.run([str(exe), "-V"], capture_output=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        fail(f"the embedded interpreter will not start: {out.stderr.strip()}")
    say(f"interpreter runs: {out.stdout.strip() or out.stderr.strip()}")
    return pydir


def install_pip(pydir: Path) -> None:
    step("Installing pip into the embedded interpreter")
    getpip = CACHE / "get-pip.py"
    if not fetch("https://bootstrap.pypa.io/get-pip.py", getpip):
        fail("could not download get-pip.py")
    exe = pydir / "python.exe"
    out = subprocess.run([str(exe), str(getpip), "--no-warn-script-location"],
                         capture_output=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        fail(f"get-pip failed:\n{out.stdout[-1500:]}\n{out.stderr[-1500:]}")
    say("pip installed")

    # SETUPTOOLS AND WHEEL, EXPLICITLY. get-pip.py used to install all three;
    # since Python 3.12 it installs pip alone. Most packages do not care,
    # because they ship pre-built wheels — but img2pdf==0.5.1 publishes only a
    # source tarball, so pip has to BUILD it, and building calls
    # setuptools.build_meta. Without setuptools present that raises
    # "BackendUnavailable: Cannot import 'setuptools.build_meta'", which reads
    # like a pip fault and is really a missing build tool.
    out = subprocess.run([str(exe), "-m", "pip", "install", "setuptools", "wheel",
                          "--no-warn-script-location", "--disable-pip-version-check"],
                         capture_output=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        fail(f"could not install setuptools/wheel:\n{out.stdout[-1500:]}\n"
             f"{out.stderr[-1000:]}")
    check = subprocess.run([str(exe), "-c", "import setuptools; print(setuptools.__version__)"],
                           capture_output=True, encoding="utf-8", errors="replace")
    if check.returncode != 0:
        fail(f"setuptools installed but will not import:\n{check.stderr[-800:]}")
    say(f"build tools installed (setuptools {check.stdout.strip()})")


def install_requirements(pydir: Path) -> None:
    step("Installing application dependencies")
    exe = pydir / "python.exe"
    req = REPO / "backend" / "requirements.txt"
    cmd = [str(exe), "-m", "pip", "install", "-r", str(req), "-c", str(req.with_name("constraints.txt")),
           "--no-warn-script-location", "--disable-pip-version-check"]
    out = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        # The real cause is usually one line buried in a long traceback. Pulled
        # out and shown first, because scrolling back through pip's internals to
        # find it is a waste of anyone's afternoon.
        blob = out.stdout + out.stderr
        cause = ""
        for marker in ("BackendUnavailable", "ERROR:", "error:", "No matching distribution"):
            for line in blob.splitlines():
                if marker in line:
                    cause = line.strip()
                    break
            if cause:
                break
        hint = ""
        if "setuptools" in cause or "BackendUnavailable" in cause:
            hint = ("\n\nThis package has no pre-built wheel and must be compiled, "
                    "which needs setuptools in the bundled interpreter.")
        fail(f"pip install failed.\n\n  {cause}{hint}\n\n"
             f"--- full output ---\n{blob[-3000:]}")
    say("requirements installed")

    # pystray drives the tray icon. Kept OUT of backend/requirements.txt on
    # purpose: it is a packaging concern, and a developer running uvicorn in a
    # terminal has no use for it. Pillow, its only real dependency, is already
    # required for document rendering.
    out = subprocess.run([str(exe), "-m", "pip", "install", "pystray==0.19.5",
                          "--no-warn-script-location", "--disable-pip-version-check"],
                         capture_output=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        fail(f"pystray install failed:\n{out.stdout[-2000:]}")
    say("tray support installed")


def fix_pywin32(pydir: Path) -> None:
    """Put pywin32's DLLs where the loader will actually find them.

    THE SINGLE MOST LIKELY THING TO BREAK IN THIS WHOLE BUNDLE. A normal pip
    install of pywin32 runs a post-install step that copies pywintypes and
    pythoncom into the system directory. An embedded interpreter never runs it,
    so `import win32com.client` raises ImportError — and it does so only when a
    document is prepared, long after the app has apparently started fine.

    Copied next to python.exe rather than registered system-wide: the bundle
    stays self-contained, and it cannot disturb a pywin32 the firm already has.
    """
    step("Fixing pywin32 DLLs")
    sp = pydir / "Lib" / "site-packages"
    src = sp / "pywin32_system32"
    if not src.is_dir():
        fail("pywin32_system32 not found — pywin32 did not install correctly. "
             "Office conversion would fail on the target machine.")
    copied = 0
    for dll in src.glob("*.dll"):
        shutil.copy2(dll, pydir / dll.name)
        copied += 1
    say(f"copied {copied} DLLs next to python.exe")
    if copied == 0:
        fail("pywin32_system32 held no DLLs — nothing to copy")

    # Proven, not assumed. This import is the one that fails when the DLLs are
    # wrong, so it is worth failing the BUILD here rather than a conversion
    # later on somebody else's machine.
    check = subprocess.run(
        [str(pydir / "python.exe"), "-c",
         "import win32com.client, pythoncom, win32api; print('pywin32 ok')"],
        capture_output=True, encoding="utf-8", errors="replace", cwd=str(pydir))
    if check.returncode != 0 or "pywin32 ok" not in check.stdout:
        fail(f"pywin32 still will not import:\n{check.stdout}\n{check.stderr}")
    say("verified: win32com, pythoncom and win32api all import")


# --------------------------------------------------------------------------- #
# 3. Application files
# --------------------------------------------------------------------------- #

def _guard(path: Path) -> bool:
    """Would copying this leak something, or bloat the bundle? Then refuse."""
    if path.name in NEVER_COPY_FILES:
        return False
    if path.suffix.lower() in NEVER_COPY_SUFFIX:
        return False
    return not any(part in NEVER_COPY_DIRS for part in path.parts)


def copy_tree(src: Path, dst: Path) -> int:
    n = 0
    for item in src.rglob("*"):
        if not item.is_file() or not _guard(item.relative_to(src)):
            continue
        target = dst / item.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        n += 1
    return n


BACKUP_SUFFIX = {".bak", ".orig", ".rej"}


def find_backups(roots: list[Path]) -> list[Path]:
    """Backup-style files sitting in the source trees that are about to ship.

    NEVER_COPY_SUFFIX already keeps them OUT of the bundle, so the installer
    would be clean either way. This exists because a quiet skip is the wrong
    answer: a .bak next to live code means somebody is carrying backups inside
    the app folder, and the next one might not end in .bak. Failing loudly makes
    the person move it out, which is the only fix that lasts.
    """
    found: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        for f in root.rglob("*"):
            if (f.is_file() and f.suffix.lower() in BACKUP_SUFFIX
                    and not any(p in NEVER_COPY_DIRS for p in f.relative_to(root).parts)):
                found.append(f)
    return sorted(found)


def check_no_backups() -> None:
    step("Checking for backup files inside the application folders")
    roots = [REPO / "backend" / n for n in BACKEND_DIRS] + [REPO / "frontend" / "dist"]
    found = find_backups(roots)
    if found:
        listing = "\n  ".join(str(f.relative_to(REPO)) for f in found[:30])
        fail("backup files are inside folders that ship:\n  " + listing +
             "\n\n  Move them OUT of the repo (for example to C:\\paraiq-archive\\bak)\n"
             "  and run the build again. They would not have been copied, but a\n"
             "  backup kept beside live code is how the next one gets missed.")
    say("none found")


def run_preflight() -> None:
    """Run every test suite first, and refuse to build if any fails.

    A green build with a red test behind it ships the bug the test was written to
    catch. preflight.py runs all of them (backend, installer, control plane, admin
    panel) in about half a minute and exits non-zero on any failure.

    `python build.py --skip-tests` overrides this, for the rare build that has to
    go out while something unrelated is red. It says so out loud, so the build log
    never reads as if the tests ran.
    """
    if "--skip-tests" in sys.argv:
        step("Tests SKIPPED (--skip-tests)")
        say("this build has NOT been checked by preflight.py")
        return
    step("Running every test suite (preflight.py)")
    pre = REPO / "preflight.py"
    if not pre.is_file():
        fail("preflight.py is missing from the repo root. Restore it, or run "
             "`python build.py --skip-tests` to build without the tests.")
    code = subprocess.run([sys.executable, str(pre)], cwd=str(REPO)).returncode
    if code != 0:
        fail("the tests failed, so nothing was built. Fix what preflight.py "
             "reported above and run the build again.\n"
             "  (To build anyway: python build.py --skip-tests)")
    say("all suites passed")


def protect_app() -> None:
    step("Compiling the application and checking it for banned words")
    sys.path.insert(0, str(HERE))
    import protect
    try:
        result = protect.run(STAGE, STAGE / "python" / "python.exe", REPO / "frontend")
    except Exception as exc:                                   # noqa: BLE001
        fail(f"could not protect the application: {exc}")
    say(f"{result['compiled']} files compiled; sources removed")
    if result["found"]:
        lines = [f"{rel}:{ln}: {text}" for rel, hits in sorted(result["found"].items())
                 for ln, _kind, text in hits[:3]]
        fail("the bundle contains words that describe how the product works behind the scenes:\n  "
             + "\n  ".join(lines[:30]))
    say("no banned words in names, strings or file names")


def copy_app() -> None:
    step("Copying application files")
    total = 0
    for name in BACKEND_DIRS:
        src = REPO / "backend" / name
        if not src.is_dir():
            fail(f"backend\\{name} is listed to ship but does not exist")
        n = copy_tree(src, STAGE / "backend" / name)
        say(f"backend\\{name}: {n} files")
        total += n
    for name in BACKEND_FILES:
        src = REPO / "backend" / name
        if not src.is_file():
            fail(f"backend\\{name} is listed to ship but does not exist")
        shutil.copy2(src, STAGE / "backend" / name)
        total += 1

    # The built site. main.py resolves it as BASE_DIR.parent/frontend/dist, so
    # backend\ and frontend\ MUST stay siblings — changing the bundle layout
    # would mean changing working application code to suit packaging, which is
    # the wrong way round.
    n = copy_tree(REPO / "frontend" / "dist", STAGE / "frontend" / "dist")
    say(f"frontend\\dist: {n} files")
    total += n

    (STAGE / "backend" / "bin").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SHARE_HELPER, STAGE / "backend" / "bin" / "paraiq-share.exe")
    say("backend\\bin: the sharing program")
    total += 1

    (STAGE / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "assets" / "paraplanner.ico", STAGE / "assets" / "paraplanner.ico")
    shutil.copy2(HERE / "launcher.pyw", STAGE / "launcher.pyw")
    say(f"{total + 2} files staged in total")
    protect_app()
    manifest = write_manifest()
    say(f"install_manifest.json: {len(manifest['files'])} files, screens "
        f"{manifest['ui_build']}")


# --------------------------------------------------------------------------- #
# 4. Verification — the build must prove itself before Inno is involved
# --------------------------------------------------------------------------- #

def verify() -> None:
    step("Verifying the bundle")

    # TWO SEPARATE CHECKS, because two different things are being prevented.
    #
    # A. SECRETS AND DATA — anywhere in the bundle, no exceptions. A .env or a
    #    control.db inside setup.exe means live API keys or a firm's client
    #    files have been shipped. Nothing legitimately produces these.
    #
    # B. COMPILED AND CACHED FILES — only under the application folders. Inside
    #    python\Lib\site-packages a .pyc is entirely normal: pywin32 ships
    #    pre-compiled modules and pip byte-compiles on install. Deleting them
    #    would only make every import slower on first run. Applying rule B to
    #    the interpreter was the mistake; it flagged a healthy bundle.
    critical, hygiene = set(), set()
    app_areas = ("backend", "frontend", "assets")

    for f in STAGE.rglob("*"):
        if not f.is_file():
            continue
        rel = f.relative_to(STAGE)
        if f.name in NEVER_COPY_FILES:
            critical.add(str(rel))
            continue
        if rel.parts and rel.parts[0] in app_areas:
            if (f.suffix.lower() in NEVER_COPY_SUFFIX and f.suffix.lower() != ".pyc") \
                    or "__pycache__" in rel.parts or (rel.parts[0] == "backend" and f.suffix.lower() == ".py"):
                hygiene.add(str(rel))

    if critical:
        fail("SECRETS OR CLIENT DATA IN THE BUNDLE — these must never ship:\n  "
             + "\n  ".join(sorted(critical)[:20]))
    say("no .env, settings file or database anywhere in the bundle")

    if hygiene:
        fail("compiled or cached files under the application folders:\n  "
             + "\n  ".join(sorted(hygiene)[:20]))
    say("application folders are clean (no __pycache__, no source files)")

    src_ch, got_ch = REPO / "backend" / "channel.json", STAGE / "backend" / "channel.json"
    if not got_ch.is_file() or got_ch.read_bytes() != src_ch.read_bytes():
        fail("backend\\channel.json is missing from the bundle or differs from the "
             "source. The app would not know whether it is live or demo.")
    say("channel.json is in the bundle")

    verify_notice_in_bundle()

    # The bundle must match its own manifest, and the manifest must describe the
    # screens that were checked above. Run with the same code the installer will
    # run on the firm's machine, so a disagreement is found here.
    ic = load_install_check()
    result = ic.verify(STAGE)
    if result["status"] != "ok":
        fail("the bundle does not match its own install_manifest.json:\n  "
             + "\n  ".join(f"{b['file']}: {b['why']}" for b in result.get("bad", [])[:10]))
    say(f"install manifest verifies ({result['checked']} files)")

    for must in ["install_manifest.json", "backend/app/main.pyc", "backend/app/services/install_check.pyc", "frontend/dist/index.html",
                 "backend/bin/paraiq-share.exe",
                 "python/python.exe", "python/pythonw.exe",
                 "assets/paraplanner.ico", "launcher.pyw"]:
        if not (STAGE / must).exists():
            fail(f"missing from the bundle: {must}")
    say("all required files present")

    # The real test: import the app with the bundled interpreter. Catches a
    # missing dependency now, on the build machine, instead of as a window that
    # opens and closes on a firm's desktop.
    env = dict(os.environ)
    env["PP_DATA_ROOT"] = str(BUILD / "_verify_data")
    out = subprocess.run(
        [str(STAGE / "python" / "python.exe"), "-c",
         "import sys; sys.path.insert(0, '.'); "
         "from app.main import app; "
         # Counted from the API description, not app.routes: newer FastAPI keeps
         # each included router as ONE entry there, so that number says little.
         "print('routes:', len(app.openapi()['paths']))"],
        capture_output=True, encoding="utf-8", errors="replace", cwd=str(STAGE / "backend"), env=env)
    if out.returncode != 0:
        fail("the bundled interpreter cannot import the app:\n"
             f"{out.stdout[-2000:]}\n{out.stderr[-2000:]}")
    say(f"app imports cleanly — {out.stdout.strip()}")
    shutil.rmtree(BUILD / "_verify_data", ignore_errors=True)

    size = sum(f.stat().st_size for f in STAGE.rglob("*") if f.is_file())
    say(f"bundle size: {size / 1_048_576:.0f} MB")


def clear_previous() -> None:
    """Remove the last build, and say plainly if it is still running.

    Windows locks a running executable. The tray app is a background process,
    so the previously built bundle very easily IS still running — and then
    python\\pythonw.exe cannot be overwritten.

    This used shutil.rmtree(..., ignore_errors=True), which swallowed exactly
    that and let the build carry on into a folder it could not write. The
    result was a PermissionError raised from deep inside zipfile, naming a path
    and nothing else. Obvious once known, invisible until then.
    """
    if not STAGE.exists():
        STAGE.mkdir(parents=True, exist_ok=True)
        say(str(STAGE))
        return
    for attempt in (1, 2):
        try:
            shutil.rmtree(STAGE)
            STAGE.mkdir(parents=True, exist_ok=True)
            say(str(STAGE))
            return
        except PermissionError as exc:
            if attempt == 1:
                # A just-stopped process can hold its handles a moment longer.
                say("the previous build is locked — waiting a few seconds")
                time.sleep(4)
                continue
            fail(
                "the previously built bundle is still running, so it cannot be "
                "replaced.\n\n"
                "  Stop it first: click the Paraplanner icon in the system tray, "
                "next to the clock,\n"
                "  and choose 'Stop Paraplanner'. If there is no tray icon, end "
                "'pythonw.exe' in Task Manager.\n\n"
                f"  Locked file: {exc.filename}")
        except OSError as exc:
            fail(f"could not clear the previous build: {exc}")


def write_channel_include():
    """Read backend\\channel.json, refuse a bad one, and write the Inno include.

    Done first, before the slow steps, because a channel file that is wrong
    would otherwise be found after ten minutes of building the wrong product.
    """
    import channel_iss
    from app import channel as _channel
    step("Which ParaIQ is this?")
    if not (REPO / "backend" / "channel.json").is_file():
        fail("backend\\channel.json is missing. Every build must say whether it is "
             "the live app or the demo app.")
    try:
        ch = _channel.load(REPO / "backend" / "channel.json")
    except _channel.ChannelError as exc:
        fail(str(exc))
    out = channel_iss.write(BUILD, REPO / "backend" / "channel.json")
    say(f"{ch.channel.upper()}: {ch.app_name}, port {ch.port}, data folder "
        f"ProgramData\\{ch.data_dir}, installer {ch.installer_prefix}-<version>.exe")
    say(f"wrote {out}")
    return ch


def write_license():
    """Put the copyright notice and the terms on the setup screen.

    Generated here, not typed into the .iss, so what the installer says, what the
    app's sign-in bar says and what Add/Remove Programs says are one text from
    backend\\app\\legal_text.py. Written with a byte-order mark and Windows line
    ends, which is what Inno's licence page reads cleanly.
    """
    step("Copyright notice and terms for the setup screen")
    backend = str(REPO / "backend")
    if backend not in sys.path:
        sys.path.insert(0, backend)
    from app import legal_text
    text = (legal_text.notice_text() + "\n\n" + "-" * 64 + "\n\n"
            + legal_text.terms_plain() )
    BUILD.mkdir(parents=True, exist_ok=True)
    lic = BUILD / "license.txt"
    lic.write_text(text.replace("\r\n", "\n").replace("\n", "\r\n"), encoding="utf-8-sig", newline="")
    inc = BUILD / "legal.iss"
    line = legal_text.copyright_line().replace('"', '""')
    inc.write_text(f'#define AppCopyright "{line}"\r\n', encoding="utf-8-sig", newline="")
    say(f"wrote {lic}")
    say(f"wrote {inc}  ({legal_text.copyright_line()})")
    return lic


def main() -> int:
    print("Paraplanner bundle build")
    arch = check_preconditions()
    check_no_backups()
    check_notice_sources()
    ch = write_channel_include()
    write_license()
    run_preflight()

    step("Clearing previous build")
    clear_previous()

    pydir = install_python(arch)
    install_pip(pydir)
    install_requirements(pydir)
    fix_pywin32(pydir)
    copy_app()
    verify()

    print(f"""
BUILD OK

  {STAGE}

Test it before compiling the installer:

  cd "{STAGE}"
  python\\pythonw.exe launcher.pyw

Paraplanner appears in the system tray. Check that the browser opens, that you
can sign in, and that preparing a Word document still works — that last one
exercises Office automation, which is the part this bundle changes most.

When that all passes, compile the installer with Inno Setup
(it produces {ch.installer_prefix}-<version>.exe in installer\\build):

  ISCC.exe "{HERE / 'paraplanner.iss'}"
""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
