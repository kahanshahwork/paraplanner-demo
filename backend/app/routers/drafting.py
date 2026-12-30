"""The SoA and RoA section: set up, strategy options, draft, settle matters, check."""
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.config import DEFAULT_EXTRACTION_MODEL, DEFAULT_FIRM
from app.routers.auth import current_user
from app.routers.chat import _case_context, _resource_or_503
from app.services import answers_state, practice, activity, compliance, drafting, readiness, roa_case, roa_inputs, rounds, set_aside, task_models
from app.services import auth as auth_svc
from app.services.soa import render_ccm_for_prompt, resolve_case
from app.storage.chat_store import ChatRepo
from app.storage.repositories import CaseRepo, CCMRepo

drafting_router = APIRouter(prefix="/api/drafting", tags=["drafting"])


def _team(user) -> str:
    return auth_svc.team_for_request(user, None)


def _case(user, case_id: str) -> tuple[str, str]:
    team_id = _team(user)
    found = resolve_case(case_id, team_id)
    if not found:
        raise HTTPException(404, "case not found")
    return team_id, found["client_id"]


def _draft(user, draft_id: str) -> tuple[str, str, str, dict]:
    team_id = _team(user)
    where = drafting.find(team_id, draft_id)
    rec = drafting.get(team_id, *where, draft_id) if where else None
    if not rec:
        raise HTTPException(404, "draft not found")
    return (team_id, *where, rec)


def _refuse(exc: Exception) -> HTTPException:
    return HTTPException(409, str(exc))


def _model(kind: str, own: Optional[str] = None) -> tuple[str, Optional[str], str]:
    """The model for drafting, or for a call with a choice of its own (`own`), which
    uses the document's drafting model until one is set."""
    task = task_models.ROA if kind == "roa" else task_models.SOA
    event = "roa.chat" if kind == "roa" else "soa.chat"
    if own:
        event = f"{own}.run"
        if task_models.model_for(own):
            task = own
    try:
        model = task_models.require_model(task, DEFAULT_EXTRACTION_MODEL)
    except task_models.NotAssigned as exc:
        raise HTTPException(503, str(exc)) from exc
    return model, task_models.effort_for(task), event


def _picture(case_id: str, team_id: str, client_id: str, kind: str) -> tuple[str, str, Optional[int]]:
    """Strategies can be looked at before the initial review, so before anything is approved:
    the approved picture where there is one, else the draft the initial review would read."""
    if CCMRepo(team_id).get_current(client_id, case_id) is None and kind == "soa":
        ccm, _, version, _ = readiness._resolve_ccm(client_id, case_id, team_id, DEFAULT_FIRM)
        if ccm is None:
            raise HTTPException(409, "Read the client's documents first.")
        return _resource_or_503(kind), render_ccm_for_prompt(ccm), version
    system, block = _case_context(case_id, team_id, kind)
    return system, block, (CCMRepo(team_id).get_current(client_id, case_id) or {}).get("_version")


def _public(rec: dict) -> dict:
    """What the screen gets: the trace and the raw reply stay on the host."""
    out = {k: v for k, v in rec.items() if k not in ("raw", "versions")}
    out["can_undo"] = bool(rec.get("versions"))
    out["fixes"] = drafting.fix_views(rec)
    return out


def _chats(team_id: str, case_id: str) -> list[dict]:
    repo = ChatRepo(team_id)
    rows = [c for c in repo.list() if c.get("case_id") == case_id]
    return [c for c in (repo.get(r["chat_id"]) for r in rows) if c]


def _picked(team_id: str, case_id: str, ids: list[str]) -> list[dict]:
    return [c for c in _chats(team_id, case_id) if c["chat_id"] in set(ids)]


# ---------------------------------------------------------------------- setup ---
@drafting_router.get("/cases/{case_id}")
def setup(case_id: str, user=Depends(current_user)):
    """Everything the set-up screen shows for one case."""
    team_id, client_id = _case(user, case_id)
    ccm = CCMRepo(team_id).get_current(client_id, case_id)
    review = readiness.get_review(client_id, case_id, team=team_id)
    open_items = [f for part in ("findings", "confirmations") for f in (review or {}).get(part, []) or []
                  if answers_state.still_open(f)]
    roa = roa_inputs.load(team_id, client_id, case_id)
    return {"client_id": client_id, "case_id": case_id,
            "picture_version": ccm.get("_version") if ccm else None,
            "review": {"done": bool(review), "open": len(open_items),
                       "blocking": sum(1 for f in open_items if f.get("severity") == "blocking")},
            "chats": [{"chat_id": c["chat_id"], "title": c.get("title") or "Untitled", "mode": c.get("mode"),
                       "updated_at": c.get("updated_at"),
                       # From before the latest fresh reading: offered, not ticked.
                       "earlier_round": rounds.is_earlier(team_id, client_id, case_id, c.get("updated_at")),
                       "messages": sum(1 for m in c.get("messages", []) if m.get("role") == "user")}
                      for c in _chats(team_id, case_id)],
            "plan": drafting.get_plan(team_id, client_id, case_id),
            "roa_ready": bool(roa.get("documents")) and bool(roa.get("check")),
            "drafts": drafting.list_drafts(team_id, client_id, case_id)}


class Step(BaseModel):
    strategy: str = Field("", max_length=600)
    amount: str = Field("", max_length=600)
    source: str = Field("", max_length=600)
    destination: str = Field("", max_length=600)
    timing: str = Field("", max_length=600)
    note: str = Field("", max_length=600)


class Plan(BaseModel):
    scope: str = Field("", max_length=4000)
    considered: list[str] = Field(default_factory=list, max_length=drafting.MAX_STEPS)
    steps: list[Step] = Field(default_factory=list, max_length=drafting.MAX_STEPS)


@drafting_router.put("/cases/{case_id}/plan")
def save_plan(case_id: str, body: Plan, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    return drafting.save_plan(team_id, client_id, case_id, body.model_dump())


# ------------------------------------------------------------ strategy options ---
class AssessBody(BaseModel):
    kind: str = Field("soa", max_length=10)
    chat_ids: list[str] = Field(default_factory=list, max_length=50)


@drafting_router.get("/cases/{case_id}/strategy")
def get_strategy(case_id: str, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    return drafting.get_strategy(team_id, client_id, case_id)


@drafting_router.post("/cases/{case_id}/strategy")
def run_strategy(case_id: str, body: AssessBody, request: Request, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    if body.kind not in drafting.KINDS:
        raise HTTPException(400, "Choose a Statement of Advice or a record of advice.")
    # A record of advice is assessed with its own method and with the earlier advice in view.
    system, block, version = _picture(case_id, team_id, client_id, body.kind)
    model, effort, event = _model(body.kind, task_models.STRATEGY)
    review = readiness.get_review(client_id, case_id, team=team_id)
    instruction = drafting.strategy_instruction(drafting.get_plan(team_id, client_id, case_id),
                                                drafting.review_answers(review),
                                                drafting.chat_extract(_picked(team_id, case_id, body.chat_ids)),
                                                (drafting.review_open(review) + "\n" + (set_aside.block(set_aside.read(team_id, client_id, case_id)) + "\n\n" + practice.block(practice.read(team_id, client_id))).strip()).strip())
    drafting.start_strategy(team_id, client_id, case_id, msgs=drafting.messages(system, block, instruction),
                            model_id=model, effort=effort, user=user, local=activity.request_is_local(request),
                            event=event, picture_version=version)
    return {"ok": True}


@drafting_router.post("/cases/{case_id}/strategy/stop")
def stop_strategy(case_id: str, user=Depends(current_user)):
    _case(user, case_id)
    return {"stopping": drafting.stop_strategy(case_id)}


class ReasonsBody(BaseModel):
    kind: str = Field("soa", max_length=10)


@drafting_router.get("/cases/{case_id}/reasons")
def get_reasons(case_id: str, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    return drafting.get_reasons(team_id, client_id, case_id)


@drafting_router.post("/cases/{case_id}/reasons")
def run_reasons(case_id: str, body: ReasonsBody, request: Request, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    kind = body.kind if body.kind in drafting.KINDS else "soa"
    system, block, _ = _picture(case_id, team_id, client_id, kind)
    model, effort, event = _model(kind, task_models.STRATEGY)
    review = readiness.get_review(client_id, case_id, team=team_id)
    instruction = drafting.reasons_instruction(drafting.get_plan(team_id, client_id, case_id),
                                               drafting.review_answers(review))
    drafting.start_reasons(team_id, client_id, case_id, msgs=drafting.messages(system, block, instruction),
                           model_id=model, effort=effort, user=user,
                           local=activity.request_is_local(request), event=event)
    return {"ok": True}


class Accept(BaseModel):
    text: str = Field("", max_length=2000)


@drafting_router.put("/cases/{case_id}/reasons/{reason_id}")
def accept_reason(case_id: str, reason_id: str, body: Accept, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    try:
        drafting.accept_reason(team_id, client_id, case_id, reason_id, body.text)
    except drafting.Refused as exc:
        raise _refuse(exc) from exc
    return drafting.get_reasons(team_id, client_id, case_id)


class CheckBody(BaseModel):
    kind: str = Field("soa", max_length=10)


@drafting_router.get("/cases/{case_id}/strategy/check")
def get_check(case_id: str, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    return drafting.get_check(team_id, client_id, case_id)


@drafting_router.post("/cases/{case_id}/strategy/check")
def run_check(case_id: str, body: CheckBody, request: Request, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    names = drafting.added_strategies(drafting.get_plan(team_id, client_id, case_id),
                                      drafting.get_strategy(team_id, client_id, case_id).get("result"))
    if not names:
        raise HTTPException(409, "No strategy has been added beyond those in the notes.")
    kind = body.kind if body.kind in drafting.KINDS else "soa"
    system, block, _ = _picture(case_id, team_id, client_id, kind)
    model, effort, event = _model(kind, task_models.STRATEGY)
    review = readiness.get_review(client_id, case_id, team=team_id)
    instruction = drafting.check_instruction(names, drafting.review_answers(review), (drafting.review_open(review) + "\n" + (set_aside.block(set_aside.read(team_id, client_id, case_id)) + "\n\n" + practice.block(practice.read(team_id, client_id))).strip()).strip())
    drafting.start_check(team_id, client_id, case_id, msgs=drafting.messages(system, block, instruction),
                         model_id=model, effort=effort, user=user,
                         local=activity.request_is_local(request), event=event)
    return {"ok": True}


class CheckAnswer(BaseModel):
    answer: str = Field("", max_length=4000)


@drafting_router.put("/cases/{case_id}/strategy/check/{question_id}")
def answer_check(case_id: str, question_id: str, body: CheckAnswer, user=Depends(current_user)):
    team_id, client_id = _case(user, case_id)
    try:
        drafting.answer_check(team_id, client_id, case_id, question_id, body.answer)
    except drafting.Refused as exc:
        raise _refuse(exc) from exc
    return drafting.get_check(team_id, client_id, case_id)


# ---------------------------------------------------------------------- drafts ---
@drafting_router.get("/drafts")
def list_drafts(client: Optional[str] = None, case: Optional[str] = None, user=Depends(current_user)):
    return {"drafts": drafting.list_drafts(_team(user), client, case)}


class NewDraft(BaseModel):
    case_id: str = Field(max_length=64)
    kind: str = Field("soa", max_length=10)
    instructions: str = Field("", max_length=drafting.MAX_TEXT)
    chat_ids: list[str] = Field(default_factory=list, max_length=50)
    use_plan: bool = True


def _write(team_id: str, rec: dict, user, request: Request) -> None:
    case_id, client_id, kind = rec["case_id"], rec["client_id"], rec["kind"]
    system, block = _case_context(case_id, team_id, kind)
    model, effort, event = _model(kind)
    review = readiness.get_review(client_id, case_id, team=team_id)
    answers = drafting.review_answers(review)
    if rec.get("plan"):
        more = drafting.check_answers(drafting.get_check(team_id, client_id, case_id))
        answers = "\n".join(x for x in (answers, more) if x)
    instruction = drafting.instruction_text(
        kind, rec["instructions"], rec.get("plan"), answers,
        drafting.chat_extract(_picked(team_id, case_id, rec["chat_ids"])), drafting.review_open(review),
        drafting.used_suggestion(rec.get("plan"), drafting.get_strategy(team_id, client_id, case_id).get("result")),
        drafting.confirmed_reasons(team_id, client_id, case_id),
        (set_aside.block(set_aside.read(team_id, client_id, case_id)) + "\n\n" + practice.block(practice.read(team_id, client_id))).strip())
    drafting.start(team_id, rec, msgs=drafting.messages(system, block, instruction), model_id=model,
                   effort=effort, user=user, local=activity.request_is_local(request), event=event)


@drafting_router.post("/drafts")
def create_draft(body: NewDraft, request: Request, user=Depends(current_user)):
    team_id, client_id = _case(user, body.case_id)
    if body.kind not in drafting.KINDS:
        raise HTTPException(400, "Choose a Statement of Advice or a record of advice.")
    _case_context(body.case_id, team_id, body.kind)          # refused before anything is made
    _model(body.kind)
    rec = drafting.create(team_id, client_id, body.case_id, kind=body.kind, instructions=body.instructions,
                          chat_ids=body.chat_ids, use_plan=body.use_plan,
                          by=user.display_name or user.username, user_id=user.user_id)
    _write(team_id, rec, user, request)
    return {"draft_id": rec["draft_id"]}


@drafting_router.get("/drafts/{draft_id}")
def get_draft(draft_id: str, user=Depends(current_user)):
    team_id, client_id, case_id, rec = _draft(user, draft_id)
    # What the initial review still has open, shown beside the draft rather than raised again.
    earlier = rounds.is_earlier(team_id, client_id, case_id, rec.get("created_at"))
    review = None if earlier else readiness.get_review(client_id, case_id, team=team_id)
    carried = [{"id": f.get("finding_id") or f.get("confirmation_id"),
                "title": f.get("title") or f.get("asked_as") or "", "blocking": f.get("severity") == "blocking"}
               for coll in ("findings", "confirmations") for f in (review or {}).get(coll, []) or []
               if answers_state.still_open(f)]
    return {**_public(rec), "carried": carried, "set_aside": set_aside.read(team_id, client_id, case_id),
            "earlier_round": earlier}


class Issued(BaseModel):
    dated: str = Field(..., max_length=10)


@drafting_router.post("/drafts/{draft_id}/issued")
def mark_issued(draft_id: str, body: Issued, user=Depends(current_user)):
    """This draft, as it stands, is what the client was given."""
    team_id, client_id, case_id, rec = _draft(user, draft_id)
    if rec["state"] != "done" or not rec.get("document"):
        raise HTTPException(409, "There is no written draft to record.")
    try:
        return roa_case.mark_issued(team_id, client_id, case_id, text=rec["document"], kind=rec["kind"],
                                    dated=body.dated, draft_id=draft_id,
                                    name=f"{drafting.KINDS[rec['kind']]} written here",
                                    by=user.display_name or user.username)
    except roa_case.Refused as exc:
        raise _refuse(exc) from exc


@drafting_router.post("/drafts/{draft_id}/run")
def rewrite(draft_id: str, request: Request, user=Depends(current_user)):
    team_id, _, _, rec = _draft(user, draft_id)
    if rec["state"] == "running":
        return {"ok": True}
    if rec["state"] == "done":
        raise HTTPException(409, "This draft is written. Start a new draft to write it again.")
    rec.pop("progress", None)
    _write(team_id, rec, user, request)
    return {"ok": True}


@drafting_router.post("/drafts/{draft_id}/stop")
def stop(draft_id: str, user=Depends(current_user)):
    _draft(user, draft_id)
    return {"stopping": drafting.stop(draft_id)}


@drafting_router.delete("/drafts/{draft_id}")
def delete_draft(draft_id: str, user=Depends(current_user)):
    team_id, client_id, case_id, rec = _draft(user, draft_id)
    if not (user.is_owner or rec["user_id"] == user.user_id):
        raise HTTPException(403, "Only the person who made this draft, or the firm owner, can delete it.")
    try:
        drafting.delete(team_id, client_id, case_id, draft_id)
    except drafting.Refused as exc:
        raise _refuse(exc) from exc
    return {"ok": True}


class IssuePatch(BaseModel):
    status: Optional[str] = Field(None, max_length=20)
    answer: Optional[str] = Field(None, max_length=4000)
    reason: str = Field("", max_length=500)
    parts: Optional[dict[str, str]] = None   # answers to some of its questions, by their order


class Restore(BaseModel):
    title: str = Field(..., max_length=600)


@drafting_router.post("/cases/{case_id}/set-aside/restore")
def restore_set_aside(case_id: str, body: Restore, user=Depends(current_user)):
    """A set-aside query may be raised again by later runs."""
    team_id, client_id = _case(user, case_id)
    return {"set_aside": set_aside.remove(team_id, client_id, case_id, body.title)}


@drafting_router.patch("/drafts/{draft_id}/issues/{issue_id}")
def patch_issue(draft_id: str, issue_id: str, body: IssuePatch, user=Depends(current_user)):
    team_id, client_id, case_id, _ = _draft(user, draft_id)
    try:
        item = drafting.set_issue(team_id, client_id, case_id, draft_id, issue_id,
                                  status=body.status, answer=body.answer, parts=body.parts,
                                  by=user.display_name or user.username)
    except drafting.Refused as exc:
        raise _refuse(exc) from exc
    if item.get("title"):
        if body.status == "dismissed":
            set_aside.add(team_id, client_id, case_id, title=item["title"], what=item.get("what", ""),
                          reason=body.reason, by=user.display_name or user.username, source="draft")
        elif body.status in ("open", "answered") or body.answer or body.parts:
            set_aside.remove(team_id, client_id, case_id, item["title"])
    return item


class Matter(BaseModel):
    id: str = Field(max_length=40)
    title: str = Field("", max_length=600)
    what: str = Field("", max_length=4000)
    where: str = Field("", max_length=2000)
    how: str = Field("", max_length=4000)
    answer: str = Field("", max_length=4000)
    group: str = Field("", max_length=200)


class Prepare(BaseModel):
    matters: list[Matter] = Field(max_length=100)
    apply: bool = False


@drafting_router.post("/drafts/{draft_id}/prepare")
def prepare(draft_id: str, body: Prepare, request: Request, user=Depends(current_user)):
    """The exact wording, or the exact request, for each matter. Nothing in the document moves."""
    team_id, _, case_id, rec = _draft(user, draft_id)
    if rec.get("progress"):
        raise HTTPException(409, "This draft is busy. Wait for it to finish.")
    system, block = _case_context(case_id, team_id, rec["kind"])
    model, effort, event = _model(rec["kind"], task_models.FIXES)
    matters = [m.model_dump() for m in body.matters]
    instruction = drafting.fix_instruction(rec.get("document", ""), matters)
    try:
        drafting.start_fixes(team_id, rec, matters, msgs=drafting.messages(system, block, instruction),
                             model_id=model, effort=effort, user=user,
                             local=activity.request_is_local(request), event=event, apply=body.apply)
    except drafting.Refused as exc:
        raise _refuse(exc) from exc
    return {"ok": True}


class Apply(BaseModel):
    ids: list[str] = Field(max_length=200)


@drafting_router.post("/drafts/{draft_id}/apply")
def apply(draft_id: str, body: Apply, user=Depends(current_user)):
    team_id, client_id, case_id, _ = _draft(user, draft_id)
    try:
        return _public(drafting.apply_fixes(team_id, client_id, case_id, draft_id, body.ids))
    except drafting.Refused as exc:
        raise _refuse(exc) from exc


class Text(BaseModel):
    text: str = Field(max_length=2_000_000)


@drafting_router.put("/drafts/{draft_id}/document")
def edit(draft_id: str, body: Text, user=Depends(current_user)):
    team_id, client_id, case_id, _ = _draft(user, draft_id)
    try:
        return _public(drafting.edit_document(team_id, client_id, case_id, draft_id, body.text))
    except drafting.Refused as exc:
        raise _refuse(exc) from exc


class Comment(BaseModel):
    text: str = Field("", max_length=4000)
    quote: str = Field("", max_length=1500)
    before: str = Field("", max_length=200)


def _comment(user, draft_id: str, comment_id: Optional[str], body: Comment) -> dict:
    team_id, client_id, case_id, _ = _draft(user, draft_id)
    try:
        return _public(drafting.save_comment(team_id, client_id, case_id, draft_id, comment_id,
                                             text=body.text, quote=body.quote, before=body.before))
    except drafting.Refused as exc:
        raise _refuse(exc) from exc


@drafting_router.post("/drafts/{draft_id}/comments")
def add_comment(draft_id: str, body: Comment, user=Depends(current_user)):
    return _comment(user, draft_id, None, body)


@drafting_router.put("/drafts/{draft_id}/comments/{comment_id}")
def change_comment(draft_id: str, comment_id: str, body: Comment, user=Depends(current_user)):
    """Empty words remove the comment."""
    return _comment(user, draft_id, comment_id, body)


@drafting_router.post("/drafts/{draft_id}/undo")
def undo(draft_id: str, user=Depends(current_user)):
    team_id, client_id, case_id, _ = _draft(user, draft_id)
    try:
        return _public(drafting.undo(team_id, client_id, case_id, draft_id))
    except drafting.Refused as exc:
        raise _refuse(exc) from exc


class CheckCompliance(BaseModel):
    instructions: str = Field("", max_length=4000)


@drafting_router.post("/drafts/{draft_id}/compliance")
def check_compliance(draft_id: str, body: Optional[CheckCompliance] = None, user=Depends(current_user)):
    """Put the draft as it stands up for compliance review. It is checked against what the app
    already holds about the case: no file is uploaded or sent again.
    Makes the review; the review page starts it."""
    team_id, client_id, case_id, rec = _draft(user, draft_id)
    if rec["state"] != "done":
        raise HTTPException(409, "There is no finished draft to check.")
    tmp = Path(tempfile.mkdtemp(prefix="aiq-draftcheck-"))
    try:
        name = f"{drafting.KINDS[rec['kind']]} draft.md"
        (tmp / name).write_text(rec["document"], encoding="utf-8")
        opened = CaseRepo(team_id).get(client_id, case_id)
        review = compliance.create(team_id, client_id, case_id, folder=tmp, names=[name],
                                   case_files=[], mode="draft", supplied="not_stated", use_picture=True,
                                   by=user.display_name or user.username, user_id=user.user_id,
                                   needs_picture=getattr(opened, "purpose", None) == "compliance",
                                   from_app=drafting.KINDS[rec["kind"]], instructions=(body.instructions if body else ""),
                                   earlier=roa_inputs.earlier_block(team_id, client_id, case_id) if rec["kind"] == "roa" else "")
    except compliance.Refused as exc:
        raise _refuse(exc) from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    compliance.link_draft(team_id, client_id, case_id, review["review_id"], draft_id)
    drafting.link_review(team_id, client_id, case_id, draft_id, review["review_id"])
    return {"review_id": review["review_id"]}
