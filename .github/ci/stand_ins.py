"""Lay out C:\\ the way the owner's PC is, so publish-demo.ps1 itself can be run.

This app's own folder is real: cloned at the previous main (with Git for Windows'
line ending conversion, as on the PC) and then given the new commit to pull. The
private folders are stand-ins holding no real kit text."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PP = (REPO / "kit-service" / "compliance_kits.py").is_file()
C = Path("C:/")
VERSION = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', (REPO / "backend/app/version.py").read_text(encoding="utf-8")).group(1)


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=ci", "-c", "user.email=ci@example.invalid", *args], cwd=str(cwd), check=True)


def put(path: Path, text: str) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    path.write_bytes(data)
    return data


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def publish(folder: Path):
    """Make `folder` a git copy with an origin whose main it can pull."""
    git("init", "-q", "-b", "main", cwd=folder)
    put(folder / ".gitattributes", "* -text\n")
    git("add", "-A", cwd=folder)
    git("commit", "-qm", "stand-in", cwd=folder)
    bare = C / "_origins" / (folder.name + ".git")
    git("clone", "-q", "--bare", str(folder), str(bare), cwd=C)
    git("remote", "add", "origin", str(bare), cwd=folder)


def manifest_kit(folder: Path, names: list, extra: dict):
    files = []
    for n in names:
        data = put(folder / n, f"stand-in {folder.name} {n}\n")
        files.append({"file": n, "sha256": sha(data), "chars": len(data)})
    put(folder / "MANIFEST.json", json.dumps({**extra, "load_order": names, "files": files}, indent=1))


def checksums(kb: Path):
    lines = [f"{sha(p.read_bytes())}  {p.relative_to(kb).as_posix()}" for p in sorted(kb.rglob("*"))
             if p.is_file() and p.name not in ("CHECKSUMS.sha256", ".gitattributes")]
    put(kb / "CHECKSUMS.sha256", "\n".join(lines) + "\n")


def compliance_kits(kb: Path):
    for name in ("compliance", "compliance_chat"):
        manifest_kit(kb / "kits" / name, ["layer1_identity.txt", "layer2_law.txt"],
                     {"kit_version": VERSION, "kb_version": VERSION, "compliance_core": {"version": VERSION}})


def aiq_knowledge(kb: Path):
    for name in ("comprehension", "readiness", "soa", "roa"):
        manifest_kit(kb / "kits" / name, ["layer1.txt"], {"kit_version": VERSION})
    compliance_kits(kb)
    version = json.dumps({"version": VERSION}, indent=1)
    put(kb / "knowledge_base/compliance-kit/VERSION.json", version)
    source = (REPO / "version_check.py").read_text(encoding="utf-8")
    law = re.search(r"^LAW\s*=\s*\(([^)]*)\)", source, re.M)
    for name in re.findall(r'"([^"]+)"', law.group(1)) if law else []:
        put(kb / "knowledge_base/law-register" / f"{name}.json", version)
    checksums(kb)


def pp_knowledge(kb: Path):
    res = REPO / "backend/app/res_local"
    for name in ("comprehension", "readiness", "soa", "roa"):
        dst = kb / "kits" / name
        shutil.copytree(res / ("soa" if name == "roa" else name), dst)
        m = dst / "MANIFEST.json"
        m.write_bytes(re.sub(rb'("kb_version":\s*")[^"]+', lambda g: g.group(1) + VERSION.encode(), m.read_bytes()))
    for name in ("comprehension-kit", "advice-gate-kit", "soa-writer-kit", "roa-writer-kit"):
        put(kb / "knowledge_base" / name / "VERSION.json", '{\n "version": "%s"\n}\n' % VERSION)
    compliance_kits(kb)
    checksums(kb)


def app_folder(folder: Path, base: str):
    bare = C / "_origins" / (folder.name + ".git")
    git("init", "-q", "--bare", "-b", "main", str(bare), cwd=C)
    git("push", "-q", str(bare), f"{base}:refs/heads/main", cwd=REPO)
    subprocess.run(["git", "clone", "-q", str(bare), str(folder)], check=True)   # converts line endings, as on the PC
    git("push", "-q", "--force", str(bare), "HEAD:refs/heads/main", cwd=REPO)


def stub_app(folder: Path):
    put(folder / "publish-demo.ps1", 'Write-Host "stand-in for the other app: Done."\n')
    put(folder / "backend/app/res_local/keep.txt", "x\n")
    publish(folder)


def main(base: str):
    (C / "_origins").mkdir(exist_ok=True)
    mine, other = ("paraplanner", "adviseriq") if PP else ("adviseriq", "paraplanner")
    app_folder(C / f"{mine}-demo", base)
    if PP:
        # The sharing program lives in a private repository. The build only copies it, so a
        # stand-in does, kept where the sharing tests will not find it and try to run it.
        put(C / "_ci/paraiq-share.exe", "stand-in\n")
    stub_app(C / f"{other}-demo")
    for folder, fill in ((C / "paraplanner-knowledgebase", pp_knowledge if PP else None),
                         (C / "adviseriq-knowledgebase", compliance_kits if PP else aiq_knowledge)):
        if fill:
            fill(folder)
        else:
            put(folder / "README.md", "stand-in\n")
        publish(folder)
    put(C / "adviseriq-admin/VERSION", VERSION + "\n")
    publish(C / "adviseriq-admin")
    targets = (REPO / "kit-service/targets.py").read_text(encoding="utf-8")
    name = re.search(r'Path\.home\(\) / "([^"]+)"', targets).group(1)
    put(Path(os.path.expanduser("~")) / name,
        json.dumps({"demo": {"url": "http://127.0.0.1:8799", "secret": "stand-in-secret"}}))


if __name__ == "__main__":
    main(sys.argv[1])
