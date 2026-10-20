#!/usr/bin/env python3
"""A settings change on the control panel must reach a RUNNING install.

    python tests/config_sync_test.py

Two halves of one promise, merged from config_propagation_test and
config_refresh_test (every check kept):

  A. A batch of usage events carries the settings version back. When it differs,
     hello() runs; when it is the same, absent or garbled, nothing happens; and
     a failed refresh does not claim the version. Wired into the real _send().
  B. hello() also repeats on its own, on a daemon thread, and survives a failing
     call, so an idle install still catches up.

WHY. hello() is the only call that applies the task models, the provider pins and
the rates. It ran at startup and then once an hour, so a change landed somewhere
between nought and sixty minutes later: not slow so much as UNPREDICTABLE. "Not
applied yet", "did not save" and "broken" looked identical, and the advice was to
restart an app the whole office works through.

A batch of usage events already goes to the same Worker every thirty seconds
whenever there is unsent work, already authenticated. The config version now
rides back on that response, so no install makes an extra request.

TO PROVE PART A CATCHES THE BUG, delete the _note_config_version(r) call from
_send() in telemetry.py, or stop hello() recording the version it applied.
TO PROVE PART B DOES, make the loop in telemetry.start() run hello() only once.
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="config-sync-")
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

from app.core import settings as st               # noqa: E402
from app.services import telemetry                # noqa: E402

_REAL_START = telemetry.start                    # part B needs the real one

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


class _Resp:
    """Only what _note_config_version reads: a status and a JSON body."""

    def __init__(self, body, status=200):
        self.status_code = status
        self._body = body
        self.text = str(body)

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


hello_calls = []


def _fake_hello():
    hello_calls.append(True)
    # What the real one does at the end: record the version it just applied.
    st.set_many({telemetry.CONFIG_VERSION_KEY: PENDING["version"]})


PENDING = {"version": ""}
telemetry.hello = _fake_hello                      # noqa: E402

print("\n-- A: a version the install has not seen triggers a refresh --------")
st.set_many({telemetry.CONFIG_VERSION_KEY: "2026-08-31T09:00:00Z"})
PENDING["version"] = "2026-08-31T10:00:00Z"
telemetry._note_config_version(_Resp({"ok": True, "stored": 3,
                                      "config_version": PENDING["version"]}))
check("hello() was called", len(hello_calls) == 1, True,
      "the events response was discarded, so a change waited up to an hour")
check("and the new version was recorded",
      st.get(telemetry.CONFIG_VERSION_KEY) == "2026-08-31T10:00:00Z")

print("\n-- the same version again does nothing --------------------------")
telemetry._note_config_version(_Resp({"ok": True, "stored": 1,
                                      "config_version": PENDING["version"]}))
check("no second refresh", len(hello_calls) == 1, True,
      "a batch goes up every 30 seconds; refreshing on each one would be a "
      "self-inflicted denial of service against the control plane")

print("\n-- nothing to act on is not an error ----------------------------")
before = len(hello_calls)
for body, why in (
    ({"ok": True, "stored": 1}, "an older Worker that does not send the field"),
    ({"ok": True, "config_version": ""}, "an empty version"),
    (ValueError("not json"), "a body that is not JSON at all"),
):
    telemetry._note_config_version(_Resp(body))
check("none of those triggered a refresh", len(hello_calls) == before, True,
      "a refresh storm from every install because one query failed on the "
      "control plane would be a worse fault than the staleness it replaced")

print("\n-- a failed refresh does not claim the version ------------------")
def _broken_hello():
    hello_calls.append(True)
    raise RuntimeError("control plane unreachable")


telemetry.hello = _broken_hello
st.set_many({telemetry.CONFIG_VERSION_KEY: "v1"})
telemetry._note_config_version(_Resp({"ok": True, "config_version": "v2"}))
check("the old version is kept", st.get(telemetry.CONFIG_VERSION_KEY) == "v1",
      True, "recording v2 after a failed fetch means the install believes it "
            "holds settings it never got, and never asks again")

print("\n-- AND IT IS ACTUALLY WIRED INTO THE SEND PATH ------------------")
# The checks above prove the function behaves. They do NOT prove anything calls
# it — removing the call from _send() left them all green, which is precisely
# the kind of hole that ships. So drive the real _send().
import httpx                                       # noqa: E402

# Saving a control URL calls telemetry.start(), which spawns the reporter — and
# that thread would then run against these stubs and print a traceback nobody
# needs. Neutered first: this test drives _send() directly and wants no
# background traffic of its own.
telemetry.start = lambda *a, **k: None
st.set_many({"PP_CONTROL_URL": "https://control.example",
             "PP_KIT_API_KEY": "pp1.test.key",
             telemetry.CONFIG_VERSION_KEY: "v-old"})

telemetry.hello = _fake_hello
PENDING["version"] = "v-new"
wired_before = len(hello_calls)

_real_post = httpx.post
httpx.post = lambda *a, **k: _Resp({"ok": True, "stored": 1,
                                    "config_version": "v-new"})
try:
    accepted = telemetry._send([{"event": "chat.message", "ok": True}])
finally:
    httpx.post = _real_post

check("the batch was accepted", accepted is True)
check("_send() reached the version check",
      len(hello_calls) == wired_before + 1, True,
      "_note_config_version is never called from _send(), so the whole "
      "mechanism is dead code however well it behaves in isolation")


# =========================================================================== #
# PART B — the heartbeat repeats instead of running once
# =========================================================================== #
# Last on purpose: it replaces telemetry's clock and leaves a daemon loop running,
# and nothing after it should have to live with either.
print("\n-- B: the heartbeat repeats instead of running once --------------")
loop_calls = []
telemetry.hello = lambda: loop_calls.append(time.time())
telemetry.send_roster = lambda: None
telemetry.enabled = lambda: True
# Compress the hour so the loop can be observed.
telemetry.time = type("T", (), {"sleep": staticmethod(lambda s: time.sleep(0.02)),
                        "time": time.time})()
telemetry.start = _REAL_START
telemetry.start()
time.sleep(0.3)

check("hello() is called more than once", len(loop_calls) > 1, True,
      f"called {len(loop_calls)} times — once means a model change never arrives")
check("it runs on a daemon thread",
      any(x.name == "telemetry-hello" and x.daemon for x in threading.enumerate()),
      True, "a non-daemon loop would stop the app exiting")

print("\na failed refresh keeps the current settings")
loop_boom = []


def _explode():
    loop_boom.append(1)
    raise RuntimeError("control plane unreachable")


telemetry.hello = _explode
time.sleep(0.2)
check("the loop survives a failing refresh", len(loop_boom) > 1, True,
      "a firm with a flaky connection must keep working on its current "
      "assignment rather than losing the loop to one bad call")


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
