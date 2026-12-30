"""Queries the person set aside on a case.

Kept on the case, not on one draft or one review, so that every later run is told, a
matter that comes back under the same title stays set aside, and nothing set aside is
lost from sight.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from app.core.config import DEFAULT_FIRM
from app.services import rounds
from app.storage import disk, paths

_BLOCK_MARK = re.compile(r"={3,}")


def key(title: str) -> str:
    return "".join(ch for ch in str(title or "").lower() if ch.isalnum())


def _file(team: str, client_id: str, case_id: str):
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id) / "set_aside.json"


def read(team: str, client_id: str, case_id: str) -> list[dict]:
    """What is set aside in the current round."""
    return [x for x in _all(team, client_id, case_id)
            if not rounds.is_earlier(team, client_id, case_id, x.get("at"))]


def _all(team: str, client_id: str, case_id: str) -> list[dict]:
    got = disk.read_json(_file(team, client_id, case_id), default=None)
    return [x for x in got if isinstance(x, dict) and x.get("key")] if isinstance(got, list) else []


def add(team: str, client_id: str, case_id: str, *, title: str, what: str = "", reason: str = "",
        by: str = "", source: str = "") -> list[dict]:
    k = key(title)
    if not k:
        return read(team, client_id, case_id)
    rows = [x for x in _all(team, client_id, case_id) if x["key"] != k]
    rows.append({"key": k, "title": str(title)[:300], "what": str(what)[:1000], "reason": str(reason).strip()[:500],
                 "by": by, "source": source, "at": datetime.now(timezone.utc).isoformat()})
    disk.write_json(_file(team, client_id, case_id), rows)
    return read(team, client_id, case_id)


def remove(team: str, client_id: str, case_id: str, title: str) -> list[dict]:
    was = _all(team, client_id, case_id)
    rows = [x for x in was if x["key"] != key(title)]
    if rows != was:
        disk.write_json(_file(team, client_id, case_id), rows)
    return read(team, client_id, case_id)


RULE = ("Do not raise these as queries again unless the facts about them have changed. If they have, "
        'raise it, start its title with "Changed: " and say what changed. This does not alter the result '
        "of any legal or compliance check.")


def block(rows: list[dict]) -> str:
    """What a run is told, so that these are not raised again. The words are the person's,
    so they cannot open or close a block of the instruction."""
    if not rows:
        return ""
    one = lambda s: _BLOCK_MARK.sub("==", " ".join(str(s or "").split()))       # noqa: E731
    lines = [f"- {one(x['title'])}" + (f": {one(x['what'])}" if x.get("what") else "")
             + (f" (set aside because: {one(x['reason'])})" if x.get("reason") else "") for x in rows]
    return "=== SET ASIDE BY THE PERSON ===\n" + RULE + "\n" + "\n".join(lines)


def apply(rows: list[dict], items: list[dict], title_of=lambda i: i.get("title")) -> bool:
    """An item that comes back under a title already set aside stays set aside."""
    held = {x["key"]: x for x in rows}
    changed = False
    for i in items or []:
        got = held.get(key(title_of(i)))
        if got and i.get("status", "open") == "open":
            i["status"], i["set_aside_reason"] = "dismissed", got.get("reason", "")
            changed = True
    return changed
