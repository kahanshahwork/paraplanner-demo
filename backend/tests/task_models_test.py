"""
Which model runs which task, and does reasoning effort actually travel.

WHAT THIS PROVES, AND WHY IT NEEDED PROVING. The reasoning setting was believed
to do nothing. It was half true, and neither half was what the handoff guessed:

  * The UI defaulted to "Auto", and Auto is deliberately sent as NOTHING, so a
    model used its own default and changing the control appeared inert. Correct
    behaviour, indistinguishable from broken.
  * _OPTIONAL_PARAMS listed "reasoning_effort", but on OpenRouter the key sent
    is "reasoning". So the retry that strips a rejected parameter could never
    strip this one — a provider refusing it got the same payload twice and the
    firm saw a 400 on a run that should have been rescued.

SECOND HALF (merged from model_assignment_test): ANY model assigned on the control
panel must actually be used. _provider_conf() once validated a model id against a
catalogue cache that only the model picker ever filled. The picker was removed so
firms would never see model names, the cache stayed permanently cold, and EVERY
assigned model was rejected locally before a request was made: changing the
assignment changed nothing and the run went to some other model entirely. Every
check there clears the cache first, because one that let it warm would pass
against the broken code.

Run: python tests/task_models_test.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="pp-taskmodels-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

# Import first, then clear — app.core.settings calls load_dotenv() at import.
import app.core.settings as _boot                              # noqa: E402,F401

_STRAYS = ("PP_LICENCE_KEY", "PP_RES_URL", "PP_CONTROL_URL",
           "PP_OPENROUTER_API_KEY", "PP_FIRM_NAME", "PP_TASK_MODELS")
_cleared = [k for k in _STRAYS if os.environ.pop(k, None) not in (None, "")]
if _cleared:
    print(f"cleared from the environment for this run: {', '.join(_cleared)}")

from app.core import settings as st                            # noqa: E402
from app.services import task_models as tm                     # noqa: E402

if not str(st.DATA_ROOT).startswith(_TMP):
    raise SystemExit(f"REFUSING TO RUN: DATA_ROOT is {st.DATA_ROOT}.")

_passed, _failed = 0, []


def check(name, cond, detail=""):
    global _passed
    if cond:
        _passed += 1
        print(f"  ok   {name}")
    else:
        _failed.append(f"{name}: {detail}")
        print(f"  FAIL {name} — {detail}")


def clear():
    st.set_many({tm.SETTING_KEY: None})


# --------------------------------------------------------------------------- #
print("\nnothing assigned means defaults, never a failure")
# --------------------------------------------------------------------------- #

clear()
check("no assignment is not an error", tm.for_task(tm.EXTRACTION) == (None, None))
check("the default is used", tm.model_for(tm.SOA, "fallback/model") == "fallback/model",
      "a licence issued before this existed would stop working")
check("and it reports itself as unassigned", tm.is_assigned() is False)

# --------------------------------------------------------------------------- #
print("\nan assignment from the control plane is adopted")
# --------------------------------------------------------------------------- #

changed = tm.apply({
    "extraction": {"model": "openai/gpt-5.6-terra", "effort": "high"},
    "review":     {"model": "z-ai/glm-5.2", "effort": "medium"},
    "soa":        {"model": "openai/gpt-5.6-terra", "effort": "xhigh"},
    "chat":       {"model": "z-ai/glm-5.2", "effort": "auto"},
    "compliance": {"model": "z-ai/glm-5.2", "effort": "high"},
    "compliance_chat": {"model": "z-ai/glm-5.2", "effort": "auto"},
})
check("applying returns True the first time", changed is True)
check("all six tasks are assigned", tm.is_assigned() is True, str(tm.summary()))
# QUALIFIED ON ARRIVAL. A bare OpenRouter id from the control panel and a
# qualified id from a built-in default named the same model but took different
# paths through provider lookup, so an assignment could behave differently from
# a default pointing at the very same thing. apply() now settles that once.
check("extraction gets its model, qualified",
      tm.model_for(tm.EXTRACTION) == "openrouter:openai/gpt-5.6-terra",
      tm.model_for(tm.EXTRACTION))
check("review gets a different one",
      tm.model_for(tm.REVIEW) == "openrouter:z-ai/glm-5.2",
      tm.model_for(tm.REVIEW))
check("SoA and chat are separate assignments",
      tm.model_for(tm.SOA) != tm.model_for(tm.CHAT),
      "a bound turn is ~172,000 tokens and an unbound one ~56; they must be "
      "separately assignable")

check("re-applying the same table changes nothing",
      tm.apply(json.loads(st.get(tm.SETTING_KEY))) is False,
      "every heartbeat would rewrite settings.json and restart telemetry")

# --------------------------------------------------------------------------- #
print("\n'auto' means send nothing — the thing that looked broken")
# --------------------------------------------------------------------------- #

check("auto resolves to no effort", tm.effort_for(tm.CHAT) is None,
      "auto must be normalised in ONE place, not compared for in the payload "
      "builder where nobody reads it")
check("a real effort survives", tm.effort_for(tm.SOA) == "xhigh")
check("and so does a middling one", tm.effort_for(tm.REVIEW) == "medium")

tm.apply({"extraction": {"model": "m/x", "effort": "ludicrous"},
          "review": {"model": "m/x"}, "soa": {"model": "m/x"},
          "chat": {"model": "m/x"}})
check("an effort this version does not know is dropped, not forwarded",
      tm.effort_for(tm.EXTRACTION) is None,
      "an unknown effort reaching OpenRouter is a 400 on a firm's run")

# --------------------------------------------------------------------------- #
print("\na bad or empty payload never wipes a working assignment")
# --------------------------------------------------------------------------- #

good = {"extraction": {"model": "a/b", "effort": "high"},
        "review": {"model": "a/b", "effort": "low"},
        "soa": {"model": "a/b", "effort": "high"},
        "chat": {"model": "a/b", "effort": "auto"},
        "compliance": {"model": "a/b", "effort": "high"},
        "compliance_chat": {"model": "a/b", "effort": "auto"}}
tm.apply(good)
for bad in (None, {}, "not a dict", {"extraction": "not a dict"},
            {"extraction": {"model": ""}}):
    tm.apply(bad)
    check(f"{str(bad)[:24]!r} leaves the assignment intact",
          tm.model_for(tm.EXTRACTION) == "openrouter:a/b",
          "an older Worker answering without the field would strand every task "
          "on a built-in default with nothing saying so")

st.set_many({tm.SETTING_KEY: "{not json at all"})
check("a corrupt assignment falls back instead of raising",
      tm.model_for(tm.REVIEW, "safe/default") == "safe/default")

# --------------------------------------------------------------------------- #
print("\nthe firm is told whether, never which")
# --------------------------------------------------------------------------- #

tm.apply(good)
blob = json.dumps(tm.summary())
check("the summary says every task is assigned",
      tm.summary()["assigned"] is True, blob)
check("and names no model anywhere", "a/b" not in blob,
      "the whole point of moving the picker off the firm's screen was that "
      "they never learn which models are used")

# --------------------------------------------------------------------------- #
print("\nreasoning actually reaches the payload")
# --------------------------------------------------------------------------- #

from app.services.model_router import _build_payload, _strip_optional  # noqa: E402

# MODEL_REGISTRY is empty — every model is discovered from the live catalogue
# now, so there is nothing hardcoded to borrow an id from. A bare OpenRouter id
# is exactly what the router receives in production.
mid = "openrouter:openai/gpt-5.6-terra"
msgs = [{"role": "user", "content": "hello"}]

payload = _build_payload(mid, "openai/gpt-5.6-terra", msgs, 1024, 0.0, False, "high")
check("an effort becomes payload['reasoning']",
      payload.get("reasoning") == {"effort": "high"}, str(payload.get("reasoning")))

payload_auto = _build_payload(mid, "openai/gpt-5.6-terra", msgs, 1024, 0.0, False, "auto")
check("'auto' sends no reasoning block at all",
      "reasoning" not in payload_auto,
      "this is why the setting looked inert — and it is correct, once the "
      "control panel stops defaulting to auto")

# THE BUG. _OPTIONAL_PARAMS named "reasoning_effort", which is never in an
# OpenRouter payload; the key is "reasoning". So a provider rejecting it got
# the identical payload on the retry.
clean, dropped = _strip_optional(payload, "reasoning is not supported by this model")
check("a rejected reasoning block CAN now be stripped",
      "reasoning" in dropped and "reasoning" not in clean,
      f"dropped={dropped} — before this fix the retry sent the same payload "
      f"twice and failed identically")
check("include_reasoning goes with it",
      "include_reasoning" not in clean,
      "asking for thinking to be streamed back is no use to a provider that "
      "has just refused to think")

# A payload that ACTUALLY carries response_format, or the named-match finds
# nothing and correctly falls back to dropping everything optional — which is
# the documented safety net, not a bug. The first version of this check built a
# payload without it and then asserted the fallback had not happened.
payload_json = _build_payload(mid, "openai/gpt-5.6-terra", msgs, 1024, 0.0,
                              True, "high")
check("response_format is in a JSON payload", "response_format" in payload_json)
clean2, dropped2 = _strip_optional(payload_json, "response_format is unsupported")
check("a complaint naming one parameter drops only that one",
      dropped2 == ["response_format"], f"dropped={dropped2}")
check("and the reasoning block survives it",
      clean2.get("reasoning") == {"effort": "high"}, str(clean2.get("reasoning")))

_, dropped3 = _strip_optional(payload, "something went wrong, no idea what")
check("an unnamed complaint still drops them all as a last resort",
      "reasoning" in dropped3,
      "a thinking hint is never worth losing the call over")


# --------------------------------------------------------------------------- #
print("\nany assigned model resolves with a COLD catalogue cache")
# --------------------------------------------------------------------------- #
from app.services import model_catalog                         # noqa: E402
from app.services.model_router import ModelRouter, _bare_id    # noqa: E402


def eq(name, got, want, note=""):
    check(name, got == want, f"got {got!r}, want {want!r}. {note}".strip())


_router = ModelRouter()
for _mid in ["anthropic/claude-haiku-4.5", "x-ai/grok-4", "z-ai/glm-5.2",
             "openai/gpt-5.6-terra", "moonshot/kimi-k2", "deepseek/deepseek-v3"]:
    model_catalog._catalog_cache.clear()
    try:
        eq(f"{_mid} resolves", _router._provider_conf(_mid)["name"], "openrouter")
    except Exception as exc:                                   # noqa: BLE001
        check(f"{_mid} resolves", False,
              f"raised {exc} - a cold cache must not reject an assigned model")

print("\nthe id sent upstream keeps OpenRouter's namespace")
model_catalog._catalog_cache.clear()
eq("a bare id is sent whole", _bare_id("z-ai/glm-5.2"), "z-ai/glm-5.2",
   "splitting on the slash is what turned z-ai/glm-5.2 into glm-5.2 and 404'd")
eq("only OUR qualifier is stripped",
   _bare_id("openrouter:anthropic/claude-haiku-4.5"), "anthropic/claude-haiku-4.5")

print("\nassignments are normalised to one form")
tm.apply({
    "extraction": {"model": "anthropic/claude-haiku-4.5", "effort": "high"},
    "review":     {"model": "openrouter:z-ai/glm-5.2", "effort": "high"},
    "soa":        {"model": "z-ai/glm-5.2", "effort": "medium"},
    "chat":       {"model": "x-ai/grok-4", "effort": "auto"},
})
# Both forms must end up identical, or an assignment behaves differently from a
# default naming the very same model.
eq("a bare id is qualified on arrival",
   tm.model_for("extraction"), "openrouter:anthropic/claude-haiku-4.5")
eq("an already-qualified id is left alone",
   tm.model_for("review"), "openrouter:z-ai/glm-5.2")
eq("the effort survives", tm.effort_for("extraction"), "high")

print("\nwhat actually goes to the provider")
for _task, _expect in (("extraction", "anthropic/claude-haiku-4.5"),
                       ("review", "z-ai/glm-5.2"),
                       ("chat", "x-ai/grok-4")):
    model_catalog._catalog_cache.clear()
    _mid = tm.model_for(_task)
    eq(f"{_task} sends {_expect}", _bare_id(_mid), _expect)
    eq(f"{_task} routes to openrouter", _router._provider_conf(_mid)["name"], "openrouter")

# --------------------------------------------------------------------------- #
print(f"\n{_passed} passed, {len(_failed)} failed")
if _failed:
    for f in _failed:
        print(f"  - {f}")
    sys.exit(1)
print("all task-model checks passed")
