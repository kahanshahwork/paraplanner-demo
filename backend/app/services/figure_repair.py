"""The server's half of putting a badly written figure right.

THE SCREEN DECIDES, THE SERVER ONLY CARRIES. Whether a repaired diagram is acceptable
(the real Mermaid parser takes it, and it says exactly what the model said) is judged
in the browser, where that parser lives -- see frontend/src/features/rich/figureRepair.js.
This module does the three things that need the stored chat or the model:

  * find a figure in a stored message, and replace ONLY that figure's inside;
  * ask the chat's own model for a syntax-only repair of one block;
  * remember, per message, which figures were given up on, so a reload does not ask
    the model again for something it has already failed to fix.

It never touches anything outside a ```mermaid / ```chart fence, never rewrites a
message it cannot find the exact figure in, and never raises into the chat: a repair
that could not be made is "no repair", and the screen then draws nothing for that figure.
"""
from __future__ import annotations

import hashlib
import re
from typing import Optional

FIGURES = ("mermaid", "chart")
MAX_SOURCE = 20_000                 # a figure bigger than this is not a figure the model repairs

_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([A-Za-z0-9_-]*)[^\n]*$")
_CLOSE_ONLY = re.compile(r"^[`~]+$")


def _norm(s: str) -> str:
    return s.replace("\r\n", "\n").replace("\r", "\n").strip()


def digest(kind: str, source: str) -> str:
    """Opaque id of a figure's source. Stored instead of the source, so the record of
    what was given up on holds no client text."""
    return hashlib.sha1((kind + "\0" + _norm(source)).encode("utf-8")).hexdigest()[:12]


def fences(text: str) -> list[dict]:
    """[{kind, start, end, inner}] for every ```mermaid / ```chart fence. start/end bound the
    inside of the fence in `text`, so text[start:end] == inner."""
    lines = text.split("\n")
    out, pos, i = [], 0, 0
    while i < len(lines):
        m = _OPEN.match(lines[i])
        if not m:
            pos += len(lines[i]) + 1
            i += 1
            continue
        fence, tag = m.group(1), m.group(2).lower()
        inner_start = pos + len(lines[i]) + 1
        j, p = i + 1, inner_start
        while j < len(lines):
            t = lines[j].strip()
            if t.startswith(fence[0] * len(fence)) and _CLOSE_ONLY.match(t):
                break
            p += len(lines[j]) + 1
            j += 1
        if tag in FIGURES:
            end = max(inner_start, p - 1)
            out.append({"kind": tag, "start": inner_start, "end": end, "inner": text[inner_start:end]})
        for k in range(i, min(j, len(lines) - 1) + 1):
            pos += len(lines[k]) + 1
        i = j + 1
    return out


def contains(text: Optional[str], kind: str, source: str) -> bool:
    want = _norm(source)
    return any(f["kind"] == kind and _norm(f["inner"]) == want for f in fences(text or ""))


def replace_figure(text: Optional[str], kind: str, original: str, repaired: str) -> Optional[str]:
    """`text` with every figure whose inside is `original` replaced by `repaired`, or None
    when there is none (so the caller changes nothing)."""
    if not text:
        return None
    want = _norm(original)
    hits = [f for f in fences(text) if f["kind"] == kind and _norm(f["inner"]) == want]
    if not hits:
        return None
    out = text
    for f in reversed(hits):
        out = out[:f["start"]] + repaired.strip() + out[f["end"]:]
    return out


# ------------------------------------------------------------- the model ------

CANNOT = "CANNOT_FIX"

_SYSTEM = {
    "mermaid": (
        "You repair the SYNTAX of one Mermaid diagram so that Mermaid 12 can draw it.\n"
        "You may change ONLY syntax: the diagram-type word, brackets, quotation marks, escaping, "
        "arrow operators, punctuation, line breaks.\n"
        "You must NOT change, add, remove, reorder or reword any text, label, node, link, "
        "direction or title. Every word and every arrow the diagram has now, it must still have, "
        "in the same order, saying the same thing. Do not tidy, improve or simplify it.\n"
        "If the diagram cannot be made to draw without changing what it says, reply with exactly "
        f"{CANNOT} and nothing else.\n"
        "Otherwise reply with the corrected diagram only, inside one ```mermaid fenced block, with no "
        "explanation before or after."),
    "chart": (
        "You repair the SYNTAX of one chart description (JSON) so that it can be read.\n"
        "The form is an object with \"type\" (bar, line, area or pie), \"categories\" (a list of labels), "
        "\"series\" (a list of {\"name\", \"values\"} where values are numbers or null, one per category), "
        "and optionally \"title\", \"caption\", \"prefix\", \"suffix\", \"stacked\", \"horizontal\".\n"
        "You may change ONLY syntax: quotes, commas, brackets, key quoting, literals such as None or "
        "NaN written for null.\n"
        "You must NOT change, add, remove, reorder or reword any label, name, number or title, and you "
        "must not invent a missing value or pad a short list.\n"
        f"If it cannot be made readable without changing what it says, reply with exactly {CANNOT} and "
        "nothing else.\n"
        "Otherwise reply with the corrected description only, inside one ```chart fenced block, with no "
        "explanation before or after."),
}


def build_messages(kind: str, source: str, error: str = "",
                   previous: str = "", previous_error: str = "") -> list[dict]:
    """The whole prompt. It holds the one figure and the parser's complaint -- nothing about
    the client, the case or the rest of the conversation."""
    label = "Mermaid diagram" if kind == "mermaid" else "chart description"
    parts = [f"This {label} could not be drawn.", ""]
    if error:
        parts += ["The parser said:", error.strip()[:600], ""]
    parts += [f"The {label}:", "```" + kind, source.strip(), "```"]
    if previous.strip():
        parts += ["", "A first repair was tried and still failed.", "That attempt:",
                  "```" + kind, previous.strip(), "```"]
        if previous_error.strip():
            parts += ["The parser said of it:", previous_error.strip()[:600]]
        parts += ["Try again from the ORIGINAL above, changing syntax only."]
    return [{"role": "system", "content": _SYSTEM[kind]},
            {"role": "user", "content": "\n".join(parts)}]


_BLOCK = re.compile(r"```[A-Za-z0-9_-]*[ \t]*\n(.*?)\n?```", re.DOTALL)


def extract_block(reply: str, kind: str) -> str:
    """The figure text out of a model reply: the first fenced block, else the whole reply.
    Empty when the model said it could not, or said nothing."""
    text = (reply or "").strip()
    if not text or CANNOT in text.upper().replace(" ", "_")[:200]:
        return ""
    m = _BLOCK.search(text)
    return (m.group(1) if m else text).strip()


# ---------------------------------------------------------------- counts ------

OUTCOMES = {"rules": "figure_rule_repaired", "model": "figure_model_repaired",
            "dropped": "figure_dropped"}


def bump(render_issues: Optional[dict], outcome: str, n: int = 1) -> dict:
    """render_issues with the count for `outcome` raised. Counts only -- no text."""
    out = dict(render_issues or {})
    key = OUTCOMES[outcome]
    out[key] = int(out.get(key, 0)) + n
    return out
