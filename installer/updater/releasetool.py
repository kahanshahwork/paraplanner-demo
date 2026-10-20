"""
Make a signed release out of a built bundle. Used by installer/build.py and by the
tests (so the tests exercise the real packer, not a copy of it).

A release is what the updater on a client's PC downloads. It is the bundle build.py
staged, MINUS the bundled interpreter (python\\): the interpreter is never replaced
by an update, because replacing it under a running service is the way to brick a
PC. A change that needs a new package or a new interpreter ships as a full
installer; the release says so (requirements_sha256) and the updater refuses to
guess.

STANDARD LIBRARY ONLY, apart from the sibling modules.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import zipfile
from pathlib import Path

try:
    import releasefmt as rf
except ImportError:                                            # pragma: no cover
    from . import releasefmt as rf                             # type: ignore

NEVER_SHIPPED = ("python/",)
FORMAT = 1


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_seq_now() -> int:
    """A number that only goes up: yymmddHHMM in UTC. Compared, never displayed."""
    return int(time.strftime("%y%m%d%H%M", time.gmtime()))


def make_release(stage: Path, out_dir: Path, seed: bytes, *, channel: str, version: str,
                 ui_build: str = "", build_seq: int | None = None,
                 requirements_sha256: str = "", notes: str = "") -> dict:
    """Zip `stage` (without python\\), describe it, sign the description."""
    stage, out_dir = Path(stage), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    build_seq = build_seq_now() if build_seq is None else int(build_seq)
    zip_name = f"ParaIQ-release-{channel}-{version}.zip"
    zip_path = out_dir / zip_name

    files: dict[str, str] = {}
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(stage.rglob("*")):
            if not f.is_file() or f.is_symlink():
                continue
            rel = f.relative_to(stage).as_posix()
            if rel.startswith(NEVER_SHIPPED) or "__pycache__" in rel.split("/") or rel.endswith(".pyc"):
                continue
            z.write(f, rel)
            files[rel] = sha256_file(f)
    if "install_manifest.json" not in files:
        raise ValueError("the bundle has no install_manifest.json; build the bundle first")

    doc = {
        "format": FORMAT, "channel": channel, "version": version, "ui_build": ui_build,
        "build_seq": build_seq, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "zip_name": zip_name, "zip_sha256": sha256_file(zip_path), "zip_size": zip_path.stat().st_size,
        "requirements_sha256": requirements_sha256, "files": files, "notes": notes[:400],
    }
    raw = json.dumps(doc, sort_keys=True, indent=1).encode("utf-8")
    (out_dir / "release.json").write_bytes(raw)
    (out_dir / "release.sig").write_text(rf.sign_release(seed, raw), encoding="ascii")
    return {"zip": zip_path, "release_json": out_dir / "release.json",
            "sig": out_dir / "release.sig", "doc": doc}
