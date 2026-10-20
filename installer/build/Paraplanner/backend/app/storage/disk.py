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
from typing import Any


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: Any) -> None:
    """Atomic write: write to a temp file in the same dir, then rename. A crash
    mid-write can never leave a half-written (corrupt) JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)          # atomic on POSIX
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
