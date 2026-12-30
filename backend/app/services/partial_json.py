"""What was finished, out of an answer that was cut off.

A run that reaches the model's own output limit stops mid-object. Everything written
before that is real work, so it is kept: whole entries of every list and whole top-level
members. The entry being written when it stopped is left out, never completed by guess.
"""
from __future__ import annotations

import json


def salvage(body: str) -> dict | None:
    """The object as far as it was finished, or None where nothing whole can be read."""
    body = (body or "").strip()
    if not body.startswith("{"):
        return None
    stack: list[str] = []
    in_str = esc = False
    cut, closers = 0, ""

    def mark(at: int):
        # Safe only between members of the top object, or between the entries of one of its lists:
        # anywhere deeper would keep half an entry as though it were whole.
        nonlocal cut, closers
        if len(stack) == 1 or stack[1:] == ["["]:
            cut, closers = at, "".join("]" if c == "[" else "}" for c in reversed(stack))

    for i, ch in enumerate(body):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                return None
            stack.pop()
            mark(i + 1)
        elif ch == ",":
            mark(i)
    if not cut:
        return None
    try:
        got = json.loads(body[:cut] + closers)
    except ValueError:
        return None
    return got if isinstance(got, dict) else None
