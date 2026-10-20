"""
Is what is on this disk what was built?

WHY THIS EXISTS
A version number proves nothing about the files next to it. One install showed
the new version in Settings and the old screens in the browser, and from the
outside the two cannot be told apart from a half-replaced install, a cached
page, or an old process still running. The installer now writes a manifest of
every file it ships and its SHA-256, and this module compares the disk to it:

  * by the installer, straight after copying, so a file that Sophos or an old
    process held open — and therefore did not get replaced — is caught while
    the person is still at the setup screen;
  * by the app, at every start, so a file quarantined LATER by antivirus is
    reported to us instead of becoming a mystery.

STANDARD LIBRARY ONLY, AND RUNNABLE ON ITS OWN
The installer runs this file with the bundled interpreter before the app has
ever started:

    python install_check.py <app folder> [--text]   -> prints JSON (or one plain
                                                       sentence with --text),
                                                       exit 0 / 1 / 2

Exit 0: every file matches. 1: something is missing or different. 2: there is no
manifest to check against (an install from before 0.7.14, or a folder that is
not an install) — reported as "unknown", never as a failure.

WHAT IT DOES NOT PROVE
It proves the files on disk are the files that were built. It does not prove a
browser is showing them (that is the UI build handshake) or that the right
process is running (that is the version the process reports).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

MANIFEST_NAME = "install_manifest.json"
MAX_REPORTED = 12


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(root) -> dict:
    """Compare the files under `root` with `root/install_manifest.json`."""
    root = Path(root)
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.is_file():
        return {"status": "unknown", "reason": "no manifest", "checked": 0,
                "bad": [], "bad_count": 0}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]
        if not isinstance(files, dict) or not files:
            raise ValueError("empty file list")
    except Exception as exc:                                   # noqa: BLE001
        return {"status": "bad", "reason": f"manifest unreadable ({exc})",
                "checked": 0, "bad": [{"file": MANIFEST_NAME, "why": "unreadable"}],
                "bad_count": 1}

    bad = []
    checked = 0
    for rel, want in files.items():
        checked += 1
        p = root / rel
        try:
            if not p.is_file():
                bad.append({"file": rel, "why": "missing"})
            elif _sha256(p) != want:
                bad.append({"file": rel, "why": "changed"})
        except OSError as exc:
            bad.append({"file": rel, "why": f"unreadable ({exc.__class__.__name__})"})

    return {
        "status": "ok" if not bad else "bad",
        "checked": checked,
        "bad_count": len(bad),
        "bad": bad[:MAX_REPORTED],
        "app_version": manifest.get("app_version"),
        "ui_build": manifest.get("ui_build"),
        "built_at": manifest.get("built_at"),
    }


def build_manifest(root, version: str, ui_build: str, built_at: str,
                   include: list[str]) -> dict:
    """Used by the build script. `include` lists folders / files relative to root."""
    root = Path(root)
    files = {}
    for item in include:
        p = root / item
        if p.is_file():
            files[item.replace("\\", "/")] = _sha256(p)
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                    files[f.relative_to(root).as_posix()] = _sha256(f)
    return {"format": 1, "app_version": version, "ui_build": ui_build,
            "built_at": built_at, "files": files}


def _text(result: dict) -> str:
    """The same answer for a person reading a message box."""
    if result["status"] == "ok":
        return f"OK: all {result['checked']} installed files match this build."
    if result["status"] == "unknown":
        return f"NOT CHECKED: {result.get('reason', 'no manifest')}."
    lines = [f"MISMATCH: {result.get('bad_count', 0)} of {result.get('checked', 0)} "
             f"installed files are missing or differ from this build."]
    for b in result.get("bad", [])[:8]:
        lines.append(f"  {b['file']} ({b['why']})")
    if result.get("bad_count", 0) > 8:
        lines.append(f"  ...and {result['bad_count'] - 8} more")
    return "\n".join(lines)


def _main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(json.dumps({"status": "unknown", "reason": "no folder given"}))
        return 2
    result = verify(argv[1])
    print(_text(result) if "--text" in argv[2:] else json.dumps(result))
    return {"ok": 0, "bad": 1}.get(result["status"], 2)


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
