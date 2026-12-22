"""The compliance kits: copies of the master, held in the knowledge base folder.

They are read from the knowledge base and are never stored in this repository, which
is public. See HOW_TO_TAKE_COMPLIANCE_KITS.md in the knowledge base.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

NAMES = ("compliance", "compliance_chat")
JOIN = "\n\n"
DOCTRINE = "../_doctrine/"      # listed by the master's manifests, never sent to a model


class KitError(RuntimeError):
    """A kit that cannot be assembled whole. There is never a partial kit."""


def manifest(kb: Path, name: str) -> dict:
    path = Path(kb) / "kits" / name / "MANIFEST.json"
    try:
        m = json.loads(path.read_text(encoding="utf-8-sig"))
        m["load_order"], m["files"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise KitError(f"{name}: {path} cannot be read ({exc})") from exc
    return m


def own_files(m: dict) -> list[str]:
    return [f for f in m["load_order"] if not f.startswith(DOCTRINE)]


def _read(kb: Path, name: str, fname: str) -> bytes:
    if Path(fname).name != fname:
        raise KitError(f"{name}: '{fname}' is not a file in the kit's own folder")
    path = Path(kb) / "kits" / name / fname
    if not path.is_file():
        raise KitError(f"{name}: {fname} is missing")
    return path.read_bytes()


def assemble(kb: Path, name: str) -> tuple[str, list[str], dict]:
    """(text, files, manifest), each file checked against the manifest."""
    m = manifest(kb, name)
    files = own_files(m)
    listed = {e.get("file"): e for e in m["files"]}
    if not files or set(files) != {f for f in listed if not str(f).startswith(DOCTRINE)}:
        raise KitError(f"{name}: the manifest's load_order and files disagree")
    parts = []
    for fname in files:
        raw = _read(kb, name, fname)
        if hashlib.sha256(raw).hexdigest() != str(listed[fname].get("sha256", "")).lower():
            raise KitError(f"{name}: {fname} has changed since it was taken")
        parts.append(raw.decode("utf-8"))
    return JOIN.join(parts), files, m


def differs_from_master(kb: Path, master: Path, name: str) -> list[str]:
    """Files that are not byte for byte the master's, including any added or dropped."""
    mine, theirs = own_files(manifest(kb, name)), own_files(manifest(master, name))
    out = [f for f in theirs if f not in mine] + [f for f in mine if f not in theirs]
    out += [f for f in mine if f in theirs and _read(kb, name, f) != _read(master, name, f)]
    if not out and mine != theirs:
        out = ["load order"]
    return out
