"""Answers about the practice and the adviser, held until they change.

A question marked `practice` is about the practice itself (its authorisations and
registrations), so one answer serves every client of that adviser. It is kept for the
adviser, told to their later runs with its date, and can be replaced or removed. Where a
client names no adviser it is kept for the team.
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.core.config import DEFAULT_FIRM
from app.services.set_aside import key
from app.storage import disk, paths
from app.storage.repositories import ClientRepo


def _file(team: str):
    return paths.team_dir(DEFAULT_FIRM, team) / "practice_answers.json"


def whose(team: str, client_id: str) -> str:
    """The adviser this client belongs to, so one adviser's answer is never used for another's."""
    client = ClientRepo(team).get(client_id)
    return str(getattr(client, "advisor_id", "") or "")


def _all(team: str) -> list[dict]:
    got = disk.read_json(_file(team), default=None)
    return [x for x in got if isinstance(x, dict) and x.get("key")] if isinstance(got, list) else []


def read(team: str, client_id: str) -> list[dict]:
    """The answers that hold for this client's adviser."""
    who = whose(team, client_id)
    return [x for x in _all(team) if x.get("who", "") == who]


def record(team: str, client_id: str, asks: list[dict], parts: dict, *, by: str) -> None:
    """Keep the answers given to the questions that are about the practice."""
    rows = {x["key"]: x for x in _all(team)}
    who = whose(team, client_id)
    changed = False
    for i, a in enumerate(asks or []):
        said = str((parts or {}).get(str(i)) or "").strip()
        words = key(a.get("ask"))
        k = f"{who}:{words}" if who else words
        if a.get("practice") and said and words and (rows.get(k) or {}).get("answer") != said:
            rows[k] = {"key": k, "who": who, "ask": a["ask"][:600], "answer": said[:2000], "by": by,
                       "at": datetime.now(timezone.utc).isoformat()}
            changed = True
    if changed:
        disk.write_json(_file(team), list(rows.values()))


def remove(team: str, k: str) -> None:
    disk.write_json(_file(team), [x for x in _all(team) if x["key"] != k])


def block(rows: list[dict]) -> str:
    if not rows:
        return ""
    one = lambda s: " ".join(str(s or "").replace("===", "==").split())      # noqa: E731
    return ("=== ABOUT THE PRACTICE, ANSWERED BEFORE ===\n"
            "The adviser's own statements about the practice, each with the date it was given. Use them, and do not "
            "ask them again unless something in this case shows one has changed or is out of date.\n"
            + "\n".join(f"- {one(x['ask'])} {one(x['answer'])} (answered {x['at'][:10]})" for x in rows))
