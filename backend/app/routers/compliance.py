"""Compliance reviews: start one, follow it, read its report, acknowledge a finding."""
import os
import shutil
import tempfile
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.core import security
from app.core.config import DEFAULT_EXTRACTION_MODEL
from app.routers.auth import current_user
from app.routers.extraction import _manifest_path, _rendered_from_prepared
from app.services import activity, compliance, doc_text, practice, task_models
from app.services import auth as auth_svc
from app.storage import disk
from app.storage.repositories import CaseRepo, CCMRepo

compliance_router = APIRouter(prefix="/api/compliance", tags=["compliance"])
MAX_FILES = 40


def _case(user, client_id: str, case_id: str, team: Optional[str] = None) -> str:
    team_id = auth_svc.team_for_request(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    return team_id


def _review(user, review_id: str) -> tuple[str, str, str]:
    team_id = auth_svc.team_for_request(user, None)
    found = compliance.find(team_id, review_id)
    if not found:
        raise HTTPException(404, "review not found")
    return (team_id, *found)


def _prepared(team_id: str, client_id: str, case_id: str) -> list:
    got = _rendered_from_prepared(team_id, client_id, case_id, disk.read_json(_manifest_path(team_id, client_id, case_id)))
    return [f for f in (got.files if got else []) if Path(f.path).suffix.lower() in doc_text.READABLE]


@compliance_router.get("/reviews")
def list_reviews(client: Optional[str] = None, case: Optional[str] = None, user=Depends(current_user)):
    return {"reviews": compliance.list_reviews(auth_svc.team_for_request(user, None), client, case)}


@compliance_router.get("/material")
def material(client: str, case: str, user=Depends(current_user)):
    """What this case already holds that a review can use."""
    team_id = _case(user, client, case)
    ccm = CCMRepo(team_id).get_current(client, case)
    return {"documents": [{"id": f.sel_id, "name": f.name} for f in _prepared(team_id, client, case)],
            "picture_version": ccm.get("_version") if ccm else None,
            "acknowledged": len(compliance.acknowledgements(team_id, client, case))}


@compliance_router.post("/reviews")
def create_review(client: str = Form(...), case: str = Form(...), document: UploadFile = File(...),
                  files: list[UploadFile] = File(default=[]),
                  mode: Literal["draft", "given"] = Form("draft"),
                  supplied: Literal["whole", "part", "not_stated"] = Form("not_stated"),
                  case_documents: list[str] = Form(default=[]), use_picture: bool = Form(True),
                  user=Depends(current_user)):
    team_id = _case(user, client, case)
    # A case made for uploaded documents only: its client documents are read and
    # confirmed first, then checked with the SoA.
    opened = CaseRepo(team_id).get(client, case)
    needs_picture = opened.purpose == "compliance" and bool(files)
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"Add at most {MAX_FILES} documents to one review.")
    tmp = Path(tempfile.mkdtemp(prefix="aiq-review-"))
    try:
        names = []
        for i, f in enumerate([document, *files]):
            name = security.safe_filename(f.filename, fallback="document")
            stem, ext = os.path.splitext(name)
            if i == 0 and ext.lower() not in (".docx", ".pdf", ".txt", ".md"):
                raise HTTPException(400, "The document to check must be Word (.docx) or PDF.")
            if ext.lower() not in doc_text.READABLE:
                raise HTTPException(400, f"“{name}” cannot be read here. Use Word (.docx), PDF, Excel (.xlsx) or text.")
            n = 2
            while name in names:                    # two files of one name are two files
                name, n = f"{stem} ({n}){ext}", n + 1
            with open(tmp / name, "wb") as out:
                left = doc_text.MAX_BYTES + 1
                while left > 0 and (chunk := f.file.read(min(1024 * 1024, left))):
                    out.write(chunk)
                    left -= len(chunk)
            names.append(name)
        wanted = set(case_documents)
        picked = [f for f in _prepared(team_id, client, case) if f.sel_id in wanted]
        rec = compliance.create(team_id, client, case, folder=tmp, names=names, case_files=picked, mode=mode,
                                supplied=supplied, use_picture=use_picture,
                                by=user.display_name or user.username, user_id=user.user_id,
                                needs_picture=needs_picture)
    except compliance.Refused as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"review_id": rec["review_id"]}


@compliance_router.post("/reviews/{review_id}/run")
def run_review(review_id: str, request: Request, user=Depends(current_user)):
    team_id, client_id, case_id = _review(user, review_id)
    try:
        # Assigned by the supplier, never chosen by the browser.
        model = task_models.require_model(task_models.COMPLIANCE, DEFAULT_EXTRACTION_MODEL)
        compliance.start(team_id, client_id, case_id, review_id, model_id=model,
                         effort=task_models.effort_for(task_models.COMPLIANCE), user=user,
                         local=activity.request_is_local(request))
    except (task_models.NotAssigned, compliance.Refused) as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


@compliance_router.post("/reviews/{review_id}/stop")
def stop_review(review_id: str, user=Depends(current_user)):
    _review(user, review_id)
    return {"stopping": compliance.stop(review_id)}


@compliance_router.get("/reviews/{review_id}")
def get_review(review_id: str, user=Depends(current_user)):
    return compliance.get(*_review(user, review_id), review_id)


@compliance_router.get("/reviews/{review_id}/document")
def get_document_text(review_id: str, user=Depends(current_user)):
    """The words of the document that was checked, so findings can be shown on it."""
    where = _review(user, review_id)
    rec = compliance.get(*where, review_id)
    doc = rec["documents"][0]
    folder = compliance._dir(*where, review_id) / "files"
    source = folder / doc["stored"]
    markdown = source.suffix.lower() in (".md", ".txt")
    path = source if markdown else folder / f"{doc['doc_id']}.text"
    return {"name": doc["name"], "markdown": markdown,
            "text": path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""}


@compliance_router.get("/reviews/{review_id}/files/{doc_id}")
def get_file(review_id: str, doc_id: str, user=Depends(current_user)):
    where = _review(user, review_id)
    doc = next((d for d in compliance.get(*where, review_id)["documents"] if d["doc_id"] == doc_id), None)
    if not doc:
        raise HTTPException(404, "document not found")
    return FileResponse(compliance._dir(*where, review_id) / "files" / doc["stored"], filename=doc["name"],
                        content_disposition_type="attachment", headers={"X-Content-Type-Options": "nosniff"})


@compliance_router.delete("/reviews/{review_id}")
def delete_review(review_id: str, user=Depends(current_user)):
    where = _review(user, review_id)
    rec = compliance.get(*where, review_id)
    if not (user.is_owner or rec["user_id"] == user.user_id):
        raise HTTPException(403, "Only the person who ran this review, or the firm owner, can delete it.")
    try:
        compliance.delete(*where, review_id)
    except compliance.Refused as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


class AckBody(BaseModel):
    entry_id: str = Field(max_length=20)
    who: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=2000)


@compliance_router.post("/reviews/{review_id}/acknowledgements")
def acknowledge(review_id: str, body: AckBody, user=Depends(current_user)):
    where = _review(user, review_id)
    if not body.who.strip() or not body.reason.strip():
        raise HTTPException(400, "Say who is acknowledging this and why.")
    try:
        return {"acknowledgements": compliance.acknowledge(*where, review_id, body.entry_id, who=body.who,
                                                           reason=body.reason, by_user=user.display_name or user.username)}
    except compliance.Refused as exc:
        raise HTTPException(400, str(exc)) from exc


class SuggestionBody(BaseModel):
    title: str = Field(min_length=1, max_length=4000)
    choice: Literal["accepted", "changed", "rejected", ""]
    text: str = Field("", max_length=4000)


@compliance_router.post("/reviews/{review_id}/suggestions")
def suggestion(review_id: str, body: SuggestionBody, user=Depends(current_user)):
    where = _review(user, review_id)
    try:
        return {"suggestions": compliance.suggestion(*where, review_id, body.title, body.choice, body.text,
                                                     by_user=user.display_name or user.username)}
    except compliance.Refused as exc:
        raise HTTPException(400, str(exc)) from exc


class AnswerBody(BaseModel):
    key: str = Field(min_length=1, max_length=60)
    parts: dict[str, str]


@compliance_router.post("/reviews/{review_id}/answers")
def answer(review_id: str, body: AnswerBody, user=Depends(current_user)):
    where = _review(user, review_id)
    try:
        return {"answers": compliance.answer(*where, review_id, body.key, body.parts,
                                             by_user=user.display_name or user.username)}
    except compliance.Refused as exc:
        raise HTTPException(400, str(exc)) from exc


@compliance_router.get("/practice-answers")
def practice_answers(client_id: str, user=Depends(current_user)):
    return {"answers": practice.read(auth_svc.team_for_request(user, None), client_id)}


@compliance_router.delete("/practice-answers/{key}")
def remove_practice_answer(key: str, client_id: str, user=Depends(current_user)):
    team = auth_svc.team_for_request(user, None)
    practice.remove(team, key)
    return {"answers": practice.read(team, client_id)}


@compliance_router.delete("/reviews/{review_id}/acknowledgements/{ack_id}")
def withdraw(review_id: str, ack_id: str, user=Depends(current_user)):
    return {"acknowledgements": compliance.withdraw(*_review(user, review_id), ack_id)}
