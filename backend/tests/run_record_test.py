"""
How a finished job is described to the supplier: where it failed and what the person saw.

Run:  python tests/run_record_test.py
"""
from __future__ import annotations

import os
import sys
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="pp-runrec-")
import _paths  # noqa: F401,E402

from app.services import run_record as rr                            # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} — {detail}")


print("\nwhere a failure belongs")
CASES = [
    ("401: No auth credentials found", None, ("AI", "key", 401)),
    ("403: forbidden", None, ("AI", "key", 403)),
    ("No API key has been supplied for model access on this PC. Please tell your supplier.", None, ("AI", "key", None)),
    ("402: Insufficient credits. Add more using https://openrouter.ai/credits", None, ("AI", "credit", 402)),
    ("429: Provider returned error [provider: Novita]", None, ("AI", "rate", 429)),
    ("404: No endpoints found for z-ai/glm-5.3.", None, ("AI", "route", 404)),
    ("404: model not found", None, ("AI", "route", 404)),
    ("400: Unsupported parameter: reasoning (code: invalid_request)", None, ("AI", "refused", 400)),
    ("502: Bad gateway", None, ("AI", "provider", 502)),
    ("The provider returned an error mid-stream: overloaded", None, ("AI", "provider", None)),
    ("429: busy  · The endpoint stayed busy across 4 attempts.", None, ("AI", "rate", 429)),
    ("Stopped: the model was repeating itself, not reasoning.", None, ("AI", "loop", None)),
    ("The model returned no visible text. It reasoned for about 9,000 tokens", None, ("AI", "empty", None)),
    ("The model produced 9,000 tokens of reasoning and no answer", None, ("AI", "empty", None)),
    ("The review was cut off at the output limit (64,000 of 64,000 tokens)", None, ("AI", "cutoff", None)),
    ("Model did not return valid JSON.", None, ("AI", "parse", None)),
    ("ReadTimeout: timed out", None, ("AI", "stalled", None)),
    ("ConnectError: [Errno 11001] getaddrinfo failed", None, ("app", "network", None)),
    ("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate in "
     "certificate chain", None, ("app", "network", None)),
    ("The comprehension resource is unavailable: could not reach the resource service (x)", None,
     ("app", "res", None)),
    ("the stream ended before the extraction finished", None, ("app", "disconnect", None)),
    ("cancelled", None, ("AI", "cancelled", None)),
    (None, "length", ("AI", "cutoff", None)),
    ("something nobody expected", None, ("AI", "other", None)),
]
for text, finish, want in CASES:
    got = rr.classify(text, finish)
    check(f"{(text or finish)[:58]!r} -> {want[1]}", got == want, str(got))
check("a job that went fine has no failure", rr.classify(None, "stop") is None)

print("\nthe pinned provider against the one that served")
check("the provider that was pinned served it", not rr.pin_missed(["novita"], "NovitaAI"))
check("spaces and case do not matter", not rr.pin_missed(["sail-research"], "Sail Research"))
check("a different provider served it", rr.pin_missed(["coreweave", "decart"], "Novita"))
check("no pin, nothing to miss", not rr.pin_missed([], "Novita"))
check("served by nobody known, nothing to miss", not rr.pin_missed(["novita"], None))

print("\nthin reasoning")
check("reasoning asked for on a big job and almost none came back",
      rr.is_thin("high", 100, 20000))
check("a normal amount of reasoning is not thin", not rr.is_thin("high", 6000, 20000))
check("a small job is not judged", not rr.is_thin("high", 0, 800))
check("no reasoning was asked for, none expected", not rr.is_thin(None, 0, 20000))

print("\nfilling in a finished event")
f = rr.enrich("extraction.run", {"ok": False, "error": "429: slow down", "tokens_out": 0,
                                 "meta": {"provider": "Novita",
                                          "trace": {"effort": "high", "pin": ["coreweave"],
                                                    "dropped": "reasoning", "refit": 31000,
                                                    "retries": 2, "pin_dropped": True,
                                                    "key_renewed": True, "max_out": 64000}}})
m = f["meta"]
check("front, category and status", (m["front"], m["cat"], m["http"]) == ("AI", "rate", 429), str(m))
check("what the router sent", m["effort"] == "high" and m["max_out"] == 64000 and m["pin"] == "coreweave")
check("what the router changed", m["dropped"] == "reasoning" and m["refit"] == 31000
      and m["retries"] == 2 and m["pin_dropped"] == 1 and m["key_renewed"] == 1, str(m))
check("a provider other than the pinned one is flagged", m["pin_miss"] == 1)
check("the router's note is not passed on as a nested object", "trace" not in m)

f = rr.enrich("soa.chat", {"ok": True, "error": None, "tokens_out": 20000, "reasoning_tokens": 50,
                           "meta": {"finish": "length", "provider": "Novita",
                                    "trace": {"effort": "high"}}})
check("a chat cut off at the output limit is still a success, but says so",
      f["ok"] is True and f["meta"]["cat"] == "cutoff" and f["meta"]["thin"] == 1, str(f))

f = rr.enrich("review.run", {"ok": False, "error": "cancelled"})
check("a run the person stopped is not a failure", f["ok"] is True and f["error"] is None
      and f["meta"]["cat"] == "cancelled", str(f))

f = rr.enrich("review.run", {"ok": False, "error": "x", "meta": {"front": "app", "cat": "sizing"}})
check("a category the caller already knows is kept", f["meta"]["cat"] == "sizing"
      and f["meta"]["front"] == "app")

f = rr.enrich("prepare.run", {"ok": False, "error": "2 of 22 document(s) did not convert: x"})
check("a failed document preparation is an app problem", f["meta"]["front"] == "app"
      and f["meta"]["cat"] == "prepare")

f = rr.enrich("prepare.run", {"ok": True})
check("a good preparation gets no failure fields", "cat" not in f["meta"])
f = rr.enrich("extraction.run", {"ok": True, "meta": {"provider": "Novita"}})
check("a good model job is marked as the AI front and nothing more",
      f["meta"].get("front") == "AI" and "cat" not in f["meta"])

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
