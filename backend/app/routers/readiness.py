"""
Readiness review endpoints — pass B of the comprehension stage.

The review is a SIBLING artefact to the CCM: generated from the current draft,
stored per case, regenerable at will, disposed (dismiss / edit / add) by the
paraplanner, and finally exported as the query pack sent to the adviser.
"""
from fastapi import Depends, APIRouter, HTTPException, UploadFile, File, Request
from fastapi.responses import Response
from pydantic import BaseModel
from typing import Optional
import time as _time
from app.services import answers_import, question_file, telemetry
from app.services import cancel
from app.services import activity   # the desktop pets: what is running, how it ended

from app.routers.auth import current_user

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



from app.core.config import DEFAULT_EXTRACTION_MODEL
from app.storage.repositories import CaseRepo
from app.services import readiness, run_history, answers_import, run_instruction, date_checks, rounds, set_aside

readiness_router = APIRouter(prefix="/api", tags=["readiness"])

# crepo is built per request from the session's team — see _team_of.


# There is ONE way to run the review: the stream below. A second, blocking
# POST used to exist beside it; its body was later merged into the streaming
# path and left behind as unreachable code, which is what made every run
# happen twice. One entry point, one run.


@readiness_router.get("/clients/{client_id}/cases/{case_id}/review")
def get_review(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    review = readiness.get_review(client_id, case_id, team=team_id)
    if review:
        readiness.check_dates(client_id, case_id, review, team=team_id)
    return {"review": review, "set_aside": set_aside.read(team_id, client_id, case_id)}


@readiness_router.get("/clients/{client_id}/cases/{case_id}/review/stream")
def stream_review(client_id: str, case_id: str, request: Request,
                  model_id: str | None = None,
                  reasoning_effort: str | None = None,
                  run_id: str | None = None,
                  instruction: str | None = None,
                  user=Depends(current_user), team: Optional[str] = None):
    """Streaming review — the path the UI uses.

    A GET consumed by EventSource, which is why the model and effort arrive as
    query parameters: EventSource cannot send a body. The blocking POST above
    is kept for scripts and for anything that wants the finished review in one
    response.
    """
    team_id = _team_of(user, team)
    from fastapi.responses import StreamingResponse
    import json as _json

    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    # The adviser's own note for this run, checked before the stream opens so a
    # note that is too long comes back as a message, not as a shortened note.
    try:
        note = run_instruction.clean(instruction)
    except run_instruction.TooLong as exc:
        raise HTTPException(400, str(exc))
    # ASSIGNED, NOT SUBMITTED. A model id arriving from the browser is ignored
    # — it is a query parameter, so anyone who can open the review screen could
    # otherwise point a run at whichever model they liked, billed to us.
    from app.services import task_models as _tm
    not_assigned = ""
    try:
        mid = _tm.require_model(_tm.REVIEW, DEFAULT_EXTRACTION_MODEL)
    except _tm.NotAssigned as exc:
        mid, not_assigned = None, str(exc)
    reasoning_effort = _tm.effort_for(_tm.REVIEW)

    started = _time.time()
    _seen: dict = {}
    # Named by the client so it can be stopped. Optional: without one the run
    # behaves exactly as it did before, which keeps any older caller working.
    token = cancel.begin(run_id, user.user_id, "Initial review")
    _here = activity.request_is_local(request)       # for the desktop pet

    def gen():
        # A GET with side effects: this request IS the run. EventSource
        # auto-reconnects when a response ends and re-issues the GET, so a
        # dropped connection would start another full review with nobody
        # touching the button. `retry` sets that reconnection delay — a day
        # here, which switches the behaviour off. The browser can no longer
        # restart the run on its own, whatever the client-side code does.
        yield "retry: 86400000\n\n"
        # Started HERE, after the first yield and just before the try that ends it:
        # a response that is closed before it ever starts must not leave a pet
        # working for ever.
        pet = activity.start(user.user_id, "Initial review", team_id=team_id, client_id=client_id,
                             case_id=case_id, local=_here)
        try:
            if mid is None:
                _seen.update(ok=False, error=not_assigned, meta={"front": "AI", "cat": "route"})
                yield f"data: {_json.dumps({'type': 'error', 'error': not_assigned})}\n\n"
                return
            for ev in readiness.stream_review(client_id, case_id, mid, reasoning_effort, team=team_id,
                                          instruction=note):
                # CHECKED BETWEEN EVENTS, which is the only place it can be:
                # the generator below is blocked inside a provider call the rest
                # of the time. A review is minutes long, so the gap between
                # events is small compared to the wait being cut short.
                if token is not None and token.cancelled():
                    _seen.update(ok=False, error="cancelled",
                                 tokens_in=ev.get("tokens_in", _seen.get("tokens_in", 0)),
                                 tokens_out=ev.get("tokens_out", _seen.get("tokens_out", 0)))
                    yield f"data: {_json.dumps({'type': 'cancelled'})}\n\n"
                    break
                if ev.get("type") == "complete":
                    _seen.update(ok=True, tokens_in=ev.get("tokens_in", 0),
                                 tokens_out=ev.get("tokens_out", 0),
                                 reasoning_tokens=ev.get("reasoning_tokens", 0),
                                 res_version=ev.get("res_version"),
                                 meta=ev.get("run_meta"))
                elif ev.get("type") == "error":
                    _seen.update(ok=False, error=ev.get("error"), meta=ev.get("run_meta"),
                                 tokens_in=ev.get("tokens_in", 0),
                                 tokens_out=ev.get("tokens_out", 0),
                                 reasoning_tokens=ev.get("reasoning_tokens", 0))
                yield f"data: {_json.dumps(ev)}\n\n"
        except Exception as e:                      # noqa: BLE001
            _seen.update(ok=False, error=str(e))
            yield f"data: {_json.dumps({'type': 'error', 'reason': 'server', 'error': str(e)})}\n\n"
        finally:
            cancel.end(run_id)
            activity.finish(pet, activity.outcome_of(_seen))
        # RECORDED EVEN WHEN CANCELLED, with whatever it had spent. The tokens
        # were produced and billed before anyone pressed stop; a dashboard that
        # dropped cancelled runs would understate the real cost of the work.
        telemetry.record(
            "review.run",
            team_id=team_id, user_id=user.user_id, role=user.role,
            model=mid,
            tokens_in=_seen.get("tokens_in", 0), tokens_out=_seen.get("tokens_out", 0),
            reasoning_tokens=_seen.get("reasoning_tokens", 0),
            ms=int((_time.time() - started) * 1000),
            ok=_seen.get("ok", False), error=_seen.get("error"),
            res_version=_seen.get("res_version"),
            meta=_seen.get("meta"),
        )
        # Terminator. Every path out of the review — complete, error, or an
        # exception above — ends with this, so the client has one unambiguous
        # signal to close on and never sits waiting on a finished stream.
        yield f"data: {_json.dumps({'type': 'end'})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",   # otherwise a proxy holds the events back
    })


class FindingPatch(BaseModel):
    reason: Optional[str] = None      # why it was set aside
    status: Optional[str] = None      # open | dismissed | resolved | answered
    query: Optional[str] = None
    resolution: Optional[str] = None  # the adviser's answer, recorded verbatim
    parts: Optional[dict[str, str]] = None  # answers to some of its questions, by their order


@readiness_router.patch("/clients/{client_id}/cases/{case_id}/review/findings/{finding_id}")
def patch_finding(client_id: str, case_id: str, finding_id: str, body: FindingPatch, user=Depends(current_user), team: Optional[str] = None):
    """Record disposition against a finding — including the adviser's answer.

    The answer is stored on the FINDING, never written into the CCM: findings
    are a sibling artefact, and a pass that is blind to the source documents
    must not be able to edit the picture. The paraplanner applies the answer to
    the CCM themselves in Verify, where the finding sits beside the field.
    """
    team_id = _team_of(user, team)
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    reason = patch.pop("reason", "")
    review = readiness.patch_finding(client_id, case_id, finding_id,
                                     {**patch, "by": user.display_name or user.username}, team=team_id)
    if review is None:
        raise HTTPException(404, "finding not found")
    f = next((x for coll in ("findings", "confirmations") for x in review.get(coll, [])
              if (x.get("finding_id") or x.get("confirmation_id")) == finding_id), None)
    if f and patch.get("status") == "dismissed":
        set_aside.add(team_id, client_id, case_id, title=f.get("title") or f.get("query") or f.get("asked_as"),
                      what=f.get("query", ""),
                      reason=reason, by=user.display_name or user.username, source="review")
    elif f and (patch.get("status") or patch.get("resolution") or patch.get("parts")):
        set_aside.remove(team_id, client_id, case_id, f.get("title") or f.get("query") or f.get("asked_as"))
    return readiness.get_review(client_id, case_id, team=team_id)


class FindingAdd(BaseModel):
    title: str
    detail: str = ""
    query: str = ""
    severity: str = "attention"
    kind: str = "missing"
    group: str = "unclear"


@readiness_router.post("/clients/{client_id}/cases/{case_id}/review/findings")
def add_finding(client_id: str, case_id: str, body: FindingAdd, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    review = readiness.add_finding(client_id, case_id, body.model_dump(),
                                   team=team_id)
    if review is None:
        raise HTTPException(404, "no review exists for this case yet — run it first")
    return review


# --------------------------------------------------------- earlier reviews -----
@readiness_router.get("/clients/{client_id}/cases/{case_id}/review/runs")
def list_review_runs(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    """Every review of this case, newest first. The one the screen shows is
    marked `current`; the others are earlier runs, kept as they were."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    return {"runs": run_history.list_runs("review", team_id, client_id, case_id)}


@readiness_router.get("/clients/{client_id}/cases/{case_id}/review/runs/{run_id}")
def get_review_run(client_id: str, case_id: str, run_id: str, user=Depends(current_user), team: Optional[str] = None):
    """An earlier review, for reading only. Nothing here can be edited — the
    answers and dismissals belong to the current review."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    rec = run_history.get_run("review", team_id, client_id, case_id, run_id)
    if not rec:
        raise HTTPException(404, "that review is not in the history")
    return {"review": rec, "read_only": True}


# ------------------------------------------------- answers returned in Word ----
MAX_ANSWER_FILE = 8 * 1024 * 1024


async def _read_answers_upload(file: UploadFile) -> dict:
    data = await file.read(MAX_ANSWER_FILE + 1)
    try:
        return answers_import.extract_answers(data)
    except answers_import.AnswerFileError as e:
        raise HTTPException(400, str(e))


EARLIER_FILE = ("That file was made from a review done before the latest fresh reading, so its answers "
                "are not recorded. Download a new file.")


def _from_an_ended_round(team_id: str, client_id: str, case_id: str, review_id: Optional[str]) -> bool:
    rec = run_history.get_run("review", team_id, client_id, case_id, review_id) if review_id else None
    return bool(rec) and rounds.is_earlier(team_id, client_id, case_id, rec.get("generated_at"))


@readiness_router.get("/clients/{client_id}/cases/{case_id}/questions.docx")
def question_document(client_id: str, case_id: str, only: str = "", user=Depends(current_user),
                      team: Optional[str] = None):
    """Every open question of the case, from all three steps, as one Word file.
    `only=review` gives the initial review's own questions, which is what its page asks for."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    data = question_file.create(team_id, client_id, case_id, only=only)
    if data is None:
        raise HTTPException(404, "Nothing is open on this case, so there is nothing to ask.")
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": 'attachment; filename="Questions for you.docx"'})


@readiness_router.post("/clients/{client_id}/cases/{case_id}/review/answers/preview")
async def preview_answers(client_id: str, case_id: str, file: UploadFile = File(...),
                          user=Depends(current_user), team: Optional[str] = None):
    """Read the adviser's answers out of the returned Word file and show what they
    would attach to. Writes nothing."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    review = readiness.get_review(client_id, case_id, team=team_id)
    # The questions file of the case is read by its own mark; an older review file as before.
    data = await file.read(MAX_ANSWER_FILE + 1)
    try:
        if question_file.ref_of(question_file.paragraphs(data)):
            return question_file.read(team_id, client_id, case_id, data)
    except answers_import.AnswerFileError as e:
        raise HTTPException(400, str(e)) from e
    await file.seek(0)
    if not review:
        raise HTTPException(404, "there is no review for this case yet")
    parsed = await _read_answers_upload(file)
    if _from_an_ended_round(team_id, client_id, case_id, parsed.get("review_id")):
        raise HTTPException(400, EARLIER_FILE)
    out = readiness.preview_answers(review, parsed)
    fid = out.get("file_review_id")
    if fid and not out["same_review"]:
        rec = run_history.get_run("review", team_id, client_id, case_id, fid)
        out["file_review_at"] = (rec or {}).get("generated_at")
    return out


class AnswerItem(BaseModel):
    id: str
    answer: str


class AnswersApply(BaseModel):
    items: list[AnswerItem]
    file_review_id: Optional[str] = None
    force: bool = False


@readiness_router.post("/clients/{client_id}/cases/{case_id}/review/answers/apply")
def apply_answers(client_id: str, case_id: str, body: AnswersApply,
                  user=Depends(current_user), team: Optional[str] = None):
    """Record the answers the person confirmed in the preview. If the file came
    from a different review than the current one, nothing is recorded unless the
    person has explicitly said to go ahead (`force`)."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    if (body.file_review_id or "").startswith("qf_"):
        applied = question_file.apply(team_id, client_id, case_id, body.file_review_id,
                                      [i.model_dump() for i in body.items], by=user.display_name or user.username)
        return {"review": readiness.get_review(client_id, case_id, team=team_id), "applied": applied}
    if _from_an_ended_round(team_id, client_id, case_id, body.file_review_id):
        raise HTTPException(400, EARLIER_FILE)
    current = readiness.get_review(client_id, case_id, team=team_id)
    if not current:
        raise HTTPException(404, "there is no review for this case yet")
    items = [i.model_dump() for i in body.items]
    if body.file_review_id and body.file_review_id != current.get("review_id"):
        if not body.force:
            raise HTTPException(409, "This file was made from an earlier review. "
                                     "Confirm to apply the answers whose question is still the same.")
        old = run_history.get_run("review", team_id, client_id, case_id, body.file_review_id)
        items = readiness.same_questions(old, current, items)
    review = readiness.apply_answers(client_id, case_id, items, team=team_id)
    applied = review.pop("_applied", 0)
    return {"review": review, "applied": applied}
