"""What has been answered, part by part.

A matter may put several questions. Each is answered on its own, and the matter is
answered only when every one is. A matter may also lean on a question asked under another
(`asked_in`): it is answered when that one is, and its own questions too.
"""
from __future__ import annotations


def compose(asks: list[dict], parts: dict) -> str:
    """The saved words: the answers given so far, each with its question where several were put."""
    said = [(a["ask"], str(parts.get(str(i)) or "").strip()) for i, a in enumerate(asks or [])]
    if len(said) <= 1:
        return said[0][1] if said else str(parts.get("0") or "").strip()
    return "\n".join(f"{q} {s}" for q, s in said if s)


def remaining(item: dict) -> list[dict]:
    """The questions of a matter that have no answer yet. A matter answered in one go
    (an older record, or the person's own words) has none left."""
    asks = item.get("asks") or []
    parts = item.get("parts")
    if not parts:
        return [] if str(item.get("resolution") or item.get("answer") or "").strip() else asks
    return [a for i, a in enumerate(asks) if not str(parts.get(str(i)) or "").strip()]


def still_open(item: dict) -> bool:
    """Not set aside, and something in it still waits."""
    if item.get("status", "open") != "open":
        return False
    return bool(item.get("partial")) or not str(item.get("resolution") or "").strip()


def set_parts(item: dict, given: dict) -> tuple[str, bool]:
    """Add answers to some of a matter's questions. Returns the saved words and whether
    every question now has one. An empty value takes that answer back."""
    parts = {str(k): str(v).strip()[:4000] for k, v in (item.get("parts") or {}).items()}
    for k, v in (given or {}).items():
        parts[str(k)] = str(v or "").strip()[:4000]
    parts = {k: v for k, v in parts.items() if v}
    item["parts"] = parts
    asks = item.get("asks") or []
    complete = bool(parts) and all(parts.get(str(i)) for i in range(max(len(asks), 1)))
    return compose(asks, parts), complete


def _id(item: dict) -> str:
    return str(item.get("finding_id") or item.get("confirmation_id") or "")


def link(review: dict) -> None:
    """Keep only links that lead to a question that really is there."""
    items = [*review.get("findings", []), *review.get("confirmations", [])]
    asking = {_id(i) for i in items if i.get("asks") or i.get("asked_as")}
    for i in items:
        said = i.get("asked_in")
        said = said if isinstance(said, list) else [said] if said else []
        kept = [str(x) for x in said if str(x) in asking and str(x) != _id(i)]
        if kept:
            i["asked_in"] = list(dict.fromkeys(kept))
        else:
            i.pop("asked_in", None)


def settle(review: dict) -> None:
    """Carry an answer to the matters that lean on it, and take it back when it is."""
    items = [*review.get("findings", []), *review.get("confirmations", [])]
    by_id = {_id(i): i for i in items}

    def done(i):
        return bool(str(i.get("resolution") or "").strip()) and not i.get("partial")

    for _ in range(3):                      # a link to a linked matter settles too
        for d in items:
            hosts = [by_id[x] for x in d.get("asked_in") or [] if x in by_id]
            if not hosts or d.get("status") == "dismissed":
                continue
            ready = all(done(h) for h in hosts)
            own_done = bool(d.get("asks")) and not remaining(d)
            if d.get("asks"):
                if d.get("parts") or d.get("resolution"):
                    d["partial"] = not (ready and own_done)
                    d["status"] = "open" if d["partial"] else "resolved"
            elif ready:
                d["resolution"] = "\n".join(
                    f"Answered with “{h.get('title') or h.get('asked_as')}”: {h['resolution']}" for h in hosts)
                d["status"], d["answered_with"] = "resolved", True
            elif d.get("answered_with"):
                d.pop("resolution", None)
                d.pop("answered_with", None)
                d["status"] = "open"
