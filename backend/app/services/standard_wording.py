"""
The firm's standard wording, put into a draft word for word.

The wording lives in the drafting kit (`2_knowledge/standard_wording.json`), not here. The
writer chooses which entries fit, and writes a marker; this file puts the approved words in
its place, so they are the same every time. A kit that carries no such file changes nothing.
Only entries marked approved are used.
"""
from __future__ import annotations

import json
import re

_FILE = re.compile(r"### FILE: [^\n]*/standard_wording\.json\n\n(.*?)\n\n─{20,}", re.S)
MARKER = re.compile(r"\{\{SW:([\w-]+):(what_it_is|benefits|risks|text)(?::-([\d, ]+))?\}\}")

RUN = (
    "=== STANDARD WORDING: WRITE THE MARKER ===\n"
    "Every strategy you recommend or retain carries the standard wording for it: each entry lists the strategies it serves, "
    "and a strategy may take more than one. Where an entry fits, do not copy its words. Write its marker where "
    "they belong: {{SW:<id>:what_it_is}}, {{SW:<id>:benefits}}, {{SW:<id>:risks}} or "
    "{{SW:<id>:text}}. The app puts the words in, one point to a line. To leave out points that are "
    "not true for this client, name their numbers, counted from 1: {{SW:<id>:risks:-2,4}}. The "
    "client's own points are still written by you, beside the marker, and do not repeat it."
)


def from_prompt(prompt: str) -> dict[str, dict]:
    m = _FILE.search(prompt or "")
    if not m:
        return {}
    try:
        got = json.loads(m.group(1))
        return {e["id"]: e for e in got["entries"]
                if isinstance(e, dict) and e.get("id") and e.get("status") == "approved"}
    except (ValueError, KeyError, TypeError):
        return {}


def expand(document: str, entries: dict[str, dict]) -> tuple[str, list[str], list[str]]:
    """(document with the words in, ids used, markers that named nothing)."""
    used, unknown = [], []

    def line_of(line: str) -> str:
        cell = line.lstrip().startswith("|")

        def words(m: re.Match) -> str:
            key, part, drop = m.group(1), m.group(2), m.group(3)
            got = (entries.get(key) or {}).get(part)
            points = [got] if isinstance(got, str) else list(got or [])
            left = {int(n) for n in re.findall(r"\d+", drop or "")}
            points = [p.replace("\n", " ").replace("|", "\\|") if cell else p
                      for i, p in enumerate(points, 1) if i not in left and str(p).strip()]
            if not points:
                unknown.append(f"{key}:{part}")
                return ""
            used.append(key)
            if part in ("benefits", "risks"):
                return "<br>".join(f"• {p}" for p in points) if cell else "\n".join(f"- {p}" for p in points)
            return ("<br><br>" if cell else "\n\n").join(points)

        if not cell:
            line = re.sub(r"^\s*[-*•]\s+(?=\{\{SW:[\w-]+:(?:benefits|risks))", "", line)
        else:
            line = re.sub(r"•\s*(?=\{\{SW:[\w-]+:(?:benefits|risks))", "", line)
        return MARKER.sub(words, line)

    out = "\n".join(line_of(x) if "{{SW:" in x else x for x in (document or "").split("\n"))
    return out, sorted(set(used)), unknown
