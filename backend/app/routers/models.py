"""
Model endpoints — deliberately simple.

There are FOUR models, hardcoded in the registry. An earlier version verified
them against each provider's live /v1/models catalog; with a fixed list that
bought nothing and cost a lot — when the catalog came back in an unexpected
shape it hid every model, and the sweep-test blocked for minutes. Both are gone.

  GET  /api/models          the registry, plus the last test result for each
  POST /api/models/test     test ONE model with a real call (fast timeout)
  GET  /api/models/tests    the stored results

Test results live HERE, in the backend, not in React state — so switching tabs
or reloading keeps them instead of resetting everything to "untested".
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.routers.auth import current_user
from datetime import datetime, timezone
import time

from app.core.config import MODEL_REGISTRY
from app.services.model_router import router as model_router

models_router = APIRouter(prefix="/api/models", tags=["models"])

# model_id -> {ok, error, ms, sample, checked_at}

# A test is a liveness check, not a job. Reasoning models think before their
# first token, so allow more than a trivial timeout — but nowhere near the
# two minutes a real completion gets.
TEST_TIMEOUT = 45


def _entry(model_id: str, cfg: dict) -> dict:
    return {
        "id": model_id,
        "label": cfg["label"],
        "provider": cfg["provider"],
        "supports_vision": cfg.get("supports_vision", False),
        "reasoning": cfg.get("reasoning", False),
        "sub": cfg.get("sub", ""),
        "reasoning_options": cfg.get("reasoning_options", []),
        "default_reasoning": cfg.get("default_reasoning"),
        "context": cfg.get("context"),
        "max_output": cfg.get("max_output"),
    }


@models_router.get("")
def list_models(vision_only: bool = False, include_unavailable: bool = False,
                refresh: bool = False, user=Depends(current_user)):
    """Every model the app can actually call, right now.

    This reads the CATALOG, not just the registry. Registry-only listing was
    why OpenRouter never appeared in any dropdown: its models are discovered
    from the provider's live catalog and deliberately have no hand-typed
    registry entry, so building the list from MODEL_REGISTRY could only ever
    show NVIDIA and OpenAI.

    The catalog also supplies each model's real context window, vision support
    and reasoning options, so the picker offers exactly what the provider says
    it accepts rather than what someone typed months ago.
    """
    from app.services.model_catalog import list_models as catalog_models

    # SIGNED IN, AND A FORCED REFRESH AT MOST SIX TIMES A MINUTE PER PERSON. The
    # list used to answer anyone on the network, and every ?refresh=true made a
    # call to the model provider with the firm's key. Every screen that fills a
    # dropdown is already signed in; an extra refresh simply reads the cache.
    from app.core import security as _security
    if refresh and _security.model_refresh_limiter.hit(user.user_id):
        refresh = False

    try:
        out = catalog_models(vision_only=vision_only,
                             include_unavailable=include_unavailable,
                             force_refresh=refresh)
    except Exception:                                   # noqa: BLE001
        # A catalog outage must never empty the dropdown — fall back to the
        # registry so the app stays usable on whatever was hand-configured.
        out = [_entry(mid, cfg) for mid, cfg in MODEL_REGISTRY.items()]
        if vision_only:
            out = [m for m in out if m["supports_vision"]]
        return out

    # carry the stored test result through, keyed the same way the UI expects
    for m in out:
        m.setdefault("sub", "")
    return out


# The Models PAGE and its diagnostics are gone: the catalog check, the probe
# runner and the per-model test endpoints. They were a developer's console for
# working out why a provider was misbehaving, and a firm has no use for a screen
# that offers to spend their tokens proving a model answers.
#
# What stays is the list above, because it is what fills every model dropdown in
# Chat, Review and Extraction. It still reads the live catalog — MODEL_REGISTRY
# is deliberately empty, so the catalog is not an extra: it IS the model list.
