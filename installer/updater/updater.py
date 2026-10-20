"""
ParaIQ updater - the entry point the scheduled task runs.

    pythonw.exe updater.py            check once, act on a signed order, exit
    pythonw.exe updater.py --now      the same, without the start-up delay
    pythonw.exe updater.py --status   print what it last did
    python      updater.py --selftest check its own files and the public key
    python      updater.py --install-task   (the installer) create the scheduled task
    python      updater.py --remove-task    delete it

Runs as SYSTEM, from the program folder's updater\\ subfolder. See updater_core.py.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import releasefmt as rf          # noqa: E402
import updater_core as core      # noqa: E402
import winops                    # noqa: E402

APP_DIR = HERE.parent


def read_channel() -> dict:
    return json.loads((APP_DIR / "backend" / "channel.json").read_text(encoding="utf-8"))


def locate() -> dict:
    ch = read_channel()
    programdata = Path(os.getenv("PROGRAMDATA") or r"C:\ProgramData")
    data_root = Path(os.getenv("PP_DATA_ROOT") or (programdata / ch["data_dir"] / "data"))
    work = Path(os.getenv("PP_UPDATER_DIR") or (programdata / (ch["data_dir"] + "-Updater")))
    return {"channel": ch["channel"], "port": int(ch["port"]), "data_root": data_root, "work": work,
            "app_name": ch.get("app_name", "ParaIQ")}


def load_public_key() -> bytes:
    return rf.read_public((HERE / "pubkey.txt").read_text(encoding="utf-8"))


def selftest() -> int:
    try:
        pub = load_public_key()
        loc = locate()
        assert len(pub) == 32
        print(f"ok: public key {pub.hex()[:16]}..., channel {loc['channel']}, port {loc['port']}")
        return 0
    except Exception as exc:                                   # noqa: BLE001
        print(f"FAILED: {exc}")
        return 1


def task_name(loc: dict) -> str:
    return f"{loc['app_name']} Updater"


NEEDS_ADMIN_TEXT = (
    "ParaIQ update service: this needs administrator rights.\n"
    "\n"
    "Close this window, open PowerShell with 'Run as administrator' (right-click\n"
    "PowerShell, choose Run as administrator) and run the same command again.\n"
    "Nothing was changed.\n"
    "\n"
    "You do not need to do this for updates to happen: the service runs by itself\n"
    "(at start-up and every 4 hours) with the rights it needs. '--status' can be\n"
    "run from an ordinary window."
)


def say(text: str) -> None:
    """Print where somebody can see it. Under pythonw there is no console (stdout is
    None), so a message box instead - a double-clicked script should not just vanish."""
    if sys.stdout is not None:
        print(text)
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "ParaIQ update service", 0x10)
    except Exception:                                          # noqa: BLE001
        pass


def show_status(loc: dict) -> int:
    """Read-only. Opens no log and creates and locks nothing, so anybody may run it
    (the work folder lets ordinary users read, not write)."""
    p = loc["work"] / "status.json"
    try:
        say(p.read_text(encoding="utf-8") if p.is_file() else "{}")
        return 0
    except PermissionError:
        say("ParaIQ update service: the status file could not be read from this window.\n"
            "Open PowerShell with 'Run as administrator' and run the same command again.")
        return 5
    except Exception as exc:                                   # noqa: BLE001
        say(f"ParaIQ update service: the status file could not be read ({exc.__class__.__name__}).")
        return 1


def main(argv) -> int:
    if "--selftest" in argv:
        return selftest()
    if "--status" in argv:
        return show_status(locate())
    # EVERYTHING BELOW WRITES (the folder, its lock, the log, the scheduled task).
    # Ask first and say so plainly: the work folder is locked so that only SYSTEM and
    # administrators can write to it, and an ordinary window used to die here with a
    # PermissionError traceback. Exit 5 is Windows' own "access denied".
    if not winops.is_admin():
        say(NEEDS_ADMIN_TEXT)
        return 5
    if "--install-task" in argv:          # run by the installer, as an administrator
        ok, msg = winops.register_task(APP_DIR, task_name(locate()))
        print(("scheduled task ready: " if ok else "scheduled task NOT created: ") + msg)
        return 0 if ok else 1
    if "--remove-task" in argv:
        ok, msg = winops.delete_task(task_name(locate()))
        print(msg)
        return 0 if ok else 1
    loc = locate()
    loc["work"].mkdir(parents=True, exist_ok=True)
    winops.harden_dir(loc["work"])
    handler = logging.handlers.RotatingFileHandler(loc["work"] / "updater.log", maxBytes=200_000, backupCount=2,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    lg = logging.getLogger("paraiq.updater")
    lg.setLevel(logging.INFO)
    lg.addHandler(handler)

    settings_file = loc["data_root"] / "settings.json"
    try:
        settings = json.loads(settings_file.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        lg.info("no settings yet (not activated); nothing to do")
        return 0
    url, key, iid = settings.get("PP_CONTROL_URL", ""), settings.get("PP_KIT_API_KEY", ""), settings.get("PP_INSTALL_ID", "")
    if not (url and key and iid):
        lg.info("this install is not connected to the control plane; nothing to do")
        return 0

    if "--now" not in argv:
        time.sleep(random.uniform(0, 240))        # spread a fleet's check-ins out

    ops = winops.RealOps(loc["port"])
    up = core.Updater(app_dir=APP_DIR, work_dir=loc["work"], data_root=loc["data_root"],
                      public_key=load_public_key(), channel=loc["channel"], install_id=iid,
                      port=loc["port"], http=winops.make_http(url, key), ops=ops, log=lg.info)
    try:
        result = up.run_once()
        lg.info("result: %s", json.dumps(result)[:300])
    except Exception as exc:                                   # noqa: BLE001
        lg.exception("updater crashed: %s", exc)
        up.status("crashed", f"{exc.__class__.__name__}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
