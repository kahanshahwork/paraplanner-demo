"""Why might an app be running but on an OLDER build? The facts that answer it.

WHEN A FIRM SAYS "I STILL SEE THE OLD SCREENS" the cause is almost always one of
a short list, and each one leaves a different trace:

  stale_process   the files on disk are newer than the process serving them. The
                  update was copied in but the OLD program is still running (it
                  was never restarted, or a restart was refused). Fix: restart,
                  or let the updater do it.
  other_installs  another ParaIQ folder exists on the PC (a demo, an old copy, a
                  per-user install). The shortcut may be starting THAT one.
  exe / app_dir   which interpreter and folder this process really came from.
  updater         the update service's last word: did it run, when, what it did.
  ui_seen         (already reported) which screen builds browsers actually loaded;
                  a browser holding an old page shows up here against ui_build.
  processes       (diagnostic mode only) every ParaIQ python process on the PC,
                  with its start time and path.

NOTHING HERE IS CLIENT DATA. Paths are program folders, never the data folder's
contents. The data folder is reported only as "under ProgramData: yes/no".

Every function swallows its own errors: a fact we could not read is None, never an
exception in somebody's sign-in.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

STALE_SLACK_S = 120          # files written a moment before the process started are not "newer"
_PROC_RE = re.compile(r"paraplanner|paraiq", re.I)


def app_root() -> Path:
    from app.core.settings import BASE_DIR
    return BASE_DIR.parent


def _manifest_mtime(root: Path) -> Optional[float]:
    try:
        return (root / "install_manifest.json").stat().st_mtime
    except OSError:
        return None


def stale_process(started: float, root: Optional[Path] = None) -> Optional[bool]:
    """True when the install on disk is newer than the process serving it."""
    m = _manifest_mtime(root or app_root())
    if m is None:
        return None
    return m > started + STALE_SLACK_S


def updater_dir() -> Optional[Path]:
    try:
        from app import channel
        base = os.getenv("PROGRAMDATA")
        if not base:
            return None
        return Path(base) / (channel.current().data_dir + "-Updater")
    except Exception:                                          # noqa: BLE001
        return None


def updater_status(directory: Optional[Path] = None) -> dict:
    """What the update service last wrote. {} when it has never run."""
    d = directory if directory is not None else updater_dir()
    if d is None:
        return {}
    try:
        doc = json.loads((Path(d) / "status.json").read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        return {}
    keep = ("state", "installed_version", "installed_build_seq", "last_outcome", "last_outcome_at",
            "last_check_at", "updater_version", "at")
    out = {k: doc[k] for k in keep if k in doc and isinstance(doc[k], (str, int, float))}
    out["detail"] = str(doc.get("detail", ""))[:120]
    return out


def other_installs(root: Optional[Path] = None) -> list:
    """Other folders on this PC that look like a ParaIQ install (names only)."""
    root = Path(root or app_root())
    found = []
    try:
        for sib in sorted(root.parent.iterdir()):
            if sib == root or not sib.is_dir() or not _PROC_RE.search(sib.name):
                continue
            if (sib / "install_manifest.json").is_file() or (sib / "backend" / "channel.json").is_file():
                found.append(sib.name[:40])
    except Exception:                                          # noqa: BLE001
        pass
    return found[:5]


def install_block(started: float) -> dict:
    """Small, stable description of where this process came from."""
    root = app_root()
    out = {"exe": str(sys.executable)[:160], "app_dir": str(root)[:160], "pid": os.getpid()}
    try:
        from app import channel
        ch = channel.current()
        out["channel"], out["port"] = ch.channel, ch.port
    except Exception:                                          # noqa: BLE001
        pass
    s = stale_process(started, root)
    if s is not None:
        out["stale"] = s
    m = _manifest_mtime(root)
    if m is not None:
        # To the minute: stable between reports, so it never makes a snapshot "new".
        out["installed_at"] = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(m))
    out["started_at"] = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(started))
    others = other_installs(root)
    if others:
        out["others"] = others
    return out


# --------------------------------------------------------------------------- #
# Diagnostic mode only: every ParaIQ process on this PC
# --------------------------------------------------------------------------- #

_PS_PROCS = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' } | "
             "Select-Object ProcessId,ExecutablePath,CreationDate | ConvertTo-Json -Compress")


def parse_processes(text: str) -> list:
    """The PowerShell JSON, reduced to ParaIQ processes. Pure, so it is tested."""
    try:
        data = json.loads(text) if text and text.strip() else []
    except Exception:                                          # noqa: BLE001
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for p in data if isinstance(data, list) else []:
        if not isinstance(p, dict):
            continue
        exe = str(p.get("ExecutablePath") or "")
        if not _PROC_RE.search(exe):
            continue
        started = str(p.get("CreationDate") or "")
        m = re.search(r"Date\((\d+)\)", started)                  # /Date(1700000000000)/
        if m:
            started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(m.group(1)) / 1000))
        out.append({"pid": p.get("ProcessId"), "exe": exe[:160], "started": started[:25]})
    return out[:8]


_proc_cache = {"at": 0.0, "data": []}


def diag_processes(run_hidden=None) -> list:
    if os.name != "nt":
        return []
    now = time.time()
    if now - _proc_cache["at"] < 600:
        return list(_proc_cache["data"])
    try:
        if run_hidden is None:
            from app.services.fleet import _run_hidden as run_hidden      # type: ignore
        text = run_hidden(["powershell", "-NoProfile", "-Command", _PS_PROCS], 20)
        _proc_cache.update(at=now, data=parse_processes(text))
    except Exception:                                          # noqa: BLE001
        pass
    return list(_proc_cache["data"])
