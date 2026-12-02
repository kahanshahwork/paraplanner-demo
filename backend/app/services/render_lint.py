"""Does a model reply contain a table or figure the screen will have to repair?

The chat screen repairs malformed tables and figures before drawing them (a figure
it cannot put right is not drawn at all; see figureRepair.js and figure_repair.py,
which add figure_rule_repaired / figure_model_repaired / figure_dropped counts to the
same record). This module looks at
the same text on the server, when the reply is stored, and counts what it finds. The
count is saved on the message as `render_issues`, so a firm that sees a reply with a
broken table can tell WHICH kind of fault it was, and so a model that starts
producing them more often shows up in the logs instead of only on a screen.

It never changes the reply and never raises: a lint that failed must not lose the
answer. It returns None for a clean reply.
"""
from __future__ import annotations

import re
from typing import Optional

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([^\s`]*)")
_DELIM_CELL = re.compile(r"^\s*:?-+:?\s*$")
_STRICT_DELIM_CELL = re.compile(r"^\s*:?-{3,}:?\s*$")
_FIGURES = {"chart", "mermaid"}
# full-width / box-drawing bars a model sometimes uses in place of a pipe
_ODD_PIPES = re.compile("[｜│┃¦]")


def _cells(line: str) -> list[str]:
    s = line.strip()
    out, cur, i = [], "", 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur += "\\|"
            i += 2
            continue
        if c == "|":
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    out.append(cur)
    if s.startswith("|"):
        out = out[1:]
    if s.endswith("|") and not s.endswith("\\|") and out:
        out = out[:-1]
    return [c.strip() for c in out]


def _is_delim(line: str, strict: bool = False) -> bool:
    t = line.strip()
    if "|" not in t or "-" not in t:
        return False
    cells = _cells(t)
    rx = _STRICT_DELIM_CELL if strict else _DELIM_CELL
    return bool(cells) and all(rx.match(c) for c in cells)


def lint(text: Optional[str]) -> Optional[dict]:
    """{"table_delimiter_mismatch": n, ...} for what the screen would have to repair,
    or None when nothing is wrong."""
    try:
        return _lint(text or "")
    except Exception:  # noqa: BLE001 — never lose a reply over its own check
        return None


def _lint(text: str) -> Optional[dict]:
    counts = {
        "table_delimiter_mismatch": 0,   # header and delimiter row disagree on the cell count
        "table_no_delimiter": 0,         # pipe rows with no delimiter row at all
        "table_run_together": 0,         # a whole table on one line
        "table_no_blank_line": 0,        # a table straight after a line of text
        "table_odd_pipes": 0,            # full-width or box-drawing bars
        "figure_unclosed": 0,            # a chart / diagram fence never closed
    }
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    fence = None
    plain: list[tuple[int, str]] = []          # (index, line) outside code
    for i, l in enumerate(lines):
        if fence:
            m = re.match(r"^ {0,3}(`{3,}|~{3,})\s*$", l)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1]:
                fence = None
            continue
        m = _FENCE.match(l)
        if m:
            fence = (m.group(1)[0], len(m.group(1)), m.group(2).lower())
            continue
        plain.append((i, l))
    if fence and fence[2] in _FIGURES:
        counts["figure_unclosed"] += 1

    # runs of pipe-led lines
    k = 0
    while k < len(plain):
        idx, l = plain[k]
        if _ODD_PIPES.search(l) and (l.count("｜") + l.count("│") + l.count("┃") + l.count("¦")) >= 2:
            counts["table_odd_pipes"] += 1
        if re.search(r"(\|\s*:?-{3,}:?\s*){2,}\|", l) and l.count("|") >= 8 and \
                not l.strip().startswith("|---") and not _is_delim(l, True):
            counts["table_run_together"] += 1
        if not l.strip().startswith("|"):
            k += 1
            continue
        j = k + 1
        while j < len(plain) and plain[j][0] == plain[j - 1][0] + 1 and plain[j][1].strip().startswith("|"):
            j += 1
        block = [x[1] for x in plain[k:j]]
        # a table straight after a line of text
        if k > 0 and plain[k - 1][0] == idx - 1 and plain[k - 1][1].strip():
            counts["table_no_blank_line"] += 1
        if len(block) >= 2:
            if _is_delim(block[1]):
                if len(_cells(block[0])) != len(_cells(block[1])):
                    counts["table_delimiter_mismatch"] += 1
            elif not any(_is_delim(b, True) for b in block):
                counts["table_no_delimiter"] += 1
        k = j

    counts = {kk: v for kk, v in counts.items() if v}
    if not counts:
        return None
    counts["total"] = sum(counts.values())
    return counts
