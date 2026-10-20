"""render_lint: what the server records about a reply's tables and figures.

The screen repairs these; the server only counts them. It must never raise, never
change the text, and say nothing about text that is fine.
"""
import _paths  # noqa: F401  (puts backend/ on sys.path)
from app.services.render_lint import lint

PASS, FAIL = [], []


def check(name, got, want=True):
    ok = got == want
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        print(f"         got  {got!r}\n         want {want!r}")


GOOD = "Intro\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\nEnd"
print("\n-- clean text says nothing ------------------------------------")
check("a valid table", lint(GOOD), None)
check("plain prose", lint("No tables here, just a | pipe."), None)
check("empty and None", (lint(""), lint(None)), (None, None))
check("a pipe table inside a code block is not counted", lint("```\n| a\n| b\n```"), None)
check("a closed chart fence", lint("```chart\n{}\n```"), None)
check("an empty-header table", lint("x\n\n| | |\n|---|---|\n| a | b |"), None)
check("alignment markers", lint("x\n\n| A | B |\n|:---|---:|\n| 1 | 2 |"), None)

print("\n-- each fault is named ----------------------------------------")
r = lint("**3. Put docs**\n\n| Part | Detail |\n|---|\n| a | b |\n| c | d |")
check("short delimiter row", (r or {}).get("table_delimiter_mismatch"), 1)
r = lint("**3. Put docs**\n| Part | Detail |\n|---|---|\n| a | b |")
check("no blank line before the table", (r or {}).get("table_no_blank_line"), 1)
r = lint("x\n\n| a | b |\n| c | d |\n")
check("rows with no delimiter row", (r or {}).get("table_no_delimiter"), 1)
r = lint("| H | H2 | |---|---| | a | b | | c | d |")
check("a table run together on one line", (r or {}).get("table_run_together"), 1)
r = lint("x\n\n\uff5c a \uff5c b \uff5c\n\uff5c---\uff5c---\uff5c")
check("full-width bars", (r or {}).get("table_odd_pipes", 0) >= 1, True)
r = lint("Intro\n\n```chart\n{\"type\":\"bar\"}\n")
check("a chart fence never closed", (r or {}).get("figure_unclosed"), 1)
r = lint("Intro\n\n```python\nprint(1)\n")
check("an unclosed code fence that is not a figure is not flagged", r, None)
r = lint("x\n| a | b |\n|---|\n| 1 | 2 |\n\n```mermaid\ngraph TD\n")
check("the total adds up", (r or {}).get("total"), sum(v for k, v in (r or {}).items() if k != "total"))
check("CRLF text is read the same way", lint("x\r\n\r\n| A | B |\r\n|---|\r\n| 1 | 2 |"), {"table_delimiter_mismatch": 1, "total": 1})

print("\n-- it never raises --------------------------------------------")
for bad in (123, b"bytes", ["a"], object()):
    try:
        lint(bad)
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    check(f"lint({type(bad).__name__}) does not raise", ok)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
