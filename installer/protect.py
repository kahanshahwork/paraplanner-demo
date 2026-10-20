"""Turn the staged application into what a firm receives.

Source files are rewritten without comments or docstrings, SQL comments inside the
database definitions are removed, then everything is compiled with the bundled
interpreter (the only one whose compiled files it can read) and the source files
are deleted. A scan of the result refuses the build if any banned word is found.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import leak_scan  # noqa: E402

_SQL_COMMENT = re.compile(r"[ \t]*--[^\n]*")
_BLANKS = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)+")


def _is_ddl(text: str) -> bool:
    return "--" in text and any(w in text for w in ("CREATE TABLE", "CREATE INDEX", "ALTER TABLE"))


class _Clean(ast.NodeTransformer):
    def _body(self, node):
        self.generic_visit(node)
        body = node.body
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                and isinstance(body[0].value.value, str):
            body = body[1:]
        node.body = body or [ast.Pass()]
        return node

    visit_Module = _body
    visit_ClassDef = _body
    visit_FunctionDef = _body
    visit_AsyncFunctionDef = _body

    def visit_Constant(self, node):
        if isinstance(node.value, str) and _is_ddl(node.value):
            cleaned = _BLANKS.sub("\n\n", _SQL_COMMENT.sub("", node.value))
            return ast.copy_location(ast.Constant(value=cleaned), node)
        return node


def strip_text(text: str) -> str:
    tree = ast.parse(text)
    tree = ast.fix_missing_locations(_Clean().visit(tree))
    return ast.unparse(tree) + "\n"


def strip_file(path: Path) -> None:
    path.write_text(strip_text(path.read_text(encoding="utf-8-sig")), encoding="utf-8", newline="\n")


def compile_dir(python: Path, folder: Path, name: str) -> int:
    """Compile every .py under `folder` beside its source, then delete the sources."""
    sources = sorted(folder.rglob("*.py"))
    for p in sources:
        strip_file(p)
    out = subprocess.run(
        [str(python), "-I", "-m", "compileall", "-q", "-b", "-o", "2",
         "--invalidation-mode", "unchecked-hash", "-d", name, str(folder)],
        capture_output=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise RuntimeError(f"compiling {name} failed: {(out.stdout + out.stderr).strip()[:600]}")
    for p in sources:
        if not p.with_suffix(".pyc").is_file():
            raise RuntimeError(f"no compiled file was made for {p.relative_to(folder)}")
        p.unlink()
    for d in sorted(folder.rglob("__pycache__"), reverse=True):
        for f in d.iterdir():
            f.unlink()
        d.rmdir()
    return len(sources)


def scan(stage: Path, frontend: Path | None = None) -> dict:
    """Banned words in what a firm receives: names and strings in the compiled
    files, text files, the built site, the launcher, and file names."""
    found: dict = {}
    for sub in ("backend", "frontend"):
        root = stage / sub
        if root.is_dir():
            found.update(leak_scan.scan_tree(root))
    dist = stage / "frontend" / "dist"
    if dist.is_dir() and frontend is not None:
        found.update(leak_scan.scan_js_strings(dist, frontend))
    launcher = stage / "launcher.pyw"
    if launcher.is_file():
        hits = leak_scan.scan_source(launcher)
        if hits:
            found["launcher.pyw"] = hits
    return found


def run(stage: Path, python: Path, frontend: Path | None = None) -> dict:
    count = 0
    for sub, name in (("app", "app"), ("scripts", "scripts")):
        folder = stage / "backend" / sub
        if folder.is_dir():
            count += compile_dir(python, folder, name)
    launcher = stage / "launcher.pyw"
    if launcher.is_file():
        strip_file(launcher)
    reqs = stage / "backend" / "requirements.txt"
    if reqs.is_file():
        keep = [ln for ln in reqs.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.lstrip().startswith("#")]
        reqs.write_text("\n".join(keep) + "\n", encoding="utf-8", newline="\n")
    left = [str(p.relative_to(stage)) for p in (stage / "backend").rglob("*.py")]
    if left:
        raise RuntimeError("source files left in the bundle: " + ", ".join(left[:10]))
    return {"compiled": count, "found": scan(stage, frontend)}
