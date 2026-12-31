"""The shared case space with an adviser. See services/adviser_share.py."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routers.auth import current_user
from app.services import adviser_share
from app.storage.repositories import CaseRepo

adviser_share_router = APIRouter(prefix="/api", tags=["adviser-share"])


def _team(user, requested: Optional[str]) -> str:
    from app.services import auth
    return auth.team_for_request(user, requested)


def _case(user, team, client_id, case_id) -> str:
    team_id = _team(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    return team_id


def _do(fn, *a, **k):
    try:
        return fn(*a, **k)
    except adviser_share.ShareError as e:
        raise HTTPException(400, str(e))


class Invite(BaseModel):
    adviser: str = Field(min_length=1, max_length=100)
    store: str = Field("", max_length=2000)


class Peer(BaseModel):
    peer: str = Field(max_length=80)


class Share(BaseModel):
    enabled: bool
    peer: str = Field("", max_length=80)
    queries: list[str] = []
    documents: list[str] = []
    progress: bool = False


@adviser_share_router.get("/clients/{client_id}/cases/{case_id}/share")
def get_share(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    return _do(adviser_share.overview, team_id, client_id, case_id)


@adviser_share_router.put("/clients/{client_id}/cases/{case_id}/share")
def set_share(client_id: str, case_id: str, body: Share, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    _do(adviser_share.configure, team_id, client_id, case_id, enabled=body.enabled, peer=body.peer,
        queries_=body.queries, documents_=body.documents, progress=body.progress, by=user.name)
    return _do(adviser_share.overview, team_id, client_id, case_id)


@adviser_share_router.post("/clients/{client_id}/cases/{case_id}/share/sync")
def sync_share(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    problems = _do(adviser_share.sync, team_id)["problems"] if adviser_share.helper() else []
    return {**_do(adviser_share.overview, team_id, client_id, case_id), "problems": problems}


@adviser_share_router.post("/clients/{client_id}/cases/{case_id}/share/received/{file_id}/add")
def add_file(client_id: str, case_id: str, file_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    name = _do(adviser_share.add_received, team_id, client_id, case_id, file_id, by=user.name)
    return {"name": name}


@adviser_share_router.post("/adviser-share/invite")
def invite(body: Invite, user=Depends(current_user), team: Optional[str] = None):
    return {"invite": _do(adviser_share.invite, _team(user, team), body.adviser, body.store)}


@adviser_share_router.post("/adviser-share/confirm")
def confirm(body: Peer, user=Depends(current_user), team: Optional[str] = None):
    _do(adviser_share.run, _team(user, team), "confirm", {"peer": body.peer})
    return {"ok": True}


@adviser_share_router.post("/adviser-share/remove")
def remove(body: Peer, user=Depends(current_user), team: Optional[str] = None):
    _do(adviser_share.run, _team(user, team), "remove", {"peer": body.peer})
    return {"ok": True}
