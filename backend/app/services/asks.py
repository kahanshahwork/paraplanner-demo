"""The questions a matter puts to the adviser.

Each is {ask, answer, options, known}: the question itself, the kind of answer wanted
(confirm, choose, fill or send), the choices where there are choices, and what is already
held that bears on it. The run that did the checking writes them. The full finding stays
beside them, so nothing here replaces it.
"""
from __future__ import annotations

import re

KINDS = ("confirm", "choose", "fill", "send")
_LINE = re.compile(r"^\s*(?:[-•]\s*)?\**\s*(ask|answer|known|practice)\s*\**\s*:\s*\**\s*(.*)$", re.I)


def _texts(value) -> list[str]:
    values = value if isinstance(value, list) else [value]
    return [str(v).strip() for v in values if str(v or "").strip()]


def clean(value) -> list[dict]:
    """What a run returned, as the screens read it. An entry with no question is left out;
    an answer kind that is not known becomes a choice where there are choices."""
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict) or not str(item.get("ask") or "").strip():
            continue
        options = _texts(item.get("options"))
        kind = str(item.get("answer") or "").strip().lower()
        if kind not in KINDS:
            kind = "choose" if options else "fill"
        out.append({"ask": str(item["ask"]).strip(), "answer": kind,
                    "options": options, "known": _texts(item.get("known"))})
        # About the practice and not this client: answered once and held (practice.py).
        if str(item.get("practice")).strip().lower() in ("true", "yes"):
            out[-1]["practice"] = True
    return out


def from_lines(body: str) -> list[dict]:
    """`Ask:`, `Answer:` and `Known:` lines, in the order written. `Answer:` may carry the
    choices after the kind, divided by |. Facts on a `Known:` line are divided the same way."""
    out: list[dict] = []
    for line in (body or "").splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        key, said = m.group(1).lower(), m.group(2).strip()
        if key == "ask":
            out.append({"ask": said, "answer": "", "options": [], "known": []})
        elif out and key == "answer":
            parts = [p.strip(" :") for p in said.split("|")]
            head = parts[0].split(":", 1)
            out[-1]["answer"] = head[0].strip().lower()
            out[-1]["options"] = [p for p in [*head[1:], *parts[1:]] if p.strip()]
        elif out and key == "practice":
            out[-1]["practice"] = said
        elif out and key == "known":
            out[-1]["known"] += [p for p in said.split("|") if p.strip()]
    return clean(out)


def joined(value: list[dict]) -> str:
    """The questions as one text, for wherever a matter is carried as a single question."""
    return "\n".join(a["ask"] for a in value or [])
