"""
Central configuration. Everything reads from here so nothing is hardcoded
across the app. Paths, the data root, and the model-routing registry all live
in one place.

Values now resolve through app.core.settings, which reads the environment first
and settings.json second — so a developer's .env and a firm's settings page
feed the same code with no branch between them. See that module for why.
"""
from pathlib import Path
import os

from app.core.settings import BASE_DIR, DATA_ROOT, SETTINGS_FILE, get as _get

# DATA_ROOT is imported, not computed here. It deliberately sits OUTSIDE the
# application folder: the two must never share a directory, or an installer
# packaging the app sweeps up whatever data happens to be there, and an update
# overwriting the app can take a firm's cases with it.

# The folder every case lives under. One firm per installation — the dimension
# exists so a deployment can be named, not so one install can serve several.
DEFAULT_FIRM = _get("PP_FIRM", "firm")

# --- model routing seam ------------------------------------------------------
# FOUR models, deliberately. This registry mirrors the call shape from the
# terminal runner that is KNOWN to work against NVIDIA Build — because that
# runner is the ground truth, not the provider docs.
#
# What the working runner does, and what this registry therefore encodes:
#   * model strings passed WHOLE (NVIDIA ids contain a slash — never split)
#   * temperature 1.0 on reasoning models (the runner's own note: "reasoning
#     models prefer 1.0"). We previously sent 0.0, which some NIM deployments
#     reject outright.
#   * NO reasoning_effort on GLM 5.2 — the runner sends model, messages,
#     stream, stream_options, max_tokens, temperature and nothing else, and
#     GLM streams reasoning_content anyway because thinking is ON by default.
#     Sending the parameter is what broke it.
#   * stream_options={"include_usage": True} so token counts come back.
#
# Fields:
#   reasoning_param  how thinking is switched on for THIS model —
#                      "native"  already on; send nothing (GLM 5.2)
#                      "effort"  reasoning_effort: <effort_level>
#   effort_level     value for reasoning_param="effort"
#   temperature      what to send; None omits the field entirely
#   context          advertised window (drives the case-attach pre-flight)
#   max_output       output ceiling; max_tokens is clamped to it
MODEL_REGISTRY = {
    # DELIBERATELY EMPTY. OpenRouter is the only provider, and its catalog is
    # rich enough that every model reports its own context, modalities, output
    # ceiling and supported parameters. Hand-typing any of that is how the
    # registry drifted out of date through glm5 -> glm-5.1 -> glm-5.2, and how
    # a discovered model ended up being told it held 128k when it held 1M.
    #
    # An entry here is an OVERRIDE, not a requirement: add one only to force a
    # call shape the catalog cannot express, keyed by the qualified id
    # ("openrouter:vendor/model"). Everything unlisted works from the catalog.
}

# Provider-level connection config. One key per provider, read from env.
PROVIDERS = {
    # THE ONLY PROVIDER. Direct NVIDIA Build and direct OpenAI routes are gone:
    # every model is reached through OpenRouter, on one key, behind one
    # OpenAI-compatible endpoint. Keeping dormant direct routes meant a second
    # untested call shape per provider and per-provider branching in the payload
    # builder — cost with no user.
    "openrouter": {
        "base_url": os.getenv("PP_OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        "api_key_env": "PP_OPENROUTER_API_KEY",
        "catalog": True,
        "discover": True,        # offer everything the catalog lists
        "reasoning_style": "unified",
        "headers": {
            "HTTP-Referer": os.getenv("PP_OPENROUTER_SITE", "https://paraplanner.local"),
            "X-Title": os.getenv("PP_OPENROUTER_TITLE", "Paraplanner Platform"),
        },
    },
}

# OpenRouter's unified reasoning ladder. Offered in full for any model whose
# catalog entry supports reasoning: OpenRouter maps a requested effort DOWN to
# the nearest level the model actually implements, so an unsupported value is
# resolved upstream rather than 400-ing the way NVIDIA's per-model fields do.
OPENROUTER_EFFORTS = ["minimal", "low", "medium", "high", "xhigh"]

# Which OpenRouter models to surface first. Matching is by substring against the
# live catalog, so a version bump is picked up without editing code — and a
# model that disappears simply stops being offered instead of 404-ing at run
# time. Anything not listed here is still available, just sorted below these.
OPENROUTER_FEATURED = [
    "openai/gpt-5.6",
    "z-ai/glm-5.2",
    "thinkingmachines/inkling",
    "musefoundry/muse-spark-1.2",
    "moonshotai/kimi-k3",
    "qwen/qwen3.8-max",
    "x-ai/grok-4.5",
]

# Which OpenRouter endpoints may serve a request, in order.
#
# WHY THIS IS PINNED. Left to itself OpenRouter picks any of 27 endpoints for
# GLM 5.2, and they are NOT interchangeable. A run routed to Fireworks stopped
# dead at 65,536 output tokens and cost $0.5552; the identical run on CoreWeave
# cost $0.3035. Same model, same tokens, 83% more money and a truncated answer.
# For costed work the endpoint has to be fixed or the numbers measure nothing.
#
# Slugs are copied from the provider cards on OpenRouter's model page (the copy
# button next to the provider name), including the /fp4 variant suffix — a slug
# that does not match exactly is ignored silently.
OPENROUTER_PROVIDER_ORDER = [
    s.strip() for s in os.getenv(
        "PP_OPENROUTER_PROVIDERS", "coreweave/fp4,decart/fp4").split(",") if s.strip()
]
# False = these endpoints or nothing. A fallback to some 27th provider with a
# 65k ceiling is not a fallback, it is the failure this pinning exists to stop.
OPENROUTER_ALLOW_FALLBACKS = os.getenv("PP_OPENROUTER_ALLOW_FALLBACKS", "0") == "1"

# Sampling for models served through OpenRouter that carry no registry entry.
#
# WHY THIS EXISTS. Discovered models have no hand-typed config, so the payload
# builder fell through to the caller's default — and the chat area's default is
# temperature 0.0. Greedy decoding is the classic cause of a degenerate
# repetition loop: at 0.0 the model always takes the single most likely token,
# so once it enters a repeating state there is no randomness to break out of it
# and it re-enters the same state forever. That is what produced ~30 identical
# paragraphs of reasoning and two runs that were cut off having written nothing.
#
# 1.0 is what reasoning models expect and what this codebase already recorded as
# correct for GLM. NO SEED is sent: a fixed seed makes a loop reproducible
# rather than a one-off, which is the opposite of what is wanted here.
OPENROUTER_SAMPLING = {
    "temperature": float(os.getenv("PP_OPENROUTER_TEMPERATURE", "1.0")),
    "top_p": float(os.getenv("PP_OPENROUTER_TOP_P", "1.0")),
}

# Runaway-repetition guard. A looping model streams happily and bills for every
# token, so nothing upstream ever reports a problem — one loop ran 11 minutes
# and cost $0.5552 for zero usable output. These settings decide when a stream
# is repeating rather than reasoning. (See LOOP_* below.)

# THE OUTPUT CEILING, AND WHY IT IS NOT JUST A NUMBER.
#
# Prompt and answer share ONE window — 1,048,576 on GLM 5.2 — and OpenRouter
# rejects any request where prompt + max_tokens exceeds it. A chat resends its
# whole history every turn, so the prompt grows and the room for an answer
# shrinks with it. A flat ceiling therefore works until it suddenly does not:
# at 131,000 the cliff sits at a prompt of ~917,576 tokens, and the failure
# looks identical to the one this replaced.
#
# So the number sent is min(MAX_OUTPUT_TOKENS, whatever is actually left).
# Early in a chat that is 131,000 every time. Late in a very long one it
# shrinks, and the answer stops early with "Cut off" — a worse answer rather
# than no answer, which is the right way round.
MAX_OUTPUT_TOKENS = int(os.getenv("PP_MAX_OUTPUT_TOKENS", "131000"))

# Prompt size is estimated from characters; there is no tokenizer here. The
# margin is deliberately generous and the headroom fixed, because the cost of
# over-estimating is a slightly smaller answer while the cost of
# under-estimating is a rejected request.
PROMPT_ESTIMATE_MARGIN = float(os.getenv("PP_PROMPT_ESTIMATE_MARGIN", "1.10"))
OUTPUT_HEADROOM_TOKENS = int(os.getenv("PP_OUTPUT_HEADROOM", "4096"))

# When the room left for an answer falls to this, say so. NOTHING IS EVER
# REMOVED FROM A CONVERSATION to make space — a chat that silently forgets its
# own early turns is worse than one that says it is full. The answer is to
# summarise and start a new chat on the same case, which rebuilds the prompt
# from the kit and CCM alone.
ROOM_WARN_TOKENS = int(os.getenv("PP_ROOM_WARN_TOKENS", "10000"))

# Below this there is no answer worth asking for, so the send is refused with
# the same message rather than spending a 700,000-token prompt on a stub.
ROOM_FLOOR_TOKENS = int(os.getenv("PP_ROOM_FLOOR_TOKENS", "1024"))

LOOP_WINDOW_CHARS = int(os.getenv("PP_LOOP_WINDOW", "240"))
LOOP_MAX_REPEATS = int(os.getenv("PP_LOOP_REPEATS", "4"))
LOOP_CHECK_EVERY = int(os.getenv("PP_LOOP_CHECK_EVERY", "2000"))

# How long a fetched provider catalog is trusted before re-fetching (seconds).
MODEL_CATALOG_TTL = int(os.getenv("PP_MODEL_CATALOG_TTL", "900"))

# Extraction is completeness-critical and needs vision.
DEFAULT_EXTRACTION_MODEL = os.getenv(
    "PP_DEFAULT_EXTRACTION_MODEL", "openrouter:openai/gpt-5.6-terra"
)

# --- SoA back-half -----------------------------------------------------------
SOA_REASONING_MODEL = os.getenv("PP_SOA_REASONING_MODEL", "openrouter:z-ai/glm-5.2")

