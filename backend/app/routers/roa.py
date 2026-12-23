"""What a record of advice stands on: the earlier advice and what the adviser has confirmed."""
import os
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core import security
from app.routers.auth import current_user
from app.services import auth as auth_svc
from app.services import doc_text, roa_inputs
from app.services.soa import resolve_case

roa_router = APIRouter(prefix="/api/roa", tags=["record of advice"])


def _case(user, case_id: str) -> tuple[str, str]:
    team_id = auth_svc.team_for_request(user, None)
    found = resolve_case(case_id, team_id)
    if not found:
        raise HTTPException(404, "case not found")
    return team_id, found["client_id"]


@roa_router.get("/cases/{case_id}")
def inputs(case_id: str, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    return roa_inputs.load(team_id, client_id, case_id)


@roa_router.post("/cases/{case_id}/documents")
def add_document(case_id: str, document: UploadFile = File(...), kind: str = Form(...),
                 dated: str = Form(...), user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    name = security.safe_filename(document.filename, fallback="document")
    ext = os.path.splitext(name)[1].lower()
    if ext not in (".docx", ".pdf", ".txt", ".md"):
        raise HTTPException(400, "Add the earlier advice as Word (.docx) or PDF.")
    tmp = Path(tempfile.mkdtemp(prefix="pp-roa-"))
    try:
        path = tmp / f"upload{ext}"
        with open(path, "wb") as out:
            left = doc_text.MAX_BYTES + 1
            while left > 0 and (chunk := document.file.read(min(1024 * 1024, left))):
                out.write(chunk)
                left -= len(chunk)
        return roa_inputs.add_document(team_id, client_id, case_id, path=path, name=name, kind=kind,
                                       dated=dated, by=user.display_name or user.username)
    except roa_inputs.Refused as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Entered(BaseModel):
    dated: str = Field(..., max_length=10)
    given_by: str = Field(..., max_length=300)
    circumstances: str = Field(..., max_length=roa_inputs.MAX_ENTERED)
    recommended: str = Field(..., max_length=roa_inputs.MAX_ENTERED)
    why: str = Field(..., max_length=roa_inputs.MAX_ENTERED)
    source: str = Field(..., max_length=300)
    own_soa: bool


@roa_router.post("/cases/{case_id}/entered")
def add_by_hand(case_id: str, body: Entered, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    try:
        return roa_inputs.add_by_hand(team_id, client_id, case_id, by=user.display_name or user.username,
                                      **body.model_dump())
    except roa_inputs.Refused as exc:
        raise HTTPException(400, str(exc)) from exc


@roa_router.delete("/cases/{case_id}/documents/{doc_id}")
def remove_document(case_id: str, doc_id: str, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    try:
        return roa_inputs.remove_document(team_id, client_id, case_id, doc_id)
    except roa_inputs.Refused as exc:
        raise HTTPException(404, str(exc)) from exc


class Check(BaseModel):
    status: str = Field(..., max_length=20)
    checked_on: str = Field("", max_length=10)
    how: str = Field("", max_length=300)
    changes: str = Field("", max_length=roa_inputs.MAX_CHANGES)


@roa_router.put("/cases/{case_id}/check")
def set_check(case_id: str, body: Check, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    try:
        return roa_inputs.set_check(team_id, client_id, case_id, by=user.display_name or user.username,
                                    **body.model_dump())
    except roa_inputs.Refused as exc:
        raise HTTPException(400, str(exc)) from exc
