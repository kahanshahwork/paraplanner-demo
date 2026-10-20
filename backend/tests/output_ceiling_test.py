#!/usr/bin/env python3
"""A request must never ask an endpoint for its whole context window.

    python tests/output_ceiling_test.py

WHY. Input and output share one window. The endpoints this app pins declare
their output limit AS their context length — Decart 1,048,576 of 1,048,576,
CoreWeave 262,144 of 262,144 — so sending that figure as max_tokens leaves zero
room for the prompt and OpenRouter refuses the request before it runs:

    this endpoint's maximum context length is 262144 tokens. however, you
    requested about 471507 tokens (209363 of text input, 262144 in the output)

That 400 fired on every case-bound send. _refit_max_tokens caught it and retried
with the remaining window as an output budget, so it read as a slow first token
rather than a failure.

TO PROVE THIS TEST CATCHES THE BUG, put either line back in _build_payload:

    max_tokens = _catalog_max_output(provider, upstream_model)   # in the None branch
    payload["provider"] = {"order": allowed, ...}                # the pin block

Each one fails a check below.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ceiling-test-")
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

from app.core import config as cfg                    # noqa: E402
from app.services import model_catalog as mc          # noqa: E402
from app.services import model_router as mr           # noqa: E402
from app.services.model_router import _build_payload  # noqa: E402

PASS = FAIL = 0

# THE CAP IS READ, NEVER TYPED. This file once hard-coded 300,000 and went red the
# day the cap was lowered, which taught people to ignore a red test. Every check
# below follows whatever config says; the one that guards the VALUE is the
# "pinned endpoints" section, which compares it to what an endpoint can emit.
CAP = cfg.MAX_OUTPUT_TOKENS
HEADROOM = cfg.OUTPUT_HEADROOM_TOKENS
WINDOW = 1_048_576
CLIFF = WINDOW - CAP - HEADROOM        # a prompt past this no longer leaves the full cap


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


# The real shape of the two endpoints, straight from the catalogue: output limit
# equal to context length on both. A fake that reported a smaller output than
# context would pass against code that is broken in production, which is exactly
# the failure mode the handoff warns about.
ENDPOINTS = {
    "coreweave/fp4": {"max_output": 262_144, "context": 262_144, "pricing": {}},
    "decart/fp4":    {"max_output": 1_048_576, "context": 1_048_576, "pricing": {}},
}

mc._endpoint_cache["z-ai/glm-5.2"] = {"by_provider": ENDPOINTS, "fetched_at": 9e18}
mc._catalog_cache["openrouter"] = {
    "ids": ["z-ai/glm-5.2"],
    "meta": {"z-ai/glm-5.2": {"context": 1_048_576, "max_output": 1_048_576}},
    "error": None,
}

MID = "openrouter:z-ai/glm-5.2"
UPSTREAM = "z-ai/glm-5.2"
MSGS = [{"role": "user", "content": "draft the statement of advice"}]

print("\na short prompt gets the full cap, not the endpoint's declaration")
p = _build_payload(MID, UPSTREAM, MSGS, None, 0.0, False, None)
check("max_tokens is the configured cap", p.get("max_tokens") == CAP,
      True, f"got {p.get('max_tokens')!r}. 1,048,576 here is the whole window "
            f"and leaves nothing for the prompt, which is the rejection this "
            f"replaced")

print("\nand a grown chat gets what is left, not the cap")
# THE CLIFF. The prompt is resent whole every turn, so it grows. At a flat cap
# the request stops fitting once the prompt passes (window - cap - headroom) —
# the identical 400, just later.
def _prompt_of(tokens):
    return [{"role": "user", "content": "x" * int(tokens * 4 / 1.10)}]

for prompt_tokens, expect in ((215_000, CAP), (700_000, CAP)):
    pg = _build_payload(MID, UPSTREAM, _prompt_of(prompt_tokens), None, 0.0, False, None)
    check(f"prompt ~{prompt_tokens:,} still gets the full cap",
          pg.get("max_tokens") == expect, True, str(pg.get("max_tokens")))
    check(f"and prompt + output fits the window at ~{prompt_tokens:,}",
          prompt_tokens + pg.get("max_tokens", 0) <= 1_048_576)

PAST = CLIFF + 40_000                  # comfortably beyond the cliff
big = _build_payload(MID, UPSTREAM, _prompt_of(PAST), None, 0.0, False, None)
check(f"a {PAST:,}-token prompt is cut below the cap",
      0 < big.get("max_tokens", 0) < CAP, True,
      f"got {big.get('max_tokens')!r} — a flat {CAP:,} here would be rejected, "
      f"which is the failure this whole change exists to stop")
check("and it still fits the window",
      PAST + big.get("max_tokens", 0) <= WINDOW, True,
      f"{PAST:,} + {big.get('max_tokens')!r}")

print("\nthe call is plain — no provider routing block")
check("no provider block at all", "provider" not in p, True,
      f"payload carried provider={p.get('provider')!r}. allow_fallbacks=False "
      f"never stopped in-list fallback anyway: an observed run went "
      f"CoreWeave 429 -> Decart 200 from a payload asking for none")
check("and the ceiling is ours, not the endpoint's whole window",
      p.get("max_tokens") != 1_048_576)

print("\nthe figure the old code sent could not have fitted")
ceiling = mr.pinned_output_ceiling(UPSTREAM, ["coreweave/fp4", "decart/fp4"])
window = min(e["context"] for e in ENDPOINTS.values())
check("the pinned ceiling equals the whole window", ceiling == window, True,
      f"ceiling={ceiling:,} window={window:,} — leaves 0 tokens for the prompt")

print("\na caller that asks for a real number still gets it")
p2 = _build_payload(MID, UPSTREAM, MSGS, 64_000, 0.0, False, None)
check("an explicit budget survives", p2.get("max_tokens") == 64_000,
      True, "review asks 64,000 and checks the room itself before calling")

p3 = _build_payload(MID, UPSTREAM, _prompt_of(1_000_000), 64_000, 0.0, False, None)
check("but an explicit budget is cut too when the room has gone",
      p3.get("max_tokens", 0) < 64_000, True,
      f"got {p3.get('max_tokens')!r} — nothing forced review's own number to "
      f"fit beside the prompt before this")

print("\nnothing else in the payload moved")
check("cache breakpoints untouched", isinstance(p.get("messages"), list))
check("usage accounting still requested", p.get("usage") == {"include": True})

# --------------------------------------------------------------------------- #
print("\nthe retry path renders what the provider actually sent")
# --------------------------------------------------------------------------- #
# THE BUG THIS CATCHES. OpenRouter answered 200, CoreWeave 429 -> Decart served,
# tokens flowed — and the screen stayed blank behind a cursor. _stream_once read
# only delta["reasoning_content"], and GLM arrives under delta["reasoning"].

FRAMES = [
    'data: {"id":"gen-x","provider":"Decart","choices":[{"delta":{"reasoning":"weighing it"}}]}',
    'data: {"choices":[{"delta":{"content":"Statement of Advice"}}]}',
    'data: {"choices":[{"delta":{},"finish_reason":"stop"}],'
    '"usage":{"prompt_tokens":215000,"completion_tokens":9000}}',
    'data: [DONE]',
]


class _Resp:
    status_code = 200

    def read(self): return b""
    def iter_lines(self): return iter(FRAMES)
    def __enter__(self): return self
    def __exit__(self, *a): return False


class _Client:
    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def stream(self, *a, **k): return _Resp()


import httpx  # noqa: E402
_real = httpx.Client
httpx.Client = _Client
try:
    evs = list(mr._stream_once({"base_url": "https://x"}, "k", {}, MID))
finally:
    httpx.Client = _real

kinds = [e["type"] for e in evs]
check("a 'reasoning' delta is forwarded, not dropped", "reasoning" in kinds,
      True, f"events={kinds} — every thinking token under the 'reasoning' key "
            f"was being discarded, which is why a 200 showed nothing")
check("the visible answer comes through",
      "".join(e["text"] for e in evs if e["type"] == "delta") == "Statement of Advice")
check("it ends on done, not on silence", kinds[-1] == "done", True, str(kinds))
check("the generation id is carried for billing checks",
      evs[-1].get("generation_id") == "gen-x", True,
      "without it a run on this path cannot be matched to its OpenRouter record")
check("and the endpoint that served it", evs[-1].get("provider_name") == "Decart")

print("\nand an empty answer says so instead of vanishing")
EMPTY = ['data: {"choices":[{"delta":{},"finish_reason":"length"}],'
         '"usage":{"prompt_tokens":215000,"completion_tokens":80}}',
         'data: [DONE]']
FRAMES[:] = EMPTY
httpx.Client = _Client
try:
    evs2 = list(mr._stream_once({"base_url": "https://x"}, "k", {}, MID))
finally:
    httpx.Client = _real
check("an empty stream yields an error, never a silent done",
      evs2[-1]["type"] == "error", True,
      f"got {evs2[-1]!r} — done with empty text makes the browser append "
      f"nothing, so the reply disappears with no explanation")

# --------------------------------------------------------------------------- #
print("\nproviders are per model, and only where one is configured")
# --------------------------------------------------------------------------- #
from app.services import task_models as tm            # noqa: E402

tm.apply_providers({"z-ai/glm-5.2": ["CoreWeave/FP4", "decart/fp4"]})
pp = _build_payload(MID, UPSTREAM, MSGS, None, 0.0, False, None)
check("the pair is sent in order",
      (pp.get("provider") or {}).get("order") == ["coreweave/fp4", "decart/fp4"],
      True, str(pp.get("provider")))
# A PREFERENCE, NOT A MANDATE. allow_fallbacks was False once, so a pin that
# matched nothing was a hard 404 that cost a whole prompt. It is True now on
# purpose (see _build_payload): the pinned endpoint serves nearly every turn and
# a fallback turn costs a cache miss, not the run.
check("the order is a preference, so fallback stays on",
      (pp.get("provider") or {}).get("allow_fallbacks") is True)

other = _build_payload("openrouter:openai/gpt-5.6-terra", "openai/gpt-5.6-terra",
                       MSGS, None, 0.0, False, None)
check("an unconfigured model gets NO provider block", "provider" not in other,
      True, f"got {other.get('provider')!r} — a global pin is what sent a "
            f"GLM-only shortlist on an OpenAI request and 404'd a model that "
            f"was fine")

check("the qualified id finds the same entry",
      tm.providers_for("openrouter:z-ai/glm-5.2") == ["coreweave/fp4", "decart/fp4"],
      True, "assignments are stored qualified, providers keyed bare — the "
            "lookup must not miss on a prefix")

tm.apply_providers({"z-ai/glm-5.2": ["decart/fp4", "DECART/FP4"]})
check("naming the same endpoint twice leaves one, not a fake fallback",
      tm.providers_for("z-ai/glm-5.2") == ["decart/fp4"])

check("an absent table is left alone, not cleared",
      tm.apply_providers(None) is False, True,
      "an older Worker answering without the field must not unpin every firm")

print("\na pin naming endpoints that do not serve the model is DROPPED")
# THE 404. "No endpoints found for z-ai/glm-5.3" on a model that works: the
# shortlist named CoreWeave and Decart, which serve 5.2 and not 5.3, and
# allow_fallbacks False left OpenRouter with nowhere to route.
tm.apply_providers({"z-ai/glm-5.2": ["fireworks", "novita/fp8"]})
stale = _build_payload(MID, UPSTREAM, MSGS, None, 0.0, False, None)
check("no provider block when nothing on the pin serves it",
      "provider" not in stale, True,
      f"got {stale.get('provider')!r} — sent as-is this is a guaranteed 404, "
      f"where no block at all is a working call that merely misses the cache")

tm.apply_providers({"z-ai/glm-5.2": ["fireworks", "decart/fp4"]})
half = _build_payload(MID, UPSTREAM, MSGS, None, 0.0, False, None)
check("a partly-valid pin keeps only what serves",
      (half.get("provider") or {}).get("order") == ["decart/fp4"], True,
      str(half.get("provider")))

tm.apply_providers({})
check("an explicitly empty table DOES clear", tm.provider_map() == {}, True,
      "otherwise a pin could be set from the panel but never removed")
plain = _build_payload(MID, UPSTREAM, MSGS, None, 0.0, False, None)
check("and the call goes back to plain", "provider" not in plain)


print("\nthe cap must fit under every PINNED endpoint's own output limit")
# THE BUG THIS CATCHES (build 0.7.6). OpenRouter silently skips any endpoint whose
# max_completion_tokens is below the requested max_tokens. GLM 5.3 on Novita and
# DeepInfra allows 131,072; Wafer and Morph allow 943,718. A cap of 300,000
# therefore routed every request to Wafer whatever the pin said, and the panel
# showed the pin as working. The figures below are the real ones.
mc._endpoint_cache["z-ai/glm-5.3"] = {"by_provider": {
    "novita/fp8":    {"max_output": 131_072, "context": 1_048_576, "pricing": {}},
    "deepinfra/fp4": {"max_output": 131_072, "context": 1_048_576, "pricing": {}},
    "wafer/fp8":     {"max_output": 943_718, "context": 1_048_576, "pricing": {}},
}, "fetched_at": 9e18}
lowest = mr.pinned_output_ceiling("z-ai/glm-5.3", ["novita/fp8", "deepinfra/fp4"])
check("the lowest pinned endpoint limit is known", lowest == 131_072, True, str(lowest))
check("the cap does not exceed it, so no pinned endpoint is skipped",
      CAP <= (lowest or 0), True,
      f"cap {CAP:,} > pinned limit {lowest:,}: OpenRouter would skip Novita and "
      f"DeepInfra and serve from Wafer instead")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
