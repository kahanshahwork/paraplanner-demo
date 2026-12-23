#!/usr/bin/env python3
"""sync_apps.py - keep the DEMO app and the LIVE app in step, on purpose.

The supplier keeps two full copies of ParaIQ on the PC:

    C:\\paraplanner-demo       the DEMO app. Every change lands here first and is tried
                              against the demo control plane.
    C:\\paraplanner-platform   the LIVE app. What clients are given. It changes only
                              when you carry a tested change across.

    python sync_apps.py status                 how the two differ (nothing is changed)
    python sync_apps.py diff backend\\app\\x.py   what changed in one file
    python sync_apps.py promote                show what would move, change nothing
    python sync_apps.py promote --apply        move it: tests, type LIVE, copy, re-test live
    python sync_apps.py seed --to C:\\paraplanner-demo    (once, from the live folder) make the demo copy

Run `status`, `diff` and `promote` from the DEMO folder. Changes travel one way,
demo -> live; running promote from the live folder is refused.

WHAT IS COMPARED: every source file. WHAT IS NEVER COMPARED OR COPIED
  backend\\channel.json   the one file that says "I am the demo" / "I am live". It
                         is the whole difference between the two apps.
  built or local things  frontend\\dist, node_modules, installer\\build, caches,
                         __pycache__, .env files, settings.json, databases, backups,
                         ParaIQ-targets.json.
The Worker side (models, prices, kits, the deployed worker.js build) is compared
with the same command when ParaIQ-targets.json exists; kit-service\\promote.py
is what copies those.

Text files are compared with line endings ignored, so a Windows checkout and a
zip extracted elsewhere do not show every file as changed.

Standard library only. Python 3.11.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "backend"))

from app import channel as _channel   # noqa: E402

CHANNEL_FILE = "backend/channel.json"

# Directories that are build output, local state or caches. Matched by NAME at any
# depth, except where a path is given.
SKIP_DIR_NAMES = {"__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "venv",
                  "node_modules", ".git", ".idea", ".vscode"}
SKIP_DIR_PATHS = {"frontend/dist", "installer/build", "installer/.cache", "backend/data"}
SKIP_DIR_PREFIXES = ("_backup", "_promote-backup")
SKIP_SUFFIXES = {".pyc", ".pyo", ".bak", ".orig", ".rej", ".log", ".db", ".sqlite",
                 ".sqlite3", ".tmp"}
SKIP_NAMES = {"settings.json", "control.db", "control.db-shm", "control.db-wal",
              "ParaIQ-targets.json", ".DS_Store", "Thumbs.db", "result.json", "reports.json", "preflight-log.txt"}

TEXT_SUFFIXES = {".py", ".pyw", ".js", ".jsx", ".mjs", ".json", ".md", ".html", ".css",
                 ".iss", ".sql", ".ps1", ".txt", ".toml", ".yml", ".yaml", ".xml",
                 ".svg", ".cfg", ".ini", ".env.example"}

# Extra things a SEED copies so the demo can build straight away. Not part of
# the comparison: they are build output, not source.
SEED_EXTRA_DIRS = ("frontend/dist", "installer/.cache")


class SyncError(Exception):
    """Something the person can fix, said in words they can act on."""


# --------------------------------------------------------------------------- #
# Looking at one app folder
# --------------------------------------------------------------------------- #

def _skip_dir(rel: str, name: str) -> bool:
    return (name in SKIP_DIR_NAMES or rel in SKIP_DIR_PATHS
            or name.startswith(SKIP_DIR_PREFIXES))


def _skip_file(name: str) -> bool:
    low = name.lower()
    if name in SKIP_NAMES or name.startswith(".env") and name != ".env.example":
        return True
    return Path(name).suffix.lower() in SKIP_SUFFIXES or low.endswith(".log")


def list_files(root: Path, include_extra: bool = False) -> list[str]:
    """Relative POSIX paths of every comparable file under root."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        keep = []
        for d in dirnames:
            rel = f"{rel_dir}/{d}" if rel_dir else d
            if _skip_dir(rel, d) and not (include_extra and rel in SEED_EXTRA_DIRS):
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in filenames:
            rel = f"{rel_dir}/{f}" if rel_dir else f
            if _skip_file(f) and not (include_extra and any(
                    rel.startswith(e + "/") for e in SEED_EXTRA_DIRS)):
                continue
            out.append(rel)
    return sorted(out)


def digest(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def snapshot(root: Path) -> dict[str, str]:
    return {rel: digest(root / rel) for rel in list_files(root) if rel != CHANNEL_FILE}


def read_version(root: Path) -> str:
    try:
        text = (root / "backend" / "app" / "version.py").read_text(encoding="utf-8-sig")
        m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.M)
        return m.group(1) if m else "?"
    except OSError:
        return "?"


def channel_of(root: Path) -> "_channel.Channel":
    f = root / "backend" / "channel.json"
    if not f.is_file():
        raise SyncError(
            f"{root} has no backend\\channel.json. That file says whether a folder is the "
            f"live app or the demo app; apply the update that adds it first.")
    try:
        return _channel.load(f)
    except _channel.ChannelError as exc:
        raise SyncError(str(exc)) from exc


# --------------------------------------------------------------------------- #
# Which folder is which
# --------------------------------------------------------------------------- #

def _default_sibling(here: Path, name: str) -> Path:
    return here.parent / name


def resolve_pair(here: Path, live_arg: Optional[str], demo_arg: Optional[str]) -> tuple[Path, Path]:
    """(demo, live) folders, checked for being the right way round."""
    here_ch = channel_of(here)
    if here_ch.is_live:
        live = here
        demo = Path(demo_arg or os.environ.get("PARAIQ_DEMO_REPO")
                    or _default_sibling(here, "paraplanner-demo")).expanduser()
    else:
        demo = here
        live = Path(live_arg or os.environ.get("PARAIQ_LIVE_REPO")
                    or _default_sibling(here, "paraplanner-platform")).expanduser()
    for label, p in (("demo", demo), ("live", live)):
        if not (p / "backend" / "app").is_dir():
            raise SyncError(f"The {label} folder {p} does not look like a ParaIQ folder "
                            f"(no backend\\app). Give its place with --{label} / --live.")
    demo, live = demo.resolve(), live.resolve()
    if demo == live:
        raise SyncError("The demo and live folders are the same folder.")
    dch, lch = channel_of(demo), channel_of(live)
    if dch.is_live:
        raise SyncError(f"{demo} says it is the LIVE app (backend\\channel.json), so it cannot "
                        f"be the demo folder. Are the two folders the wrong way round?")
    if not lch.is_live:
        raise SyncError(f"{live} says it is the {lch.channel.upper()} app, not live. "
                        f"Are the two folders the wrong way round?")
    shared = [f for f in _channel.ISOLATION_FIELDS if getattr(dch, f) == getattr(lch, f)]
    if shared:
        raise SyncError("The demo and live apps share " + ", ".join(shared) +
                        ". They could not be installed side by side. Fix backend\\channel.json "
                        "in the demo folder.")
    return demo, live


# --------------------------------------------------------------------------- #
# Comparing
# --------------------------------------------------------------------------- #

class Diff:
    def __init__(self, demo: dict, live: dict):
        self.same = sorted(k for k in demo if k in live and demo[k] == live[k])
        self.changed = sorted(k for k in demo if k in live and demo[k] != live[k])
        self.added = sorted(k for k in demo if k not in live)
        self.only_live = sorted(k for k in live if k not in demo)

    @property
    def identical(self) -> bool:
        return not (self.changed or self.added or self.only_live)

    @property
    def to_copy(self) -> list[str]:
        return sorted(self.changed + self.added)


def compare(demo: Path, live: Path) -> Diff:
    return Diff(snapshot(demo), snapshot(live))


def _show(out: Callable[[str], None], title: str, names: list[str], limit: int = 40) -> None:
    out(f"  {title} ({len(names)})")
    for n in names[:limit]:
        out(f"      {n.replace('/', chr(92))}")
    if len(names) > limit:
        out(f"      ... and {len(names) - limit} more")


# --------------------------------------------------------------------------- #
# The Worker side, through promote.py
# --------------------------------------------------------------------------- #

def real_worker_check() -> dict:
    """Compare the demo and live Workers using kit-service/promote.py."""
    sys.path.insert(0, str(HERE / "kit-service"))
    import targets
    import promote
    import publish_kits
    try:
        ts = targets.load_targets()
    except targets.TargetError as exc:
        return {"skipped": str(exc).split("\n")[0]}
    if "demo" not in ts or "live" not in ts:
        return {"skipped": "ParaIQ-targets.json needs both a 'demo' and a 'live' entry"}
    try:
        result = promote.compare(promote.read_state(ts["demo"]), promote.read_state(ts["live"]),
                                 publish_kits.local_digests())
    except targets.TargetError as exc:
        return {"skipped": f"could not check: {exc}"}
    return {"result": {k: {"same": v["same"], "note": v.get("note", "")} for k, v in result.items()}}


def print_workers(out: Callable[[str], None], check: Callable[[], dict]) -> bool:
    """Print the Worker comparison. True when nothing differs (or nothing was checked)."""
    try:
        res = check()
    except Exception as exc:                          # noqa: BLE001
        res = {"skipped": f"could not check: {exc}"}
    out("")
    out("Workers (demo -> live)")
    if "skipped" in res:
        out(f"  not checked: {res['skipped']}")
        return True
    diffs = [k for k, v in res["result"].items() if not v["same"]]
    for k, v in res["result"].items():
        out(f"  {'same     ' if v['same'] else 'DIFFERENT'}  {k}")
    if diffs:
        out("  See them in detail, and copy settings and kits:  "
            "python kit-service\\promote.py --from demo --to live")
    return not diffs


# --------------------------------------------------------------------------- #
# status / diff
# --------------------------------------------------------------------------- #

def cmd_status(args, out=print, worker_check: Callable[[], dict] = real_worker_check) -> int:
    demo, live = resolve_pair(HERE, args.live, args.demo)
    dch, lch = channel_of(demo), channel_of(live)
    d = compare(demo, live)
    dv, lv = read_version(demo), read_version(live)

    out("")
    out(f"DEMO  {demo}   version {dv}   ({dch.app_name}, port {dch.port})")
    out(f"LIVE  {live}   version {lv}   ({lch.app_name}, port {lch.port})")
    out("  isolation: OK - separate data folder, port, install folder, AppId, sign-in cookie")
    out("")
    out("App code")
    out(f"  same       {len(d.same)} files")
    if d.changed:
        _show(out, "CHANGED in demo (would update live)", d.changed)
    if d.added:
        _show(out, "ADDED in demo (would be new in live)", d.added)
    if d.only_live:
        _show(out, "ONLY IN LIVE (kept unless promote --prune)", d.only_live)

    if d.to_copy and dv == lv:
        out("")
        out(f"  note: both are version {dv} but the code differs. Raise the version "
            f"(backend\\app\\version.py and installer\\paraplanner.iss) before a live build, "
            f"or two different builds will carry one number.")

    workers_ok, checked = True, not getattr(args, "no_workers", False)
    if checked:
        workers_ok = print_workers(out, worker_check)

    out("")
    if d.identical and not checked:
        out("RESULT  app code in sync (Workers not checked).")
    elif d.identical and workers_ok:
        out("RESULT  in sync: the live app and the live Worker match the demo.")
    elif d.identical:
        out("RESULT  app code in sync; the Workers differ (above).")
    else:
        out(f"RESULT  demo is ahead of live by {len(d.to_copy)} file(s)"
            + (f" and live has {len(d.only_live)} the demo lacks" if d.only_live else "") + ".")
    return 0


def cmd_diff(args, out=print) -> int:
    demo, live = resolve_pair(HERE, args.live, args.demo)
    rel = args.file.replace("\\", "/").lstrip("/")
    a, b = live / rel, demo / rel
    if not a.is_file() and not b.is_file():
        raise SyncError(f"{args.file} exists in neither folder.")

    def lines(p: Path) -> list[str]:
        if not p.is_file():
            return []
        try:
            return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n").split("\n")
        except UnicodeDecodeError:
            return ["(binary file)"]

    shown = list(difflib.unified_diff(lines(a), lines(b), "live/" + rel, "demo/" + rel, lineterm=""))
    if not shown:
        out(f"{rel} is identical in both.")
        return 0
    for line in shown[:400]:
        out(line)
    if len(shown) > 400:
        out(f"... {len(shown) - 400} more lines")
    return 0


# --------------------------------------------------------------------------- #
# promote
# --------------------------------------------------------------------------- #

def run_preflight(root: Path) -> int:
    script = root / "preflight.py"
    if not script.is_file():
        return 0
    return subprocess.run([sys.executable, str(script)], cwd=str(root)).returncode


def cmd_promote(args, out=print, ask: Callable[[str], str] = input,
                preflight: Callable[[Path], int] = run_preflight) -> int:
    if channel_of(HERE).is_live:
        raise SyncError("Changes travel demo -> live only. Run promote from the DEMO folder "
                        "(for example C:\\paraplanner-demo).")
    demo, live = resolve_pair(HERE, args.live, args.demo)
    d = compare(demo, live)
    dv, lv = read_version(demo), read_version(live)

    out(f"\nPromote  DEMO {demo}  (version {dv})\n      to  LIVE {live}  (version {lv})\n")
    if d.changed:
        _show(out, "will UPDATE", d.changed)
    if d.added:
        _show(out, "will ADD", d.added)
    if d.only_live:
        _show(out, "only in live, " + ("WILL BE REMOVED (--prune)" if args.prune else "left alone"), d.only_live)
    if not d.to_copy and not (args.prune and d.only_live):
        out("Nothing to move: the live app already matches the demo.")
        return 0

    if not args.apply:
        out("\nDry run - nothing was changed. To move this, run again with --apply.\n"
            "(That runs the demo's tests first, asks you to type LIVE, backs up what it\n"
            " overwrites, copies, then runs the tests on the live folder.)")
        return 0

    if args.skip_tests:
        out("\nSkipping the demo's tests (--skip-tests).")
    else:
        out("\nRunning the demo's tests first: what moves to live must be what passed.")
        if preflight(demo) != 0:
            out("\nSTOPPED: the demo's tests fail, so nothing was moved. Fix them in the demo\n"
                "folder (or, knowing the risk, add --skip-tests).")
            return 3

    if not args.yes:
        answer = ask(f"\nThis changes the LIVE app folder, which clients are built from.\n"
                     f"Type LIVE to continue, anything else to stop: ")
        if answer.strip() != "LIVE":
            out("Stopped. Nothing was changed.")
            return 1

    # Back up everything that is about to be overwritten or removed.
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = live / f"_promote-backup-{stamp}"
    touched = d.changed + (d.only_live if args.prune else [])
    for rel in touched:
        src = live / rel
        if src.is_file():
            dst = backup / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    channel_before = (live / CHANNEL_FILE).read_bytes()

    for rel in d.to_copy:
        dst = live / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(demo / rel, dst)
    if args.prune:
        for rel in d.only_live:
            try:
                (live / rel).unlink()
            except OSError as exc:
                out(f"  could not remove {rel}: {exc}")

    # The one file that must never move. Checked, not trusted.
    if (live / CHANNEL_FILE).read_bytes() != channel_before:
        (live / CHANNEL_FILE).write_bytes(channel_before)
        out("WARNING: live's channel.json was touched and has been put back.")

    after = compare(demo, live)
    left = after.to_copy + (after.only_live if args.prune else [])
    summary = f"\nCopied {len(d.to_copy)} file(s)"
    if args.prune:
        summary += f", removed {len(d.only_live)}"
    if touched:
        summary += f". Backup of what was replaced: {backup}"
    out(summary + ".")
    if left:
        out(f"WARNING: {len(left)} file(s) still differ after copying:")
        for rel in left[:20]:
            out(f"      {rel}")
        return 4

    if args.skip_tests:
        out("Live's tests were skipped (--skip-tests).")
    else:
        out("\nRunning the tests on the LIVE folder...")
        if preflight(live) != 0:
            out(f"\nThe live folder's tests FAIL after the copy. The previous files are in\n"
                f"{backup}\nCopy them back to undo, then tell me what the tests said.")
            return 5

    out("\nDone: live now matches the demo.")
    out("Next, in the LIVE folder:")
    steps = []
    if any(r.startswith("frontend/src/") or r in ("frontend/package.json", "frontend/index.html")
           for r in d.to_copy):
        steps.append("cd frontend ; npm install ; npm run build ; cd ..   (the screens changed)")
    steps.append("cd installer ; python build.py   (then compile the installer with Inno Setup)")
    for s in steps:
        out(f"    {s}")
    if any(r.startswith("kit-service/worker.js") for r in d.to_copy):
        out("  worker.js changed: paste it into the LIVE Cloudflare Worker too "
            "(python sync_apps.py status will show when they match).")
    return 0


# --------------------------------------------------------------------------- #
# seed
# --------------------------------------------------------------------------- #

def cmd_seed(args, out=print) -> int:
    if not channel_of(HERE).is_live:
        raise SyncError("Seed makes the demo app FROM the live app. Run it from the live "
                        "folder (C:\\paraplanner-platform).")
    dest = Path(args.to or _default_sibling(HERE, "paraplanner-demo")).expanduser()
    if dest.exists() and any(dest.iterdir()):
        raise SyncError(f"{dest} already exists and is not empty. Seed only creates a new "
                        f"folder; move or rename the old one first.")
    # Both sides resolved: Windows spells one folder two ways (RUNNER~1 and its long name).
    if dest.resolve() == HERE.resolve() or HERE.resolve() in dest.resolve().parents:
        raise SyncError("The demo folder cannot be inside the live folder.")

    demo_channel = _channel.validate(dict(_channel.DEMO_DEFAULTS))
    dest.mkdir(parents=True, exist_ok=True)
    count = 0
    for rel in list_files(HERE, include_extra=True):
        if rel == CHANNEL_FILE:
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HERE / rel, target)
        count += 1
    import json
    (dest / "backend").mkdir(parents=True, exist_ok=True)
    (dest / CHANNEL_FILE).write_text(json.dumps(demo_channel.as_dict(), indent=2) + "\n", encoding="utf-8")

    out(f"\nCreated the demo app at {dest}  ({count} files + its own channel.json)")
    out(f"  {demo_channel.app_name}: port {demo_channel.port}, data in ProgramData\\{demo_channel.data_dir}, "
        f"installer {demo_channel.installer_prefix}-<version>.exe")
    out("  frontend\\node_modules was not copied; run  npm install  in the demo's frontend folder "
        "before the first time you change screens.")
    out("\nCheck it:  cd " + str(dest) + " ; python sync_apps.py status")
    return 0


# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Keep the demo app and the live app in step.")
    ap.add_argument("--live", help="the LIVE app folder (default: ..\\paraplanner-platform)")
    ap.add_argument("--demo", help="the DEMO app folder (default: ..\\paraplanner-demo)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("status", help="show how the two differ")
    p.add_argument("--no-workers", action="store_true", help="skip the Worker comparison (no network)")
    p = sub.add_parser("diff", help="show one file's changes")
    p.add_argument("file")
    p = sub.add_parser("promote", help="move the demo's changes to live")
    p.add_argument("--apply", action="store_true", help="actually move; without it only show")
    p.add_argument("--prune", action="store_true", help="also remove files that exist only in live")
    p.add_argument("--skip-tests", action="store_true", help="do not run preflight before/after")
    p.add_argument("--yes", action="store_true", help="do not ask for the typed LIVE")
    p = sub.add_parser("seed", help="create the demo app from the live app (once)")
    p.add_argument("--to", help="where to create it (default: ..\\paraplanner-demo)")

    args = ap.parse_args(argv)
    try:
        return {"status": cmd_status, "diff": cmd_diff, "promote": cmd_promote,
                "seed": cmd_seed}[args.cmd](args)
    except SyncError as exc:
        print(f"\n{exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
