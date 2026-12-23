#!/usr/bin/env python3
"""version_check.py - has any part of ParaIQ drifted from the app's version?

One number covers the app, the knowledge base and the shipment kits (VERSIONING.md
in the knowledge base). This reads and compares; it changes nothing.

    python version_check.py                  this app and C:\\paraplanner-knowledgebase
    python version_check.py --kb D:\\folder    the knowledge base somewhere else
    python version_check.py --target demo    also compare the kits the demo Worker holds
    python version_check.py --master D:\folder   the compliance master somewhere else

The two compliance kits are copies of the master in the AdviserIQ knowledge base.
They are compared with it file by file, never by version number.

Exit code 0: no drift. 1: drift. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KITS = ("comprehension", "readiness", "soa", "roa")
KBS = ("comprehension-kit", "advice-gate-kit", "soa-writer-kit", "roa-writer-kit")
DEFAULT_KB = r"C:\paraplanner-knowledgebase"
DEFAULT_MASTER = r"C:\adviseriq-knowledgebase"


def _text(p: Path) -> str:
    return p.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")


def _find(p: Path, pattern: str) -> str:
    try:
        m = re.search(pattern, _text(p), re.M)
    except OSError:
        return "missing"
    return m.group(1) if m else "missing"


def app_version(root: Path) -> str:
    return _find(root / "backend" / "app" / "version.py", r'^APP_VERSION\s*=\s*"([^"]+)"')


def check_app(root: Path) -> list[tuple[str, str, str]]:
    """(part, version, problem) rows; an empty problem means the part agrees."""
    want = app_version(root)
    iss = _find(root / "installer" / "paraplanner.iss", r'#define\s+AppVersion\s+"([^"]+)"')
    rows = [("app", want, ""),
            ("installer script", iss, "" if iss == want else "differs from the app")]
    for name in KITS:
        folder = root / "backend" / "app" / "res_local" / name
        try:
            m = json.loads(_text(folder / "MANIFEST.json"))
            wrong = [f["file"] for f in m["files"]
                     if len((folder / f["file"]).read_bytes().decode("utf-8")
                            .replace("\r\n", "\n")) != f["chars"]]
        except (OSError, ValueError, KeyError) as exc:
            rows.append((f"app kit {name}", "?", f"cannot be read ({exc})"))
            continue
        problem = ""
        if m.get("kb_version") != want:
            problem = "differs from the app"
        elif wrong:
            problem = "edited since it was built: " + ", ".join(wrong)
        rows.append((f"app kit {name}", str(m.get("kb_version")), problem))
    return rows


def check_kb(root: Path, kb: Path) -> list[tuple[str, str, str]]:
    want = app_version(root)
    rows = []
    for name in KBS:
        v = _find(kb / "knowledge_base" / name / "VERSION.json", r'^ "version":\s*"([^"]+)"')
        rows.append((f"knowledge base {name}", v, "" if v == want else "differs from the app"))
    for name in KITS:
        src, dst = kb / "kits" / name, root / "backend" / "app" / "res_local" / name
        v = _find(src / "MANIFEST.json", r'"kb_version":\s*"([^"]+)"')
        names = sorted({p.name for d in (src, dst) if d.is_dir() for p in d.iterdir() if p.is_file()})
        diff = [n for n in names
                if not ((src / n).is_file() and (dst / n).is_file() and _text(src / n) == _text(dst / n))]
        problem = "differs from the app" if v != want else ""
        if diff:
            problem = "app copy differs: " + ", ".join(diff)
        rows.append((f"knowledge base kit {name}", v, problem))
    sums = kb / "CHECKSUMS.sha256"
    if not sums.is_file():
        rows.append(("knowledge base files", "-", "CHECKSUMS.sha256 is missing"))
        return rows
    listed = dict(reversed(line.split("  ", 1)) for line in _text(sums).splitlines() if line)
    present = set()
    for d, dirs, files in os.walk(kb):
        dirs[:] = [x for x in dirs if x != ".git"]
        present.update((Path(d) / f).relative_to(kb).as_posix() for f in files)
    present -= {"CHECKSUMS.sha256", ".gitattributes"}
    bad = [f"changed {p}" for p in sorted(present & set(listed))
           if hashlib.sha256((kb / p).read_bytes()).hexdigest() != listed[p].lower()]
    bad += [f"new {p}" for p in sorted(present - set(listed))]
    bad += [f"gone {p}" for p in sorted(set(listed) - present)]
    rows.append(("knowledge base files", want if not bad else "-",
                 "" if not bad else "; ".join(bad[:8]) + (f"; and {len(bad) - 8} more" if len(bad) > 8 else "")))
    return rows


def check_compliance(root: Path, kb: Path, master: Path) -> tuple[list[tuple[str, str, str]], list[str]]:
    """The compliance kits held in the knowledge base, and the master if it is here."""
    sys.path.insert(0, str(HERE / "kit-service"))
    import compliance_kits as ck

    want, rows, notes = app_version(root), [], []
    have_master = (master / "kits" / ck.NAMES[0]).is_dir()
    if not any((kb / "kits" / n).is_dir() for n in ck.NAMES):
        return rows, ["Compliance kits not held in this knowledge base."]
    for name in ck.NAMES:
        label = f"knowledge base kit {name}"
        try:
            _, _, m = ck.assemble(kb, name)
            v = str(m.get("kb_version"))
            core = (m.get("compliance_core") or {}).get("version", "?")
            problem = "" if v == want else "differs from the app"
            if have_master:
                diff = ck.differs_from_master(kb, master, name)
                if diff:
                    held = ck.manifest(master, name).get("kit_version", "?")
                    problem = f"master ({held}) differs from the copy ({core}): " + ", ".join(diff)
        except ck.KitError as exc:
            v, problem = "?", str(exc)
        rows.append((label, v, problem))
    if not have_master:
        notes.append(f"Compliance master not compared: {master} was not found (use --master).")
    return rows, notes


def check_worker(name: str) -> list[tuple[str, str, str]]:
    sys.path.insert(0, str(HERE / "kit-service"))
    import publish_kits
    import targets
    status = targets.admin_call(targets.get_target(name), "GET", "/admin/status")
    held = status.get("kits") or {}
    rows = []
    for kit, digest in publish_kits.local_digests().items():
        meta = held.get(kit) or {}
        rows.append((f"{name} Worker {kit}", str(meta.get("kit_version") or "-"),
                     "" if meta.get("sha256") == digest else "does not hold this app's kit: publish it"))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", default=os.environ.get("PARAIQ_KB_DIR") or DEFAULT_KB)
    ap.add_argument("--master", default=os.environ.get("AIQ_KB_DIR") or DEFAULT_MASTER,
                    help="the knowledge base that holds the compliance master")
    ap.add_argument("--target", help="also compare a Worker, by name from ParaIQ-targets.json")
    args = ap.parse_args()

    rows, notes = check_app(HERE), []
    kb = Path(args.kb)
    if (kb / "knowledge_base").is_dir():
        rows += check_kb(HERE, kb)
        more, said = check_compliance(HERE, kb, Path(args.master))
        rows += more
        notes += said
    else:
        notes.append(f"Knowledge base not checked: {kb} was not found (use --kb).")
    if args.target:
        try:
            rows += check_worker(args.target)
        except Exception as exc:  # noqa: BLE001
            rows.append((f"{args.target} Worker", "?", str(exc)))
    else:
        notes.append("Workers not checked (add --target demo or --target live).")
    sibling = HERE.parent / ("paraplanner-platform" if HERE.name == "paraplanner-demo" else "paraplanner-demo")
    if (sibling / "backend" / "app" / "version.py").is_file():
        notes.append(f"For information: {sibling.name} is at {app_version(sibling)}.")

    for part, version, problem in rows:
        print(f"{part:36} {version:10} {'DRIFT: ' + problem if problem else 'ok'}")
    for n in notes:
        print(n)
    drift = sum(1 for r in rows if r[2])
    print(f"\n{drift} part(s) have drifted." if drift else "\nNo drift in what was checked.")
    return 1 if drift else 0


if __name__ == "__main__":
    sys.exit(main())
