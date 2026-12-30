"""
The readiness review — pass B of the comprehension stage.

Assembles the call in the load-bearing order:

  system = readiness kit (identity+craft, guards, requirement index, output spec)
  user   = the DRAFT CCM, rendered whole            — the picture under review

The pass is BLIND to the source documents by construction: it receives only the
draft CCM (which already carries the adviser's instructions as narratives). It
therefore cannot invent, correct, or derive a fact — it can only report absence
against declared requirements and draft the queries that resolve it.

Findings are a SIBLING artefact to the CCM (never written into it), stored per
case and regenerable at any time without touching the CCM version. Disposition
(dismiss / edit / add) is the paraplanner's, applied via the store below.
"""
from datetime import datetime, timezone
from typing import Optional
from functools import lru_cache
import json
import os
import re
import uuid

from app.services import answers_state, asks, date_checks, practice, question_list, rounds, run_history, set_aside
from app.core.config import DEFAULT_FIRM, MODEL_REGISTRY
from app.storage import paths, disk
from app.services import partial_json
from app.storage.repositories import CCMRepo, ExtractionRepo
from app.services import roa_case, roa_inputs
from app.services.readiness_res import readiness_system_prompt, res_info
from app.services.res_client import res_meta
from app.services.readiness_res import RES_NAME as RES_NAME_READINESS
from app.services.model_router import router
from app.services import ccm_tables
from app.services import run_instruction

VALID_KINDS = {"missing", "conflict", "unclear", "confirmation_needed", "unbindable_instruction"}
VALID_SEVERITIES = {"blocking", "attention"}
VALID_GROUPS = {"blocking", "conflicts", "unclear"}

# Room that must be left for the answer before the review is sent. It does not limit
# the answer: that may run to whatever the model and its host allow. A prompt that
# does not leave this much is refused, because an oversized one is silently trimmed
# upstream and a review of half the requirement index reports absences that are not real.
REVIEW_ROOM = 64_000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ----------------------------------------------------------------- storage ----
def get_review(client_id: str, case_id: str, *, team: str, firm: str = DEFAULT_FIRM):
    """The case's review. One made before the latest fresh reading is history: nothing
    reads it as the case's review (see services/rounds.py)."""
    review = disk.read_json(paths.review_file(firm, team, client_id, case_id), default=None)
    if not review or rounds.is_earlier(team, client_id, case_id, review.get("generated_at")):
        return None
    return question_list.lay_review(team, client_id, case_id, review)


def save_review(client_id: str, case_id: str, review: dict, *, team: str, firm: str = DEFAULT_FIRM) -> None:
    disk.write_json(paths.review_file(firm, team, client_id, case_id), review)


def patch_finding(client_id: str, case_id: str, finding_id: str, patch: dict,
                  *, team: str, firm: str = DEFAULT_FIRM):
    """Paraplanner disposition: status, query edits, and the adviser's answer.
    Never touches model-authored detail — the audit trail stays honest."""
    review = get_review(client_id, case_id, team=team, firm=firm)
    if not review:
        return None
    allowed = {"status", "query", "resolution", "answer_source"}
    given = patch.get("parts")
    for coll in ("findings", "confirmations", "candidates"):
        for item in review.get(coll, []):
            iid = item.get("finding_id") or item.get("confirmation_id") or item.get("candidate_id")
            if iid == finding_id:
                for k, v in patch.items():
                    if k in allowed:
                        item[k] = v
                if "query" in patch:
                    item.pop("asks", None)       # the person's own wording is now the question
                    item.pop("parts", None)
                    item.pop("partial", None)
                if "resolution" in patch:
                    item.pop("parts", None)      # one answer in the person's words covers it
                    item.pop("partial", None)
                    item.pop("answered_with", None)
                    item["answered_at"] = _now()
                if given:
                    text, complete = answers_state.set_parts(item, given)
                    item["resolution"], item["partial"] = text, bool(text) and not complete
                    item["status"] = "resolved" if complete else "open"
                    item.pop("answered_with", None)
                    item["answered_at"] = _now()
                    practice.record(team, client_id, item.get("asks"), item["parts"], by=str(patch.get("by") or ""))
                if patch.get("status") == "open" and "resolution" not in patch and not given:
                    item.pop("answered_with", None)
                item["edited_at"] = _now()
                _to_list(team, client_id, case_id, review, iid, patch, item)
                answers_state.settle(review)
                _recount(review)   # a dismissed or answered finding leaves the counts
                save_review(client_id, case_id, review, team=team, firm=firm)
                return review
    return None


def _to_list(team, client_id, case_id, review, iid, patch: dict, item: dict) -> None:
    """What was done on the review screen, kept against the question itself."""
    where = (team, client_id, case_id, "review", run_history.run_id_of(review, "review"), iid)
    by = str(patch.get("by") or "")
    if "query" in patch:
        question_list.reword(*where, str(patch["query"]))
    if patch.get("parts"):
        question_list.write(*where, parts=patch["parts"], by=by)
    elif "resolution" in patch:
        question_list.write(*where, whole=str(patch["resolution"] or ""), by=by)
    elif patch.get("status") == "open":
        if item.get("set_aside_reason") is not None:
            question_list.unaside(*where)              # brought back: its answers stand
        else:
            question_list.write(*where, whole="", by=by)       # reopened: asked again
            item.pop("resolution", None)
            item.pop("parts", None)
            item.pop("partial", None)


def add_finding(client_id: str, case_id: str, data: dict, *, team: str, firm: str = DEFAULT_FIRM):
    """A paraplanner-authored query, added beside the model's findings."""
    review = get_review(client_id, case_id, team=team, firm=firm)
    if not review:
        return None
    finding = {
        "finding_id": f"pp_{uuid.uuid4().hex[:8]}",
        "kind": data.get("kind", "missing"),
        "severity": data.get("severity", "attention"),
        "group": data.get("group", "unclear"),
        "title": data.get("title", ""),
        "detail": data.get("detail", ""),
        "query": data.get("query", ""),
        "requirement_source": {"type": "paraplanner", "id": None, "item": None, "behavior": None},
        "refers_to": {"parameters": [], "narratives": [], "observations": []},
        "status": "open",
        "authored_by": "paraplanner",
        "added_at": _now(),
    }
    review.setdefault("findings", []).append(finding)
    _recount(review)
    save_review(client_id, case_id, review, team=team, firm=firm)
    return review


# ------------------------------------------------------------- the run --------
def _render_ccm(ccm: dict) -> str:
    # Spreadsheets attached to the picture are part of it (services/ccm_tables.py):
    # a slim index in the JSON, the full tables after the END marker.
    body, tables_block = ccm_tables.dump_with_tables(ccm, 1)
    text = (
        "===== DRAFT CLIENT CASE MEMORY (CCM) — UNDER REVIEW =====\n"
        "This is the draft picture the comprehension pass built. It is NOT yet\n"
        "approved. Review it against the requirement index per your resource. You are\n"
        "blind to the source documents; the picture is all you have and all you\n"
        "may speak about.\n\n"
        + body
        + "\n===== END CCM ====="
    )
    return text + ("\n\n" + tables_block if tables_block else "")


def _strip_fences(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    # some reasoning models prepend a <think> block despite instructions
    text = re.sub(r"^<think>.*?</think>\s*", "", text, flags=re.S)
    i = text.find("{")
    return text[i:] if i > 0 else text


def _looks_truncated(body: str) -> bool:
    """A JSON document that opens and never closes was cut off, not malformed."""
    body = (body or "").strip()
    if not body.startswith("{"):
        return False
    depth = 0
    in_str = esc = False
    for ch in body:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
    return depth > 0 or in_str


def check_dates(client_id: str, case_id: str, review: dict, *, team: str, firm: str = DEFAULT_FIRM) -> None:
    """Add the arithmetic checks to a review already made, so an older case has them too."""
    ccm = _resolve_ccm(client_id, case_id, team, firm)[0]
    if ccm is not None and date_checks.merge(review, ccm):
        set_aside.apply(set_aside.read(team, client_id, case_id), review["findings"],
                        lambda f: f.get("title") or f.get("query"))
        _recount(review)
        save_review(client_id, case_id, review, team=team, firm=firm)


def _recount(review: dict) -> None:
    counts = {"blocking": 0, "conflict": 0, "unclear": 0, "attention": 0,
              "confirmation": 0, "candidate": 0}
    for f in review.get("findings", []):
        # A finding the paraplanner has dismissed or the adviser has answered is
        # no longer outstanding. Counting it would leave the pipeline reporting
        # blocking work after the work was done, and nothing would ever clear.
        if f.get("status") in ("dismissed", "resolved", "answered"):
            continue
        if f.get("severity") == "blocking":
            counts["blocking"] += 1
        else:
            counts["attention"] += 1
        if f.get("kind") == "conflict":
            counts["conflict"] += 1
        elif f.get("kind") in ("unclear", "confirmation_needed", "unbindable_instruction"):
            counts["unclear"] += 1
    counts["confirmation"] = sum(1 for c in review.get("confirmations", [])
                                 if c.get("status") == "open")
    counts["candidate"] = len(review.get("candidates", []))
    review.setdefault("summary", {})["counts"] = counts


def _validate(parsed: dict) -> dict:
    """Server-side backstop on the model output. Invalid enum values are coerced
    to the safe reading (attention/unclear), never dropped — a malformed finding
    is still a finding the paraplanner should see.

    Also accepts the PREVIOUS finding shape. A model working from habit still
    emits `detail` and `requirement_source`; those are folded into the new
    fields rather than discarded, so no run loses content over a format change.
    """
    parsed.setdefault("findings", [])
    parsed.setdefault("confirmations", [])
    parsed.setdefault("candidates", [])
    parsed.setdefault("nominated_strategies", [])
    parsed.setdefault("section_feasibility", [])
    seen = set()
    for i, f in enumerate(parsed["findings"]):
        fid = f.get("finding_id") or f"f{i+1}"
        if fid in seen:
            fid = f"{fid}_{i}"
        f["finding_id"] = fid
        seen.add(fid)
        if f.get("kind") not in VALID_KINDS:
            f["kind"] = "unclear"
        if f.get("severity") not in VALID_SEVERITIES:
            f["severity"] = "attention"
        if f.get("group") not in VALID_GROUPS:
            f["group"] = ("blocking" if f["severity"] == "blocking"
                          else "conflicts" if f["kind"] == "conflict" else "unclear")
        f.setdefault("status", "open")
        f["asks"] = asks.clean(f.get("asks"))
        f["query"] = str(f.get("query") or "") or asks.joined(f["asks"])
        for key in ("from", "why", "form"):
            f[key] = str(f.get(key) or "")
        f.setdefault("refers_to", {"parameters": [], "narratives": [], "observations": []})

        # new shape: the detail lives in lists, not prose
        for key in ("missing_items", "holds"):
            v = f.get(key) or []
            f[key] = v if isinstance(v, list) else [str(v)]

        # old shape -> new, losing nothing
        legacy = f.pop("requirement_source", None) or {}
        if "about" not in f:
            f["about"] = {"type": legacy.get("type", "picture"),
                          "id": legacy.get("id"),
                          "name": legacy.get("item") or ""}
        detail = f.pop("detail", None)
        if detail:
            target = "holds" if f["kind"] in ("conflict", "count_mismatch") else "missing_items"
            if not f[target]:
                f[target] = [detail]
    for i, c in enumerate(parsed["confirmations"]):
        c.setdefault("confirmation_id", f"c{i+1}")
        c.setdefault("status", "open")
    answers_state.link(parsed)
    for f in parsed["findings"]:
        if f.get("asked_in") and not f["asks"]:
            f["query"] = ""          # its question is the one it points to
    for i, x in enumerate(parsed["candidates"]):
        x.setdefault("candidate_id", f"x{i+1}")
    # Silence means held: the spec makes an omitted heading a positive statement,
    # so a stray "held" row is dropped rather than shown as needing attention.
    parsed["section_feasibility"] = [
        s for s in parsed["section_feasibility"] if s.get("evidence_status") != "held"
    ]
    _recount(parsed)
    return parsed


def _newer_update(client_id: str, case_id: str, team: str, approved: dict) -> bool:
    """A case made from an earlier one starts approved, so new documents read since then are
    what needs reviewing."""
    if not roa_case.linked(team, client_id, case_id):
        return False
    from app.services import run_history
    good = run_history.latest_good_extraction(team, client_id, case_id)
    return bool(good) and (good.get("saved_at") or "") > (approved.get("_saved_at") or "")


def _record_of_advice_run(client_id: str, case_id: str, team: str, ccm: dict) -> str:
    """For a case made from an earlier one: the earlier advice, what differs, and the run line."""
    if not roa_case.linked(team, client_id, case_id):
        return ""
    base = roa_case.base_of(team, client_id, case_id)
    parts = [roa_case.legend(ccm), roa_inputs.earlier_block(team, client_id, case_id)]
    if base:
        parts.append("===== WHAT DIFFERS SINCE THE EARLIER ADVICE (worked out by the app) =====\n"
                     + roa_case.changes_text(roa_case.compare(base, ccm)) + "\n===== END =====")
    parts.append("=== RUN: RECORD OF ADVICE ===")
    return "\n\n" + "\n\n".join(p for p in parts if p)


def _resolve_ccm(client_id: str, case_id: str, team: str, firm: str) -> tuple[dict | None, str, int, str | None]:
    """The picture to review: the approved CCM if one exists, else the draft the
    extraction pass produced.

    Same resolution the Verify screen uses (`verify_source`), and deliberately
    so — readiness is pass B of COMPREHENSION and is meant to run on the draft,
    before the paraplanner approves anything. Reading only the saved CCM made
    the step impossible to reach in its own pipeline position: nothing writes a
    CCM until Verify approves one, so a review placed before Verify could never
    find a picture to review.
    """
    ccm = CCMRepo(team, firm).get_current(client_id, case_id)
    if ccm is not None and not _newer_update(client_id, case_id, team, ccm):
        return ccm, "ccm", CCMRepo(team, firm).get_version(client_id, case_id), None
    # THE NEWEST EXTRACTION THAT PRODUCED A PICTURE, not simply the newest one. A
    # failed or stopped re-extraction replaces extraction.json, so reading that file
    # alone made the review say "no draft picture" while a good one sat one step
    # back in the run history. Verify already looks back the same way.
    from app.services import run_history
    rec = run_history.latest_good_extraction(team, client_id, case_id, firm)
    if rec and rec.get("draft_ccm"):
        return rec["draft_ccm"], "draft", 0, run_history.run_id_of(rec, "extraction")
    return None, "none", 0, None


def _est_tokens(text: str) -> int:
    """Token estimate that does not lie about JSON.

    len//4 is the usual rule of thumb and it holds for English prose. The
    requirement index is 192 KB of punctuation-dense JSON, which tokenises far
    closer to 2.5 chars/token — so the old estimate reported ~64k for a kit that
    real runs measured much higher. Weighting non-alphanumeric characters
    tracks actual usage well enough to make the preflight trustworthy; the
    provider's reported tokens_in remains the authority once a call returns.
    """
    if not text:
        return 0
    dense = sum(1 for ch in text if not ch.isalnum() and not ch.isspace())
    return int(len(text) / 4 + dense / 3)


@lru_cache(maxsize=1)
def _est_tokens_of_res() -> int:
    return _est_tokens(readiness_system_prompt())


def _model_context(model_id: str) -> tuple[int | None, str]:
    """Context window and label, preferring what the provider's catalog reports
    over anything hand-typed. A catalog-discovered model has no registry entry
    at all, so without this the preflight would have no window to check."""
    cfg = MODEL_REGISTRY.get(model_id, {})
    try:
        from app.services.model_catalog import list_models
        for m in list_models(include_unavailable=True):
            if m["id"] == model_id:
                return m.get("context") or cfg.get("context"), m.get("label", model_id)
    except Exception:      # noqa: BLE001 — a catalog problem must not block a run
        pass
    return cfg.get("context"), cfg.get("label", model_id)


def _fit_check(ccm_text: str, model_id: str) -> dict:
    """Confirm the whole kit and the whole CCM will fit the model's context.

    Both halves are load-bearing: the requirement index IS the list of things
    the review checks against, and the CCM is the only picture it may speak
    about. A prompt trimmed at either end produces a review that looks normal
    and is quietly wrong, so this refuses rather than sends.
    """
    res = res_info()
    res_tokens = _est_tokens_of_res()
    ccm_tokens = _est_tokens(ccm_text)
    total = res_tokens + ccm_tokens
    context, label = _model_context(model_id)
    info = {
        "res_chars": res["chars"],
        "res_tokens": res_tokens,
        "ccm_tokens": ccm_tokens,
        "prompt_tokens_est": total,
        "context": context,
    }
    if context and total + REVIEW_ROOM > context:
        info["error"] = (
            f"The review does not fit this model. The instructions and CCM come to "
            f"about {total:,} tokens and {label} holds {context:,}, "
            f"leaving no room for the answer. "
            f"Choose a longer-context model."
        )
    return info


_IN_FLIGHT: set[tuple[str, str]] = set()


def stream_review(client_id: str, case_id: str, model_id: str,
                  reasoning_effort: str | None = None,
                  *, team: str, firm: str = DEFAULT_FIRM, instruction: str | None = None):
    """Run the review as a stream, yielding seam events.

    Streaming is not cosmetic here. `complete()` has no retry for a transient
    gateway failure; `stream()` does — TRANSIENT = {429,500,502,503,504} with
    backoff — and that is precisely the failure a shipment this size provokes:
    the provider accepts the request, cannot produce a first token in time
    because a large prompt is queued, and answers 504. Running this pass through
    complete() meant eating the one error the streaming path was built to
    survive.

    It also makes the silent failure visible. A reasoning model on a ~100k-token
    prompt can spend its entire output budget thinking and return nothing; as a
    blocking call that is indistinguishable from a hang, but as a stream the
    reasoning arrives token by token and the cause is obvious while it happens.

    Yields: {"type": "status"|"reasoning"|"delta"|"complete"|"error", ...}
    """
    # One review per case at a time.
    #
    # A browser EventSource that is not explicitly closed AUTO-RECONNECTS when
    # the response ends, re-issuing the GET — and the GET is the run. A user who
    # navigates away mid-review therefore starts a second full review without
    # touching anything; it completes minutes later and overwrites the first,
    # leaving two different answers for one unchanged picture and no trace of
    # what happened. The client now closes on unmount, but the guard belongs
    # here too: the server should not be startable twice for the same case by a
    # reconnect it cannot see the cause of.
    key = (client_id, case_id)
    if key in _IN_FLIGHT:
        yield {"type": "error", "reason": "already_running",
               "error": ("A review is already running for this case. It will finish on its "
                         "own — reopen this screen to see it.")}
        return
    _IN_FLIGHT.add(key)
    try:
        yield from _stream_review_inner(client_id, case_id, model_id, reasoning_effort, team, firm,
                                        instruction)
    finally:
        _IN_FLIGHT.discard(key)


def _stream_review_inner(client_id: str, case_id: str, model_id: str,
                         reasoning_effort: str | None, team: str, firm: str,
                         instruction: str | None = None):
    ccm, source, version, draft_run_id = _resolve_ccm(client_id, case_id, team, firm)
    if ccm is None:
        yield {"type": "error", "reason": "no_draft",
               "error": "This case has no draft picture yet — run extraction first."}
        return

    # The picture, then (if the adviser wrote one) their note — sized together, so
    # a note can never be what tips a review over the model's limit unseen.
    ccm_text = (_render_ccm(ccm) + _record_of_advice_run(client_id, case_id, team, ccm)
                + (run_instruction.for_review(instruction) or "")
                + "\n\n" + question_list.block(team, client_id, case_id)
                + "\n\n" + set_aside.block(set_aside.read(team, client_id, case_id))
                + "\n\n" + practice.block(practice.read(team, client_id))).rstrip()
    ship = _fit_check(ccm_text, model_id)
    if "error" in ship:
        yield {"type": "error", "reason": "too_large", "error": ship["error"], "sizing": ship,
               "run_meta": {"front": "app", "cat": "sizing"}}
        return

    # NO NUMBERS IN THIS LINE. It used to say "(N tokens est of instructions) ...
    # (N tokens est)": the app's own size guess, shown as if it were a count. The
    # only token numbers on screen are the ones the provider reports after the
    # run. (The guess is still made -- _fit_check needs it to refuse a review
    # that cannot fit -- it is just not shown.)
    yield {"type": "status", "stage": "preparing", "sizing": ship,
           "message": (f"Preparing the review with the "
                       f"{'draft' if source == 'draft' else f'CCM v{version}'}…")}

    messages = [
        {"role": "system", "content": readiness_system_prompt()},
        # The adviser's own note for this run, if they wrote one, goes AFTER the
        # picture so the picture stays the front of the message. See run_instruction.
        {"role": "user", "content": ccm_text},
    ]

    text = ""
    tokens_in = tokens_out = reasoning_tokens = 0
    finish_reason = None
    served_by = generation_id = None
    trace = {}

    def _run_meta(extra=None):
        base = {"provider": served_by, "generation_id": generation_id,
                "finish": finish_reason, "cutoff": finish_reason == "length",
                "passes": 1, "trace": trace or None}
        base.update(extra or {})
        return {k: v for k, v in base.items() if v is not None}

    # The screen is told THAT the model is reasoning, never what (see
    # services/reasoning_signal.py): at most one text-free signal a second.
    from app.services.reasoning_signal import ReasoningSignal
    _thinking = ReasoningSignal()
    for ev in router.stream(model_id=model_id, messages=messages,
                            max_tokens=None, temperature=0.0,
                            reasoning_effort=reasoning_effort):
        kind = ev.get("type")
        if kind == "reasoning":
            if _thinking.due():
                yield {"type": "reasoning"}
        elif kind == "delta":
            yield {"type": "delta", "text": ev.get("text", "")}
        elif kind == "error":
            trace = ev.get("trace") or trace
            yield {"type": "error", "reason": "upstream",
                   "error": ev.get("error", "unknown provider error"), "sizing": ship,
                   "run_meta": _run_meta()}
            return
        elif kind == "done":
            text = ev.get("text", "")
            tokens_in = ev.get("tokens_in", 0) or 0
            tokens_out = ev.get("tokens_out", 0) or 0
            reasoning_tokens = ev.get("reasoning_tokens", 0) or 0
            finish_reason = ev.get("finish_reason")
            served_by = ev.get("provider_name")
            generation_id = ev.get("generation_id")
            trace = ev.get("trace") or trace

    if not (text or "").strip():
        yield {"type": "error", "reason": "empty", "sizing": ship, "run_meta": _run_meta(),
               "tokens_in": tokens_in, "reasoning_tokens": reasoning_tokens,
               "error": (f"The review used its whole output allowance thinking "
                         f"({reasoning_tokens:,} tokens) and produced no answer. "
                         f"Please run it again; if it happens again, tell your supplier.")}
        return

    # Truncation first. A review cut off mid-object is well-formed JSON as far as
    # it got, so json.loads fails and the natural conclusion is "the model can't
    # follow the output spec" — which is wrong. What it finished is kept, and the
    # review says on its face that it is incomplete.
    body = _strip_fences(text)
    incomplete = None
    try:
        parsed = json.loads(body)
    except Exception:
        parsed = None
    if parsed is None or finish_reason == "length":
        if finish_reason == "length" or _looks_truncated(body):
            kept = parsed if isinstance(parsed, dict) else partial_json.salvage(body)
            if not kept or not (kept.get("findings") or kept.get("confirmations")):
                yield {"type": "error", "reason": "truncated", "sizing": ship,
                       "run_meta": _run_meta(),
                       "tokens_in": tokens_in, "tokens_out": tokens_out,
                       "raw_tail": text[-400:],
                       "error": (f"The review was cut off after {tokens_out:,} tokens, the most this "
                                 f"model could write, before any query was finished. Run it again, "
                                 f"and tell your supplier if it happens again.")}
                return
            parsed = kept
            incomplete = (f"This review is incomplete. It reached the most this model could write "
                          f"({tokens_out:,} tokens). What it finished is shown; more may be missing. "
                          f"Run it again before relying on it as the full list.")
        else:
            yield {"type": "error", "reason": "bad_json", "raw_head": text[:800],
                   "run_meta": _run_meta(),
                   "sizing": ship, "error": "The review model did not return valid JSON."}
            return

    review = _validate(parsed)
    review["review_id"] = f"rev_{uuid.uuid4().hex[:10]}"
    review["case_id"] = case_id
    review["ccm_source"] = source
    # Which extraction's picture a draft review was made on (None for an approved
    # CCM). Lets the run be traced to a run in the extraction history.
    review["draft_run_id"] = draft_run_id
    review["ccm_version"] = version if source == "ccm" else ccm.get("_version", 0)
    review["generated_at"] = _now()
    if incomplete:
        review["incomplete"] = incomplete
    else:
        review.pop("incomplete", None)
    review["model"] = model_id
    review["reasoning_effort"] = reasoning_effort
    # Kept on the run it was sent with, so the history can show it beside that run.
    review["instruction"] = instruction
    # The provider's own count, not our estimate. len//4 undercounts badly on
    # the requirement index (dense JSON tokenises nearer 2.5 chars/token), which
    # is why the estimate read ~64k while real runs reported far more.
    review["tokens_in"] = tokens_in
    review["tokens_out"] = tokens_out
    review["reasoning_tokens"] = reasoning_tokens
    review["sizing"] = ship | {"tokens_in_actual": tokens_in}
    # The review this one replaces is kept, whole — with whatever answers and
    # dismissals the adviser had recorded against it. Only a NEW run archives;
    # patch_finding saves the same review and must not.
    run_history.archive_current("review", team, client_id, case_id, firm)
    # WHICH KIT PRODUCED THIS REVIEW. First question in any compliance review,
    # and unanswerable once kits can change without an app redeploy. Read from
    # res_meta rather than the shipment preflight so the checksum travels too —
    # a version string can be reused, a sha256 cannot.
    try:
        _meta = res_meta(RES_NAME_READINESS)
        review["resource"] = RES_NAME_READINESS
        review["res_version"] = _meta.get("version")
        review["res_sha256"] = _meta.get("sha256")
    except Exception as _exc:                       # noqa: BLE001
        # Never lose a completed review over its own metadata. An unknown
        # version is honest; a discarded review is not.
        review["resource"] = RES_NAME_READINESS
        review["res_version"] = None
        review["res_error"] = str(_exc)[:200]
    date_checks.merge(review, ccm)
    set_aside.apply(set_aside.read(team, client_id, case_id), review.get("findings"),
                    lambda f: f.get("title") or f.get("query"))
    _recount(review)
    save_review(client_id, case_id, review, team=team, firm=firm)
    yield {"type": "complete", "review": review,
           "tokens_in": tokens_in, "tokens_out": tokens_out,
           "reasoning_tokens": reasoning_tokens,
           # Passed out so the router can put it on the telemetry event without
           # re-reading the kit.
           "res_version": review.get("res_version"),
           # How the call went, for the run's telemetry row. Counts and ids.
           "run_meta": _run_meta()}
    # Ends here. A generator PAUSES at a yield, it does not stop: Starlette
    # calls next() once more after sending this frame, so any statement left
    # below would execute as a second, silent, full-price run.
    return


# ----------------------------------------------------- answers from Word ------
def _find_item(review: dict, ref: str):
    """The finding or confirmation carrying this reference, with its collection."""
    for coll in ("findings", "confirmations"):
        for item in review.get(coll, []) or []:
            iid = item.get("finding_id") or item.get("confirmation_id")
            if iid == ref:
                return coll, item
    return None, None


def preview_answers(review: Optional[dict], parsed: dict, history_lookup=None) -> dict:
    """Match the answers read from a returned Word file to the CURRENT review.

    Nothing is written. The person sees each match before anything is applied, so
    an answer that landed on the wrong query is caught by eye, not discovered
    later. `same_review` is False when the file was made from an earlier review:
    the references (f3, c2) are then only coincidentally the same, and the app
    says so rather than quietly attaching answers to different questions.
    """
    file_review_id = parsed.get("review_id")
    current_id = (review or {}).get("review_id")
    matches, unmatched = [], []
    for it in parsed.get("items", []):
        coll, item = _find_item(review or {}, it["ref"])
        if not item:
            unmatched.append({"ref": it["ref"], "answer": it["answer"]})
            continue
        matches.append({
            "id": it["ref"],
            "kind": "confirmation" if coll == "confirmations" else "finding",
            "title": item.get("title") or item.get("asked_as") or "",
            "query": item.get("query") or item.get("asked_as") or "",
            "answer": it["answer"],
            "existing_answer": item.get("resolution") or "",
            "status": item.get("status"),
            "will_replace": bool(item.get("resolution")) and item.get("resolution") != it["answer"],
        })
    return {
        "file_review_id": file_review_id,
        "current_review_id": current_id,
        "same_review": bool(file_review_id) and file_review_id == current_id,
        "file_has_reference": bool(file_review_id),
        "matches": matches,
        "unmatched": unmatched,
        "blank": parsed.get("blank", 0),
    }


def same_questions(old: Optional[dict], current: dict, items: list[dict]) -> list[dict]:
    """An older review file names a query by its place in that review. An answer moves to
    the current review only where the query it was written under is asked there too."""
    out = []
    for it in items:
        _coll, was = _find_item(old or {}, str(it.get("id", "")))
        if not was:
            continue
        words = {set_aside.key(was.get(k)) for k in ("title", "query", "asked_as")} - {""}
        for coll in ("findings", "confirmations"):
            now = next((i for i in current.get(coll, []) or []
                        if words & {set_aside.key(i.get(k)) for k in ("title", "query", "asked_as")}), None)
            if now:
                out.append({**it, "id": now.get("finding_id") or now.get("confirmation_id")})
                break
    return out


def apply_answers(client_id: str, case_id: str, items: list[dict], *, team: str,
                  firm: str = DEFAULT_FIRM) -> Optional[dict]:
    """Record the chosen answers on their findings. Same effect as typing the
    answer in the app: stored on the finding as `resolution`, never written into
    the CCM, status becomes resolved, and it is marked as having come from a
    returned Word file so the audit trail says where it came from."""
    review = get_review(client_id, case_id, team=team, firm=firm)
    if not review:
        return None
    done = 0
    for it in items:
        coll, item = _find_item(review, str(it.get("id", "")))
        ans = (it.get("answer") or "").strip()
        if not item or not ans:
            continue
        # A query of several questions is answered only when each is: ticks for some
        # of them are taken part by part.
        asked = item.get("asks") or []
        given = {}
        if len(asked) > 1:
            for line in ans.splitlines():
                i = next((i for i, q in enumerate(asked) if line.startswith(q["ask"])), None)
                if i is None:
                    given = {}                  # words of the adviser's own answer the query whole
                    break
                given[str(i)] = line[len(asked[i]["ask"]):].strip()
        if given:
            text, complete = answers_state.set_parts(item, given)
            item["resolution"], item["partial"] = text, not complete
            item["status"] = "resolved" if complete else "open"
        else:
            item.pop("parts", None)
            item.pop("partial", None)
            item["resolution"] = ans
            item["status"] = "resolved"
        item["answered_at"] = _now()
        item["edited_at"] = _now()
        item["answer_source"] = "word"
        where = (team, client_id, case_id, "review", run_history.run_id_of(review, "review"), str(it.get("id")))
        if given:
            question_list.write(*where, parts=given)
        else:
            question_list.write(*where, whole=ans)
        done += 1
    answers_state.settle(review)
    _recount(review)
    save_review(client_id, case_id, review, team=team, firm=firm)
    review["_applied"] = done
    return review
