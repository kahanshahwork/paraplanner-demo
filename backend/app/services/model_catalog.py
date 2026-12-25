"""
Model catalog — stops the app from offering models that don't work.

THE PROBLEM THIS SOLVES
    The registry used to be a hand-typed list. Provider model strings drift
    (z-ai/glm5 -> z-ai/glm-5.1 -> z-ai/glm-5.2), and a string that is merely
    *plausible* fails at call time, not at pick time — so a wrong entry showed
    up in the dropdown, got selected for a real job, and 404'd mid-run.

TWO LAYERS OF CHECK, because they catch different failures:

  1. CATALOG (cheap, automatic, cached)
     GET {base_url}/models on each provider and match every registry entry
     against what the provider actually serves. Catches typos and renames.
     Costs nothing, so it runs whenever the list is requested.

  2. PROBE (real, on demand)
     Actually send a 1-token completion to the model and see what comes back.
     Catches what the catalog cannot: a model that is listed publicly but not
     enabled for YOUR account. On NVIDIA that returns
     "Function not found for account ..." — a 404 from an id that is perfectly
     correct. Only a real call reveals it. This spends credits, so it runs when
     you ask it to, never on boot.

A model is offered to the UI when the catalog says it exists. A model is
'verified' when a probe has actually succeeded.
"""
from datetime import datetime, timezone
from app.services import net
import os
import time

from app.core import settings as _settings
from app.core.config import (MODEL_REGISTRY, PROVIDERS, MODEL_CATALOG_TTL,
                             OPENROUTER_EFFORTS, OPENROUTER_FEATURED)


def _efforts(provider: str, cmeta: dict, cfg: dict) -> list[str]:
    """Which reasoning levels the UI may offer for this model.

    On OpenRouter the full ladder is always safe: it normalises a requested
    effort to the nearest level the model actually implements, so asking for
    'xhigh' of a model that only does low/high resolves upstream instead of
    400-ing. That is why these are not enumerated per model — the catalog says
    WHETHER reasoning is supported, never which values, and it does not need to.

    NVIDIA and OpenAI are the opposite: their endpoints reject an effort they
    do not implement, which is what the router's strip-and-retry exists for. So
    those keep their hand-checked per-model lists.
    """
    if provider == "openrouter":
        return OPENROUTER_EFFORTS if cmeta.get("reasoning") else []
    return cfg.get("reasoning_options", [])


def _sub_from_meta(cmeta: dict) -> str:
    bits = []
    if cmeta.get("context"):
        bits.append(f"{cmeta['context']:,} context")
    if cmeta.get("supports_vision"):
        bits.append("vision")
    if cmeta.get("reasoning"):
        bits.append("reasoning")
    return " · ".join(bits)

# provider -> {"ids": set[str], "fetched_at": float, "error": str|None}
_catalog_cache: dict[str, dict] = {}
# model_id -> {"ok": bool, "error": str|None, "ms": int, "checked_at": iso}
_probe_results: dict[str, dict] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def invalidate_cache() -> None:
    """Forget the cached catalog. Called when an API key changes.

    Without this, saving a key on the settings page appears to do nothing for up
    to MODEL_CATALOG_TTL (15 minutes): the "No API key set" result is cached
    exactly like a successful fetch, so the dropdowns stay empty long after the
    key is correct. Whoever saved it would reasonably conclude the key was
    wrong and start changing things that were never the problem.

    Probe results are deliberately KEPT. They record what a real call did, and
    that is still true regardless of which key is configured now.
    """
    _catalog_cache.clear()
    _endpoint_cache.clear()


# ------------------------------------------------------------- catalog -------
def takes(upstream_model: str, provider: str = "openrouter") -> tuple[bool | None, bool | None]:
    """(reads PDF files, reads pictures) for one model. (None, None) when the list
    of models could not be read: a guess here would send pages the model cannot see."""
    meta = (fetch_catalog(provider).get("meta") or {}).get(upstream_model)
    if not meta:
        return None, None
    return meta.get("takes_file"), meta.get("supports_vision")


def fetch_catalog(provider: str, force: bool = False) -> dict:
    """Fetch (and cache) the provider's live model list."""
    conf = PROVIDERS.get(provider)
    if not conf:
        return {"ids": set(), "error": f"unknown provider {provider}", "fetched_at": 0}
    if not conf.get("catalog"):
        return {"ids": None, "error": None, "fetched_at": time.time()}  # None = unknown

    cached = _catalog_cache.get(provider)
    if cached and not force and (time.time() - cached["fetched_at"]) < MODEL_CATALOG_TTL:
        return cached

    # _settings.get, NOT os.getenv. The key can arrive from two places — a
    # developer's .env or a firm's settings page — and this function used to see
    # only the first. The consequence was invisible and expensive to diagnose: a
    # firm saves a valid OpenRouter key, model CALLS work (model_router already
    # read settings), and yet every dropdown in Chat, Review and Extraction
    # stays empty, because the list comes from here. No error anywhere. The
    # settings layer checks the environment first, so a developer's .env behaves
    # exactly as it did before this line changed.
    api_key = _settings.get(conf["api_key_env"], "")
    if not api_key:
        result = {"ids": None, "error": "No API key set",
                  "fetched_at": time.time()}
        _catalog_cache[provider] = result
        return result

    import httpx
    try:
        headers = {"Authorization": f"Bearer {api_key}"}
        headers.update(conf.get("headers") or {})
        with net.client(timeout=20) as client:
            resp = client.get(f"{conf['base_url']}/models", headers=headers)
        if resp.status_code >= 400:
            result = {"ids": None, "meta": {}, "error": f"catalog HTTP {resp.status_code}",
                      "fetched_at": time.time()}
        else:
            data = resp.json()
            ids, meta = set(), {}
            for m in data.get("data", []):
                mid = m.get("id")
                if not mid:
                    continue
                ids.add(mid)
                # Everything the provider already knows about its own model. The
                # catalog used to be read for existence only and the rest thrown
                # away — which is why context length and vision support had to be
                # hand-typed per model, and silently went stale on every rename.
                arch = m.get("architecture") or {}
                top = m.get("top_provider") or {}
                params = m.get("supported_parameters") or []
                meta[mid] = {
                    "name": m.get("name") or mid,
                    "context": m.get("context_length") or top.get("context_length"),
                    "max_output": top.get("max_completion_tokens"),
                    "supports_vision": "image" in (arch.get("input_modalities") or []),
                    "takes_file": "file" in (arch.get("input_modalities") or []),
                    "reasoning": "reasoning" in params or "include_reasoning" in params,
                    "supported_parameters": params,
                    "pricing": m.get("pricing") or {},
                }
            result = {"ids": ids, "meta": meta, "error": None, "fetched_at": time.time()}
    except Exception as e:  # noqa: BLE001 — never let a catalog failure break the app
        result = {"ids": None, "meta": {}, "error": str(e), "fetched_at": time.time()}

    _catalog_cache[provider] = result
    return result


def list_models(vision_only: bool = False, include_unavailable: bool = False,
                force_refresh: bool = False) -> list[dict]:
    """The registry, annotated with live availability.

    availability:
      "available"    the provider's catalog lists this id
      "missing"      the catalog does NOT list it — wrong/renamed string
      "unknown"      no catalog (no key, fetch failed, or provider has none)
    """
    catalogs = {p: fetch_catalog(p, force=force_refresh) for p in PROVIDERS}
    out = []
    for mid, cfg in MODEL_REGISTRY.items():
        provider = cfg["provider"]
        cat = catalogs.get(provider, {})
        ids = cat.get("ids")
        upstream = cfg.get("upstream") or (
            mid.split("/", 1)[-1])

        if ids is None:
            availability = "unknown"
        elif upstream in ids or mid in ids:
            availability = "available"
        else:
            availability = "missing"

        probe = _probe_results.get(mid)
        cmeta = (cat.get("meta") or {}).get(upstream) or (cat.get("meta") or {}).get(mid) or {}
        entry = {
            "id": mid,
            "label": cfg["label"],
            "provider": provider,
            "sub": cfg.get("sub", ""),
            # The provider's own numbers win over hand-typed ones — they are the
            # authority on their model and they never go stale.
            "supports_vision": cmeta.get("supports_vision", cfg.get("supports_vision", False)),
            "reasoning": cmeta.get("reasoning", cfg.get("reasoning", False)),
            "context": cmeta.get("context") or cfg.get("context"),
            "max_output": cmeta.get("max_output") or cfg.get("max_output"),
            "reasoning_options": _efforts(provider, cmeta, cfg),
            "default_reasoning": cfg.get("default_reasoning"),
            "availability": availability,
            "catalog_error": cat.get("error"),
            "probe": probe,
            "discovered": False,
        }
        if vision_only and not entry["supports_vision"]:
            continue
        if not include_unavailable and availability == "missing":
            continue
        out.append(entry)

    # Providers marked `discover` offer everything their catalog lists, not just
    # what someone remembered to type into the registry. This is the whole point
    # of OpenRouter: new models appear without a code change, and one that is
    # withdrawn stops being offered instead of 404-ing mid-job.
    known = {m["id"] for m in out}
    for provider, conf in PROVIDERS.items():
        if not conf.get("discover"):
            continue
        meta = (catalogs.get(provider) or {}).get("meta") or {}
        for mid, cmeta in meta.items():
            # Namespaced, because the SAME id can exist on two providers:
            # z-ai/glm-5.2 is served by both NVIDIA and OpenRouter, and without
            # a prefix the second one is deduped away and becomes unreachable —
            # you could never choose which provider actually runs it.
            qualified = f"{provider}:{mid}"
            if qualified in known or mid in known and provider != "openrouter":
                continue
            if qualified in known:
                continue
            entry = {
                "id": qualified,
                "label": cmeta.get("name") or mid,
                "provider": provider,
                "sub": _sub_from_meta(cmeta),
                "supports_vision": cmeta.get("supports_vision", False),
                "reasoning": cmeta.get("reasoning", False),
                "context": cmeta.get("context"),
                "max_output": cmeta.get("max_output"),
                "reasoning_options": _efforts(provider, cmeta, {}),
                "default_reasoning": None,
                "availability": "available",   # it came FROM the catalog
                "catalog_error": None,
                "probe": _probe_results.get(qualified),
                "discovered": True,
                "upstream": mid,
            }
            if vision_only and not entry["supports_vision"]:
                continue
            out.append(entry)

    # available first, then unknown; featured models ahead of the long tail
    order = {"available": 0, "unknown": 1, "missing": 2}

    def featured_rank(m):
        bare = m["id"].split(":", 1)[-1]
        for i, f in enumerate(OPENROUTER_FEATURED):
            if bare.startswith(f):
                return i
        return len(OPENROUTER_FEATURED)

    out.sort(key=lambda m: (order.get(m["availability"], 3), featured_rank(m),
                            m["provider"], m["label"]))
    return out


# ------------------------------------------------------------ endpoints ------
# provider_slug -> {max_output, context, pricing}, per model
_endpoint_cache: dict[str, dict] = {}


def fetch_endpoints(model_slug: str, force: bool = False) -> dict:
    """Per-ENDPOINT specs for one OpenRouter model.

    THE MODEL CATALOG CANNOT ANSWER THIS. /models reports one context and one
    max_completion_tokens per model — `top_provider`, whichever endpoint
    OpenRouter ranks first. GLM 5.2 has 27 endpoints and they differ: CoreWeave
    serves 262,144 output, Decart 1,048,576, Fireworks 65,536. Sending the
    top-provider figure to whoever happens to serve is what let a request ask
    Fireworks for 262,144 and silently receive 65,536 — truncating the answer
    with no error anywhere.

    Returns {} on any failure; callers must treat that as "unknown", never as
    zero.
    """
    cached = _endpoint_cache.get(model_slug)
    if cached and not force and (time.time() - cached["fetched_at"]) < MODEL_CATALOG_TTL:
        return cached["by_provider"]

    conf = PROVIDERS.get("openrouter") or {}
    # Settings layer, for the same reason as fetch_catalog above. Left on
    # os.getenv this returns {} on a settings-page install, which reads as
    # "endpoint specs unknown" — and unknown means the output ceiling stops
    # being clamped, which is how a run gets silently truncated.
    api_key = _settings.get(conf.get("api_key_env", ""), "")
    if not api_key:
        return {}

    import httpx
    by_provider: dict[str, dict] = {}
    try:
        headers = {"Authorization": f"Bearer {api_key}"}
        headers.update(conf.get("headers") or {})
        with net.client(timeout=20) as client:
            resp = client.get(f"{conf['base_url']}/models/{model_slug}/endpoints",
                              headers=headers)
        if resp.status_code < 400:
            data = (resp.json() or {}).get("data") or {}
            for ep in data.get("endpoints", []):
                # `tag` is the slug form used by provider routing (coreweave/fp4).
                slug = ep.get("tag") or ep.get("name") or ""
                if not slug:
                    continue
                by_provider[slug.lower()] = {
                    "max_output": ep.get("max_completion_tokens"),
                    "context": ep.get("context_length"),
                    "pricing": ep.get("pricing") or {},
                    "name": ep.get("provider_name") or slug,
                }
    except Exception:      # noqa: BLE001 — never let this break a call
        return {}

    _endpoint_cache[model_slug] = {"by_provider": by_provider, "fetched_at": time.time()}
    return by_provider


def pinned_providers_for(model_slug: str, provider_order: list[str]) -> list[str]:
    """The pinned providers that ACTUALLY SERVE this model.

    The pin list is global, but endpoints are per model. CoreWeave and Decart
    serve GLM 5.2; they do not serve OpenAI models. Sending that pin with
    allow_fallbacks False on an OpenAI request left OpenRouter with an empty
    shortlist and it answered, correctly, "No endpoints found for
    openai/gpt-5.6-terra" — a 404 on a model that works perfectly well.

    Returns [] when nothing matches OR when the endpoint list cannot be read.
    Callers must then send NO provider block: unpinned routing is a working
    call, whereas a pin that matches nothing is a guaranteed failure.
    """
    eps = fetch_endpoints(model_slug)
    if not eps:
        return []
    return [p for p in provider_order if p.lower() in eps]


def pinned_output_ceiling(model_slug: str, provider_order: list[str]) -> int | None:
    """The output ceiling that is true for EVERY endpoint allowed to serve.

    The lowest of them, deliberately. Any one of the pinned providers may take
    the request, so a figure only the best of them honours is a figure the
    others will silently clamp — and a silently clamped ceiling is exactly what
    makes reasoning overrun the room it actually has.
    """
    eps = fetch_endpoints(model_slug)
    if not eps:
        return None
    ceilings = [eps[p.lower()]["max_output"] for p in provider_order
                if p.lower() in eps and eps[p.lower()].get("max_output")]
    return min(ceilings) if ceilings else None


# --------------------------------------------------------------- probe -------
def probe_model(model_id: str) -> dict:
    """Send a real 1-token request. The only way to prove a model works for
    THIS account. Costs one call."""
    from app.services.model_router import router

    started = time.time()
    result = router.complete(
        model_id=model_id,
        messages=[{"role": "user", "content": "Reply with the single word: ok"}],
        max_tokens=16,
        temperature=0,
    )
    ms = int((time.time() - started) * 1000)
    record = {
        "ok": not result.error,
        "error": result.error,
        "ms": ms,
        "sample": (result.text or "").strip()[:60],
        "checked_at": _now_iso(),
    }
    _probe_results[model_id] = record
    return record


def probe_all(provider: str | None = None, vision_only: bool = False) -> list[dict]:
    """Probe every registered model (optionally one provider). Sequential on
    purpose — NVIDIA's free tier caps at ~40 requests/minute and a burst of
    parallel probes would rate-limit itself into false failures."""
    out = []
    for mid, cfg in MODEL_REGISTRY.items():
        if provider and cfg["provider"] != provider:
            continue
        if vision_only and not cfg.get("supports_vision"):
            continue
        record = probe_model(mid)
        out.append({"id": mid, "label": cfg["label"],
                    "provider": cfg["provider"], **record})
    return out


def probe_results() -> dict:
    return _probe_results
