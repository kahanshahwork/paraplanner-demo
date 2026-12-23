"""publish-demo.ps1 updates every folder it reads, and names them to the version check.
Stopping on a folder it never updated is what this guards against."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
text = (ROOT / "publish-demo.ps1").read_text(encoding="utf-8")
folders = dict(re.findall(r'^\$(\w+)\s*=\s*"(C:\\(?!_)[^"\\]+)"', text, re.M))
loop = re.search(r"foreach \(\$repo in ([^)]*)\) \{ Update-Repo \$repo \}", text)
updated = set(re.findall(r"\$(\w+)", loop.group(1))) if loop else set()
check_line = next(line for line in text.splitlines() if 'version_check.py' in line)
failed = [f"{name} is read but never updated" for name in folders if name not in updated]
failed += [f"the version check is not told where {name} is" for name in folders
           if name not in ("app", "res") and f"${name}" not in check_line]
for line in failed:
    print("FAIL " + line)
print(f"{2 - bool(failed)} passed, {int(bool(failed))} failed" if failed else "2 passed, 0 failed")
raise SystemExit(1 if failed else 0)
