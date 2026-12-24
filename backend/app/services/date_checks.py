"""Facts that can be checked against each other and against their own date, by arithmetic.

No model is asked. A query is raised only where the client picture itself holds what is
needed to show it; where it does not say when a value was stated, nothing is assumed.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

_DOB = re.compile(r"\bdate of birth\b|\bbirth date\b|\bdob\b", re.I)
_AGE = re.compile(r"\bage\b", re.I)
# An age that is about something else: a plan, a rule or a date to come.
_NOT_NOW = re.compile(r"retire|preserv|pension|target|goal|until|\bat\b|\bby\b|finish|stop|expir|cease|limit|entry|next", re.I)
# A figure that is history by nature, so its age says nothing.
_HISTORY = re.compile(r"purchase|original|cost base|acquir|opened|started|commenced|lodged|previous|prior|last year|\b20\d\d\b", re.I)
STALE_DAYS = 366


def _day(value) -> Optional[date]:
    m = re.match(r"\s*(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    if not m:
        return None
    try:
        return date(*map(int, m.groups()))
    except ValueError:
        return None


def _age_on(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _stated(p: dict) -> Optional[date]:
    days = [_day(x.get("as_at")) for x in p.get("provenance") or [] if isinstance(x, dict)]
    return max((d for d in days if d), default=None)


def _say(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def _finding(fid: str, title: str, query: str, holds: list, why: str, params: list, severity: str) -> dict:
    return {"finding_id": fid, "title": title, "query": query, "holds": holds, "missing_items": [], "why": why,
            "from": "The client.", "form": "", "status": "open", "severity": severity, "kind": "conflict",
            "group": "conflicts", "checked_by": "app", "refers_to": {"parameters": params, "narratives": [], "observations": []}}


def findings(ccm: dict, today: Optional[date] = None) -> list[dict]:
    today = today or date.today()
    if not isinstance(ccm, dict):
        return []
    params = [p for a in ccm.get("areas") or [] if isinstance(a, dict)
              for p in a.get("parameters") or [] if isinstance(p, dict)]
    names = {s.get("subject_id"): s.get("display_name") or "this person" for s in ccm.get("subjects") or []}
    born, out = {}, []
    for s in ccm.get("subjects") or []:
        if _day(s.get("date_of_birth")):
            born[s.get("subject_id")] = (_day(s["date_of_birth"]), None)
    for p in params:
        if _DOB.search(str(p.get("label") or "")) and _day(p.get("value")):
            born[p.get("owner")] = (_day(p["value"]), p.get("param_id"))
    for p in params:
        label = str(p.get("label") or "")
        if p.get("owner") not in born or p.get("status") != "established" or not _AGE.search(label) or _NOT_NOW.search(label):
            continue
        try:
            said = int(float(str(p.get("value")).split()[0]))
        except (ValueError, IndexError):
            continue
        dob, dob_id = born[p["owner"]]
        stated = _stated(p)
        # With no date for the recorded age, only an age nobody could yet have reached is wrong.
        wrong = said != _age_on(dob, stated) if stated else (said > _age_on(dob, today) or said < 0)
        if not wrong:
            continue
        who = names.get(p["owner"], "this person")
        worked = (f"On {_say(stated)} the date of birth makes the age {_age_on(dob, stated)}." if stated
                  else f"Today the date of birth makes the age {_age_on(dob, today)}.")
        out.append(_finding(f"chk_age_{p.get('param_id')}", f"Age and date of birth do not agree: {who}",
                            f"Which is right for {who}: the date of birth of {_say(dob)}, or the recorded age of {said}?",
                            [f"Recorded age: {said}.", f"Date of birth: {_say(dob)}.", worked],
                            "Age decides eligibility, limits and projections.",
                            [x for x in (p.get("param_id"), dob_id) if x], "blocking"))
    old = []
    for p in params:
        stated = _stated(p)
        if (p.get("status") == "established" and str(p.get("unit") or "").upper() in ("AUD", "PERCENT") and stated
                and (today - stated).days > STALE_DAYS and not _HISTORY.search(str(p.get("label") or ""))):
            old.append((p, stated))
    if old:
        def shown(p):
            v = p.get("value")
            if str(p.get("unit")).upper() == "AUD" and isinstance(v, (int, float)):
                return f"${v:,.2f}".removesuffix(".00")
            return f"{v}%" if str(p.get("unit")).lower() == "percent" else str(v)
        out.append(_finding("chk_stale", "Figures more than a year old",
                            "Please send current statements for the figures listed here.",
                            [f"{p.get('label')}: {shown(p)}, as at {_say(d)}." for p, d in old],
                            "Balances, rates and premiums change. Advice must rest on current figures.",
                            [p.get("param_id") for p, _ in old if p.get("param_id")], "attention"))
    return out


def merge(review: dict, ccm: dict, today: Optional[date] = None) -> bool:
    """Bring a review's arithmetic checks up to date. What the person did with one is kept;
    one that no longer holds, and was never touched, goes."""
    held = review.setdefault("findings", [])
    was = {f.get("finding_id"): f for f in held if f.get("checked_by") == "app"}
    now = findings(ccm, today)
    for f in now:
        old = was.get(f["finding_id"])
        if old:
            f.update({k: old[k] for k in ("status", "resolution", "answered_at", "set_aside_reason", "edited_at") if k in old})
    kept = [f for f in was.values() if f["finding_id"] not in {x["finding_id"] for x in now}
            and (f.get("status") != "open" or f.get("resolution"))]
    fresh = [f for f in held if f.get("checked_by") != "app"] + now + kept
    if fresh == held:
        return False
    review["findings"] = fresh
    return True
