"""
The built-in chat area.

A chat works WITHOUT a case: plain conversation with the selected model through
the same model-routing seam extraction uses (NVIDIA / OpenAI / Anthropic — one
key per provider, model user-selected).

When a chat IS bound to a case, every completion is assembled exactly like the
SoA call: SoA kit (whole, cached prefix) as system → the case's current CCM as
the first user turn → the conversation → the new message. The kit and CCM are
injected SERVER-SIDE on every call and are never stored in the chat or returned
to the client.

NO THRESHOLDS IN THIS AREA. There is no context pre-flight, no assumed window,
no output ceiling applied here. The previous version refused a send when its own
chars/4 estimate exceeded a hardcoded 128k default, and clamped max_tokens to a
hand-typed figure. Both were guesses about the model rather than facts from it,
and both were wrong the moment a model arrived from a provider catalog instead
of the registry: a 1M-context GLM was told it held 128k and blocked. The
provider is the only authority on its own limits, so the request goes out and
the provider's real answer is surfaced verbatim if it objects.

Token counts are still reported — they are the point of a costing run — but they
are INFORMATION, never a gate.

Streaming is SSE: data: {"delta": "..."} chunks, then data: {"done": {...}}.
"""
from fastapi import Depends, APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional
import json as _json
import time as _time

from app.services import question_list
from app.services import telemetry
from app.services import cancel
from app.services import activity   # the desktop pets: what is running, how it ended
from app.services.render_lint import lint as _render_lint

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



from app.core.config import SOA_REASONING_MODEL, DEFAULT_FIRM, MODEL_REGISTRY
from app.storage.chat_store import ChatRepo
from app.storage.repositories import CCMRepo
from app.services.model_router import router as model_router
from app.services.soa import resolve_case, list_case_models, render_ccm_for_prompt
from app.services import run_gateway
from app.services import roa_case, roa_inputs

chat_router = APIRouter(prefix="/api/chat", tags=["chat"])

# chats is built per request from the session's team — see _team_of.

PLAIN_SYSTEM = (
    "You are the assistant inside a paraplanning workbench. Be direct, precise "
    "and practical. No case is attached to this chat, so you hold no client "
    "facts — never invent any."
)

def _est_tokens(text: str) -> int:
    return len(text) // 4


# ------------------------------------------------------- model resolution ----
# MODEL_REGISTRY holds the four hand-typed models ONLY. Everything from a
# provider's live catalog — every OpenRouter model — is deliberately absent from
# it. Reading the registry alone therefore returned {} for those, and every
# `.get(..., default)` behind it silently produced a made-up number: a 128k
# window for a model that holds 1M, and the raw id in place of the label. That
# is exactly what put "openrouter:z-ai/glm-5.2 holds 128k" on screen.
#
# One resolver, used everywhere in this file. Registry first (it carries our own
# call-shape overrides), then the provider's own catalog entry, which is the
# authority on context, output ceiling and name.
def _model_cfg(model_id: str) -> dict:
    """Everything known about a model, registry or catalog, never {} by accident."""
    cfg = dict(MODEL_REGISTRY.get(model_id) or {})
    try:
        from app.services.model_catalog import list_models as catalog_models
        for m in catalog_models(include_unavailable=True):
            if m["id"] == model_id:
                # The provider's numbers fill the gaps; explicit registry values
                # still win, because those encode a call shape we tested.
                for key in ("label", "provider", "context", "max_output",
                            "supports_vision", "reasoning"):
                    if cfg.get(key) in (None, "") and m.get(key) is not None:
                        cfg[key] = m[key]
                break
    except Exception:      # noqa: BLE001 — a catalog outage must not block a chat
        pass
    cfg.setdefault("label", model_id)
    return cfg


def _known_model(model_id: str) -> bool:
    """Is this a model the router can actually call?

    Registry membership alone was the test, so every catalog-discovered model
    was rejected with "unknown model" at send time — the app offered it in the
    picker and then refused to run it.
    """
    if model_id in MODEL_REGISTRY:
        return True
    try:
        from app.services.model_catalog import list_models as catalog_models
        return any(m["id"] == model_id for m in catalog_models(include_unavailable=True))
    except Exception:      # noqa: BLE001
        return False       # catalog down: registry models still work


# ------------------------------------------------------------- sessions ------
@chat_router.get("/sessions")
def list_sessions(user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    return _with_client(ChatRepo(team_id).list(), team_id)


def _with_client(chats: list[dict], team_id: str) -> list[dict]:
    """Say whose chat each one is, so the list can be grouped by client.

    A chat carries only a case id. The client is looked up once per case per
    request. A chat with no case is "General"; one whose case has since been
    deleted keeps its place under "Deleted case" instead of vanishing or
    breaking the list.
    """
    seen: dict = {}
    for c in chats:
        cid = c.get("case_id")
        if not cid:
            c.update(client_id=None, client_name="General", case_name=None)
            continue
        if cid not in seen:
            try:
                r = resolve_case(cid, team_id)
            except Exception:      # noqa: BLE001 — a lookup failure must not hide the list
                r = None
            if r:
                from app.storage.repositories import ClientRepo
                cl = ClientRepo(team_id).get(r["client_id"])
                seen[cid] = (r["client_id"], cl.display_name if cl else "Client",
                             getattr(r["case"], "name", None))
            else:
                seen[cid] = (None, "Deleted case", None)
        c["client_id"], c["client_name"], c["case_name"] = seen[cid]
    return chats


MODES = ("general", "soa", "roa", "compliance")
# The modes that draft a client document against a case: a case is required, and the
# reply is split into the document, the adviser notes and the trace.
DRAFTING = ("soa", "roa")


def _mode_of(chat: dict) -> str:
    """general | soa | roa | compliance. Chats saved before ParaIQ carry no mode: a
    bound case meant the SoA kit then, so it still does."""
    m = chat.get("mode")
    # A general chat with a case bound cannot exist through the API (see
    # _check_mode); if the file says so anyway, the case wins, as it always did.
    if m == "general" and chat.get("case_id"):
        return "soa"
    if m in MODES:
        return m
    return "soa" if chat.get("case_id") else "general"


def _task_of(chat: dict) -> str:
    """The model-assignment task a chat runs under. Each mode has its own, because
    their costs and their kits are nothing alike."""
    from app.services import task_models as _tm
    return {"soa": _tm.SOA, "roa": _tm.ROA, "compliance": _tm.COMPLIANCE_CHAT}.get(_mode_of(chat), _tm.CHAT)


def _event_of(chat: dict) -> str:
    """The telemetry event name. Distinct names, no schema change (see the note
    where the turn is recorded)."""
    return {"soa": "soa.chat", "roa": "roa.chat", "compliance": "compliance.chat"}.get(_mode_of(chat), "chat.message")


def _purpose_of(chat: dict) -> str:
    """The run_gateway purpose: which kit this chat reads."""
    return {"compliance": "compliance_chat", "roa": "roa"}.get(_mode_of(chat), "soa")


def _model_or_503(chat: dict, fallback, user=None, team_id=None) -> str:
    """The model assigned to this chat's task. With none assigned the person is told
    so, and the supplier is told too, instead of a run going to some built-in model."""
    from app.services import task_models as _tm
    try:
        return _tm.require_model(_task_of(chat), fallback)
    except _tm.NotAssigned as exc:
        try:
            from app.services import telemetry
            telemetry.record(_event_of(chat),
                             team_id=team_id, user_id=getattr(user, "user_id", None),
                             role=getattr(user, "role", None), ok=False, error=str(exc),
                             meta={"front": "AI", "cat": "route"})
        except Exception:                                      # noqa: BLE001
            pass
        raise HTTPException(503, str(exc))


class SessionCreate(BaseModel):
    model_id: str = SOA_REASONING_MODEL
    case_id: Optional[str] = None
    mode: Optional[str] = Field(None, max_length=20)   # general | soa | roa | compliance


def _check_mode(mode: str, case_id: Optional[str]) -> None:
    """The combinations that make sense. soa IS the case-bound kit, so it needs a
    case; general is the plain chat, so it has none; compliance may have either."""
    if mode not in MODES:
        raise HTTPException(400, f"mode must be one of: {', '.join(MODES)}")
    if mode == "soa" and not case_id:
        raise HTTPException(400, "an SoA chat needs a case")
    if mode == "roa" and not case_id:
        raise HTTPException(400, "a record of advice chat needs a case")
    if mode == "general" and case_id:
        raise HTTPException(400, "a general chat has no case; use SoA or compliance mode to attach one")


@chat_router.post("/sessions")
def create_session(body: SessionCreate, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    if body.case_id and not resolve_case(body.case_id, team_id):
        raise HTTPException(404, "case not found or has no CCM")
    # THE SERVER PICKS THE MODEL, NOT THE BROWSER. The chat screen used to
    # fetch the whole catalogue purely so it could put models[0].id in this
    # field, which meant an empty catalogue produced "No models available" and
    # no chat at all — on a screen that no longer offers a choice. Whatever the
    # browser sends is ignored.
    from app.services import task_models as _tm
    from app.core.config import DEFAULT_EXTRACTION_MODEL
    mode = body.mode or ("soa" if body.case_id else "general")
    _check_mode(mode, body.case_id)
    assigned = _model_or_503({"case_id": body.case_id, "mode": mode},
                             DEFAULT_EXTRACTION_MODEL, user, team_id)
    return ChatRepo(team_id).create(model_id=assigned, case_id=body.case_id, mode=mode)


@chat_router.get("/sessions/{chat_id}")
def get_session(chat_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    chat = ChatRepo(team_id).get(chat_id)
    if not chat:
        raise HTTPException(404, "chat not found")
    return chat


class SessionPatch(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    model_id: Optional[str] = Field(None, max_length=200)
    case_id: Optional[str] = Field(None, max_length=64)       # send "" to unbind
    reasoning_effort: Optional[str] = Field(None, max_length=20)
    mode: Optional[str] = Field(None, max_length=20)


@chat_router.patch("/sessions/{chat_id}")
def patch_session(chat_id: str, body: SessionPatch, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    patch = {}
    if body.title is not None:
        patch["title"] = body.title
    if body.model_id is not None:
        patch["model_id"] = body.model_id
    if body.reasoning_effort is not None:
        patch["reasoning_effort"] = body.reasoning_effort
    if body.case_id is not None:
        cid = body.case_id or None
        if cid and not resolve_case(cid, team_id):
            raise HTTPException(404, "case not found or has no CCM")
        patch["case_id"] = cid
    repo = ChatRepo(team_id)
    current = repo.get(chat_id)
    if not current:
        raise HTTPException(404, "chat not found")
    # The mode after this patch. Binding a case to a general chat makes it an SoA
    # chat and unbinding the case of an SoA chat makes it general, as it always
    # did; a compliance chat stays compliance either way. An explicit mode wins.
    cur_mode = _mode_of(current)
    new_case = patch["case_id"] if "case_id" in patch else current.get("case_id")
    if body.mode is not None:
        new_mode = body.mode
    elif cur_mode == "general" and new_case:
        new_mode = "soa"
    elif cur_mode in DRAFTING and not new_case:
        new_mode = "general"
    else:
        new_mode = cur_mode
    _check_mode(new_mode, new_case)
    if new_mode != current.get("mode"):
        patch["mode"] = new_mode
    chat = repo.update(chat_id, patch)
    if not chat:
        raise HTTPException(404, "chat not found")
    return chat


@chat_router.delete("/sessions/{chat_id}")
def delete_session(chat_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    if not ChatRepo(team_id).delete(chat_id):
        raise HTTPException(404, "chat not found")
    return {"ok": True}


class TruncateBody(BaseModel):
    keep: int          # keep the first N messages, drop the rest


@chat_router.post("/sessions/{chat_id}/truncate")
def truncate(chat_id: str, body: TruncateBody, user=Depends(current_user), team: Optional[str] = None):
    """Drop messages from an index onward. Backs 'regenerate' (drop the last
    assistant turn) and 'edit and resend' (drop from the edited message on)."""
    team_id = _team_of(user, team)
    chat = ChatRepo(team_id).truncate(chat_id, max(0, body.keep))
    if not chat:
        raise HTTPException(404, "chat not found")
    return chat


# ---------------------------------------------------------------- figures -----
# A diagram or chart the model wrote with a slip of syntax is put right by the SCREEN
# first (rules, judged by the real parser). What the rules cannot fix can be sent here
# once or twice. See services/figure_repair.py for what this does and does not do.
_FIG_TRIES: dict = {}          # (team, chat, figure id) -> attempts this run of the app
_FIG_MAX_TRIES = 3


class FigureRepairBody(BaseModel):
    kind: str                  # "mermaid" | "chart"
    source: str                # the figure exactly as stored
    error: str = ""            # what the parser said about it
    previous: str = ""         # a first repair that also failed, on the second try
    previous_error: str = ""


class FigureCommitBody(BaseModel):
    kind: str
    original: str
    repaired: Optional[str] = None
    how: str                   # "rules" | "model" | "dropped"


@chat_router.post("/sessions/{chat_id}/figure/repair")
def figure_repair(chat_id: str, body: FigureRepairBody, user=Depends(current_user),
                  team: Optional[str] = None):
    """One syntax-only repair of one figure, from the chat's own model.

    Returns {"candidate": text | None, "reason": ...}. It NEVER returns an error status
    for a repair that could not be made: "no candidate" is a normal answer and the screen
    then draws nothing for that figure. The answer is only a candidate -- the screen
    accepts it after the real parser has taken it and it says exactly what the original
    said, and only then asks for it to be stored (figure/commit).

    Only a figure that is really in this chat is repaired, so this cannot be used as a
    general way to call the model. No new control-panel task: the chat's own model runs
    it (the SoA model for a case-bound chat, the chat model otherwise), at minimal
    reasoning, with a prompt that holds the one figure and the parser's complaint and
    nothing about the client, the case or the conversation.
    """
    from app.services import figure_repair as fr, task_models as _tm
    team_id = _team_of(user, team)
    repo = ChatRepo(team_id)
    chat = repo.get(chat_id)
    if not chat:
        raise HTTPException(404, "chat not found")
    kind = body.kind.lower()
    if kind not in fr.FIGURES or not body.source.strip() or len(body.source) > fr.MAX_SOURCE:
        return {"candidate": None, "reason": "not_repairable"}
    if not any(fr.contains(m.get(f), kind, body.source)
               for m in chat.get("messages", []) if m.get("role") == "assistant"
               for f in ("content", "raw", "issues")):
        return {"candidate": None, "reason": "not_in_chat"}
    if repo.figure_given_up(chat_id, kind, body.source):
        return {"candidate": None, "reason": "already_tried"}
    key = (team_id, chat_id, fr.digest(kind, body.source))
    if _FIG_TRIES.get(key, 0) >= _FIG_MAX_TRIES:
        return {"candidate": None, "reason": "too_many"}
    _FIG_TRIES[key] = _FIG_TRIES.get(key, 0) + 1

    t0 = _time.monotonic()
    candidate, res = "", None
    try:
        model_id = _model_or_503(chat, chat.get("model_id"), user, team_id)
        res = model_router.complete(
            model_id=model_id,
            messages=fr.build_messages(kind, body.source, body.error, body.previous, body.previous_error),
            max_tokens=None, temperature=0.0, reasoning_effort="minimal", timeout=90)
        if not getattr(res, "error", None):
            candidate = fr.extract_block(res.text, kind)
            if len(candidate) > fr.MAX_SOURCE * 2:
                candidate = ""
    except Exception:                                            # noqa: BLE001 -- no repair is not a failure
        candidate = ""
    try:
        telemetry.record(
            "figure.repair", team_id=team_id, user_id=getattr(user, "user_id", None),
            role=getattr(user, "role", None), ok=bool(candidate),
            tokens_in=getattr(res, "tokens_in", 0) or 0, tokens_out=getattr(res, "tokens_out", 0) or 0,
            reasoning_tokens=getattr(res, "reasoning_tokens", 0) or 0,
            cached_tokens=getattr(res, "cached_tokens", 0) or 0,
            ms=int((_time.monotonic() - t0) * 1000),
            meta={"front": "AI", "cat": "figure", "where": kind, "effort": "minimal"})
    except Exception:                                            # noqa: BLE001
        pass
    return {"candidate": candidate or None, "reason": None if candidate else "empty"}


@chat_router.post("/sessions/{chat_id}/figure/commit")
def figure_commit(chat_id: str, body: FigureCommitBody, user=Depends(current_user),
                  team: Optional[str] = None):
    """Store a repair the screen has already checked, or note that a figure was given up on.

    "rules" / "model": replace that figure's inside, and only that, in the stored message
    (and in `raw`, which is what the model reads back as its own earlier turn, so it stops
    copying its own mistake). "dropped": remember it so a reload does not ask again.
    Nothing is changed when the exact figure is not in the chat. Counts only are kept."""
    from app.services import figure_repair as fr
    team_id = _team_of(user, team)
    repo = ChatRepo(team_id)
    kind = body.kind.lower()
    if kind not in fr.FIGURES or body.how not in fr.OUTCOMES:
        raise HTTPException(400, "unknown figure kind or outcome")
    if body.how == "dropped":
        got = repo.figure_given_up(chat_id, kind, body.original, record=True)
        if got is None:
            raise HTTPException(404, "chat not found")
        return {"changed": 0, "recorded": bool(got)}
    repaired = (body.repaired or "").strip()
    if not repaired or repaired == body.original.strip() or len(repaired) > fr.MAX_SOURCE * 2:
        raise HTTPException(400, "nothing to store")
    res = repo.patch_figure(chat_id, kind, body.original, repaired, body.how)
    if res is None:
        raise HTTPException(404, "chat not found")
    return res


@chat_router.get("/cases")
def chat_cases(user=Depends(current_user), team: Optional[str] = None):
    """Cases selectable in the chat area = cases with an approved CCM."""
    team_id = _team_of(user, team)
    return list_case_models(team_id)


# ------------------------------------------------------- prompt assembly -----
def _case_context(case_id: str, team_id: str, purpose: str = "soa") -> tuple[str, str]:
    """(kit, ccm_block) for a bound case. Raises HTTPException if unusable.

    THE KIT FETCH CAN FAIL, AND IT USED TO FAIL AS A 500. soa_system_prompt()
    raises ResUnavailable — not HTTPException — so a kit service that was down,
    a lapsed licence, or a Cloudflare edge block surfaced as an uncaught
    exception and a stack trace in the browser. This installation has no local
    kits at all, so that is not a remote possibility: it is what every firm sees
    the first time their licence or their internet has a bad minute.

    res_client's own messages are already written for a person to read, so they
    are passed straight through rather than replaced with something vaguer. 503
    rather than 500 because the request was valid and the app is fine — a
    dependency is not.
    """
    resolved = resolve_case(case_id, team_id)
    if not resolved:
        raise HTTPException(404, "the case this chat was about no longer exists")
    ccm = CCMRepo(team_id).get_current(resolved["client_id"], case_id)
    if ccm is None:
        raise HTTPException(409, "this case has no approved client information yet; confirm the facts first")
    block = render_ccm_for_prompt(ccm)
    marks = roa_case.legend(ccm)
    if marks:
        block += "\n\n" + marks
    if purpose == "roa":
        # The earlier advice and the adviser's record ride after the picture.
        try:
            block += "\n\n" + roa_inputs.prompt_block(team_id, resolved["client_id"], case_id)
        except roa_inputs.NotReady as exc:
            raise HTTPException(409, str(exc)) from exc
        found = roa_case.changes(team_id, resolved["client_id"], case_id)
        if found:
            block += ("\n\n===== WHAT DIFFERS FROM THE PICTURE THE EARLIER ADVICE RELIED ON "
                      "(worked out by the app) =====\n" + roa_case.changes_text(found) + "\n===== END =====")
    res = _resource_or_503(purpose)
    return res, block


def _resource_or_503(purpose: str) -> str:
    """The kit for this purpose, through the run gateway (the one place that
    decides where kit text comes from). Failure is told in words, not a trace."""
    what = ("compliance" if purpose.startswith("compliance")
            else "record of advice" if purpose == "roa" else "SoA")
    try:
        return run_gateway.system_prompt(purpose)
    except Exception as exc:                        # noqa: BLE001
        raise HTTPException(
            503, f"the {what} resource is unavailable, so this chat cannot run: {exc}") from exc


def _said(m: dict) -> str:
    """What the model itself wrote for a stored message, for resending to it.

    A case-bound reply is stored as the client's document (`content`) plus the
    whole of what the model emitted (`raw`, present only when the model split it
    into document / issue summary / trace). The model's own earlier turns go
    back to it exactly as it wrote them, so splitting what the CHAT SHOWS does
    not change what the MODEL SEES.
    """
    return m.get("raw") or m["content"]


def _build_messages(chat: dict, new_message: str,
                    history: Optional[list] = None, *, team_id: str) -> list[dict]:
    """Kit → CCM → history → new message when a case is bound (identical order
    to the SoA call, so the kit+CCM prefix caches); plain system otherwise."""
    if history is None:
        history = [{"role": m["role"], "content": _said(m)}
                   for m in chat.get("messages", [])]

    # A compliance chat with no case is the kit and the conversation, nothing else.
    if _mode_of(chat) == "compliance" and not chat.get("case_id"):
        messages = [{"role": "system", "content": _resource_or_503("compliance_chat")}]
        messages.extend(history)
        messages.append({"role": "user", "content": new_message})
        return messages

    if chat.get("case_id"):
        # Shape matched to the terminal runner that works: kit WHOLE as the
        # system message, then the CCM and the instruction together in ONE user
        # turn. No synthetic assistant acknowledgement — the runner has none,
        # and an invented turn is context the model has to reconcile.
        res, ccm_block = _case_context(chat["case_id"], team_id, _purpose_of(chat))
        # What was asked and answered on the case, so a chat neither asks again nor guesses.
        resolved = resolve_case(chat["case_id"], team_id)
        if resolved:
            told = question_list.block(team_id, resolved["client_id"], chat["case_id"])
            if told:
                ccm_block += "\n\n" + told
        messages = [{"role": "system", "content": res}]
        turns = history + [{"role": "user", "content": new_message}]
        first_user = next((i for i, m in enumerate(turns) if m["role"] == "user"), None)
        if first_user is not None:
            turns = list(turns)
            turns[first_user] = {
                "role": "user",
                "content": (ccm_block + "\n\n=== INSTRUCTION ===\n"
                            + turns[first_user]["content"]),
            }
        else:
            messages.append({"role": "user", "content": ccm_block})
        messages.extend(turns)
        return messages

    messages = [{"role": "system", "content": PLAIN_SYSTEM}]
    messages.extend(history)
    messages.append({"role": "user", "content": new_message})
    return messages


@chat_router.get("/sessions/{chat_id}/context")
def context_estimate(chat_id: str, user=Depends(current_user), team: Optional[str] = None):
    """What a send costs, as a number the UI can show. Nothing is compared to a
    limit here and nothing is blocked — a rough chars/4 estimate is not a fact
    worth refusing a real run over."""
    team_id = _team_of(user, team)
    chat = ChatRepo(team_id).get(chat_id)
    if not chat:
        raise HTTPException(404, "chat not found")
    cfg = _model_cfg(chat["model_id"])
    if _mode_of(chat) == "compliance" and not chat.get("case_id"):
        res = _resource_or_503("compliance_chat")
        history = sum(_est_tokens(_said(m)) for m in chat.get("messages", []))
        return {"case_bound": False, "mode": "compliance",
                "res_tokens": _est_tokens(res), "ccm_tokens": 0,
                "history_tokens": history,
                "prompt_tokens": _est_tokens(res) + history,
                "model_label": cfg["label"], **_room_report(chat, team_id)}
    if not chat.get("case_id"):
        return {"case_bound": False, "mode": _mode_of(chat), "prompt_tokens": 0,
                "model_label": cfg["label"]}
    res, ccm_block = _case_context(chat["case_id"], team_id, _purpose_of(chat))
    history = sum(_est_tokens(_said(m)) for m in chat.get("messages", []))
    prompt = _est_tokens(res) + _est_tokens(ccm_block) + history
    return {
        "case_bound": True,
        "mode": _mode_of(chat),
        "res_tokens": _est_tokens(res),
        "ccm_tokens": _est_tokens(ccm_block),
        "history_tokens": history,
        "prompt_tokens": prompt,
        "model_label": cfg["label"],
        **_room_report(chat, team_id),
    }


def _room_report(chat: dict, team_id: str) -> dict:
    """How much space is left for an answer, and whether to say so.

    A chat resends its whole history every turn, so the prompt grows and the
    room shrinks. THE HISTORY IS NEVER TRIMMED TO MAKE SPACE — a chat that
    quietly forgets its own early turns is worse than one that says it is full,
    because the forgetting is invisible and the fullness is not. When the room
    runs low the answer is a new chat on the same case, which rebuilds the
    prompt from the kit and CCM and nothing else.
    """
    from app.services import model_router as _mr
    from app.core.config import (ROOM_WARN_TOKENS,
                                 ROOM_FLOOR_TOKENS)
    from app.services import task_models as _tm

    model_id = _tm.model_for(_task_of(chat), chat.get("model_id"))
    try:
        messages = _build_messages(chat, "", team_id=team_id)
        provider = _mr._provider_of(model_id)
        room = _mr.output_room(provider, _mr._bare_id(model_id), messages)
    except Exception:                      # noqa: BLE001
        room = None
    if room is None:
        # The window is unknown, so there is nothing honest to report. Silence
        # beats a made-up number on a screen someone would act on.
        return {"room_known": False}
    return {
        "room_known": True,
        "room_left": room,
        "max_output": room,
        "warn": room <= ROOM_WARN_TOKENS,
        "full": room <= ROOM_FLOOR_TOKENS,
    }


def _refuse_if_full(chat: dict, team_id: str) -> None:
    """Stop a send that has no room left for an answer.

    Only at the floor, never as a precaution: the prompt figure is a chars/4
    estimate and refusing a real run over an estimate is exactly the kind of
    false failure this codebase has been burned by. At the floor there is no
    answer worth asking for, and sending anyway spends a prompt of hundreds of
    thousands of tokens to be told so by the provider.
    """
    report = _room_report(chat, team_id)
    if report.get("full"):
        left = report.get("room_left", 0)
        raise HTTPException(413, (
            f"This conversation has reached its length limit. About "
            f"{left:,} tokens are left, which is not enough for an answer. "
            f"Nothing has been lost. Ask for a summary of this chat, then "
            f"start a new chat on the same case and paste it in."))


# ------------------------------------------------------------ completion -----
class SendBody(BaseModel):
    message: str = ""
    model_id: Optional[str] = None      # override the session's model
    # Named by the client so the turn can be stopped for real. Aborting the
    # browser's fetch only stops the text arriving — the provider keeps
    # generating and the firm keeps paying. A bound turn sends ~172,000 tokens,
    # so this is exactly where stopping has to mean something.
    run_id: Optional[str] = None


def _run(chat_id: str, chat: dict, model_id: str, messages: list[dict],
         persist_user: Optional[str], *, user, team_id: str,
         run_id: Optional[str] = None, local: bool = False):
    """Persist the user turn, stream the reply, persist the reply.

    Takes the ALREADY-RESOLVED team, not a request parameter. A helper that
    re-derived it would need the session, and passing a session down into
    plumbing is how a team ends up being read from somewhere it should not be.
    Handlers resolve once, at the edge, and everything below works in that team.
    """
    # ASSIGNED, NOT STORED ON THE CHAT ROW. A case-bound chat is the SoA
    # surface and an unbound one is ordinary chat; they are separate
    # assignments because their costs are nothing alike — a bound turn carries
    # the SoA kit and the CCM at roughly 172,000 tokens, an unbound one about
    # 56. The reasoning effort travels with the model for the same reason it
    # exists at all: it was defaulting to "auto", which is sent as nothing, so
    # the setting appeared to do nothing no matter what anyone chose.
    from app.services import task_models as _tm
    _task = _task_of(chat)
    effort = _tm.effort_for(_task)
    if persist_user is not None:
        ChatRepo(team_id).append(chat_id, "user", persist_user)

    # NO NUMBER OF OURS. None here means "ask this endpoint for exactly what it
    # declares it can give" — the router reads that live from the provider's own
    # catalog entry. Sending nothing at all was worse than a bad guess: a
    # provider's default output is a fraction of its maximum (CoreWeave declares
    # 262,144 for GLM 5.2 and defaults to 65,536), so silence forfeited three
    # quarters of the room and truncated the SoA mid-reasoning.
    max_tokens = None

    usage = {"in": 0, "out": 0, "reasoning": 0, "cached": 0, "finish": None,
             "provider": None, "generation_id": None, "trace": None}

    # A CASE-BOUND REPLY ARRIVES AS THREE ARTEFACTS in one stream: the client's
    # document, then ===ISSUE_SUMMARY=== and the adviser's notes, then ===TRACE===
    # and a JSON record. Only the document belongs in the chat pane and in a Word
    # export; the other two are for the adviser and the platform. The split
    # happens on the wire so the person watching never sees a separator or the
    # trace scroll past. An unbound chat has no artefacts and is untouched.
    from app.services.artefact_split import SplitStream, split_text
    # Only a drafted advice document is split into document / notes / trace. A compliance
    # answer is the answer, shown whole.
    _bound_chat = _mode_of(chat) in DRAFTING

    def event_gen():
        full = []
        splitter = SplitStream() if _bound_chat else None
        # THE DOCUMENT IS DONE BUT THE REPLY IS NOT. After the client document the
        # model writes the adviser's notes and a trace, which are held back and
        # reach the browser only in the final event. For a minute or more nothing
        # arrived, and the screen sat on the document's last character with a
        # blinking cursor — indistinguishable from a stuck run. `phase` says what
        # is happening, and repeats (rate-limited) as proof the run is alive.
        hidden_chars = 0
        last_phase_at = 0.0
        errored = False
        error_text = None
        cancelled = False
        started_at = _time.time()
        token = cancel.begin(run_id, user.user_id, "Chat reply")
        # The pet for this run. Never raises; None just means no pet.
        pet = activity.start(user.user_id, "Chat reply", team_id=team_id,
                             case_id=chat.get("case_id"), local=local)
        reached_done = False
        from app.services.reasoning_signal import ReasoningSignal
        _thinking = ReasoningSignal()
        try:
            for ev in model_router.stream(model_id=model_id, messages=messages,
                                          max_tokens=max_tokens, temperature=0.0,
                                          reasoning_effort=effort):
                # Checked before every chunk is handled. Breaking here keeps
                # whatever was generated so far — a half-written answer is
                # usually worth reading, and throwing it away would make Stop
                # feel like Undo.
                if token is not None and token.cancelled():
                    cancelled = True
                    if splitter:
                        _held = splitter.close()
                        if _held:
                            yield f"data: {_json.dumps({'delta': _held})}\n\n"
                    yield f"data: {_json.dumps({'cancelled': True})}\n\n"
                    break
                if ev["type"] == "reasoning":
                    # A SIGNAL, NOT THE TEXT (0.7.22, services/reasoning_signal.py).
                    # A reasoning model can think for a minute before its first
                    # visible token, and with nothing on the wire the chat looks
                    # dead -- so the screen is told the moment reasoning starts,
                    # and about once a second after. It is never told WHAT the
                    # model is thinking: that shows how the app works underneath
                    # and helps no adviser. Nothing is accumulated either.
                    if _thinking.due():
                        yield f"data: {_json.dumps({'reasoning': True})}\n\n"
                    continue
                if ev["type"] == "delta":
                    full.append(ev["text"])
                    shown = splitter.feed(ev["text"]) if splitter else ev["text"]
                    if shown:
                        yield f"data: {_json.dumps({'delta': shown})}\n\n"
                    if splitter is not None and splitter.has_artefacts:
                        hidden_chars += len(ev["text"])
                        _now = _time.time()
                        if _now - last_phase_at >= 2.5:
                            last_phase_at = _now
                            yield f"data: {_json.dumps({'phase': 'notes', 'chars': hidden_chars})}\n\n"
                elif ev["type"] == "error":
                    errored = True
                    error_text = ev["error"]
                    usage["trace"] = ev.get("trace")
                    yield f"data: {_json.dumps({'error': ev['error']})}\n\n"
                    break
                elif ev["type"] == "done":
                    reached_done = True
                    if ev.get("text"):
                        full.clear()
                        full.append(ev["text"])
                    _art = split_text("".join(full)) if _bound_chat else None
                    if splitter:
                        # The few characters held back in case they were the
                        # start of a separator belong to the document now.
                        tail = splitter.close()
                        if tail:
                            yield f"data: {_json.dumps({'delta': tail})}\n\n"
                    usage["in"] = ev.get("tokens_in", 0)
                    usage["out"] = ev.get("tokens_out", 0)
                    usage["reasoning"] = ev.get("reasoning_tokens", 0)
                    usage["cached"] = ev.get("cached_tokens", 0)
                    usage["provider"] = ev.get("provider_name")
                    usage["generation_id"] = ev.get("generation_id")
                    usage["trace"] = ev.get("trace")
                    # "length" means the provider CUT IT OFF. An answer that
                    # stops early reads exactly like one that finished, and
                    # telling them apart used to mean opening OpenRouter's logs.
                    usage["finish"] = ev.get("finish_reason")
                    yield ("data: " + _json.dumps({"done": {
                        "tokens_in": usage["in"],
                        "tokens_out": usage["out"],
                        "reasoning_tokens": usage["reasoning"],
                        "cached_tokens": usage["cached"],
                        "provider_name": usage["provider"],
                        "finish_reason": usage["finish"],
                        # The authoritative client document and the adviser
                        # notes, so the browser replaces what it assembled from
                        # deltas with exactly what is stored.
                        **({"document": _art["document"], "issues": _art["issues"]}
                           if _art and _art["separated"] else {}),
                    }}) + "\n\n")
        except Exception as e:  # noqa: BLE001 — a crash must not hang the stream
            errored = True
            error_text = str(e)
            yield f"data: {_json.dumps({'error': str(e)})}\n\n"
        finally:
            cancel.end(run_id)
            # A stream closed before it said 'done' (the tab was shut) is a stop.
            activity.finish(pet, "stopped" if cancelled else "failed" if errored
                            else "done" if reached_done else "stopped")

        text = "".join(full)
        _stored, _raw, _issues = text, None, None
        if _bound_chat and text:
            _a = split_text(text)
            if _a["separated"]:
                _stored, _raw, _issues = _a["document"], text, _a["issues"]
        # Tables and figures the screen had to repair: counted and kept on the message,
        # and logged, so a drift in the model's output is visible. Never changes the text.
        _render_issues = _render_lint(_stored) if text else None
        if _render_issues:
            import logging as _logging
            _logging.getLogger("paraplanner.render").warning(
                "reply needed table/figure repair: %s (chat %s)", _render_issues, chat_id)
        # A cancelled reply is SAVED, marked as cut short. Discarding it would
        # lose work the firm has already paid for, and the partial answer is
        # usually the reason they stopped — they had read enough.
        if text and cancelled:
            ChatRepo(team_id).append(chat_id, "assistant", _stored,
                         tokens_in=usage["in"], tokens_out=usage["out"],
                         finish_reason="cancelled",
                         reasoning_tokens=usage["reasoning"],
                         cached_tokens=usage["cached"],
                         raw=_raw, issues=_issues, render_issues=_render_issues)
        elif text and not errored:
            ChatRepo(team_id).append(chat_id, "assistant", _stored,
                         tokens_in=usage["in"], tokens_out=usage["out"],
                         finish_reason=usage["finish"],
                         reasoning_tokens=usage["reasoning"],
                         cached_tokens=usage["cached"],
                         raw=_raw, issues=_issues, render_issues=_render_issues)

        # Usage goes to the control plane: counts and opaque ids, never the
        # prompt, the answer or the client's name. This is also the ONLY record
        # of a turn that FAILED, since an errored turn saves no assistant
        # message and the trace store that used to catch it is gone.
        # A CASE-BOUND TURN IS NOT AN ORDINARY CHAT MESSAGE, AND THE DASHBOARD
        # HAS TO BE ABLE TO SAY SO. An unbound turn sends ~56 tokens; a bound one
        # sends the SoA kit and the CCM, around 172,000. Both reported as
        # "chat.message", so the single most expensive operation in the product
        # was averaged in with idle questions and could not be costed at all.
        #
        # A DIFFERENT EVENT NAME, not a new field: `event` is already a column on
        # the control plane and already grouped by on the dashboard, so this
        # separates them with no schema change and no migration. Bound chat IS
        # the SoA drafting path — stream_soa() in soa.py is dead code, nothing
        # calls it — so the name says soa rather than inventing a third category.
        _bound = _mode_of(chat) != "general"
        _res_version = None
        if _bound:
            try:
                _res_version = run_gateway.stamp(_purpose_of(chat)).get("version")
            except Exception:                   # noqa: BLE001
                pass                            # metadata must never fail a turn

        telemetry.record(
            _event_of(chat),
            team_id=team_id,
            user_id=user.user_id, role=user.role,
            model=model_id,
            tokens_in=usage["in"], tokens_out=usage["out"],
            reasoning_tokens=usage["reasoning"], cached_tokens=usage["cached"],
            ms=int((_time.time() - started_at) * 1000),
            ok=not errored and not cancelled,
            error=("cancelled" if cancelled else error_text if errored else None),
            res_version=_res_version,
            # The diagnosis the comment below says belongs in telemetry: which
            # endpoint served the turn, its id for the call, how it ended.
            meta={"provider": usage.get("provider"),
                  "generation_id": usage.get("generation_id"),
                  "finish": usage.get("finish"),
                  "cutoff": usage.get("finish") == "length",
                  "trace": usage.get("trace")},
        )

        # NO TRACE IS WRITTEN. The trace store used to persist the full prompt,
        # the reasoning stream and the answer for every turn — a second copy of
        # the client's CCM and their entire conversation living outside the case
        # folder, plus the shipment kit in plaintext, in two places. On a firm's
        # own machine that is client personal information nobody asked to have
        # duplicated, and nothing in the app ever read it back.
        #
        # What it was genuinely good for was diagnosing a turn that FAILED,
        # since an errored turn saves no assistant message and so leaves no
        # record at all. That belongs in telemetry instead: model, provider,
        # generation id, token counts, finish reason and error — enough to
        # diagnose, carrying no prompt and no content. Until that exists,
        # `usage` above still holds every one of those fields.

        yield "data: [DONE]\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@chat_router.post("/sessions/{chat_id}/send")
def send(chat_id: str, body: SendBody, request: Request, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    chat = ChatRepo(team_id).get(chat_id)
    if not chat:
        raise HTTPException(404, "chat not found")
    if not body.message.strip():
        raise HTTPException(400, "empty message")

    # WHATEVER THE BROWSER SENT IS IGNORED. The model is assigned per task on
    # the control panel; a firm has no picker any more and body.model_id is
    # accepted only so an older cached page does not fail validation.
    from app.services import task_models as _tm
    model_id = _model_or_503(chat, chat.get("model_id"), user, team_id)

    messages = _build_messages(chat, body.message, team_id=team_id)
    _refuse_if_full(chat, team_id)
    return _run(chat_id, chat, model_id, messages, persist_user=body.message,
                user=user, team_id=_team_of(user, team), run_id=body.run_id,
                local=activity.request_is_local(request))


@chat_router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str, user=Depends(current_user)):
    """Stop a run that is under way. Chat, extraction or review — all three.

    One endpoint for every long operation rather than three, because the
    mechanism is identical and a caller only ever holds a run id. Returns 404
    when the run is unknown, already finished, or belongs to someone else — the
    three are deliberately indistinguishable, so a run id cannot be probed.
    """
    if not cancel.cancel(run_id, user.user_id):
        raise HTTPException(404, "that run is not running")
    return {"ok": True, "cancelled": run_id}


@chat_router.get("/runs")
def list_runs(user=Depends(current_user)):
    """What this person has running now."""
    return {"runs": cancel.active(user.user_id)}


@chat_router.post("/sessions/{chat_id}/regenerate")
def regenerate(chat_id: str, body: SendBody, request: Request, user=Depends(current_user), team: Optional[str] = None):
    """Re-answer the last user turn. Drops the previous assistant reply first so
    the conversation doesn't accumulate two answers to one question."""
    team_id = _team_of(user, team)
    chat = ChatRepo(team_id).get(chat_id)
    if not chat:
        raise HTTPException(404, "chat not found")
    msgs = chat.get("messages", [])
    if not msgs:
        raise HTTPException(400, "nothing to regenerate")

    if msgs[-1]["role"] == "assistant":
        chat = ChatRepo(team_id).truncate(chat_id, len(msgs) - 1)
        msgs = chat["messages"]
    if not msgs or msgs[-1]["role"] != "user":
        raise HTTPException(400, "no user message to answer")

    last_user = msgs[-1]["content"]
    history = [{"role": m["role"], "content": _said(m)} for m in msgs[:-1]]

    # The retry path. Same rule as the send path: assigned, never submitted.
    from app.services import task_models as _tm
    model_id = _model_or_503(chat, chat.get("model_id"), user, team_id)
    messages = _build_messages(chat, last_user, history=history, team_id=team_id)
    _refuse_if_full(chat, team_id)
    return _run(chat_id, chat, model_id, messages, persist_user=None,
                user=user, team_id=_team_of(user, team),
                run_id=getattr(body, "run_id", None),
                local=activity.request_is_local(request))


# ---------------------------------------------------------- diagnostics -----
@chat_router.post("/sessions/{chat_id}/diagnose")
def diagnose(chat_id: str, user=Depends(current_user), team: Optional[str] = None):
    """Isolate WHERE a case-bound chat fails, instead of guessing.

    Runs three escalating probes with a tiny output budget and reports the
    provider's real answer at each step:

      A  no kit          — proves the key and the model itself work
      B  kit only        — proves the provider accepts a ~0.6 MB request body
      C  kit + CCM       — proves the full prompt is accepted

    The first step that fails names the cause: A means credentials or model,
    B means request size or context, C means the CCM pushes it over. If all
    three pass but a real send still fails, the problem is the output budget,
    not the prompt — which is what max_output now clamps.
    """
    team_id = _team_of(user, team)
    chat = ChatRepo(team_id).get(chat_id)
    if not chat:
        raise HTTPException(404, "chat not found")
    if not chat.get("case_id"):
        raise HTTPException(400, "attach a case first — this diagnoses the case-bound path")

    model_id = chat["model_id"]
    res, ccm_block = _case_context(chat["case_id"], team_id, _purpose_of(chat))
    ping = "Reply with the single word: ok"

    steps = [
        ("A · model only", [{"role": "user", "content": ping}]),
        ("B · resource only", [{"role": "system", "content": res},
                          {"role": "user", "content": ping}]),
        ("C · resource + CCM", [{"role": "system", "content": res},
                           {"role": "user", "content": ccm_block},
                           {"role": "assistant", "content": "The client case memory is loaded."},
                           {"role": "user", "content": ping}]),
    ]

    # No budget of ours. The diagnostic must match the real call shape exactly,
    # and the real call now sends no max_tokens at all — a probe carrying a
    # ceiling the real send does not have can only report failures that aren't
    # real ones.
    probe_budget = None

    out = []
    for name, messages in steps:
        body_bytes = sum(len(m["content"].encode()) for m in messages)

        # STREAM, exactly like the real chat and exactly like the terminal
        # runner. This step used to call complete() with max_tokens=32, and
        # both halves of that were wrong:
        #   * non-streaming holds a 0.58 MB request open with no bytes moving
        #     while a reasoning model thinks — the gateway times out and
        #     answers 500. The runner streams every call for this reason.
        #   * a small token budget is consumed entirely by reasoning, so even a
        #     healthy model returns no visible text. The runner uses 32000 and
        #     warns about exactly this, so the budget here is the model's full
        #     ceiling — anything less can reproduce the same false failure.
        # A diagnostic that doesn't match the real call shape reports failures
        # that aren't real ones.
        text_parts, error, tokens_in, tokens_out = [], None, 0, 0
        try:
            for ev in model_router.stream(model_id=model_id, messages=messages,
                                          max_tokens=probe_budget, temperature=0.0):
                if ev["type"] == "delta":
                    text_parts.append(ev["text"])
                elif ev["type"] == "error":
                    error = ev["error"]
                    break
                elif ev["type"] == "done":
                    tokens_in = ev.get("tokens_in", 0)
                    tokens_out = ev.get("tokens_out", 0)
                    if ev.get("text"):
                        text_parts = [ev["text"]]
        except Exception as e:  # noqa: BLE001
            error = f"{type(e).__name__}: {e}"

        sample = "".join(text_parts).strip()
        # The REQUEST is what this step tests. A model that streamed cleanly but
        # spent its budget reasoning has proved the call works — reporting that
        # as a failure is what made a working 0.58 MB request look rejected.
        ok = not error
        out.append({
            "step": name,
            "ok": ok,
            "request_bytes": body_bytes,
            "request_mb": round(body_bytes / 1024 / 1024, 2),
            "prompt_tokens": tokens_in,
            "tokens_out": tokens_out,
            "error": error,
            "note": None if sample else (
                "Accepted and streamed, but the budget went to reasoning before "
                "any visible text. Lower the reasoning level or raise max tokens."),
            "sample": sample[:60],
        })
        if not ok:
            break        # no point escalating once a step fails

    cfg = _model_cfg(model_id)
    verdict = "All three steps passed — the prompt is fine for this model."
    failed = next((s for s in out if not s["ok"]), None)
    if failed:
        if failed["step"].startswith("A"):
            verdict = ("The model itself failed on a tiny request — this is a key, "
                       "entitlement or model-id problem, not the case. Check the "
                       "Models page and test this model there.")
        elif failed["step"].startswith("B"):
            verdict = (f"The model works, but the "
                       f"{failed['request_mb']} MB request carrying the SoA resource "
                       f"failed: {failed['error']}")
        else:
            verdict = ("Resource alone was accepted but resource + CCM was not — the CCM "
                       "pushes this past the limit. A longer-context model, or a "
                       "smaller CCM, is needed.")

    return {
        "model_id": model_id,
        "model_label": cfg["label"],
        # Reported as the PROVIDER declares them, or null. Never a stand-in
        # figure — a made-up ceiling in a diagnostic is worse than no ceiling.
        "model_context": cfg.get("context"),
        "max_output": cfg.get("max_output"),
        "res_chars": len(res),
        "ccm_chars": len(ccm_block),
        "steps": out,
        "verdict": verdict,
    }
