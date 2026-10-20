"""
A firm's model key can be rotated from the control panel and the app follows.

    python tests/model_key_rotation_test.py

WHAT THIS GUARDS. Each firm has its own OpenRouter key and its own expiry. The
key used to reach an install only at activation, so an expired or rotated key
stayed dead on every machine until somebody re-entered the licence key by hand.
The control plane now hands the key down on each heartbeat, and a rejected key
(HTTP 401) makes the app fetch the current one and try again.

THE FAILURES THAT MATTER MOST HERE ARE THE QUIET ONES:
  * a blank or missing key from the control plane WIPING a working key;
  * a refresh loop hammering the control plane because a key is dead at both ends;
  * the key landing in a log line.
Each has its own check below.

The network is replaced throughout. Nothing here can reach a real control plane
or a real OpenRouter, whatever is in the developer's backend\\.env.
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
import traceback

# A private data root BEFORE anything imports app.core.settings, which reads it
# at import time and creates the folder.
_TMP = tempfile.mkdtemp(prefix="pp-keyrot-test-")
os.environ["PP_DATA_ROOT"] = _TMP

import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

# IMPORT FIRST, THEN CLEAR — see activation_test.py. load_dotenv() runs at
# import and would otherwise put the developer's real credentials straight back.
import app.core.settings as _boot                            # noqa: E402,F401

for _name in ("PP_KIT_API_KEY", "PP_KIT_API_URL", "PP_CONTROL_URL",
              "PP_OPENROUTER_API_KEY", "PP_FIRM_NAME", "PP_INSTALL_ID",
              "PP_MODEL_PROVIDERS", "PP_TASK_MODELS"):
    os.environ.pop(_name, None)

import httpx                                                 # noqa: E402

from app.core import settings as S                           # noqa: E402
from app.services import activation, model_router, telemetry  # noqa: E402

KEY = "PP_OPENROUTER_API_KEY"
PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


# set_many() restarts telemetry when the control address is saved. Left alone
# that would heartbeat against whatever the address says, from a unit test.
telemetry.start = lambda: None
try:
    from app.services import lease as _lease
    _lease.start = lambda: None
except Exception:                                            # noqa: BLE001
    pass


class _LogCapture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


_cap = _LogCapture()
logging.getLogger().addHandler(_cap)
logging.getLogger().setLevel(logging.DEBUG)


# --------------------------------------------------------------------------- #
# Stand-ins for the network
# --------------------------------------------------------------------------- #

class FakeResp:
    def __init__(self, status, body=None, lines=None):
        self.status_code = status
        self._body = body if body is not None else {}
        self._lines = lines or []
        self.text = str(self._body)

    def json(self):
        return self._body

    def read(self):
        return b""

    def iter_lines(self):
        return iter(self._lines)


def _chat_ok():
    return FakeResp(200, {"choices": [{"message": {"content": "ok"}}],
                          "usage": {"prompt_tokens": 5, "completion_tokens": 1}})


def _stream_ok():
    import json as _j
    return FakeResp(200, lines=[
        "data: " + _j.dumps({"choices": [{"delta": {"content": "ok"}}],
                             "provider": "Novita"}),
        "data: " + _j.dumps({"choices": [], "usage": {
            "prompt_tokens": 5, "completion_tokens": 1}}),
        "data: [DONE]",
    ])


class FakeClient:
    """Rejects the dead key with 401 and accepts anything else."""
    seen: list = []
    dead = "dead-key-0000000000"

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    @staticmethod
    def _bearer(headers):
        return (headers or {}).get("Authorization", "").replace("Bearer ", "")

    def post(self, url, headers=None, json=None, **k):
        token = self._bearer(headers)
        FakeClient.seen.append(token)
        if token == FakeClient.dead:
            return FakeResp(401, {"error": {"message": "No auth credentials found",
                                            "code": 401}})
        return _chat_ok()

    def stream(self, method, url, headers=None, json=None, **k):
        token = self._bearer(headers)
        FakeClient.seen.append(token)
        resp = (FakeResp(401, {"error": {"message": "invalid key", "code": 401}})
                if token == FakeClient.dead else _stream_ok())

        class _Ctx:
            def __enter__(self_inner):
                return resp

            def __exit__(self_inner, *a):
                return False
        return _Ctx()


_REAL_CLIENT = httpx.Client
_REAL_POST = httpx.post


def reset_router():
    model_router._last_key_refresh = 0.0
    FakeClient.seen = []


# --------------------------------------------------------------------------- #
print("\n-- activation.apply_model_key ---------------------------------------")
try:
    S.set_many({KEY: "old-key-aaaaaaaaaaaaaaaa"})
    check("a new key replaces the old one",
          activation.apply_model_key("new-key-bbbbbbbbbbbbbbbb"), True)
    check("and is what the app now holds",
          S.get(KEY), "new-key-bbbbbbbbbbbbbbbb")
    check("the same key again changes nothing",
          activation.apply_model_key("new-key-bbbbbbbbbbbbbbbb"), False)
    for label, value in (("None", None), ("an empty string", ""),
                         ("whitespace only", "   ")):
        check(f"{label} never clears a working key",
              (activation.apply_model_key(value), S.get(KEY)),
              (False, "new-key-bbbbbbbbbbbbbbbb"),
              "a control plane with no key for this firm must not wipe theirs")
    check("a value with whitespace inside is refused, not saved",
          (activation.apply_model_key("not a key"), S.get(KEY)),
          (False, "new-key-bbbbbbbbbbbbbbbb"))
    check("the key never appears in a log line",
          any("bbbbbbbbbbbbbbbb" in line or "aaaaaaaaaaaaaaaa" in line
              for line in _cap.lines), False,
          "a credential in a log is a credential in every support email")
except Exception:                                            # noqa: BLE001
    FAIL += 1
    traceback.print_exc()

# --------------------------------------------------------------------------- #
print("\n-- the heartbeat applies a rotated key ------------------------------")
try:
    S.set_many({KEY: "old-key-aaaaaaaaaaaaaaaa",
                "PP_CONTROL_URL": "https://control.test",
                "PP_KIT_API_KEY": "pp1.test.key", "PP_CONFIG_VERSION": None})

    def fake_post(url, *a, **k):
        assert url.startswith("https://control.test"), f"unexpected call to {url}"
        return FakeResp(200, fake_post.body)

    httpx.post = fake_post

    fake_post.body = {"ok": True, "firm": "Test Firm",
                      "model_key": "rotated-key-cccccccccccc",
                      "config_version": "2026-10-13T05:00:00.000Z",
                      "install_status": "active"}
    telemetry.hello()
    check("a key on the heartbeat is applied", S.get(KEY),
          "rotated-key-cccccccccccc")
    check("the version is stamped once it has been applied",
          S.get("PP_CONFIG_VERSION"), "2026-10-13T05:00:00.000Z")

    fake_post.body = {"ok": True, "firm": "Test Firm",
                      "config_version": "2026-10-13T06:00:00.000Z",
                      "install_status": "active"}
    telemetry.hello()
    check("a heartbeat with NO key leaves the working key alone", S.get(KEY),
          "rotated-key-cccccccccccc")

    fake_post.body = {"ok": True, "firm": "Test Firm", "model_key": None,
                      "config_version": "2026-10-13T07:00:00.000Z",
                      "install_status": "pending"}
    telemetry.hello()
    check("a null key (pending machine, or nothing set) leaves it alone too",
          S.get(KEY), "rotated-key-cccccccccccc")
except Exception:                                            # noqa: BLE001
    FAIL += 1
    traceback.print_exc()
finally:
    httpx.post = _REAL_POST

# --------------------------------------------------------------------------- #
print("\n-- _renewed_key: when a rejected key is worth a refresh -------------")
try:
    calls = {"n": 0}

    def fake_hello_sets(new_value):
        def _h():
            calls["n"] += 1
            S.set_many({KEY: new_value})
            return {"ok": True}
        return _h

    real_hello = telemetry.hello

    # 1. a background check-in already replaced it: no second request at all
    S.set_many({KEY: "already-rotated-key-ffff"})
    reset_router()
    calls["n"] = 0
    telemetry.hello = fake_hello_sets("should-not-be-used-9999")
    check("a key that already changed is used without asking again",
          model_router._renewed_key("dead-key-0000000000"),
          "already-rotated-key-ffff")
    check("and made no request", calls["n"], 0)

    # 2. the stored key is the rejected one: ask, and take what comes back
    S.set_many({KEY: "dead-key-0000000000"})
    reset_router()
    calls["n"] = 0
    telemetry.hello = fake_hello_sets("live-key-eeeeeeeeeeee")
    check("a rejected key triggers one refresh and returns the new key",
          model_router._renewed_key("dead-key-0000000000"),
          "live-key-eeeeeeeeeeee")
    check("with exactly one request", calls["n"], 1)

    # 3. dead at both ends: the second attempt inside a minute must NOT ask again
    S.set_many({KEY: "dead-key-0000000000"})
    telemetry.hello = fake_hello_sets("dead-key-0000000000")
    reset_router()
    calls["n"] = 0
    first = model_router._renewed_key("dead-key-0000000000")
    second = model_router._renewed_key("dead-key-0000000000")
    check("a control plane that has no better key yields nothing", first, None)
    check("and a repeat inside the gap does not hit it again",
          (second, calls["n"]), (None, 1),
          "every failing call would otherwise hammer the control plane")

    # 4. an exception on the failure path is swallowed, not raised
    def boom():
        raise RuntimeError("control plane exploded")
    telemetry.hello = boom
    reset_router()
    S.set_many({KEY: "dead-key-0000000000"})
    check("a failing refresh never raises into the caller",
          model_router._renewed_key("dead-key-0000000000"), None)
except Exception:                                            # noqa: BLE001
    FAIL += 1
    traceback.print_exc()
finally:
    telemetry.hello = real_hello

# --------------------------------------------------------------------------- #
print("\n-- a 401 mid-call is retried once with the fresh key ----------------")
MODEL = "openrouter:z-ai/glm-5.3"
MSGS = [{"role": "user", "content": "hi"}]
try:
    httpx.Client = FakeClient
    real_hello = telemetry.hello

    # complete()
    S.set_many({KEY: FakeClient.dead})
    reset_router()
    telemetry.hello = fake_hello_sets("live-key-eeeeeeeeeeee")
    result = model_router.router.complete(model_id=MODEL, messages=MSGS,
                                          max_tokens=100)
    check("complete(): the run succeeds after the key is renewed",
          (result.error, result.text), (None, "ok"),
          f"error was {result.error!r}")
    check("complete(): the dead key was tried first, then the live one",
          FakeClient.seen, [FakeClient.dead, "live-key-eeeeeeeeeeee"])

    # complete(), no better key anywhere: one retry only, original error shown
    S.set_many({KEY: FakeClient.dead})
    reset_router()
    telemetry.hello = fake_hello_sets(FakeClient.dead)
    result = model_router.router.complete(model_id=MODEL, messages=MSGS,
                                          max_tokens=100)
    check("complete(): with no better key the 401 is reported",
          "401" in (result.error or ""), True, f"error was {result.error!r}")
    check("complete(): and the dead key was only sent once",
          FakeClient.seen, [FakeClient.dead])

    # stream()
    S.set_many({KEY: FakeClient.dead})
    reset_router()
    telemetry.hello = fake_hello_sets("live-key-eeeeeeeeeeee")
    events = list(model_router.router.stream(model_id=MODEL, messages=MSGS,
                                             max_tokens=100))
    kinds = [e.get("type") for e in events]
    done = [e for e in events if e.get("type") == "done"]
    check("stream(): ends in a done event, not an error",
          ("done" in kinds, "error" in kinds), (True, False),
          f"events were {kinds}")
    check("stream(): the answer arrives", bool(done) and done[-1].get("text"), "ok")
    check("stream(): dead key first, live key second",
          FakeClient.seen, [FakeClient.dead, "live-key-eeeeeeeeeeee"])

    # stream(), nothing better to use
    S.set_many({KEY: FakeClient.dead})
    reset_router()
    telemetry.hello = fake_hello_sets(FakeClient.dead)
    events = list(model_router.router.stream(model_id=MODEL, messages=MSGS,
                                             max_tokens=100))
    errs = [e for e in events if e.get("type") == "error"]
    check("stream(): with no better key the error surfaces",
          bool(errs) and "401" in errs[0].get("error", ""), True,
          f"events were {[e.get('type') for e in events]}")
    check("stream(): and it was not retried in a loop",
          FakeClient.seen, [FakeClient.dead])
except Exception:                                            # noqa: BLE001
    FAIL += 1
    traceback.print_exc()
finally:
    httpx.Client = _REAL_CLIENT
    telemetry.hello = real_hello

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
