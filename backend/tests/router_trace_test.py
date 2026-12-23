"""The router tells the run record what it changed on its own, so the supplier can
see it: dropped settings, a dropped provider pin, a refitted output limit, a
renewed key, and what was actually sent.

Run:  python tests/router_trace_test.py
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="pprtrace-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402
import app.core.settings as _boot                      # noqa: E402
for stray in ("PP_LICENCE_KEY", "PP_CONTROL_URL", "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

import httpx                                             # noqa: E402
from app.core import settings as st                      # noqa: E402
from app.services import model_router as mr             # noqa: E402
from app.services import task_models as tm              # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if not cond and detail else ""))


st.set_many({"PP_OPENROUTER_API_KEY": "sk-or-test-key-000000000000"})
MODEL = "openrouter:vendor/some-model"


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.text = str(body)

    def json(self):
        return self._body


OK = Resp(200, {"choices": [{"message": {"content": "answer"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


def err(status, message):
    return Resp(status, {"error": {"message": message}})


class Scripted:
    """Answers each post in turn and remembers what was sent."""
    def __init__(self, replies):
        self.replies, self.sent = list(replies), []

    def client(self):
        outer = self

        class C:
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def post(self, url, headers=None, json=None):
                outer.sent.append((headers, json))
                return outer.replies.pop(0)
        return C


def run(replies, **kw):
    s = Scripted(replies)
    real = httpx.Client
    httpx.Client = s.client()
    try:
        res = mr.router.complete(MODEL, [{"role": "user", "content": "hi"}], **kw)
    finally:
        httpx.Client = real
    return res, s


print("\n-- a plain call: what was sent is recorded --------------------------")
res, s = run([OK], max_tokens=1234, reasoning_effort="medium")
check("it worked", res.error is None and res.text == "answer", str(res.error))
check("the effort that was really sent is in the trace", res.trace.get("effort") == "medium", str(res.trace))
check("so is the output limit", res.trace.get("max_out") == 1234, str(res.trace))
check("nothing else is claimed", not any(k in res.trace for k in ("dropped", "refit", "pin_dropped", "key_renewed", "retries")), str(res.trace))

print("\n-- the provider refuses a setting: it is dropped and said so --------")
res, s = run([err(400, "Unsupported parameter: reasoning"), OK], max_tokens=1000, reasoning_effort="high")
check("the retry worked", res.error is None and len(s.sent) == 2, str(res.error))
check("the dropped setting is named in the trace", "reasoning" in (res.trace.get("dropped") or ""), str(res.trace))
check("and it really was not sent the second time", "reasoning" not in s.sent[1][1] and "reasoning_effort" not in s.sent[1][1])

print("\n-- the provider pin finds no endpoint: it is dropped and said so ----")
tm.apply_providers({"vendor/some-model": ["pinned/fp4"]})
real_pin = mr.pinned_providers_for
mr.pinned_providers_for = lambda model, order: list(order)
res, s = run([err(404, "No endpoints found for vendor/some-model"), OK], max_tokens=1000)
check("the plain retry worked", res.error is None and len(s.sent) == 2, str(res.error))
check("the trace says the pin was dropped", res.trace.get("pin_dropped") is True, str(res.trace))
check("and what the pin was", res.trace.get("pin") == ["pinned/fp4"], str(res.trace))

print("\n-- the pin matches nothing the provider offers: ignored and said so --")
mr.pinned_providers_for = lambda model, order: []
res, s = run([OK], max_tokens=1000)
check("the call went out unpinned, keeping the privacy rule", s.sent[0][1]["provider"] == {"zdr": True, "data_collection": "deny"})
check("the trace says the pin was asked for and not used", res.trace.get("pin_ignored") == "pinned/fp4", str(res.trace))
mr.pinned_providers_for = real_pin
tm.apply_providers({})

print("\n-- the key is rejected and renewed ---------------------------------")
real_renew = mr._renewed_key
mr._renewed_key = lambda old: "sk-or-fresh-key-1111111111"
try:
    res, s = run([err(401, "bad key"), OK], max_tokens=1000)
finally:
    mr._renewed_key = real_renew
check("it worked with the new key", res.error is None, str(res.error))
check("the trace says the key was renewed", res.trace.get("key_renewed") is True, str(res.trace))
check("the second call used the new key", "fresh-key" in (s.sent[1][0] or {}).get("Authorization", ""))

print("\n-- a failure keeps the trace and the provider's own words ----------")
res, s = run([err(402, "Insufficient credits")], max_tokens=1000, reasoning_effort="low")
check("the error is the provider's message", "Insufficient credits" in (res.error or ""), str(res.error))
check("the trace is still there", res.trace.get("effort") == "low", str(res.trace))

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
