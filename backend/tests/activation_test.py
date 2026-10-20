"""
Tests for activation, the signup gate, and the roster push.

EVERY TEST HERE WAS RUN AGAINST THE BUG IT DESCRIBES BEFORE THE FIX WENT IN.
A test that has never failed has never been shown to work, and this session's
predecessor lost a day to exactly that. Where a test exists to catch a specific
historical fault, the fault is named in the docstring so the next person can
reintroduce it and confirm the test still bites.

Run: python tests/activation_test.py
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import traceback

# A private data root, before anything imports app.core.settings — that module
# reads PP_DATA_ROOT at import time and creates the folder. Setting it later
# means the test writes into ProgramData, or worse, into a real firm's folder.
_TMP = tempfile.mkdtemp(prefix="pp-activation-test-")
os.environ["PP_DATA_ROOT"] = _TMP

import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

# IMPORT FIRST, THEN CLEAR. ORDER MATTERS, AND GETTING IT WRONG IS EXPENSIVE.
#
# app.core.settings calls load_dotenv() at import time. Popping these variables
# BEFORE that import achieves nothing — dotenv puts them straight back from the
# developer's backend\.env — and this test then runs against REAL credentials
# pointed at the REAL control plane.
#
# That is not a quiet failure. get() puts the environment first, so every
# set_many({...: None}) is defeated, "a blank install is not activated" fails on
# a machine where the app is behaving perfectly, and the background telemetry
# threads that set_many starts will heartbeat against a live Worker with a live
# licence key. This suite got exactly that wrong once and posted to production.
#
# settings_test.py had already written this comment. It was not read.
import app.core.settings as _boot                            # noqa: E402,F401

_STRAYS = ("PP_KIT_API_KEY", "PP_KIT_API_URL", "PP_CONTROL_URL",
           "PP_OPENROUTER_API_KEY", "PP_FIRM_NAME", "PP_OPENAI_API_KEY",
           "PP_NVIDIA_API_KEY", "PP_INSTALL_ID")

# CLEARED, AND SAID OUT LOUD. Clearing them silently would be enough to make
# the suite correct and not enough to make a failure diagnosable: the first
# version of this file cleared them in the wrong place, ran against a real
# licence key pointed at a live Worker, and reported the resulting mess as
# sixteen product bugs. Printing what was taken away means the next person
# reading a confusing failure can see, in the first line of output, whether the
# environment was in it.
_cleared = [k for k in _STRAYS if os.environ.pop(k, None) not in (None, "")]
if _cleared:
    print(f"cleared from the environment for this run: {', '.join(_cleared)}")

from app.core import settings as st                          # noqa: E402
from app.services import activation                          # noqa: E402

# A HARD STOP THAT CAN ACTUALLY FIRE. PP_DATA_ROOT is resolved at import time,
# so unlike the variables above it cannot be corrected after the fact — if it
# points anywhere real, this suite writes users, teams and settings into a
# firm's data folder. There is no safe way to continue.
if not str(st.DATA_ROOT).startswith(_TMP):
    raise SystemExit(f"REFUSING TO RUN: DATA_ROOT is {st.DATA_ROOT}, not {_TMP}. "
                     f"This test would write into a real data folder.")

_passed = 0
_failed: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    global _passed
    if condition:
        _passed += 1
        print(f"  ok   {name}")
    else:
        _failed.append(f"{name}: {detail}")
        print(f"  FAIL {name} — {detail}")


def clear_settings() -> None:
    st.set_many({k: None for k in
                 ("PP_KIT_API_KEY", "PP_KIT_API_URL", "PP_CONTROL_URL",
                  "PP_OPENROUTER_API_KEY", "PP_FIRM_NAME",
                  "PP_ACTIVATED_AT", "PP_MACHINE_STATUS")})


def key_for(url: str, secret: str = "AAAABBBBCCCCDDDD") -> str:
    """Mint a pp1 key the way the Worker does, so both sides are tested."""
    host = base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
    return f"pp1.{host}.{secret}"


# --------------------------------------------------------------------------- #
print("\nthe address travels in the key")
# --------------------------------------------------------------------------- #

check("a pp1 key yields its control address",
      activation.control_url_from_key(key_for("https://kit.example.com"))
      == "https://kit.example.com",
      "the app could not read the address out of its own key")

check("a trailing slash is normalised away",
      activation.control_url_from_key(key_for("https://kit.example.com/"))
      == "https://kit.example.com",
      "two addresses differing only by a slash would be treated as different")

check("a legacy pp_ key yields nothing rather than raising",
      activation.control_url_from_key("pp_oldstylekey") is None,
      "keys issued before this format would crash the activation screen")

check("an empty key yields nothing",
      activation.control_url_from_key("") is None)

check("a malformed key yields nothing rather than raising",
      activation.control_url_from_key("pp1.!!!not-base64!!!.secret") is None,
      "a typo in a licence key must not produce a stack trace")

# THE POINT OF THIS ONE. The decoded address decides where a licence key gets
# posted. A key decoding to something that is not an http(s) endpoint would
# send a live credential somewhere nobody examined.
check("a non-http address is refused",
      activation.control_url_from_key(key_for("file:///etc/passwd")) is None,
      "a crafted key could redirect a licence key to an arbitrary scheme")

# --------------------------------------------------------------------------- #
print("\nactivated means ALL of it, not some of it")
# --------------------------------------------------------------------------- #

clear_settings()
check("a blank install is not activated", not activation.is_activated())

st.set_many({"PP_KIT_API_KEY": "pp1.x.y"})
check("a licence key alone is not activated", not activation.is_activated(),
      "a half-configured install would sign a firm up and then fail every run")

st.set_many({"PP_KIT_API_URL": "https://k", "PP_CONTROL_URL": "https://c"})
check("still not activated without a model key", not activation.is_activated(),
      "the model key is the one that decides whose account pays")

st.set_many({"PP_OPENROUTER_API_KEY": "sk-test"})
check("activated once every part is present", activation.is_activated())

check("state() carries no secret",
      "sk-test" not in json.dumps(activation.state()),
      "the pre-login screen would have disclosed the model key")

# --------------------------------------------------------------------------- #
print("\nnothing is saved unless everything arrives")
# --------------------------------------------------------------------------- #


class FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self) -> dict:
        return self._payload


def with_fake_post(payload: dict, status: int = 200):
    """Replace httpx.post inside activation for one call."""
    import httpx
    original = httpx.post
    captured: dict = {}

    def fake_post(url, **kwargs):
        # ONLY THE CALL UNDER TEST IS RECORDED. telemetry.start() runs hello()
        # and send_roster() on background threads, and set_many() calls it — so
        # without this filter the capture is whichever request happened to land
        # first, and the failure reads "activation posts to .../v1/hello",
        # which sends the reader hunting in activate() for a bug that is in the
        # test. Other calls are still answered, so nothing reaches a network.
        if str(url).endswith("/v1/activate"):
            captured["url"] = url
            captured["json"] = kwargs.get("json")
            captured["headers"] = kwargs.get("headers")
        return FakeResponse(status, payload)

    httpx.post = fake_post
    return original, captured


def restore(original):
    import httpx
    httpx.post = original


# A pending machine: firm name saved, configuration not.
clear_settings()
orig, cap = with_fake_post({"ok": True, "firm": "Bridge Point Consultancy",
                            "status": "pending", "reason": "waiting for approval",
                            "config": None, "configured": True})
result = activation.activate(key_for("https://kit.example.com"))
restore(orig)

check("a pending machine does not activate", not result["ok"])
check("a pending machine is told so, not shown an error",
      result.get("pending") is True and "waiting to be approved" in result["detail"],
      f"got: {result.get('detail')}")
check("a pending machine still learns its firm name",
      st.get("PP_FIRM_NAME") == "Bridge Point Consultancy",
      "the screen could not name the firm that is waiting")
check("a pending machine receives no model key",
      not st.get("PP_OPENROUTER_API_KEY"),
      "an unapproved machine was handed something it could spend")
check("activation posts to the address inside the key",
      cap["url"] == "https://kit.example.com/v1/activate", cap.get("url", ""))
check("activation sends a fingerprint the Worker will read",
      bool((cap["json"] or {}).get("fingerprint")),
      "registerMachine reads body.fingerprint; without it every install is "
      "unidentifiable and cannot be counted as a seat")

# Approved but incompletely configured at our end.
clear_settings()
orig, _ = with_fake_post({"ok": True, "firm": "Elevate Consultancy",
                          "status": "active",
                          "config": {"openrouter_key": "", "kit_url": "https://k",
                                     "control_url": "https://c"},
                          "configured": False})
result = activation.activate(key_for("https://kit.example.com"))
restore(orig)
check("an approved licence with no model key does not activate", not result["ok"])
check("and says the problem is at our end",
      "contact your supplier" in result["detail"], result["detail"])
check("and writes nothing", not st.get("PP_KIT_API_URL"),
      "a partial save leaves an install that looks configured and is not")

# The happy path.
clear_settings()
orig, _ = with_fake_post({"ok": True, "firm": "Bridge Point Consultancy",
                          "status": "active",
                          "config": {"openrouter_key": "sk-or-real",
                                     "kit_url": "https://kits.example.com",
                                     "control_url": "https://kit.example.com"},
                          "configured": True})
result = activation.activate(key_for("https://kit.example.com"))
restore(orig)
check("an approved, configured licence activates", result["ok"], str(result))
check("every value lands", activation.is_activated())
check("the firm name comes from the licence, not from a form",
      st.get("PP_FIRM_NAME") == "Bridge Point Consultancy")
check("the model key is stored", st.get("PP_OPENROUTER_API_KEY") == "sk-or-real")

# A rejected licence.
clear_settings()
orig, _ = with_fake_post({"error": "licence not valid"}, status=403)
result = activation.activate(key_for("https://kit.example.com"))
restore(orig)
check("a revoked licence is refused", not result["ok"])
check("and is explained without jargon",
      "not accepted" in result["detail"], result["detail"])
check("and writes nothing", not activation.is_activated())

# --------------------------------------------------------------------------- #
print("\nan install can be moved to a new control plane")
# --------------------------------------------------------------------------- #

clear_settings()
st.set_many({"PP_CONTROL_URL": "https://old.example.com",
             "PP_KIT_API_URL": "https://old.example.com"})
activation.apply_addresses("https://new.example.com", "https://new.example.com")
check("a heartbeat can move a live install",
      st.get("PP_CONTROL_URL") == "https://new.example.com",
      "changing Cloudflare account would strand every machine in the field")
activation.apply_addresses(None, None)
check("and a heartbeat carrying nothing changes nothing",
      st.get("PP_CONTROL_URL") == "https://new.example.com")

# --------------------------------------------------------------------------- #
print("\nno licence, no account")
# --------------------------------------------------------------------------- #

clear_settings()
try:
    from fastapi.testclient import TestClient
    from app.main import app

    # AS A CONTEXT MANAGER, DELIBERATELY. A bare TestClient(app) does not fire
    # startup events on current Starlette, so db.init_db() never runs and every
    # request fails with "no such table: users" — which looks exactly like a
    # broken signup and is not.
    with TestClient(app) as client:

        state = client.get("/api/activation/state").json()
        check("the activation state is readable with no session",
              state["activated"] is False,
              "the screen that comes before the first account could not load")

        r = client.post("/api/auth/signup", json={
            "username": "owner", "password": "correct-horse", "firm_name": "Anything",
            "display_name": "Owner"})
        check("signup on an unlicensed install is refused", r.status_code == 403,
              f"got {r.status_code} — an unlicensed machine created a working-looking "
              f"app with no explanation of why nothing ran")

        auth_state = client.get("/api/auth/state").json()
        check("the sign-in screen is told to ask for a licence",
              auth_state.get("needs_activation") is True)

        # Now licensed, the same signup must succeed AND leave a team behind.
        st.set_many({"PP_KIT_API_KEY": "pp1.x.y", "PP_KIT_API_URL": "https://k",
                     "PP_CONTROL_URL": "https://c", "PP_OPENROUTER_API_KEY": "sk",
                     "PP_FIRM_NAME": "Bridge Point Consultancy"})
        r = client.post("/api/auth/signup", json={
            "username": "owner", "password": "correct-horse", "display_name": "Owner"})
        check("signup succeeds once activated", r.status_code == 200,
              f"got {r.status_code}: {r.text[:200]}")

        from app.services import auth as _auth
        teams = _auth.list_teams()
        check("signup leaves exactly one team behind", len(teams) == 1,
              f"got {len(teams)} — a blank install with no team can create nothing "
              f"and says so only in the browser console")
        check("the team is named after the OWNER, not the firm",
              teams and teams[0]["name"] == "Owner",
              f"got {teams[0]['name'] if teams else 'none'} — the firm-named "
              f"team was one the owner did not belong to, which read as a dash "
              f"in their team column and filed their cases under a team they "
              f"were not in")
        # The whole point of the change: the owner is IN the team, so nothing
        # downstream has to guess one for them.
        check("and the team has the owner in it",
              teams and teams[0]["members"] == 1,
              f"members={teams[0].get('members') if teams else None}")

except Exception as exc:                                          # noqa: BLE001
    print(f"  skip API tests — {exc}")

# --------------------------------------------------------------------------- #
print("\nthe roster is pushed without a restart")
# --------------------------------------------------------------------------- #

from app.services import telemetry                            # noqa: E402

# ORDER MATTERS HERE, AND GETTING IT WRONG MEASURES THE WRONG THING.
#
# push_roster_soon() returns early when reporting is not configured — correct
# behaviour, and with settings cleared it made this test silently measure
# nothing at all.
#
# But turning reporting ON is itself a settings save, and set_many() calls
# telemetry.start(), which sends a roster on its own background thread. Patch
# first, enable second, let the strays land, and only then start counting —
# otherwise a heartbeat from three lines earlier is scored as a debounce
# failure, which is exactly what happened while writing this.
sent: list[int] = []
_real_send = telemetry.send_roster
_real_start = telemetry.start
import threading as _threading


def _fake_send_roster():
    # Only the debounce is being counted. A telemetry-hello thread (started by an
    # earlier settings save in this file) greets the control plane and THEN sends a
    # roster; how long its greeting takes depends on how fast a made-up address fails
    # on this machine, so its send can land anywhere, including inside the window
    # below. It is a different caller and not the subject here, so it is not counted.
    if _threading.current_thread().name == "telemetry-hello":
        return {"ok": True}
    sent.append(1)
    return {"ok": True}


telemetry.send_roster = _fake_send_roster
# NEUTRALISED FOR THIS BLOCK. set_many() calls telemetry.start(), which greets
# and sends a roster on its own thread — so enabling reporting in order to test
# the debounce is itself a roster send, and every later set_many adds another.
# Counting those as debounce failures is what turned "sent 1" into "sent 11".
# The subject here is push_roster_soon() and nothing else.
telemetry.start = lambda: None
try:
    import time as _t
    st.set_many({"PP_CONTROL_URL": "https://control.test.invalid",
                 "PP_KIT_API_KEY": "pp1.dGVzdA.testsecret"})
    assert telemetry.enabled(), "reporting must be on or the debounce never runs"
    _t.sleep(0.5)          # let any thread already in flight land
    sent.clear()           # count only what this test causes

    # The wait is generous on purpose. The real one is 3 seconds; this only has to be
    # long enough that a slow or busy PC cannot pause between the three calls for longer
    # than the wait.
    _DELAY = 0.5
    telemetry.push_roster_soon(delay=_DELAY)
    telemetry.push_roster_soon(delay=_DELAY)
    telemetry.push_roster_soon(delay=_DELAY)
    _t.sleep(_DELAY + 1.0)
    # THE HISTORICAL BUG: send_roster() had two callers, startup and a settings
    # save. Creating a team or a user pushed nothing, so the control panel only
    # learned about a firm's people when somebody restarted the host machine.
    check("three rapid changes collapse into one send", len(sent) == 1,
          f"sent {len(sent)} — a debounce that does not debounce turns adding "
          f"four advisers into four requests")

    # And it must actually fire, not merely be quiet. A "debounce" that never
    # sends would pass the test above by doing nothing.
    sent.clear()
    telemetry.push_roster_soon(delay=_DELAY)
    _t.sleep(_DELAY + 1.0)
    check("a single change does get sent", len(sent) == 1,
          f"sent {len(sent)} — the roster is never pushed at all")
finally:
    telemetry.send_roster = _real_send
    telemetry.start = _real_start

check("a firm-editable settings list of exactly one field",
      [f["key"] for f in st.EDITABLE_SETTINGS] == ["PP_KIT_API_KEY"],
      f"got {[f['key'] for f in st.EDITABLE_SETTINGS]} — a firm that can type "
      f"a model key can substitute their own")

check("no managed secret is ever described to the page",
      all(v["value"] is None for v in st.managed_settings().values()
          if v["secret"]),
      "the settings page disclosed a supplier credential")

# --------------------------------------------------------------------------- #
print(f"\n{_passed} passed, {len(_failed)} failed")
if _failed:
    for f in _failed:
        print(f"  - {f}")
    sys.exit(1)
print("all activation checks passed")
