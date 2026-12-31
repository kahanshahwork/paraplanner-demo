"""
HTTP API. Thin controllers over the repositories. One router, grouped by tag.

EVERY REPOSITORY IS BUILT PER REQUEST, FROM THE SESSION'S TEAM.
They used to be module-level singletons, which was fine when one install meant
one user. It cannot survive teams: a shared object holds one team, and whichever
team happened to load first would serve everybody. Building them per request
from `user.team_id` means a handler physically cannot address another team's
folder — the team is never a parameter a caller can supply.

An owner has no team of their own. Owner-only views take an explicit team, and
anything that writes requires a real team, because data owned by nobody is data
no session can reach.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from typing import Optional

from app.services import roa_case, rounds
from app.models.domain import ClientCreate, CaseCreate, ClientStatus
from app.routers.auth import current_user
from app.services import auth as auth_svc
from app.storage.repositories import ClientRepo, CaseRepo, CCMRepo
from app.services.model_router import router as model_router

api = APIRouter(prefix="/api")


def _team_of(user, requested: Optional[str] = None) -> str:
    """The team this request works in — from the SESSION, never the URL.

    A member always gets their own, whatever they ask for. That is what makes a
    crafted request unable to cross teams.

    An owner belongs to no team, so one is resolved for them: whatever they last
    chose in this session, or the firm's first team. It used to be an error
    unless they named one, which meant the person who owns the firm was locked
    out of every client and case the moment a second team existed — while
    advisors kept working, because that endpoint handles owners separately. A
    confusing half-broken app rather than a clear refusal.
    """
    from app.services import auth as _auth
    return _auth.team_for_request(user, requested)    # the one shared copy of the rule


def _clients(user, team=None) -> ClientRepo:
    team_id = _team_of(user, team)
    return ClientRepo(team_id)


def _cases(user, team=None) -> CaseRepo:
    team_id = _team_of(user, team)
    return CaseRepo(team_id)


def _ccm(user, team=None) -> CCMRepo:
    team_id = _team_of(user, team)
    return CCMRepo(team_id)


# --------------------------------------------------------------- Advisors ----
# Advisors live in control.db now: an advisor belongs to exactly one team, and
# that constraint is what gives every client and case beneath them a team.

class AdvisorBody(BaseModel):
    name: str = Field(max_length=200)
    email: str = Field("", max_length=254)
    team_id: Optional[str] = Field(None, max_length=64)


@api.get("/advisors", tags=["advisors"])
def list_advisors(user=Depends(current_user)):
    return auth_svc.list_advisors(user)


@api.post("/advisors", tags=["advisors"])
def create_advisor(body: AdvisorBody, team: Optional[str] = None,
                   user=Depends(current_user)):
    if not user.can_manage_team:
        raise HTTPException(403, "only a team admin or the owner can add an advisor")
    # Resolved the same way as every other request. Reading body.team_id alone
    # meant an owner — who has no team of their own — had to name one in the
    # payload, so adding an advisor from the UI failed with "an advisor must
    # belong to a team" while every other screen worked.
    #
    # BUT body.team_id IS NOW READ, FOR AN OWNER, WHEN IT IS GIVEN. It was
    # declared on AdvisorBody and then ignored completely, so an owner choosing
    # a team got their OWN team instead — silently, with a 200 and a plausible
    # advisor record. Every advisor an owner created piled into one team, which
    # is why the firm looked unsegregated no matter how many teams existed.
    #
    # Validated against a real team rather than trusted: an unknown id would
    # otherwise create an advisor in a team that does not exist, visible to
    # nobody and deletable only from the database.
    chosen = (body.team_id or "").strip() if user.is_owner else ""
    if chosen:
        if not auth_svc.get_team(chosen):
            raise HTTPException(400, "that team does not exist")
        team_id = chosen
    else:
        team_id = _team_of(user, team if user.is_owner else None)
    return auth_svc.create_advisor(body.name, body.email, team_id)


@api.delete("/advisors/{advisor_id}", tags=["advisors"])
def delete_advisor(advisor_id: str, user=Depends(current_user)):
    advisor = auth_svc.get_advisor(advisor_id)
    if advisor is None:
        raise HTTPException(404, "advisor not found")
    if not user.may_see_team(advisor["team_id"]):
        raise HTTPException(404, "advisor not found")     # not 403 — do not confirm it exists
    if not user.can_manage_team:
        raise HTTPException(403, "only a team admin or the owner can remove an advisor")
    auth_svc.delete_advisor(advisor_id)
    return {"ok": True}


# ---------------------------------------------------------------- Clients ----
@api.get("/clients", tags=["clients"])
def list_clients(advisor_id: Optional[str] = None, team: Optional[str] = None,
                 all_teams: bool = False, user=Depends(current_user)):
    """Clients in one team, or — for an owner only — across every team.

    THE OWNER COULD NOT SEE THEIR OWN FIRM. Every list here is scoped by
    _team_of(), which resolves an owner to ONE team: whichever they last picked.
    So the person who owns the firm saw one slice of it with nothing on the page
    saying which slice, while list_advisors() had always returned every team's
    advisors — which meant the Advisors screen counted one team's clients
    against all teams' advisors and showed zero for everybody else's.

    all_teams IS OWNER ONLY, and the check is on the SESSION rather than on
    anything in the request. A team admin asking for it gets their own team, not
    an error: the scope is not theirs to widen, and a 403 would only tell a
    crafted request that the wider view exists.
    """
    if all_teams and user.is_owner:
        from app.services import auth as _auth
        out = []
        for t in _auth.list_teams():
            for c in ClientRepo(t["team_id"]).list(advisor_id):
                # The team travels ON the row. The caller is looking at several
                # teams at once and cannot infer it from the request any more.
                row = c.model_dump() if hasattr(c, "model_dump") else dict(c)
                row["team_id"] = t["team_id"]
                row["team_name"] = t["name"]
                out.append(row)
        return out
    return _clients(user, team).list(advisor_id)


@api.get("/recent-cases", tags=["cases"])
def recent_cases(limit: int = 5, team: Optional[str] = None, all_teams: bool = False,
                 user=Depends(current_user)):
    """The cases worked on most recently, newest first, with what was last done.

    Scoped like the client list: the session's own team, or every team for an
    owner who asks (`all_teams` is checked against the SESSION, so a member
    cannot widen it)."""
    from app.services import recent_work
    if all_teams and user.is_owner:
        teams = auth_svc.list_teams()
    else:
        team_id = _team_of(user, team)
        t = auth_svc.get_team(team_id) or {}
        teams = [{"team_id": team_id, "name": t.get("name")}]
    return {"cases": recent_work.recent_cases(teams, limit)}


@api.post("/clients", tags=["clients"])
def create_client(body: ClientCreate, team: Optional[str] = None, user=Depends(current_user)):
    return _clients(user, team).create(body)


@api.get("/clients/{client_id}", tags=["clients"])
def get_client(client_id: str, team: Optional[str] = None, user=Depends(current_user)):
    c = _clients(user, team).get(client_id)
    if not c:
        raise HTTPException(404, "client not found")
    return c


class ClientPatch(BaseModel):
    # TYPED LIKE THE RECORD IT CHANGES. `status` was a plain string, so a PATCH
    # with status "" (or anything but active/inactive) was WRITTEN to the client's
    # file -- and from then on every screen that read that client failed, until
    # somebody edited the file by hand. Found by tests/route_abuse_test.py.
    display_name: Optional[str] = Field(None, max_length=200)
    status: Optional[ClientStatus] = None
    mobile: Optional[str] = Field(None, max_length=60)
    email: Optional[str] = Field(None, max_length=254)

    @field_validator("status", mode="before")
    @classmethod
    def _no_lead(cls, v):
        return "active" if v == "lead" else v       # the retired status, as everywhere


@api.patch("/clients/{client_id}", tags=["clients"])
def update_client(client_id: str, body: ClientPatch, team: Optional[str] = None, user=Depends(current_user)):
    c = _clients(user, team).update(client_id, body.model_dump())
    if not c:
        raise HTTPException(404, "client not found")
    return c


# CLIENT AND CASE DELETION LIVE IN routers/backup.py.
#
# What used to be here was a plain delete: any signed-in member could remove a
# client and every case beneath it — the documents, the picture, the review, the
# advice record — with no owner check, no confirmation and no copy kept. It was
# also registered before the guarded version, so FastAPI matched it first and
# the guarded one would never have run.
#
# The replacements are owner-only, require the record's name to be typed, and
# write a backup before anything is removed. Deleting is now one path, and that
# path cannot skip the backup.


# ------------------------------------------------------------------ Cases ----
@api.get("/clients/{client_id}/cases", tags=["cases"])
def list_cases(client_id: str, team: Optional[str] = None, user=Depends(current_user)):
    return _cases(user, team).list(client_id)


@api.post("/clients/{client_id}/cases", tags=["cases"])
def create_case(client_id: str, body: CaseCreate, team: Optional[str] = None, user=Depends(current_user)):
    if body.client_id != client_id:
        raise HTTPException(400, "client_id mismatch")
    # The client must exist. Writing a case for one that does not would build a
    # folder tree named after whatever the caller sent (0.7.22).
    if not _clients(user, team).get(client_id):
        raise HTTPException(404, "client not found")
    return _cases(user, team).create(body)


@api.get("/clients/{client_id}/cases/{case_id}", tags=["cases"])
def get_case(client_id: str, case_id: str, team: Optional[str] = None, user=Depends(current_user)):
    c = _cases(user, team).get(client_id, case_id)
    if not c:
        raise HTTPException(404, "case not found")
    return c


# Case deletion is in routers/backup.py — owner only, name typed to confirm,
# and a backup written before anything goes. See the note above.


# -------------------------------------------------------------------- CCM ----
@api.get("/clients/{client_id}/cases/{case_id}/ccm", tags=["ccm"])
def get_ccm(client_id: str, case_id: str, team: Optional[str] = None, user=Depends(current_user)):
    data = _ccm(user, team).get_current(client_id, case_id)
    from app.routers.extraction import tables_meta
    return {
        "version": _ccm(user, team).get_version(client_id, case_id),
        "ccm": data,
        # state of each attached spreadsheet and the size budget (see ccm_tables)
        "tables_meta": tables_meta(_team_of(user, team), client_id, case_id, data),
    }


class CCMSave(BaseModel):
    ccm: dict


@api.put("/clients/{client_id}/cases/{case_id}/ccm", tags=["ccm"])
def save_ccm(client_id: str, case_id: str, body: CCMSave, team: Optional[str] = None, user=Depends(current_user)):
    # Attached spreadsheets are the app's data: whatever the browser sends back is
    # replaced by the stored version (by id), and an id the app never stored is
    # dropped. Sending fewer tables is the person removing them, and is honoured.
    from app.routers.extraction import canonical_tables_for_save
    # The case must exist. The file writer creates any missing folder, so a save to
    # a client/case that was never made used to build a folder tree named after
    # whatever the caller sent -- a stray folder on Linux, a 500 on Windows (0.7.22).
    if not _cases(user, team).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    ccm = canonical_tables_for_save(_team_of(user, team), client_id, case_id, body.ccm)
    if roa_case.linked(_team_of(user, team), client_id, case_id):
        ccm = roa_case.marks_on_save(_ccm(user, team).get_current(client_id, case_id), ccm)
    rounds.on_save(_team_of(user, team), client_id, case_id, body.ccm)
    version = _ccm(user, team).save(client_id, case_id, ccm)
    return {"version": version}


# ----------------------------------------------------------------- Models ----
# The model endpoints moved to routers/models.py so listing, live catalog
# verification and health probing sit together. Nothing is registered here any
# more — /api/models is served there.
