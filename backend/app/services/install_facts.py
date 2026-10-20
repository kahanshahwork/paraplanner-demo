"""Where this running program came from, and whether it is the newest on this PC."""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

STALE_SLACK_S = 120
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
    m = _manifest_mtime(root or app_root())
    if m is None:
        return None
    return m > started + STALE_SLACK_S


def other_installs(root: Optional[Path] = None) -> list:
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
        out["installed_at"] = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(m))
    out["started_at"] = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(started))
    others = other_installs(root)
    if others:
        out["others"] = others
    return out
