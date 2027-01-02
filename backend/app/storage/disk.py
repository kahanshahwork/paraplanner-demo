"""
Disk primitives. The source of truth is the filesystem — every read comes from
disk, every write goes to disk atomically. There is NO in-memory-only state, so
a restart loses nothing. A DB may later *index* these files (handoff §3a) but the
file stays authoritative.
"""
from pathlib import Path
import json
import os
import tempfile
import time
from typing import Any

from app.storage import vault


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    def load():
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    return _when_free(load)


# Windows refuses to replace or delete a file that somebody has open, even only to read it
# (a screen asking how a run is going, a virus scanner), and can refuse to open one in the
# instant it is being replaced. The wait is short, so try again.
_BUSY_WAITS = (0.01, 0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2)


def _when_free(action):
    for wait in _BUSY_WAITS:
        try:
            return action()
        except PermissionError:
            time.sleep(wait)
    return action()                    # still refused: let the caller know


def replace(tmp, dest) -> None:
    _when_free(lambda: os.replace(tmp, dest))


def unlink(path: Path, missing_ok: bool = False) -> None:
    _when_free(lambda: path.unlink(missing_ok=missing_ok))


def write_json(path: Path, data: Any) -> None:
    """Atomic write: write to a temp file in the same dir, then rename. A crash
    mid-write can never leave a half-written (corrupt) JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if vault.covered(path):
        vault.write_sealed(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
        return
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def list_dirs(path: Path) -> list[str]:
    if not path.exists():
        return []
    return sorted(p.name for p in path.iterdir() if p.is_dir())


def delete_tree(path: Path) -> None:
    import shutil
    if path.exists():
        shutil.rmtree(path)
