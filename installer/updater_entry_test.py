#!/usr/bin/env python3
"""The update service's command line, run by somebody who is NOT an administrator.

    python updater_entry_test.py

WHAT WENT WRONG (0.7.15, found on a real laptop). Somebody opened an ordinary
PowerShell window and ran the update service by hand. Its work folder is locked
so that only SYSTEM and administrators can write to it - on purpose, so an
ordinary user cannot plant something there for a program running as SYSTEM to
trust - and so the service could not open its own log and died with a
PermissionError traceback. Even `--status`, which only reads, opened the log
first. The scheduled task (which runs as SYSTEM) was never affected; only a
person at a keyboard saw it.

WHAT IS GUARDED NOW
  * a command that would WRITE (a check, an install, a removal) first asks
    whether it is allowed to, and if not says so in plain words and changes
    NOTHING (it does not even create the folder - an ordinary user creating that
    folder would leave one nobody had locked down);
  * `--status` and `--selftest` only read, so they work for anybody and never
    touch the log;
  * if Windows cannot say whether we are an administrator, we carry on as before
    rather than refuse a service that would have worked.

NOT PROVEN HERE: the real Windows answer to "am I an administrator". That needs a
real PC: run `updater.py --now` from an ordinary window and from an elevated one.
"""
import importlib.util
import io
import contextlib
import json
import os
import pathlib
import shutil
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


# A private copy of the updater beside a fake app folder, so the real one is never
# touched and APP_DIR (the folder above updater\) has the channel.json it expects.
TMP = pathlib.Path(tempfile.mkdtemp(prefix="ppupd-entry-"))
APP = TMP / "app"
shutil.copytree(HERE / "updater", APP / "updater", ignore=shutil.ignore_patterns("__pycache__"))
(APP / "backend").mkdir()
(APP / "backend" / "channel.json").write_text(json.dumps(
    {"channel": "demo", "port": 8001, "data_dir": "ParaIQ-Demo", "app_name": "ParaIQ Demo"}), encoding="utf-8")
DATA = TMP / "data"
WORK = TMP / "work"
os.environ["PP_DATA_ROOT"] = str(DATA)
os.environ["PP_UPDATER_DIR"] = str(WORK)
os.environ["PROGRAMDATA"] = str(TMP / "pd")

spec = importlib.util.spec_from_file_location("updater_under_test", APP / "updater" / "updater.py")
upd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upd)
winops = upd.winops


def run(argv, admin):
    """Run main(argv) as an administrator or not. Returns (exit code, text shown, exception)."""
    winops.is_admin = lambda: admin
    out = io.StringIO()
    code = exc = None
    with contextlib.redirect_stdout(out):
        try:
            code = upd.main(argv)
        except BaseException as e:                              # noqa: BLE001
            exc = e
    return code, out.getvalue(), exc


def reset():
    for d in (WORK, DATA, TMP / "pd"):
        shutil.rmtree(d, ignore_errors=True)


calls = []
winops.register_task = lambda *a, **k: (calls.append(("register", a)) or (True, "ok"))
winops.delete_task = lambda *a, **k: (calls.append(("delete", a)) or (True, "ok"))
real_harden = winops.harden_dir
winops.harden_dir = lambda p: calls.append(("harden", str(p)))

print("\n-- somebody who is not an administrator runs a command that writes -----------")
for argv in ([], ["--now"], ["--install-task"], ["--remove-task"]):
    reset(); calls.clear()
    code, text, exc = run(argv, admin=False)
    label = " ".join(argv) or "(no option)"
    check(f"{label}: no crash", exc is None, repr(exc))
    check(f"{label}: it says plainly that administrator rights are needed",
          "administrator" in text.lower() and "run as administrator" in text.lower(), text[:200])
    check(f"{label}: it says nothing was changed", "nothing was changed" in text.lower())
    check(f"{label}: it exits with 'access denied' (5), not 0, so a script notices", code == 5, str(code))
    check(f"{label}: it created no folder and no log", not WORK.exists())
    check(f"{label}: it did not try to lock a folder or touch the scheduled task", calls == [], str(calls))
    check(f"{label}: no traceback in what it printed", "Traceback" not in text)

reset(); calls.clear()
_, text, _ = run(["--now"], admin=False)
check("the message tells them the automatic check does not need this",
      "every 4 hours" in text or "by itself" in text.lower())

print("\n-- --status and --selftest only read, so anybody may run them ----------------")
reset()
WORK.mkdir(parents=True)
(WORK / "status.json").write_text(json.dumps({"state": "up to date", "installed_version": "0.7.17"}), encoding="utf-8")
# the log exists and is unwritable for this user, as it is on a real PC: make opening it an error
(WORK / "updater.log").write_text("x", encoding="utf-8")
real_open = pathlib.Path.open
real_rt = pathlib.Path.read_text


def deny_log(self, *a, **k):
    if self.name == "updater.log":
        raise PermissionError(13, "Permission denied", str(self))
    return real_open(self, *a, **k)


pathlib.Path.open = deny_log
import logging.handlers as _lh
real_rfh = _lh.RotatingFileHandler


def rfh_denied(filename, *a, **k):
    if os.path.basename(str(filename)) == "updater.log":
        raise PermissionError(13, "Permission denied", str(filename))
    return real_rfh(filename, *a, **k)


_lh.RotatingFileHandler = rfh_denied
try:
    calls.clear()
    code, text, exc = run(["--status"], admin=False)
    check("--status as an ordinary user: no crash even though the log cannot be opened", exc is None, repr(exc))
    check("--status shows what the service last did", '"up to date"' in text and "0.7.17" in text, text)
    check("--status exits 0", code == 0, str(code))
    check("--status never tried to lock or create anything", calls == [])

    code, text, exc = run(["--status"], admin=True)
    check("--status as an administrator behaves the same (no log opened)", exc is None and code == 0 and "0.7.17" in text)
finally:
    _lh.RotatingFileHandler = real_rfh
    pathlib.Path.open = real_open

reset()
code, text, exc = run(["--status"], admin=False)
check("--status before the service has ever run: prints an empty status and does not create the folder",
      exc is None and code == 0 and text.strip() == "{}" and not WORK.exists(), text)

reset(); WORK.mkdir(parents=True); (WORK / "status.json").write_text("{}", encoding="utf-8")


def deny_status(self, *a, **k):
    if self.name == "status.json":
        raise PermissionError(13, "Permission denied", str(self))
    return real_rt(self, *a, **k)


pathlib.Path.read_text = deny_status
try:
    code, text, exc = run(["--status"], admin=False)
finally:
    pathlib.Path.read_text = real_rt
check("--status that cannot read the file says so in words, no traceback",
      exc is None and code != 0 and "Traceback" not in text and "administrator" in text.lower(), text)

code, text, exc = run(["--selftest"], admin=False)
check("--selftest needs no administrator (it only checks its own files)", exc is None and "administrator" not in text.lower(), text)

print("\n-- an administrator (and the SYSTEM task, which counts as one) is unaffected --")
reset(); calls.clear()
code, text, exc = run(["--now"], admin=True)
check("a check with no settings yet still ends quietly with 0 (nothing to do)", exc is None and code == 0, f"{code} {exc!r}")
check("it created its work folder and wrote its log", (WORK / "updater.log").is_file())
check("it locked the folder", ("harden", str(WORK)) in calls)
check("it printed no complaint about rights", "administrator" not in text.lower())

reset(); calls.clear()
code, text, exc = run(["--install-task"], admin=True)
check("--install-task as an administrator still creates the task", exc is None and code == 0 and calls and calls[0][0] == "register", str(calls))

print("\n-- how 'am I an administrator?' is decided ------------------------------------")
winops2 = importlib.util.spec_from_file_location("winops_fresh", APP / "updater" / "winops.py")
w = importlib.util.module_from_spec(winops2)
winops2.loader.exec_module(w)
check("it answers yes or no", isinstance(w.is_admin(), bool))
# Pretend to be Windows with a fake Windows API, so this behaves the same on Linux and on a real
# Windows PC (where the real answer would otherwise be returned: False in a normal window).
import ctypes


class _Shell32:
    def __init__(self, answer):
        self.answer = answer

    def IsUserAnAdmin(self):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class _FakeWindll:
    def __init__(self, answer):
        self.shell32 = _Shell32(answer)


_had = hasattr(ctypes, "windll")
_old = getattr(ctypes, "windll", None)
w.IS_WINDOWS = True
try:
    ctypes.windll = _FakeWindll(OSError("Windows could not be asked"))
    check("if Windows cannot be asked, it assumes yes and lets the service try (never refuses a working service)",
          w.is_admin() is True)
    ctypes.windll = _FakeWindll(0)
    check("if Windows says 'not an administrator' (0), the answer is no", w.is_admin() is False)
    ctypes.windll = _FakeWindll(1)
    check("if Windows says 'administrator' (1), the answer is yes", w.is_admin() is True)
finally:
    if _had:
        ctypes.windll = _old
    else:
        del ctypes.windll

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
