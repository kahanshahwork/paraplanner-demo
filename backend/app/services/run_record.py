"""Turns the end of a model job into the one record the supplier reads.

Callers hand over what they already have (ok, the exact error text, a few counts
and the router's note of what it changed on the way). This adds:

  front   AI (the model service) or app (this PC or the program)
  cat     what kind of failure, in one word
  http    the status the model service answered, when it did
  flags   dropped settings, a provider other than the pinned one, thin reasoning

so "it failed" always arrives with where it failed and what the person saw.
"""
from __future__ import annotations

import re
from typing import Any, Optional

AI_EVENTS = {"extraction.run", "review.run", "soa.chat", "roa.chat", "chat.message",
             "compliance.chat", "compliance.review", "compliance.comprehension",
             "strategy.run", "fixes.run"}

_HTTP = re.compile(r"^\s*(\d{3})\s*:")
_ALNUM = re.compile(r"[^a-z0-9]")


def classify(error: Optional[str], finish: Optional[str] = None) -> Optional[tuple]:
    """(front, cat, http) for a failure; None when nothing went wrong."""
    if not error:
        return ("AI", "cutoff", None) if finish == "length" else None
    t = str(error).lower()
    m = _HTTP.match(str(error))
    http = int(m.group(1)) if m else None

    if t.strip() == "cancelled":
        return ("AI", "cancelled", None)
    if "no api key" in t:
        return ("AI", "key", None)
    if "stream ended before" in t:
        return ("app", "disconnect", None)
    if "resource is unavailable" in t or "resource service" in t:
        return ("app", "res", http)
    if "certificate" in t or "ssl" in t or "tls" in t:
        return ("app", "network", http)
    if any(w in t for w in ("connecterror", "connection refused", "getaddrinfo",
                            "name or service", "name resolution", "unreachable",
                            "no route", "could not reach", "connect timeout",
                            "connecttimeout", "all connection attempts")):
        return ("app", "network", http)
    if "no endpoints found" in t or "has been assigned" in t:
        return ("AI", "route", http)
    if http in (401, 403):
        return ("AI", "key", http)
    if http == 402 or "insufficient credit" in t or "more credits" in t:
        return ("AI", "credit", http or 402)
    if http == 429:
        return ("AI", "rate", http)
    if http == 404:
        return ("AI", "route", http)
    if http in (400, 413, 422):
        return ("AI", "refused", http)
    if http == 408 or "timed out" in t or "timeout" in t or "readtimeout" in t:
        return ("AI", "stalled", http)
    if http and http >= 500:
        return ("AI", "provider", http)
    if "mid-stream" in t or "stayed busy" in t or "provider returned" in t:
        return ("AI", "provider", http)
    if "repeating itself" in t:
        return ("AI", "loop", http)
    if "no visible text" in t or "and no answer" in t:
        return ("AI", "empty", http)
    if finish == "length" or "output limit" in t or "cut off" in t:
        return ("AI", "cutoff", http)
    if "valid json" in t:
        return ("AI", "parse", http)
    return ("AI", "other", http)


def _norm(name: Any) -> str:
    return _ALNUM.sub("", str(name or "").lower())


def pin_missed(pin: Any, served: Any) -> bool:
    """True when providers were pinned and a different one served the call."""
    if not pin or not served:
        return False
    s = _norm(served)
    for p in (pin if isinstance(pin, (list, tuple)) else str(pin).split(",")):
        n = _norm(p)
        if n and (n in s or s in n):
            return False
    return True


_REASONING_ASKED = {"low", "medium", "high", "xhigh", "max"}


def is_thin(effort: Optional[str], reasoning_tokens: int, tokens_out: int) -> bool:
    """Reasoning was asked for on a sizeable job and almost none came back."""
    if str(effort or "").lower() not in _REASONING_ASKED:
        return False
    if tokens_out < 1500:
        return False
    return reasoning_tokens < 0.05 * tokens_out


def enrich(event: str, fields: dict) -> dict:
    """The fields of one event with `front`, `cat` and the router's notes filled in."""
    f = dict(fields)
    meta = dict(f.get("meta") or {})
    trace = meta.pop("trace", None)
    trace = trace if isinstance(trace, dict) else {}
    err = f.get("error")
    ok = f.get("ok", True)
    finish = meta.get("finish")

    if event in AI_EVENTS:
        for k in ("effort", "max_out", "dropped", "refit", "retries"):
            if trace.get(k) not in (None, "", 0):
                meta[k] = trace[k]
        for k in ("pin_dropped", "pin_ignored", "key_renewed"):
            if trace.get(k):
                meta[k] = 1
        pin = trace.get("pin")
        if pin:
            meta["pin"] = ",".join(str(x) for x in pin)
            if pin_missed(pin, meta.get("provider")):
                meta["pin_miss"] = 1
        if ok and is_thin(trace.get("effort"), int(f.get("reasoning_tokens") or 0),
                          int(f.get("tokens_out") or 0)):
            meta["thin"] = 1

        verdict = classify(err, finish) if (err or finish == "length") else None
        if meta.get("cat"):
            meta.setdefault("front", "AI")
        elif verdict:
            front, cat, http = verdict
            meta["front"], meta["cat"] = front, cat
            if http:
                meta["http"] = http
            if cat == "cancelled":
                f["ok"], f["error"] = True, None
            elif cat == "cutoff" and not err:
                f["error"] = None
        else:
            meta.setdefault("front", "AI")
    elif ok is False and "front" not in meta:
        verdict = classify(err, finish)
        meta["front"] = "app"
        meta["cat"] = "prepare" if event == "prepare.run" else (verdict[1] if verdict else "other")

    f["meta"] = meta
    return f
