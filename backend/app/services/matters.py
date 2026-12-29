"""
Matters: the goals, instructions and notes of a picture, grouped.

`ccm["narratives"]` stays exactly as it was read, every passage with its own id,
words and source. `ccm["matters"]` only says which of them speak of the same thing:

    {"matter_id", "title", "narrative_ids": [...], "differs": str|None}

The model writes the grouping in the same answer as the picture. This module makes
it true by construction: every passage sits under exactly one matter, an id that
names no passage is dropped, and a passage left out stands as its own matter. So
grouping can never lose, repeat or reword anything.

Standard library only.
"""
from __future__ import annotations

KEY = "matters"


def _passages(ccm: dict) -> dict[str, dict]:
    return {n["narrative_id"]: n for n in (ccm.get("narratives") or [])
            if isinstance(n, dict) and n.get("narrative_id")}


def normalise(ccm: dict) -> dict:
    """→ the picture with a complete `matters`. One with no matters at all (read
    before grouping, or by an earlier resource) is returned unchanged."""
    if not isinstance(ccm, dict) or not isinstance(ccm.get(KEY), list):
        return ccm
    passages = _passages(ccm)
    placed: set[str] = set()
    used: set[str] = set()
    out: list[dict] = []

    def add(m: dict, ids: list[str], fallback: str) -> None:
        mid = str(m.get("matter_id") or fallback)
        n = 2
        while mid in used:
            mid, n = f"{m.get('matter_id') or fallback}-{n}", n + 1
        used.add(mid)
        out.append({"matter_id": mid, "title": str(m.get("title") or "").strip(),
                    "narrative_ids": ids, "differs": str(m.get("differs") or "").strip() or None})

    for m in ccm[KEY]:
        if not isinstance(m, dict):
            continue
        ids = []
        for i in m.get("narrative_ids") or []:
            if isinstance(i, str) and i in passages and i not in placed:
                placed.add(i)
                ids.append(i)
        if ids:
            add(m, ids, f"m_{ids[0]}")
    for i in passages:
        if i not in placed:
            add({}, [i], f"m_{i}")
    return {**ccm, KEY: out}


def for_prompt(ccm: dict) -> dict:
    """The picture as the later models read it: each matter with its passages
    under it, whole, in place of the flat list. Nothing is removed from a passage,
    and its id stays, so a finding can still point at it."""
    if not isinstance(ccm, dict) or not ccm.get(KEY):
        return ccm
    ccm = normalise(ccm)
    passages = _passages(ccm)
    grouped = []
    for m in ccm[KEY]:
        entry = {"matter_id": m["matter_id"], "title": m["title"]}
        if m["differs"]:
            entry["differs"] = m["differs"]
        entry["statements"] = [passages[i] for i in m["narrative_ids"]]
        grouped.append(entry)
    out = {}
    for k, v in ccm.items():
        if k == KEY:
            continue
        if k == "narratives":
            out[KEY] = grouped
            # A passage with no id cannot be grouped; it is still sent.
            loose = [n for n in v or [] if not (isinstance(n, dict) and n.get("narrative_id"))]
            if loose:
                out["narratives"] = loose
        else:
            out[k] = v
    return out
