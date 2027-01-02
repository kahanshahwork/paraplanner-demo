"""Sending to an adviser. See services/adviser_share.py."""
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
    store: str = Field("", max_length=2000)          # a folder, for testing on one PC
    endpoint: str = Field("", max_length=300)        # or Cloudflare R2: these four
    bucket: str = Field("", max_length=100)
    key_id: str = Field("", max_length=200)
    secret: str = Field("", max_length=200)


class Peer(BaseModel):
    peer: str = Field(max_length=80)


class Send(BaseModel):
    peer: str = Field("", max_length=80)
    queries: list[str] = []
    documents: list[str] = []
    drafts: list[str] = []
    ccm: bool = False
    progress: Optional[bool] = None


class Auto(BaseModel):
    peer: str = Field("", max_length=80)
    ccm: bool


@adviser_share_router.get("/clients/{client_id}/cases/{case_id}/share")
def get_share(client_id: str, case_id: str, only: Optional[str] = None, user=Depends(current_user),
              team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    return _do(adviser_share.overview, team_id, client_id, case_id, only)


@adviser_share_router.post("/clients/{client_id}/cases/{case_id}/share/send")
def send(client_id: str, case_id: str, body: Send, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    _do(adviser_share.send, team_id, client_id, case_id, peer=body.peer, queries_=body.queries,
        documents_=body.documents, drafts_=body.drafts, ccm=body.ccm, progress=body.progress, by=user.display_name or user.username)
    return _do(adviser_share.overview, team_id, client_id, case_id)


@adviser_share_router.put("/clients/{client_id}/cases/{case_id}/share/auto")
def auto(client_id: str, case_id: str, body: Auto, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    _do(adviser_share.set_auto, team_id, client_id, case_id, peer=body.peer, ccm=body.ccm, by=user.display_name or user.username)
    return _do(adviser_share.overview, team_id, client_id, case_id)


@adviser_share_router.delete("/clients/{client_id}/cases/{case_id}/share")
def stop(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    _do(adviser_share.stop, team_id, client_id, case_id, by=user.display_name or user.username)
    return _do(adviser_share.overview, team_id, client_id, case_id)


@adviser_share_router.post("/clients/{client_id}/cases/{case_id}/share/sync")
def sync_share(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    problems = _do(adviser_share.sync, team_id)["problems"] if adviser_share.helper() else []
    return {**_do(adviser_share.overview, team_id, client_id, case_id), "problems": problems}


@adviser_share_router.post("/clients/{client_id}/cases/{case_id}/share/received/{file_id}/add")
def add_file(client_id: str, case_id: str, file_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _case(user, team, client_id, case_id)
    name = _do(adviser_share.add_received, team_id, client_id, case_id, file_id, by=user.display_name or user.username)
    return {"name": name}


@adviser_share_router.get("/adviser-share")
def hub(user=Depends(current_user), team: Optional[str] = None):
    return _do(adviser_share.hub, _team(user, team))


@adviser_share_router.post("/adviser-share/sync")
def hub_sync(user=Depends(current_user), team: Optional[str] = None):
    team_id = _team(user, team)
    problems = _do(adviser_share.sync, team_id)["problems"] if adviser_share.helper() else []
    return {**_do(adviser_share.hub, team_id), "problems": problems}


@adviser_share_router.post("/adviser-share/invite")
def invite(body: Invite, user=Depends(current_user), team: Optional[str] = None):
    return {"invite": _do(adviser_share.invite, _team(user, team), body.adviser, body.store,
                          {k: getattr(body, k) for k in ("endpoint", "bucket", "key_id", "secret")})}


@adviser_share_router.post("/adviser-share/confirm")
def confirm(body: Peer, user=Depends(current_user), team: Optional[str] = None):
    _do(adviser_share.run, _team(user, team), "confirm", {"peer": body.peer})
    return {"ok": True}


@adviser_share_router.post("/adviser-share/remove")
def remove(body: Peer, user=Depends(current_user), team: Optional[str] = None):
    _do(adviser_share.remove_adviser, _team(user, team), body.peer, by=user.display_name or user.username)
    return {"ok": True}
