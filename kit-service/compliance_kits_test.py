"""Compliance kits: assembly, drift against the master, and no publishing yet.

    python kit-service/compliance_kits_test.py

The kit text here is made up. No real kit text belongs in this repository.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import compliance_kits as ck  # noqa: E402
import publish_kits  # noqa: E402
import version_check as vc  # noqa: E402

PASS = FAIL = 0


def check(name, ok, note=""):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(ok), FAIL + (not ok)
    print(f"  {'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f"  {note}"))


def make(folder: Path, version: str, doctrine: bool = False) -> Path:
    for name in ck.NAMES:
        d = folder / "kits" / name
        d.mkdir(parents=True)
        files = []
        for i in (1, 2):
            raw = f"layer {i} of {name}\n".encode()
            (d / f"layer{i}.txt").write_bytes(raw)
            files.append({"file": f"layer{i}.txt", "sha256": hashlib.sha256(raw).hexdigest()})
        order = [f["file"] for f in files]
        if doctrine:
            order.insert(0, "../_doctrine/rules.md")
            files.insert(0, {"file": "../_doctrine/rules.md", "sha256": "0"})
        (d / "MANIFEST.json").write_text(json.dumps({
            "kb_version": version, "kit_version": "1.0.0", "compliance_core": {"version": "1.0.0"},
            "load_order": order, "files": files}), encoding="utf-8")
    return folder


def edit(kb: Path, name: str) -> None:
    f = kb / "kits" / name / "layer2.txt"
    f.write_bytes(f.read_bytes() + b"x")


def problems(kb: Path, master: Path) -> list[str]:
    return [r[2] for r in vc.check_compliance(ROOT, kb, master)[0] if r[2]]


def publish(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HERE / "publish_kits.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    version = vc.app_version(ROOT)
    kb = make(tmp / "kb", version)
    master = make(tmp / "master", version, doctrine=True)

    text, files, _ = ck.assemble(kb, "compliance")
    check("layers are joined in load order",
          text == "layer 1 of compliance\n\n\nlayer 2 of compliance\n" and files == ["layer1.txt", "layer2.txt"])
    check("a copy that matches the master is not drift", not problems(kb, master), problems(kb, master))
    rows, notes = vc.check_compliance(ROOT, kb, tmp / "absent")
    check("a missing master is said, not passed over",
          not any(r[2] for r in rows) and "not compared" in " ".join(notes))

    edit(master, "compliance")
    check("one changed character in the master is drift",
          len(problems(kb, master)) == 1 and "layer2.txt" in problems(kb, master)[0])
    edit(kb, "compliance_chat")
    check("one changed character in the copy is drift",
          any("changed since it was taken" in p for p in problems(kb, master)))
    r = publish("--compliance", "--dry-run", "--kb", str(kb), "--out", str(tmp / "out"))
    check("an edited copy is refused whole",
          r.returncode != 0 and "REFUSED" in r.stderr and not (tmp / "out").exists())

    clean = make(tmp / "clean", version)
    r = publish("--compliance", "--dry-run", "--kb", str(clean))
    check("a dry run reports both kits", r.returncode == 0 and "compliance_chat" in r.stdout, r.stderr)
    r = publish("--compliance", "--kb", str(clean))
    check("publishing them needs a Worker to publish to", r.returncode != 0 and "published, checksum" not in r.stdout, r.stdout + r.stderr)

check("the ordinary publish does not include them", not set(ck.NAMES) & set(publish_kits.SPECS))
check("this repository holds no compliance kit",
      not any((ROOT / "backend" / "app" / "res_local" / n).exists() for n in ck.NAMES))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
