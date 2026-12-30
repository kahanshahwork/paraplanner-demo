"""
The comprehension call. Assembles the message in the load-bearing order:

  system  = comprehension kit (whole, in order) — the stable cached prefix
  user    = the rendered documents (PDFs/images as multimodal parts, text inline)

Then calls the model seam (user-selected model), parses the returned JSON draft
CCM, and records in/out tokens. Nothing variable precedes the kit, so the kit
prefix caches across calls.
"""
from pathlib import Path
from dataclasses import dataclass, field
import base64
import time as _time
import json
import math
import mimetypes

from app.services.comprehension_res import comprehension_system_prompt
from app.services import roa_case
from app.services import extension
from app.services import run_instruction
from app.services import ccm_tables
from app.services import matters
from app.services.render_layer import RenderResult
from app.services.model_router import router, ModelResult


@dataclass
class ExtractionOutcome:
    ok: bool
    ccm: dict | None = None
    raw_text: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    # Carried so extraction can be priced like every other task. Reasoning is
    # charged at output rates and cached input at a discount; reporting zero for
    # both made extraction look cheaper than it was.
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    model_id: str = ""
    error: str | None = None
    render_notes: list[str] = field(default_factory=list)
    files_read: list[str] = field(default_factory=list)
    # Parameters whose shape breaks the output spec's own rules — see check_ccm.
    # Reported beside the result; the picture itself is never altered.
    output_checks: list[dict] = field(default_factory=list)
    # Only when an existing picture was extended: what the update added, changed,
    # kept as the adviser left it, or put back. See extension.reconcile.
    merge_report: dict | None = None
    # HOW the run went, as counts: documents in, parameters out. Reported with
    # the run so "why did this one take so long / return so little?" can be
    # answered from the run itself. Never content.
    run_meta: dict = field(default_factory=dict)


def _stream_meta(rendered, ccm, provider, generation_id, finish, ttft_ms,
                 trace=None) -> dict:
    meta = {"docs": len(rendered.files), "passes": 1,
            "provider": provider, "generation_id": generation_id,
            "finish": finish, "ttft_ms": ttft_ms,
            "cutoff": finish == "length", "trace": trace or None}
    if ccm is not None:
        meta["params"] = count_params(ccm)
    return {k: v for k, v in meta.items() if v is not None}


def count_params(ccm) -> int:
    """How many parameters a picture holds. 0 for anything that is not one."""
    if not isinstance(ccm, dict):
        return 0
    n = 0
    for area in ccm.get("areas") or []:
        if isinstance(area, dict):
            n += len(area.get("parameters") or [])
    return n


# ---------------------------------------------------------------------------
# Checking what came back against the output spec's OWN rules.
#
# The kit says a numeric unit (AUD, percent, years) carries a number, and that
# `value` MUST be null whenever status is not_held, not_disclosed, conflicted or
# unknown. A model sometimes breaks one: a run read a fillable form whose values
# it could not place into table rows and produced one parameter typed AUD whose
# "value" was a pasted block of `IV2: 10000; 1_14: 10000; ...` with status
# unknown. The screen formatted that as dollars and showed "$NaN".
#
# This never edits the picture. Choosing a "corrected" value would be exactly
# the guessing the kit forbids, and quietly dropping the text would hide what
# the model actually said. It only NAMES each parameter that breaks a rule, so
# the paraplanner is told where to look before relying on it.
# ---------------------------------------------------------------------------
_NUMERIC_UNITS = {"AUD", "percent", "years"}
_MUST_BE_NULL = {"not_held", "not_disclosed", "conflicted", "unknown"}
_MAX_CHECKS = 200


def _is_number(v) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return math.isfinite(v)
    if isinstance(v, str):
        t = v.strip().replace("$", "").replace(",", "").replace("%", "").replace(" ", "")
        if not t:
            return False
        try:
            return math.isfinite(float(t))
        except ValueError:
            return False
    return False


def _sources_of(p: dict, docs: dict) -> list[dict]:
    """Where a parameter's value came from, so a pointer can say WHICH document
    and page to open. Read from the provenance the picture already carries —
    nothing is looked up or inferred. A conflicted parameter's two values each
    name their own document. [] means the picture records no source for it, which
    is itself worth telling the reader."""
    out: list[dict] = []

    seen = set()

    def add(doc_id, page, excerpt):
        key = (doc_id, page, (excerpt or "").strip())
        if key in seen:                  # the same place named twice is one source
            return
        seen.add(key)
        out.append({"document": docs.get(doc_id) or (doc_id or "unnamed document"),
                    "doc_id": doc_id, "page": page,
                    "excerpt": (excerpt or "").strip()[:300]})

    for pr in p.get("provenance") or []:
        if isinstance(pr, dict):
            add(pr.get("doc_id"), pr.get("page"), pr.get("excerpt"))
    conflict = p.get("conflict")
    if isinstance(conflict, dict):
        for v in conflict.get("values") or []:
            if isinstance(v, dict):
                add(v.get("doc_id"), v.get("page"), v.get("excerpt"))
    return out[:4]


def check_ccm(ccm) -> list[dict]:
    """Parameters that break the output spec's own rules, one entry each.

    [{"area", "param_id", "label", "problems": [..], "detail": "<one sentence>",
      "value": <as stored>, "status", "sources": [{"document","page","excerpt"}]}]
    Empty when the picture is clean or is not the expected shape (a shape
    problem is the JSON parser's job, not this check's).
    """
    out: list[dict] = []
    if not isinstance(ccm, dict):
        return out
    docs = {d.get("doc_id"): d.get("filename") for d in (ccm.get("documents") or [])
            if isinstance(d, dict)}
    for area in ccm.get("areas") or []:
        if not isinstance(area, dict):
            continue
        for p in area.get("parameters") or []:
            if not isinstance(p, dict):
                continue
            problems, said = [], []
            value, status, unit = p.get("value"), p.get("status"), p.get("unit")
            if status in _MUST_BE_NULL and value is not None:
                problems.append("value_with_blank_status")
                said.append(f"has a value although its status is '{status}'")
            if unit in _NUMERIC_UNITS and value is not None and not _is_number(value):
                problems.append("non_numeric_value")
                said.append(f"is typed {unit} but its value is not a number")
            if problems:
                out.append({
                    "area": area.get("label") or area.get("area_id") or "",
                    "param_id": p.get("param_id") or "",
                    "label": p.get("label") or "",
                    "problems": problems,
                    "detail": "; ".join(said),
                    "value": value if isinstance(value, (int, float, bool)) or value is None
                             else str(value)[:300],
                    "status": status,
                    "unit": unit,
                    "sources": _sources_of(p, docs),
                })
                if len(out) >= _MAX_CHECKS:
                    return out
    return out


# ---------------------------------------------------------------------------
# The one instruction that accompanies the rendered documents.
#
# It states the PRINCIPLE and enumerates nothing. An earlier version listed the
# things to capture — "lifestyle assets: contents, cars, boat, caravan, cash",
# "residency, HECS, private cover, will, executors", named time-horizons — which
# is a list of what one fact-find template happened to contain. A list teaches by
# its boundaries as much as its contents: naming caravans while omitting trusts,
# company structures, crypto, overseas property, foreign pension transfers or a
# lapsing binding nomination tells the model which kinds of thing count. G10
# already says capture everything stated, and adds that significance ORDERS but
# never FILTERS — an enumeration filters.
#
# ONE constant, used by both the blocking and streaming paths. They previously
# carried separately-worded copies that had already drifted: the streaming path
# had dropped the parentheticals and compressed the omission-vs-invention line,
# so the same case got materially different instructions depending on which entry
# point ran it — and the UI uses the streaming one.
# ---------------------------------------------------------------------------
COMPREHENSION_INSTRUCTION = (
    "Below are all rendered documents for ONE client case. Read them and produce "
    "the single JSON client picture per the output spec.\n\n"
    "COMPLETENESS IS MANDATORY (Guard G10): transcribe every value every document "
    "states, whatever kind of value it is and whether or not it seems significant — "
    "significance orders what you record, it never filters it. Create ONE narrative "
    "for every distinct goal, reason or scope block, wherever it appears and however "
    "it is grouped; do not merge or skip any. Then, without changing any narrative, "
    "list in `matters` which narratives are about the same matter, each narrative "
    "under exactly one, as the output spec sets out. Work through each document section by "
    "section. A stated fact with no matching parameter is a failure as serious as "
    "inventing one. Return ONLY the JSON object."
)


def _user_content(rendered, provider: str, base_ccm: dict | None,
                  instruction: str | None = None) -> list[dict]:
    """The one user message. Fresh: the instruction, then the documents. Extending:
    the extension instruction, the existing picture as text, then ONLY the new
    documents. Both paths use this, so the blocking and streaming routes cannot
    drift apart in what they send.

    `instruction` is the adviser's own note for this run (already cleaned — see
    run_instruction). It follows the instruction and precedes the documents, in
    both ways of running."""
    note = run_instruction.for_extraction(instruction)
    if base_ccm is None:
        content = [{"type": "text", "text": COMPREHENSION_INSTRUCTION}]
        if note:
            content.append({"type": "text", "text": note})
    else:
        content = [{"type": "text", "text": extension.DATED_INSTRUCTION if roa_case.legend(base_ccm)
                    else extension.EXTEND_INSTRUCTION}]
        if note:
            content.append({"type": "text", "text": note})
        content += [{"type": "text", "text": extension.existing_picture_text(base_ccm)},
                    {"type": "text", "text": "===== NEW DOCUMENTS ====="}]
    names = _source_names(rendered)
    for rf in rendered.files:
        content.extend(_file_to_parts(rf, provider, names[rf.name]))
    return content


def _merge(base_ccm: dict, proposed: dict) -> tuple[dict, dict]:
    """The update checked against what went in, with the carried marks worked out."""
    out, report = extension.reconcile(base_ccm, proposed)
    if roa_case.legend(base_ccm):
        out = roa_case.marks_after_update(base_ccm, out, proposed)
        for item in report["items"]:
            if item["type"] == "value_changed":
                item["note"] = "Changed since the earlier advice. Check the new figure."
    return out, report


def _provider_of(model_id: str) -> str:
    """Provider for a model_id.

    Splitting the raw id on "/" was wrong for catalog-discovered models:
    "openrouter:openai/gpt-5.6-terra" became provider "openrouter:openai", which
    matches nothing, so every PDF silently took the fallback branch regardless of
    what the endpoint could actually accept. The qualifier before the colon is
    the provider; the rest is the upstream model name.
    """
    from app.core.config import MODEL_REGISTRY
    cfg = MODEL_REGISTRY.get(model_id)
    if cfg:
        return cfg["provider"]
    if ":" in model_id:
        return model_id.split(":", 1)[0]
    return model_id.split("/", 1)[0] if "/" in model_id else "openai"


def _file_to_parts(rf, provider: str, source: str = "") -> list[dict]:
    """Turn one prepared file into OpenAI-style content part(s).

    TWO BRANCHES. Every prepared file used to be a PDF, whatever it started
    as, and this function had exactly one branch to match. render_layer.py
    can now also emit kind="sheet" for an .xlsx/.xlsm it converted
    mechanically to a Markdown grid (see sheet_grid.py) rather than through
    Office and a vision model — that file is already plain UTF-8 text, so it
    is sent as a text part, not wrapped in base64 inside a file part. Turning
    it into an "image" of text would be exactly the PDF-rasterisation mistake
    the paragraph below already warns against, one step removed: it would
    throw away the very thing this path exists to keep (position as text,
    not pixels).

    PDFs ARE NEVER RASTERISED. They carry a text layer and table structure, and
    turning those pages back into flat pictures throws both away — degrading
    exactly the material that must be read most carefully. An earlier version
    did that for every provider except one, and when the renderer was missing it
    substituted a placeholder line, so eight documents reached the model as
    eight sentences saying nothing could be rendered.

    The file part below is the OpenAI-compatible shape, which is what OpenRouter
    speaks, so there is no provider question to answer. The parameter is kept
    only because callers pass it.
    """
    # The name is said in words: a file part's own filename does not reach every model.
    name = source or rf.name
    header = f"--- Document file name: {name} ---"
    if rf.kind == "sheet":
        text = rf.path.read_text(encoding="utf-8")
        parts = [{"type": "text", "text": f"{header}\n{text}"}]
        if rf.companion:
            # Charts and pictures cannot be written as text, so the same workbook
            # goes as a PDF too.
            pdf = rf.path.parent / rf.companion
            b64 = base64.b64encode(pdf.read_bytes()).decode("ascii")
            parts += [{"type": "text", "text": f"--- {name}, the same workbook as a PDF, for its charts and pictures. "
                                               "It is one document with the text above. ---"},
                      {"type": "file", "file": {"filename": rf.companion,
                                                "file_data": f"data:application/pdf;base64,{b64}"}}]
        return parts

    data = rf.path.read_bytes()
    b64 = base64.b64encode(data).decode("ascii")
    return [{"type": "text", "text": header}, {
        "type": "file",
        "file": {
            "filename": rf.name,
            "file_data": f"data:application/pdf;base64,{b64}",
        },
    }]


def run_extraction(
    rendered: RenderResult,
    model_id: str,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
    base_ccm: dict | None = None,
) -> ExtractionOutcome:
    if not rendered.files:
        return ExtractionOutcome(
            ok=False, error="No readable documents after rendering.",
            render_notes=rendered.notes,
        )

    # A KIT FAILURE IS AN OUTCOME, NOT AN EXCEPTION. This installation has no
    # local kits, so a lapsed licence or a brief network fault makes this fetch
    # raise ResUnavailable — which propagated out of the route as a 500 with a
    # stack trace, saved no record and reported no usage. Returned as a normal
    # failure instead: the case status is restored, the reason is stored where
    # the adviser can read it, and the attempt shows on the dashboard rather
    # than vanishing.
    try:
        system = comprehension_system_prompt()
    except Exception as exc:                        # noqa: BLE001
        return ExtractionOutcome(
            ok=False, error=f"The comprehension resource is unavailable: {exc}",
            render_notes=rendered.notes,
            run_meta={"front": "app", "cat": "res", "docs": len(rendered.files)},
        )
    provider = _provider_of(model_id)

    content = _user_content(rendered, provider, base_ccm)

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": content},
    ]

    res: ModelResult = router.complete(
        model_id=model_id, reasoning_effort=reasoning_effort,
        messages=messages,
        max_tokens=max_tokens,
        temperature=0.0,
        response_json=True,
    )

    outcome = ExtractionOutcome(
        ok=False,
        raw_text=res.text,
        tokens_in=res.tokens_in,
        tokens_out=res.tokens_out,
        reasoning_tokens=res.reasoning_tokens,
        cached_tokens=res.cached_tokens,
        model_id=res.model_id,
        render_notes=rendered.notes,
        files_read=[f.name for f in rendered.files],
    )

    raw = res.raw if isinstance(res.raw, dict) else {}
    try:
        finish = (raw.get("choices") or [{}])[0].get("finish_reason")
    except Exception:                               # noqa: BLE001
        finish = None
    outcome.run_meta = {k: v for k, v in {
        "docs": len(rendered.files), "passes": 1,
        "provider": raw.get("provider"), "generation_id": raw.get("id"),
        "finish": finish, "cutoff": finish == "length",
        "trace": res.trace or None}.items() if v is not None}

    if res.error:
        outcome.error = res.error
        return outcome

    ccm = _parse_json(res.text)
    if ccm is None:
        outcome.error = "Model did not return valid JSON."
        return outcome

    if base_ccm is not None:
        ccm, report = _merge(base_ccm, ccm)
        outcome.merge_report = report
    # The whole workbooks go beside the picture, after the model's answer — it
    # neither sees nor writes them (services/ccm_tables.py).
    ccm = _finish_picture(ccm, rendered, base_ccm)
    ccm, _tables_report = ccm_tables.attach(ccm, rendered, base_ccm)
    outcome.ok = True
    outcome.ccm = ccm
    outcome.output_checks = check_ccm(ccm)
    outcome.run_meta["params"] = count_params(ccm)
    return outcome


def _source_names(rendered) -> dict[str, str]:
    """The name each prepared file was uploaded under, keyed by the prepared name."""
    rows = {r.get("id"): r for r in (getattr(rendered, "manifest", None) or []) if isinstance(r, dict)}
    out = {}
    for rf in rendered.files:
        row = rows.get(getattr(rf, "sel_id", "")) or {}
        out[rf.name] = row.get("source") or rf.name
    return out


def _finish_picture(ccm: dict, rendered, base_ccm: dict | None = None) -> dict:
    """What the app settles after the model's answer: every narrative under one
    matter, and each document named as the file it came from."""
    if base_ccm and base_ccm.get(matters.KEY) and not ccm.get(matters.KEY):
        ccm = {**ccm, matters.KEY: base_ccm[matters.KEY]}   # an addition never loses the grouping
    ccm = matters.normalise(ccm)
    names = _source_names(rendered)
    known = {}
    for prepared, source in names.items():
        known[prepared.lower()] = source
        known[source.lower()] = source
    for d in ccm.get("documents") or []:
        if isinstance(d, dict):
            said = str(d.get("filename") or "").strip().lower()
            if said in known:
                d["filename"] = known[said]
    return ccm


def _parse_json(text: str) -> dict | None:
    text = text.strip()
    # tolerate accidental ```json fences
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
    try:
        return json.loads(text)
    except Exception:
        # last resort: grab the outermost {...}
        try:
            start = text.index("{")
            end = text.rindex("}") + 1
            return json.loads(text[start:end])
        except Exception:
            return None


def stream_extraction(rendered, model_id: str, max_tokens: int | None = None,
                      reasoning_effort: str | None = None, base_ccm: dict | None = None,
                      instruction: str | None = None):
    """Streaming variant of run_extraction. A generator yielding status/delta
    events for the UI, then a final 'complete' event carrying the parsed CCM +
    tokens. The caller (SSE endpoint) persists the result."""
    if not rendered.files:
        yield {"type": "error", "error": "No readable documents after rendering."}
        return

    yield {"type": "status", "stage": "reading",
           "message": f"Sending {len(rendered.files)} document(s) to the model…",
           "files": [f.name for f in rendered.files]}

    # Same as the blocking path: an unavailable kit is reported as a failure
    # event, not raised. Raised, it escaped mid-stream — the browser saw a
    # connection that simply stopped, with no message and no saved record.
    try:
        system = comprehension_system_prompt()
    except Exception as exc:                        # noqa: BLE001
        yield {"type": "error",
               "error": f"The comprehension resource is unavailable: {exc}",
               "run_meta": {"front": "app", "cat": "res", "docs": len(rendered.files)}}
        return
    provider = _provider_of(model_id)
    content = _user_content(rendered, provider, base_ccm, instruction)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": content},
    ]

    full_text = ""
    tokens_in = tokens_out = 0
    reasoning_tokens = cached_tokens = 0
    served_by = generation_id = finish_reason = None
    trace = {}
    t_start = _time.time()
    ttft_ms = None
    from app.services.reasoning_signal import ReasoningSignal
    _thinking = ReasoningSignal()
    for ev in router.stream(model_id=model_id, reasoning_effort=reasoning_effort, messages=messages,
                            max_tokens=max_tokens, temperature=0.0, response_json=True):
        if ev["type"] in ("delta", "reasoning") and ttft_ms is None:
            ttft_ms = int((_time.time() - t_start) * 1000)
        if ev["type"] == "delta":
            full_text += ev["text"]
            yield {"type": "delta", "text": ev["text"]}
        elif ev["type"] == "reasoning":
            # A SIGNAL, NOT THE TEXT (0.7.22, see services/reasoning_signal.py).
            # The screen needs to know the model is thinking -- a dozen documents
            # can mean minutes of it, and an empty panel is what people refresh
            # out of -- but not what it is thinking: that shows how the app works
            # underneath. At most one text-free signal a second. It is never
            # mixed into full_text: the extraction output must parse as JSON.
            if _thinking.due():
                yield {"type": "reasoning"}
        elif ev["type"] == "error":
            yield {"type": "error", "error": ev["error"],
                   "tokens_in": tokens_in, "tokens_out": tokens_out,
                   "run_meta": _stream_meta(rendered, None, served_by, generation_id,
                                            finish_reason, ttft_ms, ev.get("trace"))}
            return
        elif ev["type"] == "done":
            full_text = ev["text"] or full_text
            tokens_in = ev["tokens_in"]
            tokens_out = ev["tokens_out"]
            reasoning_tokens = ev.get("reasoning_tokens") or 0
            cached_tokens = ev.get("cached_tokens") or 0
            served_by = ev.get("provider_name")
            generation_id = ev.get("generation_id")
            finish_reason = ev.get("finish_reason")
            trace = ev.get("trace") or trace

    yield {"type": "status", "stage": "parsing", "message": "Parsing the client picture…"}
    ccm = _parse_json(full_text)
    if ccm is None:
        yield {"type": "complete", "ok": False,
               "error": "Model did not return valid JSON.",
               "raw_text": full_text, "tokens_in": tokens_in, "tokens_out": tokens_out,
               "reasoning_tokens": reasoning_tokens, "cached_tokens": cached_tokens,
               "run_meta": _stream_meta(rendered, None, served_by, generation_id,
                                        finish_reason, ttft_ms, trace),
               "model_id": model_id, "files_read": [f.name for f in rendered.files]}
        return

    report = None
    if base_ccm is not None:
        ccm, report = _merge(base_ccm, ccm)
    ccm = _finish_picture(ccm, rendered, base_ccm)
    ccm, tables_report = ccm_tables.attach(ccm, rendered, base_ccm)
    yield {"type": "complete", "ok": True, "ccm": ccm,
           "merge_report": report,
           "tables_report": tables_report,
           "output_checks": check_ccm(ccm),
           "tokens_in": tokens_in, "tokens_out": tokens_out, "model_id": model_id,
           # Additive: the streaming path used to drop these, so extraction by
           # streaming reported zero reasoning and zero cached tokens.
           "reasoning_tokens": reasoning_tokens, "cached_tokens": cached_tokens,
           "run_meta": _stream_meta(rendered, ccm, served_by, generation_id,
                                    finish_reason, ttft_ms, trace),
           "files_read": [f.name for f in rendered.files],
           "render_notes": rendered.notes}
