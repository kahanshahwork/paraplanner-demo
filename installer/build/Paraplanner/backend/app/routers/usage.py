"""
The usage page's API.

WHO SEES WHAT
  Owner        — the whole firm, every team, every member, and may drill into
                 any one team.
  Team admin   — their own team, and the members in it.
  Member       — their own team's totals and their own line within it.

A member seeing their team's total is deliberate. Usage here is a shared
resource: knowing that Initial Review costs 166,000 tokens a run is what stops
somebody re-running it four times to see if the wording changes. Hiding it
teaches nobody anything.

WHAT NOBODY SEES. Client names, case names, documents. The ledger never held
them — same allowlist as the outbound events — so there is nothing here to
withhold.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional

from app.routers.auth import current_user
from app.services import auth as auth_service
from app.services import usage

usage_router = APIRouter(prefix="/api/usage", tags=["usage"])

# A window, not a free-form range. Three choices cover what anyone actually
# asks — this week, this month, this quarter — and an arbitrary date picker is
# a lot of surface for a question nobody has asked yet.
ALLOWED_DAYS = (7, 30, 90)


def _days(days: int) -> int:
    return days if days in ALLOWED_DAYS else 30


def _scope(user, requested_team: Optional[str]) -> Optional[str]:
    """Which team this person may look at. None means the whole firm.

    An owner asking for a specific team gets it; an owner asking for nothing
    gets everything. Anyone else is pinned to their own team whatever they send,
    which is the same rule the rest of the app uses — the session decides, not
    the URL.
    """
    if user.is_owner:
        return requested_team or None
    if requested_team and requested_team != user.team_id:
        raise HTTPException(403, "you can only see your own team's usage")
    return user.team_id


@usage_router.get("")
def get_usage(days: int = Query(30), team: Optional[str] = None,
              user=Depends(current_user)):
    """Everything the page needs, in one request.

    One call rather than six: the page shows all of this at once, and six
    round trips would mean six separate loading states for a screen that is
    reading a local SQLite file in a few milliseconds.
    """
    d = _days(days)
    team_id = _scope(user, team)

    firm_name = None
    try:
        from app.core import settings as st
        firm_name = st.get("PP_FIRM_NAME") or None
    except Exception:                               # noqa: BLE001
        pass

    payload = {
        "days": d,
        "scope": "team" if team_id else "firm",
        "team_id": team_id,
        "firm_name": firm_name,
        "activities": usage.by_activity(d, team_id),
        # NO MODELS. Removing the tab from the screen was not enough — the names
        # still travelled in this response and were one devtools tab away. A
        # firm buys an outcome, not a router: naming the model tells them what
        # is behind the product, roughly what it costs to run, and that they
        # could buy it directly.
        "daily": usage.daily(d, team_id),
        "members": usage.by_member(d, team_id),
        "failures": usage.recent_failures(d, 20, team_id),
    }

    if team_id:
        rows = [t for t in usage.by_team(d) if t["team_id"] == team_id]
        payload["totals"] = rows[0] if rows else usage.firm_totals(d)
        payload["teams"] = []
        payload["team_name"] = rows[0]["name"] if rows else team_id
    else:
        payload["totals"] = usage.firm_totals(d)
        payload["teams"] = usage.by_team(d)

    # Only an owner can switch scope, so only an owner is offered the list.
    payload["can_pick_team"] = bool(user.is_owner)
    if user.is_owner:
        payload["all_teams"] = [
            {"team_id": t["team_id"], "name": t["name"]}
            for t in auth_service.list_teams()
        ]
    return payload
