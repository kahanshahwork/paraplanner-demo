"""protect.py: what a firm receives has no comments, no source, no banned words,
and still starts. Run: python installer/protect_test.py"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import leak_scan  # noqa: E402
import protect  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if not cond and detail else ""))


print("\n-- source is stripped, behaviour is not changed -------------------")
src = '''"""module notes"""
import sqlite3
# a comment about the design
SCHEMA = """
CREATE TABLE t (
  id INTEGER PRIMARY KEY,   -- the key, explained
  note TEXT                 -- more explaining
);
-- a whole-line comment
"""
FLAG = "--text"


def f(x):
    """Doc."""
    # inside
    return x + 1


class C:
    """Doc."""


def only_doc():
    """Nothing else."""
'''
out = protect.strip_text(src)
check("comments are gone", "#" not in out and "design" not in out)
check("docstrings are gone", "module notes" not in out and "Doc." not in out and "Nothing else" not in out)
check("SQL comments inside a table definition are gone", "explained" not in out and "whole-line" not in out and "CREATE TABLE t" in out)
check("a string that merely contains '--' is left alone", "'--text'" in out or '"--text"' in out)
ns = {}
exec(compile(out, "x", "exec"), ns)
check("it still runs: function, class, empty body", ns["f"](1) == 2 and ns["C"] and ns["only_doc"]() is None)
check("the table definition still works", sqlite3_ok := (lambda: (__import__("sqlite3").connect(":memory:").executescript(ns["SCHEMA"]) is not None))())

print("\n-- compile, remove the source, import the result ------------------")
tmp = Path(tempfile.mkdtemp())
try:
    pkg = tmp / "app"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "__init__.py").write_text("# nothing\n")
    (pkg / "sub" / "__init__.py").write_text("")
    (pkg / "sub" / "mod.py").write_text('"""notes"""\n# secret reasoning\nVALUE = 41 + 1\n')
    (pkg / "data.md").write_text("kept")
    n = protect.compile_dir(Path(sys.executable), pkg, "app")
    check("every source file was compiled", n == 3, str(n))
    check("no source is left", not list(pkg.rglob("*.py")))
    check("no __pycache__ is left", not list(pkg.rglob("__pycache__")))
    check("data files are untouched", (pkg / "data.md").read_text() == "kept")
    r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, r'{tmp}'); from app.sub import mod; print(mod.VALUE)"],
                       capture_output=True, text=True)
    check("the compiled package imports", r.stdout.strip() == "42", r.stdout + r.stderr)
    data = (pkg / "sub" / "mod.pyc").read_bytes()
    check("no comment text and no source path inside the compiled file", b"secret reasoning" not in data and str(tmp).encode() not in data)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n-- the scan --------------------------------------------------------")
tmp = Path(tempfile.mkdtemp())
try:
    (tmp / "backend" / "app").mkdir(parents=True)
    (tmp / "backend" / "app" / "ok.py").write_text("X = 1\n")
    (tmp / "backend" / "app" / "bad.py").write_text('SHIPMENT = "a kit of things"\n')
    protect.compile_dir(Path(sys.executable), tmp / "backend" / "app", "app")
    found = protect.scan(tmp)
    check("a banned word in a compiled name or string is found", any("bad.pyc" in k for k in found), str(found))
    check("a clean file is not reported", not any("ok.pyc" in k for k in found), str(found))
    (tmp / "backend" / "app" / "knowledge_notes.pyc").write_bytes(b"")
    check("a banned word in a file name is found", any("knowledge_notes" in k for k in protect.scan(tmp)))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n-- the library list ships without commentary ----------------------")
tmp = Path(tempfile.mkdtemp())
try:
    (tmp / "backend" / "app").mkdir(parents=True)
    shutil.copy2(REPO / "backend" / "requirements.txt", tmp / "backend" / "requirements.txt")
    protect.run(tmp, Path(sys.executable))
    shipped = (tmp / "backend" / "requirements.txt").read_text()
    check("only the library lines remain", shipped.strip() and not any(ln.lstrip().startswith("#") for ln in shipped.splitlines()))
    check("the pins are all still there", "fastapi==" in shipped and "cryptography>=" in shipped and "truststore==" in shipped)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n-- the real application ---------------------------------------------")
tmp = Path(tempfile.mkdtemp())
try:
    shutil.copytree(REPO / "backend" / "app", tmp / "backend" / "app",
                    ignore=shutil.ignore_patterns("__pycache__", "res_local", "kits", "*.bak"))
    for name in ("channel.json", "requirements.txt"):
        shutil.copy2(REPO / "backend" / name, tmp / "backend" / name)
    if (REPO / "frontend" / "dist").is_dir():
        shutil.copytree(REPO / "frontend" / "dist", tmp / "frontend" / "dist")
    shutil.copy2(HERE / "launcher.pyw", tmp / "launcher.pyw")
    result = protect.run(tmp, Path(sys.executable), REPO / "frontend")
    check("the whole application compiles", result["compiled"] > 50, str(result["compiled"]))
    found = result["found"]
    check("no banned word in anything that would be installed (code, screens, text, names)", not found,
          "; ".join(f"{k}: {v[0][2][:60]}" for k, v in list(found.items())[:5]))
    check("the launcher is stripped but still a script", (tmp / "launcher.pyw").is_file() and "#" not in (tmp / "launcher.pyw").read_text(encoding="utf-8"))
    env = dict(os.environ, PP_DATA_ROOT=str(tmp / "data"))
    r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, '.'); from app.main import app; print(len(app.openapi()['paths']))"],
                       capture_output=True, encoding="utf-8", errors="replace", cwd=str(tmp / "backend"), env=env)
    check("the compiled application starts and has its routes", r.returncode == 0 and r.stdout.strip().isdigit() and int(r.stdout) > 50,
          (r.stdout + r.stderr)[-400:])
    r = subprocess.run([sys.executable, "-I", str(tmp / "backend" / "app" / "services" / "install_check.pyc"), str(tmp), "--text"],
                       capture_output=True, text=True)
    check("the installer's file check runs from its compiled form", r.returncode in (0, 1, 2) and "Traceback" not in r.stderr,
          (r.stdout + r.stderr)[-300:])
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
