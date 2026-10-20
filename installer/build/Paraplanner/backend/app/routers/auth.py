"""
Login, logout, and account management.

THE FIRST ACCOUNT IS THE AWKWARD ONE. Somebody has to create the first user, and
at that moment there is nobody to authorise them. So /auth/signup works only
while the users table is EMPTY and seals itself permanently once anyone exists.
Any looser rule and whoever reaches the app first over the office network can
make themselves an owner.

SESSIONS TRAVEL IN AN HTTP-ONLY COOKIE. Not in a header the page has to attach,
because a token JavaScript can read is a token any injected script can steal,
and not in the URL, because URLs end up in logs and browser history.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from typing import Optional

from app.services import auth
from app.services import legal as _legal
from app.storage import db

log = logging.getLogger("paraplanner.auth")

auth_router = APIRouter(prefix="/api/auth", tags=["auth"])

# The cookie's NAME belongs to the channel. Browsers key cookies by host and not by
# port, so the live app on :8000 and the demo app on :8001 would share one
# "pp_session" and signing in to either would sign the other out. Live keeps the
# original name, so existing sign-ins survive.
from app import channel as _channel  # noqa: E402
COOKIE_NAME = _channel.current().cookie_name


# --------------------------------------------------------------------------- #
# The dependency every protected route uses
# --------------------------------------------------------------------------- #

def current_user(pp_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME)) -> auth.User:
    """The logged-in user, or 401.

    Every route that touches firm data depends on this, and takes the team from
    what it returns. No route reads a team from the URL or the body — that is
    what makes cross-team access impossible rather than merely checked.
    """
    user = auth.user_for_token(pp_session or "")
    if user is None:
        raise HTTPException(401, "not signed in")

    # THE LEASE LOCK LIVES HERE AND NOWHERE ELSE. Every route that touches firm
    # data already depends on current_user, so one check closes the whole app —
    # rather than a per-router check that a new router could forget to add.
    #
    # 403 and not 401: the session is perfectly valid, and saying "not signed
    # in" would send them round a sign-in loop that could never succeed. The
    # front end shows the detail text as a lock screen.
    from app.services import lease as _lease

    if _lease.is_locked():
        # The header is what lets the browser tell this apart from an ordinary
        # "only the owner can do that" 403. Both are 403s and both carry text;
        # only this one should end the session. Without the marker the front
        # end would have to match on the message wording, which would break the
        # first time anyone reworded it.
        raise HTTPException(403, _lease.lock_message(),
                            headers={"X-ParaIQ-Locked": "1"})

    return user


def require_owner(user: auth.User = Depends(current_user)) -> auth.User:
    if not user.is_owner:
        raise HTTPException(403, "only the firm owner can do this")
    return user


def require_team_admin(user: auth.User = Depends(current_user)) -> auth.User:
    if not user.can_manage_team:
        raise HTTPException(403, "you do not manage this team")
    return user


# --------------------------------------------------------------------------- #
# Bodies
# --------------------------------------------------------------------------- #

class SignupBody(BaseModel):
    username: str
    password: str
    display_name: str = ""
    firm_name: str = ""


class LoginBody(BaseModel):
    username: str
    password: str


class NewUserBody(BaseModel):
    username: str
    password: str
    display_name: str = ""
    role: str = "member"
    team_id: Optional[str] = None


class NewTeamBody(BaseModel):
    name: str


class PasswordBody(BaseModel):
    password: str


class OwnPasswordBody(BaseModel):
    current_password: str
    new_password: str


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@auth_router.get("/state")
def state(pp_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME)):
    """What the login screen needs before anyone has signed in.

    `needs_setup` is what tells the UI to show signup instead of login. Safe to
    expose unauthenticated: it reveals only whether this install has ever been
    used, which anyone reaching a blank install already knows.
    """
    from app.services import activation as _act
    user = auth.user_for_token(pp_session or "")
    licensed = _act.is_activated()
    return {
        "needs_setup": not db.has_any_user(),
        # WHAT THE SCREEN SHOWS FIRST. An unlicensed install must ask for a
        # licence key, not for a username — signing up on a machine with no
        # configuration produces an account that can open an app which cannot
        # do anything, and no explanation of why.
        "needs_activation": not licensed,
        "licensed": licensed,
        # The firm name is chosen by us when the licence is issued, and comes
        # down with activation. Shown here so the person setting the machine up
        # can confirm they were given the right key before creating an account.
        "firm": _act.state().get("firm"),
        # Which app this is, so the screen can say DEMO when it is not live.
        "channel": _channel.current().channel,
        "channel_label": _channel.current().label,
        "signed_in": user is not None,
        # SHOWN ON EVERY SCREEN, SIGNED IN OR NOT: who owns this software.
        "copyright": _legal.copyright_line(),
        # True while the password in use is a temporary one an owner or team
        # admin set; the screen holds the person at "choose your own".
        "must_change_password": bool(user and user.must_change),
        # The terms in force and whether THIS person has accepted that version.
        # None before sign-in: acceptance belongs to a person, not to a PC.
        "terms": None if user is None else _legal.status_for(user.user_id),
        "user": None if user is None else {
            "user_id": user.user_id, "username": user.username,
            "display_name": user.display_name, "role": user.role,
            "team_id": user.team_id,
            "active_team_id": auth.resolve_team(user),
        },
    }


@auth_router.post("/signup")
def signup(body: SignupBody, response: Response):
    """Create the first owner. Works once, on a blank install, then never again."""
    if db.has_any_user():
        raise HTTPException(409, "this installation is already set up — sign in instead")

    # NO LICENCE, NO ACCOUNT. This is the gate the whole change exists for.
    # Previously a blank install would happily create an owner, a team and a
    # working-looking app on a machine that had never been licensed, and the
    # first sign that anything was wrong came when a run failed. Refusing here
    # means an unlicensed machine can do exactly one thing — activate.
    from app.services import activation as _act
    if not _act.is_activated():
        raise HTTPException(
            403, "this installation has not been activated yet — enter the "
                 "licence key you were sent before creating an account")
    try:
        user = auth.create_user(body.username, body.password,
                                body.display_name or body.username,
                                role="owner", team_id=None)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    # THE FIRM NAME IS NO LONGER TYPED HERE. It arrives with the licence, so
    # what a firm sees on their dashboard and what we see on ours are the same
    # string by construction rather than by someone typing carefully. A
    # submitted firm_name is ignored rather than rejected: older browsers with
    # a cached copy of the sign-up page still send one, and failing their
    # signup over a field we no longer want would be a poor trade.
    from app.core import settings as st
    firm_name = str(st.get("PP_FIRM_NAME", "") or "").strip()

    # THE OWNER'S OWN TEAM, CREATED HERE AND ASSIGNED TO THEM.
    #
    # This used to create a team named after the firm — "Bridge Point
    # Consultancy" — that the owner was deliberately NOT put in. The result read
    # as nonsense on screen: a firm containing one team the owner did not belong
    # to, and an owner whose team column showed a dash. It also meant the
    # owner's own clients and cases were filed under a team they were not in.
    #
    # An owner is a team of one. The team is named after them, they are in it,
    # and adding staff means adding new teams beside it rather than reinterpreting
    # this one.
    #
    # Still created rather than left to the owner, because everything —
    # advisors, clients, cases, chat — is team-scoped: an owner with no team has
    # an app where nothing can be created and no visible explanation, since the
    # failure only appears in the browser console.
    try:
        owner_team = auth.create_team(body.display_name or body.username)
        auth.set_user_team(user.user_id, owner_team["team_id"])

        # PUSHED AFTER THE TEAM EXISTS, AND THE ORDERING IS THE POINT. The
        # roster used to be sent as a side effect of saving the firm name, which
        # happened BEFORE any team was created — so the very first roster the
        # control plane ever received listed zero teams, and nothing sent
        # another until somebody restarted the app. On a host the whole office
        # works through, "restart the app" means "not today", which is why a
        # newly signed-up firm appeared on the dashboard as a name with nothing
        # under it.
        from app.services import telemetry
        telemetry.push_roster_soon()
    except Exception as exc:                       # noqa: BLE001
        # A failure here must not cost them the account they just created. They
        # can add a team from Teams & users; a signup that half-succeeded and
        # rolled back would be far worse.
        log.warning("could not create the owner's team: %s", exc)

    token = auth.login(body.username, body.password)
    _set_cookie(response, token)
    return {"ok": True, "user_id": user.user_id, "role": user.role}


def _who(request: Request):
    """Where a request came from, as little as is useful: address and browser."""
    client = request.client
    return (client.host if client else ""), request.headers.get("user-agent", "")


@auth_router.post("/login")
def login(body: LoginBody, response: Response, request: Request):
    token = auth.login(body.username, body.password)
    ip, ua = _who(request)
    if token is None:
        # Counted, never named: the username that was tried is not recorded
        # anywhere, here or on the control plane.
        from app.services import fleet
        fleet.record_login_failed(ip, ua)
        # One message for a wrong name and a wrong password. Telling them apart
        # turns a password guess into a two-step problem.
        raise HTTPException(401, "incorrect username or password")
    _set_cookie(response, token)
    user = auth.user_for_token(token)
    from app.services import fleet
    fleet.record_login(user, ip, ua, request.headers.get("x-paraiq-ui"))
    return {"ok": True, "must_change_password": user.must_change,
            "user": {"username": user.username, "role": user.role,
                     "display_name": user.display_name,
                     "team_id": user.team_id}}


@auth_router.post("/logout")
def logout(response: Response, pp_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME)):
    if pp_session:
        try:
            who = auth.user_for_token(pp_session)
            if who is not None:
                from app.services import fleet
                fleet.record_ops("session.logout", team_id=who.team_id,
                                 user_id=who.user_id, role=who.role)
        except Exception:                          # noqa: BLE001
            pass
        auth.logout(pp_session)
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


class ActiveTeamBody(BaseModel):
    team_id: Optional[str] = None


@auth_router.post("/active-team")
def set_active_team(body: ActiveTeamBody, response: Response,
                    pp_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
                    user: auth.User = Depends(current_user)):
    """Choose which team an owner is working in.

    Owner only, because everyone else has exactly one team and letting them set
    this would be a way to ask for another. The team is checked to exist before
    it is stored, so a stale id from an old browser tab cannot leave a session
    pointing at a team that was deleted.
    """
    if not user.is_owner:
        raise HTTPException(403, "only the firm owner works across teams")
    if body.team_id and auth.get_team(body.team_id) is None:
        raise HTTPException(404, "no such team")
    auth.set_active_team(pp_session or "", body.team_id)
    return {"ok": True, "team_id": body.team_id}


@auth_router.get("/me")
def me(user: auth.User = Depends(current_user)):
    effective = auth.resolve_team(user)
    team = auth.get_team(effective) if effective else None
    return {"user_id": user.user_id, "username": user.username,
            "display_name": user.display_name, "role": user.role,
            "team_id": user.team_id,
            # What the app is ACTUALLY reading right now. For an owner that is
            # not their own team — they have none — so the UI needs it named
            # explicitly or they cannot tell whose data is on screen.
            "active_team_id": effective,
            "active_team_name": team["name"] if team else None}


# ---- teams ----------------------------------------------------------------

@auth_router.get("/structure")
def get_structure(days: int = 30, user: auth.User = Depends(current_user)):
    """The firm, its teams, and who is in each — in one call.

    WHY ONE CALL AND NOT THREE. The Teams & users screen used to fetch teams and
    users separately and show them as two flat lists side by side, leaving the
    reader to join them by eye on a "team" column. The structure is a tree and
    it is now sent as one, so every place that displays it — this app and the
    supplier's panel — shows the same shape rather than each inventing its own.

    Scoped by role the same way the flat endpoints were: an owner sees the whole
    firm, anyone else sees only their own team.
    """
    from app.services import usage as _usage

    teams = auth.list_teams()
    people = auth.list_users(user)

    if not user.is_owner:
        teams = [t for t in teams if t["team_id"] == user.team_id]

    try:
        spend = _usage.by_team_and_task(days)
    except Exception as exc:                        # noqa: BLE001
        # Usage is decoration here. A firm must still be able to manage its
        # people when the ledger cannot be read.
        log.warning("could not read per-team usage: %s", exc)
        spend = {}

    by_team: dict = {}
    for p in people:
        by_team.setdefault(p.get("team_id"), []).append(p)

    out = []
    for t in teams:
        tid = t["team_id"]
        out.append({
            **t,
            "people": by_team.get(tid, []),
            "usage": spend.get(tid, {}),
            # Marks the owner's own team of one, so it can be shown first and
            # labelled rather than looking like an oddly named ordinary team.
            "is_owner_team": any(m.get("role") == "owner"
                                 for m in by_team.get(tid, [])),
        })

    # Anyone left over: accounts created before owners had teams, which really
    # do belong to no team. Shown rather than hidden — a person who exists but
    # appears nowhere is the kind of thing that gets noticed a year later.
    orphans = by_team.get(None, [])

    from app.core import settings as st
    return {
        "firm": str(st.get("PP_FIRM_NAME", "") or "").strip() or "This firm",
        "teams": out,
        "unassigned": orphans,
        "days": days,
    }


@auth_router.get("/teams")
def get_teams(user: auth.User = Depends(current_user)):
    if user.is_owner:
        return auth.list_teams()
    return [t for t in auth.list_teams() if t["team_id"] == user.team_id]


@auth_router.post("/teams")
def post_team(body: NewTeamBody, user: auth.User = Depends(require_owner)):
    try:
        return auth.create_team(body.name)
    except Exception as exc:                        # noqa: BLE001
        if "UNIQUE" in str(exc):
            raise HTTPException(409, f"a team called '{body.name}' already exists") from exc
        raise HTTPException(400, str(exc)) from exc


# ---- users ----------------------------------------------------------------

@auth_router.get("/users")
def get_users(user: auth.User = Depends(current_user)):
    return auth.list_users(user)


@auth_router.post("/users")
def post_user(body: NewUserBody, user: auth.User = Depends(require_team_admin)):
    team_id = body.team_id
    role = body.role

    if not user.is_owner:
        # A team admin can only ever add to their OWN team, and can never mint
        # an owner. Taking the team from the session rather than the body is
        # what stops a crafted request planting a user in another team.
        team_id = user.team_id
        if role == "owner":
            raise HTTPException(403, "only the firm owner can create another owner")
    try:
        created = auth.create_user(body.username, body.password,
                                   body.display_name or body.username, role, team_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    from app.services import fleet
    fleet.record_change("user.create", user=user,
                        detail={"role": created.role})
    return {"user_id": created.user_id, "username": created.username,
            "role": created.role, "team_id": created.team_id}


@auth_router.post("/users/{user_id}/status")
def post_status(user_id: str, status: str,
                user: auth.User = Depends(require_team_admin)):
    target = auth.get_user(user_id)
    if target is None:
        raise HTTPException(404, "no such user")
    if not user.may_see_team(target.team_id) and not user.is_owner:
        raise HTTPException(403, "that user is not in your team")
    if target.user_id == user.user_id:
        raise HTTPException(400, "you cannot disable your own account")
    if status not in ("active", "disabled"):
        raise HTTPException(400, "status must be active or disabled")
    auth.set_user_status(user_id, status)
    from app.services import fleet
    fleet.record_change("user.status", user=user, detail={"to": status})
    return {"ok": True}


@auth_router.post("/users/{user_id}/password")
def post_password(user_id: str, body: PasswordBody,
                  user: auth.User = Depends(current_user)):
    """Change a password. Yours always; someone else's only if you manage them."""
    if user_id != user.user_id:
        if not user.can_manage_team:
            raise HTTPException(403, "you cannot change another user's password")
        target = auth.get_user(user_id)
        if target is None:
            raise HTTPException(404, "no such user")
        if not user.is_owner and target.team_id != user.team_id:
            raise HTTPException(403, "that user is not in your team")
    # A password somebody ELSE chose is temporary: the person must replace it
    # with their own before the app opens. Your own is never temporary.
    other = user_id != user.user_id
    try:
        auth.set_password(user_id, body.password, must_change=other)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    from app.services import fleet
    fleet.record_change("user.password", user=user, detail={"self": not other})
    return {"ok": True, "temporary": other}


@auth_router.post("/password/change")
def change_own_password(body: OwnPasswordBody,
                        pp_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
                        user: auth.User = Depends(current_user)):
    """Choose your own password. Needs the one you have now (a temporary one, if
    that is what an owner gave you). Keeps this session; ends your others."""
    try:
        auth.change_own_password(user.user_id, body.current_password,
                                 body.new_password, keep_token=pp_session)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    from app.services import fleet
    fleet.record_change("user.password", user=user, detail={"self": True})
    return {"ok": True}


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME, token,
        httponly=True,          # unreadable from JavaScript
        samesite="lax",
        # NOT secure=True. This runs over plain HTTP on an office LAN, and a
        # secure cookie would simply never be sent — locking every user out
        # with no visible reason. Revisit if this ever gets a TLS front.
        secure=False,
        max_age=db.SESSION_DAYS * 24 * 3600,
        path="/",
    )
