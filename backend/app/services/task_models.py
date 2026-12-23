"""
Which model runs which task. Decided by the supplier, never by the firm.

WHY THIS MODULE EXISTS
Every surface used to take a model id and a reasoning effort straight from the
browser: a form field on extraction, a query parameter on review, a column on
the chat row. That had three consequences and only the first was intended.

  * A FIRM CHOSE WHAT THEY SPENT. The picker listed the whole OpenRouter
    catalogue, so any run could be pointed at the most expensive model
    available, on an account the firm does not pay for.
  * IT DISCLOSED THE ROUTER. A dropdown reading "z-ai/glm-5.2" and
    "openai/gpt-5.6-terra" tells a firm exactly what sits behind the product
    and how to buy it directly.
  * REASONING EFFORT LOOKED BROKEN. The UI defaulted to "Auto", and Auto is
    deliberately sent as nothing at all, so the model used its own default and
    changing the setting appeared to do nothing whatsoever. It was not broken;
    it was never being asked for.

All four surfaces now read from here. ONE assignment serves every firm — which
model runs an extraction is a product decision, not a per-customer one — and it
arrives with activation and is refreshed on every heartbeat. Changing a model
everywhere is one edit on the control panel and no release.

WHAT HAPPENS WHEN NOTHING IS ASSIGNED
The task falls back to the built-in default rather than failing. A firm whose
licence was configured before this existed keeps working, and the settings page
says plainly that the assignment has not arrived. Refusing to run would turn a
missing control-panel field into an outage on someone else's desk.
"""
from __future__ import annotations

import json
import logging
from typing import Optional

from app.core import settings as _settings

log = logging.getLogger("paraplanner.models")

# The four places a model is used. Named here once; the routers import these
# rather than spelling the strings out, so a typo is an ImportError rather than
# a silent fallback to the default model.
EXTRACTION = "extraction"
REVIEW = "review"
SOA = "soa"
CHAT = "chat"
# ParaIQ adds two: the compliance review of an advice document, and the
# compliance chat mode. Named "compliance", never "review": REVIEW is the older
# initial review of the client picture and the two must never be mistaken.
COMPLIANCE = "compliance"
COMPLIANCE_CHAT = "compliance_chat"
# Reading the client's documents for a compliance check of uploaded files. When the
# control panel has not set it, the ordinary extraction model does the job.
COMPLIANCE_COMPREHENSION = "compliance_comprehension"

# Drafting a record of advice. When the control panel has not set it, the SoA's model
# and effort do the job, so a PC is not left unable to draft until someone sets it.
ROA = "roa"

# Two calls of the drafting section. Unset, each uses the model of the document it serves
# (SoA or record of advice), and the control panel says so.
STRATEGY = "strategy"
FIXES = "fixes"

TASKS = (EXTRACTION, REVIEW, SOA, ROA, STRATEGY, FIXES, CHAT, COMPLIANCE, COMPLIANCE_CHAT, COMPLIANCE_COMPREHENSION)

SETTING_KEY = "PP_TASK_MODELS"

# WHICH ENDPOINTS MAY SERVE WHICH MODEL. Keyed by the model's own OpenRouter
# slug, never by task: providers are a property of the model, so picking the
# same model for two tasks must not need the pair chosen twice.
#
#   {"z-ai/glm-5.2": ["coreweave/fp4", "decart/fp4"]}
#
# First is primary, second is the fallback, and nothing else is allowed to
# serve. An empty or missing entry means a plain call with no provider block,
# which is the behaviour of every model nobody has configured.
PROVIDERS_KEY = "PP_MODEL_PROVIDERS"
# Pictures and megabytes one request may carry, by hosting service, as measured and
# entered on the control panel: {"baseten": {"images": 64, "mb": 16}}.
HOST_LIMITS_KEY = "PP_HOST_LIMITS"

# Only these efforts are accepted. A value typed into the control panel that
# this version does not understand is dropped rather than forwarded — an
# unknown effort reaching OpenRouter is a 400 on a firm's run, and the person
# who caused it is not the person who sees it.
VALID_EFFORTS = ("minimal", "low", "medium", "high", "xhigh")


def _assignments() -> dict:
    """The whole assignment table, as delivered by the control plane."""
    raw = _settings.get(SETTING_KEY)
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:                               # noqa: BLE001
        # A corrupt assignment must not stop the app. Every task falls back to
        # its default and the settings page reports the assignment as missing.
        log.warning("task model assignment could not be read; using defaults")
        return {}


def for_task(task: str) -> tuple[Optional[str], Optional[str]]:
    """The model id and reasoning effort for one task.

    Returns (None, None) when nothing is assigned, which the callers read as
    "use your built-in default".
    """
    entry = _assignments().get(task) or {}
    if task == ROA and not (isinstance(entry, dict) and entry.get("model")):
        entry = _assignments().get(SOA) or {}
    if not isinstance(entry, dict):
        return None, None

    model = entry.get("model") or None
    effort = entry.get("effort") or None

    # "auto" is stored as an assignment but means "send nothing", which is
    # exactly what made this look broken. Normalised to None here so the one
    # place that decides is this one, not a comparison buried in the payload
    # builder that nobody reads.
    if effort in ("auto", "none", ""):
        effort = None
    elif effort not in VALID_EFFORTS:
        log.warning("ignoring unknown reasoning effort %r for %s", effort, task)
        effort = None

    return model, effort


def _bare(model_id: str) -> str:
    """The OpenRouter slug, with our "openrouter:" qualifier removed.

    Assignments are stored qualified and the control panel keys providers by the
    bare slug, so one of the two has to be normalised. Doing it here means the
    lookup cannot miss because of a prefix, which is the same class of bug that
    once turned z-ai/glm-5.2 into glm-5.2 and 404'd. The slash inside the id is
    OpenRouter's own namespacing and is left alone.
    """
    prefix, sep, rest = (model_id or "").partition(":")
    return rest if sep and rest else (model_id or "")


def provider_map() -> dict:
    """The whole model -> [primary, fallback] table."""
    raw = _settings.get(PROVIDERS_KEY)
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:                               # noqa: BLE001
        log.warning("model provider map could not be read; using plain calls")
        return {}


def providers_for(model_id: str) -> list:
    """Endpoints allowed to serve this model, in order. [] means plain call."""
    table = provider_map()
    entry = table.get(_bare(model_id)) or table.get(model_id) or []
    if not isinstance(entry, list):
        return []
    return [str(p).strip() for p in entry if str(p or "").strip()][:2]


def host_limits() -> dict:
    raw = _settings.get(HOST_LIMITS_KEY)
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:                               # noqa: BLE001
        return {}


def apply_host_limits(table: Optional[dict]) -> bool:
    """Adopt the per-host limits handed down. Absent leaves them alone; empty clears."""
    if not isinstance(table, dict):
        return False
    clean = {}
    for host, entry in table.items():
        if not isinstance(entry, dict):
            continue
        kept = {k: int(entry[k]) for k in ("images", "mb")
                if isinstance(entry.get(k), (int, float)) and 0 < entry[k] <= 10000}
        if kept:
            clean[str(host).strip().lower()] = kept
    if clean == host_limits():
        return False
    _settings.set_many({HOST_LIMITS_KEY: json.dumps(clean)})
    return True


def apply_providers(mapping: Optional[dict]) -> bool:
    """Adopt a provider table handed down by activation or a heartbeat.

    An absent field leaves the current table alone, exactly as apply() does for
    models: an older Worker that answers without it must not silently unpin
    every firm. An explicitly empty table, however, IS a clearing — that is how
    a provider choice is undone from the control panel.
    """
    if mapping is None or not isinstance(mapping, dict):
        return False
    clean = {}
    for model, order in mapping.items():
        slug = _bare(str(model or "").strip())
        if not slug or not isinstance(order, list):
            continue
        picks, seen = [], set()
        for p in order:
            name = str(p or "").strip().lower()
            # Duplicates are dropped rather than sent: naming the same endpoint
            # as primary and fallback is a shortlist of one wearing a disguise.
            if name and name not in seen:
                seen.add(name)
                picks.append(name)
        if picks:
            clean[slug] = picks[:2]
    if clean == provider_map():
        return False
    _settings.set_many({PROVIDERS_KEY: json.dumps(clean)})
    log.info("model providers updated for: %s", ", ".join(sorted(clean)) or "(none)")
    return True


def model_for(task: str, default: Optional[str] = None) -> Optional[str]:
    model, _ = for_task(task)
    return model or default


class NotAssigned(RuntimeError):
    """No model has been sent for this task, and none is built in."""


NOT_ASSIGNED_TEXT = ("No model has been assigned to this task on this PC yet. Open Settings "
                     "and check the supplier connection, then try again; if it still does "
                     "not work, tell your supplier.")


def require_model(task: str, fallback: Optional[str] = None) -> str:
    model = model_for(task, fallback or None)
    if not model:
        raise NotAssigned(NOT_ASSIGNED_TEXT)
    return model


def effort_for(task: str, default: Optional[str] = None) -> Optional[str]:
    _, effort = for_task(task)
    return effort or default


def comprehension_for(purpose: Optional[str], fallback: Optional[str] = None) -> tuple[str, Optional[str], str]:
    """(model, effort, usage event) for reading a case's documents."""
    if purpose == "compliance":
        model, effort = for_task(COMPLIANCE_COMPREHENSION)
        if not model:
            model, effort = require_model(EXTRACTION, fallback), effort_for(EXTRACTION)
        return model, effort, "compliance.comprehension"
    return require_model(EXTRACTION, fallback), effort_for(EXTRACTION), "extraction.run"


def is_assigned() -> bool:
    """Has the control plane sent an assignment for every task?"""
    table = _assignments()
    return all((table.get(t) or {}).get("model") for t in TASKS if t not in (COMPLIANCE_COMPREHENSION, ROA, STRATEGY, FIXES))


def summary() -> dict:
    """For the settings page and /health. Says WHETHER, never WHICH.

    An owner needs to know their installation is fully set up. They do not need
    the model ids, and putting them on a screen would undo the point of moving
    the choice off that screen in the first place.
    """
    table = _assignments()
    return {
        "assigned": is_assigned(),
        "tasks": {t: bool((table.get(t) or {}).get("model")) for t in TASKS},
        # Count only. WHICH endpoints serve is supplier machinery and belongs on
        # the control panel, not on a screen a firm reads.
        "providers_pinned": len(provider_map()),
    }


def apply(assignment: Optional[dict]) -> bool:
    """Adopt an assignment handed down by activation or a heartbeat.

    Returns True when something changed. Ignores an empty or malformed payload
    rather than clearing what is already working — a control plane that answers
    without the field, because it is an older Worker, must not wipe a good
    assignment and leave every task on its default.
    """
    if not isinstance(assignment, dict) or not assignment:
        return False
    clean = {}
    for task in TASKS:
        entry = assignment.get(task)
        if not isinstance(entry, dict):
            continue
        model = str(entry.get("model") or "").strip()
        if not model:
            continue
        # ONE FORM, DECIDED HERE.
        #
        # The app's own defaults are written qualified — "openrouter:openai/
        # gpt-5.6-terra" — while the control panel sends bare OpenRouter ids
        # like "anthropic/claude-haiku-4.5". Both reach the router, and the two
        # forms took different paths through provider lookup and id-stripping,
        # so an assignment could behave differently from a default naming the
        # very same model.
        #
        # Qualifying here means every id downstream has exactly one shape. The
        # slash inside the id is OpenRouter's own namespacing and is left
        # alone — splitting on it is what once turned z-ai/glm-5.2 into
        # glm-5.2 and 404'd.
        if ":" not in model:
            model = "openrouter:" + model
        effort = str(entry.get("effort") or "").strip().lower()
        clean[task] = {"model": model,
                       "effort": effort if effort in VALID_EFFORTS else "auto"}
    if not clean:
        return False
    if clean == _assignments():
        return False
    _settings.set_many({SETTING_KEY: json.dumps(clean)})
    log.info("task models updated for: %s", ", ".join(sorted(clean)))
    return True
