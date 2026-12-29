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

# NO FIGURE OF OURS. The number sent is what the model and its host allow, cut only by
# the room the prompt leaves.
HEADROOM = cfg.OUTPUT_HEADROOM_TOKENS
WINDOW = 1_048_576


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

def _prompt_of(tokens):
    return [{"role": "user", "content": "x" * int(tokens * 4 / 1.10)}]


def room_for(messages):
    return WINDOW - mr._prompt_tokens(messages) - HEADROOM


check("this install sets no output figure of its own", cfg.MAX_OUTPUT_TOKENS, 0)

print("\nan answer may use everything the prompt leaves, and never more")
p = _build_payload(MID, UPSTREAM, MSGS, None, 0.0, False, None)
check("a short prompt is offered all the room", p.get("max_tokens"), room_for(MSGS))
for tokens in (215_000, 700_000, 1_000_000):
    m = _prompt_of(tokens)
    got = _build_payload(MID, UPSTREAM, m, None, 0.0, False, None).get("max_tokens", 0)
    check(f"prompt ~{tokens:,}: the answer gets what is left", got, room_for(m))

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
p2 = _build_payload(MID, UPSTREAM, MSGS, 16, 0.0, False, None)
check("an explicit budget survives", p2.get("max_tokens"), 16)
p3 = _build_payload(MID, UPSTREAM, _prompt_of(1_000_000), 64_000, 0.0, False, None)
check("but an explicit budget is cut too when the room has gone", p3.get("max_tokens", 0) < 64_000)

mc._catalog_cache["openrouter"]["meta"]["z-ai/glm-5.2"]["max_output"] = 200_000
check("a model that declares less than the room gets what it declares",
      _build_payload(MID, UPSTREAM, MSGS, None, 0.0, False, None).get("max_tokens"), 200_000)
mc._catalog_cache["openrouter"]["meta"]["z-ai/glm-5.2"]["max_output"] = 1_048_576

print("\nan account that cannot cover the whole request is asked for what it can")
refit, room = mr._refit_max_tokens({"max_tokens": 900_000}, "This request requires more credits, or fewer "
                                   "max_tokens. You requested up to 900000 tokens, but can only afford 41,000.")
check("the affordable figure is used", (refit or {}).get("max_tokens"), 41_000)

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


print("\nwith hosts chosen, the figure fits under every one of them")
# OpenRouter passes over any host whose own limit is below what is asked, so asking for
# more than a chosen host allows moves the request to another one without saying so.
mc._endpoint_cache["z-ai/glm-5.3"] = {"by_provider": {
    "novita/fp8":    {"max_output": 131_072, "context": 1_048_576, "pricing": {}},
    "deepinfra/fp4": {"max_output": 131_072, "context": 1_048_576, "pricing": {}},
    "wafer/fp8":     {"max_output": 943_718, "context": 1_048_576, "pricing": {}},
}, "fetched_at": 9e18}
mc._catalog_cache["openrouter"]["ids"].append("z-ai/glm-5.3")
mc._catalog_cache["openrouter"]["meta"]["z-ai/glm-5.3"] = {"context": 1_048_576, "max_output": 943_718}
tm.apply_providers({"z-ai/glm-5.3": ["wafer/fp8"]})
q = _build_payload("openrouter:z-ai/glm-5.3", "z-ai/glm-5.3", MSGS, None, 0.0, False, None)
check("a host with a high limit is used to it", q.get("max_tokens"), 943_718)
tm.apply_providers({"z-ai/glm-5.3": ["novita/fp8", "wafer/fp8"]})
q = _build_payload("openrouter:z-ai/glm-5.3", "z-ai/glm-5.3", MSGS, None, 0.0, False, None)
check("the lowest chosen host's limit is asked for", q.get("max_tokens"), 131_072)
tm.apply_providers({})

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
