"""Find words in shipped code that describe how the product works behind the scenes.

Used two ways: by the build, which refuses to produce a setup file if anything is
found in what would be installed, and by `python installer/leak_scan.py <folder>`
to look at source while working.

Only what ends up on a client's disk matters, so comments and docstrings (which the
build removes) are not scanned in source; names and string values are.
"""
from __future__ import annotations

import ast
import io
import marshal
import re
import sys
import tokenize
import types
from pathlib import Path

WORDS = (
    r"[Kk]its?|KITS?",
    r"[Kk]nowledge",
    r"[Dd]octrine",
    r"[Pp]reamble",
    r"[Ss]hipment",
    r"[Ll]ayer[1-6]_",
    r"[Ii]dentity_and_craft",
)
BANNED = re.compile(r"(?<![A-Za-z])(?:" + "|".join(WORDS) + r")(?![a-z])")

MODEL_IDS = re.compile(
    r"\b(?:z-ai|zai|glm|qwen|deepseek|moonshot|kimi|anthropic|openai|gemini|claude|"
    r"llama|mistral|minimax)[-/:][A-Za-z0-9._:-]+", re.I)

SKIP_DIRS = {"node_modules", "__pycache__", ".git", "build", ".cache", "res_local",
             "tests", "dist-src"}
TEXT_SUFFIXES = {".jsx", ".mjs", ".js", ".css", ".html", ".json", ".txt", ".md", ".iss", ".bat",
                 ".ps1", ".cmd", ".yml", ".yaml", ".cfg", ".ini", ".toml", ".xml", ".svg"}


def _doc_ranges(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(
                    getattr(body[0], "value", None), ast.Constant) and isinstance(
                    body[0].value.value, str):
                n = body[0]
                lines.update(range(n.lineno, (n.end_lineno or n.lineno) + 1))
    return lines


def scan_source(path: Path, models: bool = False) -> list[tuple[int, str, str]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    doc = _doc_ranges(tree)
    out: list[tuple[int, str, str]] = []
    middle = getattr(tokenize, "FSTRING_MIDDLE", -1)
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except tokenize.TokenError:
        return out
    for t in toks:
        if t.type == tokenize.COMMENT:
            continue
        if t.type not in (tokenize.NAME, tokenize.STRING, middle):
            continue
        if t.type != tokenize.NAME and t.start[0] in doc:
            continue
        for rx, kind in ((BANNED, "word"), (MODEL_IDS, "model")):
            if kind == "model" and not models:
                continue
            m = rx.search(t.string)
            if m:
                out.append((t.start[0], kind, t.string[:100]))
                break
    return out


def scan_text(path: Path, models: bool = False) -> list[tuple[int, str, str]]:
    out = []
    if path.suffix.lower() in (".js", ".mjs"):
        return out                     # built scripts are read by scan_js_strings
        for i, line in enumerate(data.splitlines(), 1):
            for lit in _JS_STRING.findall(line):
                for rx, kind in ((BANNED, "word"), (MODEL_IDS, "model")):
                    if kind == "model" and not models:
                        continue
                    m = rx.search(lit)
                    if m:
                        s0 = max(0, m.start() - 30)
                        out.append((i, kind, lit[s0:m.end() + 30]))
                        break
        return out
    try:
        data = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return out
    for i, line in enumerate(data.splitlines(), 1):
        for rx, kind in ((BANNED, "word"), (MODEL_IDS, "model")):
            if kind == "model" and not models:
                continue
            for m in rx.finditer(line):
                s = max(0, m.start() - 30)
                out.append((i, kind, line[s:m.end() + 30]))
                break
    return out


def _walk_code(code: types.CodeType, out: list, where: str) -> None:
    for name in (code.co_name, code.co_filename, *code.co_names, *code.co_varnames,
                 *code.co_freevars, *code.co_cellvars):
        if BANNED.search(name):
            out.append((code.co_firstlineno, "word", f"{where}: name {name}"))
    for c in code.co_consts:
        if isinstance(c, str) and BANNED.search(c):
            out.append((code.co_firstlineno, "word", f"{where}: {c[:80]!r}"))
        elif isinstance(c, types.CodeType):
            _walk_code(c, out, where)


def scan_pyc(path: Path) -> list[tuple[int, str, str]]:
    out: list = []
    try:
        code = marshal.loads(path.read_bytes()[16:])
    except Exception as exc:                        # noqa: BLE001
        return [(0, "word", f"unreadable compiled file: {exc}")]
    _walk_code(code, out, path.name)
    return out


def scan_tree(root: Path, models: bool = False, include_tests: bool = False) -> dict:
    found: dict[str, list] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        parts = set(p.relative_to(root).parts)
        if parts & (SKIP_DIRS - ({"tests"} if include_tests else set())):
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        if BANNED.search(rel):
            found.setdefault(rel, []).append((0, "word", "file name"))
        if p.suffix == ".py":
            hits = scan_source(p, models)
        elif p.suffix == ".pyc":
            hits = scan_pyc(p)
        elif p.suffix.lower() in TEXT_SUFFIXES:
            hits = scan_text(p, models)
        else:
            continue
        if hits:
            found.setdefault(rel, []).extend(hits)
    return found


def scan_js_strings(dist: Path, frontend: Path) -> dict:
    """The string values in the built scripts, read with a real parser, so a name a
    library gave to one of its own functions is not mistaken for our wording."""
    import json
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        return {"(node)": [(0, "word", "node is needed to read the built scripts and was not found")]}
    out = subprocess.run([node, str(Path(__file__).resolve().parent / "js_strings.mjs"), str(dist), str(frontend)],
                         capture_output=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        return {"(node)": [(0, "word", "reading the built scripts failed: " + out.stderr.strip()[:200])]}
    found: dict = {}
    for rel, strings in json.loads(out.stdout).items():
        for text in strings:
            if text.startswith("__unparsed__") or BANNED.search(text):
                found.setdefault("frontend/dist/" + rel, []).append((0, "word", text[:100]))
    return found


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: leak_scan.py <folder> [--models] [--tests]")
        return 2
    root = Path(argv[0])
    found = scan_tree(root, models="--models" in argv, include_tests="--tests" in argv)
    n = 0
    for rel, hits in found.items():
        for line, kind, text in hits:
            n += 1
            print(f"{rel}:{line}: [{kind}] {text}")
    print(f"\n{n} hit(s) in {len(found)} file(s)")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
