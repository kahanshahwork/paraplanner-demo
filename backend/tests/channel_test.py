"""
The live app and the demo app are two products: separate data, separate sign-in,
separate licences, and a licence cannot cross over.

    python tests/channel_test.py

WHAT THIS GUARDS, AND WHY EACH THING IS A REAL FAILURE
  * The two apps must not share a folder, a port, an AppId or a cookie. Browsers
    key cookies by host and NOT port, so a shared cookie name means signing in to
    the demo signs the live app out.
  * The LIVE values must stay exactly what every client install already uses. A
    changed data folder would leave a firm's records behind on the next update.
  * A live key typed into the demo app (or the reverse) must be refused BEFORE
    anything is saved, in all three places a control-plane reply is read:
    activation, the lease check and the heartbeat.
  * A successful activation starts the lease over. Without that, the lock screen's
    "I have a new licence key" accepted the key and reloaded straight back into the
    old lock (the verdict of the previous licence stayed in settings).

Run in a private data root; the network is replaced throughout.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="pp-channel-test-")
os.environ["PP_DATA_ROOT"] = _TMP

HERE = Path(__file__).resolve().parent
LIVE_FILE = HERE / "channel.live.json"
os.environ["PP_CHANNEL_FILE"] = str(LIVE_FILE)

import _paths  # noqa: F401,E402

import app.core.settings as _boot                                 # noqa: E402,F401

for _n in ("PP_KIT_API_KEY", "PP_KIT_API_URL", "PP_CONTROL_URL", "PP_OPENROUTER_API_KEY",
           "PP_FIRM_NAME", "PP_INSTALL_ID"):
    os.environ.pop(_n, None)

import httpx                                                      # noqa: E402

from app import channel                                           # noqa: E402
from app.core import settings as S                                # noqa: E402
from app.services import activation, lease, telemetry            # noqa: E402

if not str(S.DATA_ROOT).startswith(_TMP):
    raise SystemExit(f"REFUSING TO RUN: data root is {S.DATA_ROOT}, not {_TMP}")

telemetry.start = lambda: None
lease.start = lambda: None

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


def raises(fn, exc=channel.ChannelError):
    try:
        fn()
    except exc as e:
        return str(e)
    except Exception as e:                                        # noqa: BLE001
        return f"WRONG EXCEPTION {type(e).__name__}: {e}"
    return None


live = dict(channel.LIVE_DEFAULTS)
demo = dict(channel.DEMO_DEFAULTS)

# --------------------------------------------------------------------------- #
print("\nthe live values are the ones every client already has")
# --------------------------------------------------------------------------- #

L = channel.validate(live)
check("data folder is still Paraplanner", L.data_dir, "Paraplanner")
check("port is still 8000", L.port, 8000)
check("AppId is still the original", L.app_id, "{8A7C4E12-3B5D-4F91-9C2A-1D6E8F0B7A34}")
check("install folder is still ParaIQ", L.install_dir, "ParaIQ")
check("sign-in cookie keeps its original name", L.cookie_name, "pp_session")
check("live data root on Windows is unchanged",
      str(channel.default_data_root(True, r"C:\ProgramData")).replace("\\", "/"),
      "C:/ProgramData/Paraplanner/data")
check("live data root off Windows is unchanged",
      channel.default_data_root(False, "", Path("/home/x")), Path("/home/x/.paraplanner/data"))
check("the repo's test fixture IS the live defaults",
      json.loads(LIVE_FILE.read_text(encoding="utf-8")), live)

# --------------------------------------------------------------------------- #
print("\nthe two apps share nothing that would collide")
# --------------------------------------------------------------------------- #

D = channel.validate(demo)
for f in channel.ISOLATION_FIELDS:
    check(f"live and demo differ in {f}", getattr(L, f) != getattr(D, f), True,
          f"both are {getattr(L, f)!r}")
check("sign-in cookies differ (cookies are per host, not per port)", L.cookie_name != D.cookie_name, True)
check("demo cookie name", D.cookie_name, "pp_session_demo")
check("demo data folder is not the live one",
      str(channel.default_data_root(True, r"C:\ProgramData")).replace("\\", "/") !=
      "C:/ProgramData/ParaIQ-Demo/data", True)

# --------------------------------------------------------------------------- #
print("\na bad channel file is refused in words, not guessed at")
# --------------------------------------------------------------------------- #

check("a good file validates", raises(lambda: channel.validate(live)), None)
check("a missing field is named",
      "port" in (raises(lambda: channel.validate({k: v for k, v in live.items() if k != "port"})) or ""), True)
check("an unknown field is refused",
      "unknown" in (raises(lambda: channel.validate({**live, "colour": "red"})) or ""), True)
check("a port below 1024 is refused", raises(lambda: channel.validate({**live, "port": 80})) is not None, True)
check("a text port is refused", raises(lambda: channel.validate({**live, "port": "8000"})) is not None, True)
check("a true/false port is refused", raises(lambda: channel.validate({**live, "port": True})) is not None, True)
check("a malformed AppId is refused", raises(lambda: channel.validate({**live, "app_id": "8A7C4E12"})) is not None, True)
check("a quote in a name is refused (it would break the installer script)",
      raises(lambda: channel.validate({**live, "app_name": 'Para"IQ'})) is not None, True)
check("a backslash in a folder name is refused",
      raises(lambda: channel.validate({**live, "data_dir": "a\\b"})) is not None, True)
check("a space in the mutex is refused", raises(lambda: channel.validate({**live, "mutex": "a b"})) is not None, True)
check("a non-live channel must have a label",
      raises(lambda: channel.validate({**demo, "label": ""})) is not None, True)
check("an upper-case channel name is refused", raises(lambda: channel.validate({**live, "channel": "Live"})) is not None, True)

with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    check("a missing file means live, as before this file existed",
          channel.load(t / "nope.json").channel, "live")
    (t / "bad.json").write_text("{not json", encoding="utf-8")
    check("a damaged file raises rather than guessing live",
          "not valid JSON" in (raises(lambda: channel.load(t / "bad.json")) or ""), True)
    (t / "bom.json").write_text(json.dumps(demo), encoding="utf-8-sig")
    check("a file saved with a BOM (Notepad does this) still loads", channel.load(t / "bom.json").channel, "demo")

# --------------------------------------------------------------------------- #
print("\nthe channel decides the data folder and the cookie in a real process")
# --------------------------------------------------------------------------- #

with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    (t / "demo.json").write_text(json.dumps(demo), encoding="utf-8")
    home = t / "home"
    home.mkdir()
    # On Windows the default data folder is under PROGRAMDATA, not under the home
    # folder. Point PROGRAMDATA at the throwaway folder so the probe process can
    # never create (or touch) the machine's real C:\ProgramData\Paraplanner or
    # C:\ProgramData\ParaIQ-Demo.
    programdata = t / "programdata"
    programdata.mkdir()
    ON_WINDOWS = platform.system() == "Windows"

    def probe(channel_file):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PP_")}
        env.update({"HOME": str(home), "USERPROFILE": str(home), "PROGRAMDATA": str(programdata),
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PP_CHANNEL_FILE": str(channel_file)})
        code = ("import sys; sys.path.insert(0, %r); "
                "from app.core import settings as s; "
                "from app.routers import auth; "
                "print(s.DATA_ROOT); print(auth.COOKIE_NAME)") % str(HERE.parent)
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             env=env, cwd=str(HERE.parent), timeout=120)
        return out.stdout.split("\n")[:2], out.stderr[-400:]

    (a_root, a_cookie), err = probe(LIVE_FILE)
    live_tail, demo_tail = (("/Paraplanner/data", "/ParaIQ-Demo/data") if ON_WINDOWS
                            else ("/.paraplanner/data", "/.paraiq-demo/data"))
    live_what = "ProgramData\\Paraplanner\\data" if ON_WINDOWS else "~/.paraplanner/data"
    demo_what = "ProgramData\\ParaIQ-Demo\\data" if ON_WINDOWS else "~/.paraiq-demo/data"
    base = str(programdata if ON_WINDOWS else home).replace("\\", "/")
    check(f"live process uses {live_what}", a_root.replace("\\", "/").endswith(live_tail), True, err)
    check("…and that folder is under the throwaway base, never the real one",
          a_root.replace("\\", "/").startswith(base), True, a_root)
    check("live process uses the original cookie", a_cookie, "pp_session", err)
    (b_root, b_cookie), err = probe(t / "demo.json")
    check(f"demo process uses {demo_what}", b_root.replace("\\", "/").endswith(demo_tail), True, err)
    check("demo process uses its own cookie", b_cookie, "pp_session_demo", err)
    check("the two data folders are different", a_root != b_root, True)

# --------------------------------------------------------------------------- #
print("\nsigning in to one app does not sign in (or out) the other")
# --------------------------------------------------------------------------- #

# Browsers keep cookies per HOST, not per port: the live app on localhost:8000 and
# the demo app on localhost:8001 see the same cookie jar. Each app must therefore
# set, and read, a cookie with its own name. Run for real, in a fresh process per
# channel, through the actual routes.
_COOKIE_PROBE = r'''
import os, sys, json
sys.path.insert(0, %(tests)r); sys.path.insert(0, %(backend)r)
import _paths, test_activation_support
from fastapi.testclient import TestClient
from app.main import app
from app.routers.auth import COOKIE_NAME
# `with` runs the app's startup, which creates the database.
with TestClient(app) as c:
    r = c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                         "display_name": "Owner", "firm_name": "F"})
    names = list(r.cookies.keys())
    value = r.cookies.get(names[0]) if names else ""
    def signed_in(cookie_name):
        with TestClient(app) as k:
            k.cookies.set(cookie_name, value)
            return k.get("/api/auth/state").json().get("signed_in")
    print(json.dumps({"name": COOKIE_NAME, "set": names, "own": signed_in(COOKIE_NAME),
                      "other": signed_in(%(other)r)}))
'''


def cookie_probe(channel_file, other_cookie):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PP_")}
    env.update({"PP_DATA_ROOT": tempfile.mkdtemp(prefix="pp-cookie-"), "PP_CHANNEL_FILE": str(channel_file),
                "PYTHONDONTWRITEBYTECODE": "1"})
    code = _COOKIE_PROBE % {"tests": str(HERE), "backend": str(HERE.parent), "other": other_cookie}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                         cwd=str(HERE.parent), timeout=180)
    try:
        return json.loads(out.stdout.strip().splitlines()[-1])
    except Exception:                                               # noqa: BLE001
        return {"error": (out.stdout + out.stderr)[-600:]}


with tempfile.TemporaryDirectory() as t:
    (Path(t) / "demo.json").write_text(json.dumps(demo), encoding="utf-8")
    lv = cookie_probe(LIVE_FILE, "pp_session_demo")
    dm = cookie_probe(Path(t) / "demo.json", "pp_session")
check("live app sets the original cookie", lv.get("set"), ["pp_session"], str(lv))
check("live app accepts its own cookie", lv.get("own"), True)
check("live app does NOT accept the demo cookie", lv.get("other"), False)
check("demo app sets its own cookie", dm.get("set"), ["pp_session_demo"], str(dm))
check("demo app accepts its own cookie", dm.get("own"), True)
check("demo app does NOT accept the live cookie", dm.get("other"), False)

# --------------------------------------------------------------------------- #
print("\nthe key guard: what each side says of the other")
# --------------------------------------------------------------------------- #


def as_channel(which: str):
    """Make this process the live or the demo app."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(demo if which == "demo" else live, f)
    os.environ["PP_CHANNEL_FILE"] = f.name
    channel.reset_for_tests()
    return f.name


as_channel("live")
check("a live app accepts a reply with no channel field (every Worker before this change)",
      channel.reply_mismatch({"ok": True}), None)
check("a live app accepts channel=live", channel.reply_mismatch({"channel": "live"}), None)
msg = channel.reply_mismatch({"channel": "demo"})
check("a live app refuses a demo reply", msg is not None and "DEMO" in msg, True, str(msg))
check("the message tells a person what to do", "live licence key" in (msg or ""), True)
check("case and spaces in the field do not matter", channel.reply_mismatch({"channel": " LIVE "}), None)
check("a non-dict reply is treated as live, never raises", channel.reply_mismatch(None), None)

as_channel("demo")
msg = channel.reply_mismatch({"ok": True})
check("a demo app refuses a reply with no channel (that is a live Worker)", msg is not None, True)
check("and says how to fix a demo Worker missing its variable", "CHANNEL variable" in (msg or ""), True, str(msg))
check("a demo app accepts channel=demo", channel.reply_mismatch({"channel": "demo"}), None)

# --------------------------------------------------------------------------- #
print("\nactivation: wrong channel saves nothing; success starts the lease over")
# --------------------------------------------------------------------------- #

import base64                                                     # noqa: E402


def key_for(url):
    return "pp1." + base64.urlsafe_b64encode(url.encode()).decode().rstrip("=") + ".SECRETSECRET"


class Resp:
    def __init__(self, status, payload):
        self.status_code, self._p, self.text = status, payload, json.dumps(payload)

    def json(self):
        return self._p


def post_with(handler):
    """Replace httpx.post; return the original."""
    original = httpx.post
    httpx.post = handler
    return original


KEYS = ("PP_KIT_API_KEY", "PP_KIT_API_URL", "PP_CONTROL_URL", "PP_OPENROUTER_API_KEY", "PP_FIRM_NAME",
        "PP_ACTIVATED_AT", "PP_MACHINE_STATUS", lease.LEASE_STATUS, lease.LEASE_REASON, lease.LEASE_OK_AT)


def blank():
    S.set_many({k: None for k in KEYS})


def good_reply(chan=None, status="active"):
    r = {"ok": True, "firm": "Kahan Demo", "status": status,
         "config": {"openrouter_key": "sk-demo", "kit_url": "https://kits.example", "control_url": "https://c.example"}
         if status == "active" else None, "configured": True}
    if chan is not None:
        r["channel"] = chan
    return r


# ---- wrong channel, both ways, nothing saved -------------------------------
for app_is, reply_is in (("live", "demo"), ("demo", None), ("demo", "live")):
    as_channel(app_is)
    blank()
    S.set_many({lease.LEASE_STATUS: "paused", lease.LEASE_REASON: "old"})
    orig = post_with(lambda url, **kw: Resp(200, good_reply(reply_is)))
    try:
        r = activation.activate(key_for("https://c.example"))
    finally:
        httpx.post = orig
    tag = f"{app_is} app, reply channel {reply_is!r}"
    check(f"{tag}: refused", r.get("ok"), False)
    check(f"{tag}: flagged as a channel problem", r.get("wrong_channel"), True)
    check(f"{tag}: licence key not saved", S.get("PP_KIT_API_KEY"), None)
    check(f"{tag}: model key not saved", S.get("PP_OPENROUTER_API_KEY"), None)
    check(f"{tag}: firm name not saved", S.get("PP_FIRM_NAME"), None)
    check(f"{tag}: lease untouched", S.get(lease.LEASE_STATUS), "paused")

# a PENDING reply from the wrong channel must not even save the firm name
as_channel("live")
blank()
orig = post_with(lambda url, **kw: Resp(200, good_reply("demo", status="pending")))
try:
    r = activation.activate(key_for("https://c.example"))
finally:
    httpx.post = orig
check("a pending reply from the other channel saves no firm name", S.get("PP_FIRM_NAME"), None)
check("and is not reported as 'waiting for approval'", r.get("pending"), None)

# ---- right channel: activates, and the lease starts over -------------------
for app_is, reply_is in (("live", None), ("live", "live"), ("demo", "demo")):
    as_channel(app_is)
    blank()
    # what the PREVIOUS licence left behind: paused, an old timestamp
    S.set_many({lease.LEASE_STATUS: "paused", lease.LEASE_REASON: "Paused for non-payment",
                lease.LEASE_OK_AT: time.time() - 90 * 3600})
    check(f"{app_is}: before, the old verdict locks the app", lease.is_locked(), True)
    orig = post_with(lambda url, **kw: Resp(200, good_reply(reply_is)))
    try:
        r = activation.activate(key_for("https://c.example"))
    finally:
        httpx.post = orig
    tag = f"{app_is} app, reply channel {reply_is!r}"
    check(f"{tag}: activates", r.get("ok"), True, str(r))
    check(f"{tag}: lease verdict reset to active", S.get(lease.LEASE_STATUS), "active")
    check(f"{tag}: old lock reason cleared", S.get(lease.LEASE_REASON) or "", "")
    check(f"{tag}: lease timestamp is fresh", time.time() - float(S.get(lease.LEASE_OK_AT)) < 60, True)
    check(f"{tag}: the app is no longer locked", lease.is_locked(), False)

# a pending machine must NOT clear a lock: nothing has been approved yet
as_channel("live")
blank()
S.set_many({lease.LEASE_STATUS: "paused", lease.LEASE_REASON: "old"})
orig = post_with(lambda url, **kw: Resp(200, good_reply(None, status="pending")))
try:
    r = activation.activate(key_for("https://c.example"))
finally:
    httpx.post = orig
check("a pending machine is reported pending", r.get("pending"), True)
check("and the old lock is left exactly as it was", S.get(lease.LEASE_STATUS), "paused")

# state() carries the channel for the screens
as_channel("demo")
st = activation.state()
check("state() says which app this is", (st["channel"], st["channel_label"]), ("demo", "DEMO"))
check("and still carries no secret", "sk-" in json.dumps(st), False)

# --------------------------------------------------------------------------- #
print("\nthe lease: a reply from the other channel is not a verdict")
# --------------------------------------------------------------------------- #

as_channel("live")
blank()
S.set_many({"PP_CONTROL_URL": "https://c.example", "PP_KIT_API_KEY": key_for("https://c.example"),
            lease.LEASE_STATUS: "active", lease.LEASE_OK_AT: 1000.0})
for reply, what in (({"status": "revoked", "channel": "demo"}, "a revoked verdict"),
                    ({"status": "active", "channel": "demo"}, "an active verdict")):
    orig = post_with(lambda url, **kw: Resp(200, reply))
    try:
        r = lease.check_now()
    finally:
        httpx.post = orig
    check(f"{what} from the demo Worker is ignored", r.get("ok"), False)
    check(f"{what}: status unchanged", S.get(lease.LEASE_STATUS), "active")
    check(f"{what}: timestamp not renewed", float(S.get(lease.LEASE_OK_AT)), 1000.0)

orig = post_with(lambda url, **kw: Resp(200, {"status": "active", "channel": "live"}))
try:
    r = lease.check_now()
finally:
    httpx.post = orig
check("the same reply from the right channel IS honoured", r.get("ok"), True)
check("and renews the lease", float(S.get(lease.LEASE_OK_AT)) > 1000.0, True)

# --------------------------------------------------------------------------- #
print("\nthe heartbeat: a reply from the other channel adopts nothing")
# --------------------------------------------------------------------------- #

as_channel("live")
blank()
S.set_many({"PP_CONTROL_URL": "https://c.example", "PP_KIT_API_KEY": key_for("https://c.example"),
            "PP_OPENROUTER_API_KEY": "sk-original", "PP_KIT_API_URL": "https://kits.original"})
hello_body = {"ok": True, "firm": "X", "model_key": "sk-from-demo", "kit_url": "https://kits.demo",
              "control_url": "https://c.demo"}
orig = post_with(lambda url, **kw: Resp(200, {**hello_body, "channel": "demo"}))
try:
    r = telemetry.hello()
finally:
    httpx.post = orig
check("hello from the demo Worker is reported as failed", r.get("ok"), False)
check("model key not replaced", S.get("PP_OPENROUTER_API_KEY"), "sk-original")
check("kit address not replaced", S.get("PP_KIT_API_URL"), "https://kits.original")
check("control address not replaced", S.get("PP_CONTROL_URL"), "https://c.example")

orig = post_with(lambda url, **kw: Resp(200, {**hello_body, "channel": "live"}))
try:
    r = telemetry.hello()
finally:
    httpx.post = orig
check("hello from the right channel still works", r.get("ok"), True, str(r))
check("and still rotates the model key", S.get("PP_OPENROUTER_API_KEY"), "sk-from-demo")

# --------------------------------------------------------------------------- #
print("\nthe Worker says which channel it serves")
# --------------------------------------------------------------------------- #

src = (HERE.parent.parent / "kit-service" / "worker.js").read_text(encoding="utf-8")
check("worker.js defines channelOf", "function channelOf(env)" in src, True)
check("a Worker with no CHANNEL variable is live", 'env.CHANNEL) || "live"' in src, True)
for where in ('/v1/lease', '/v1/hello', '/v1/activate'):
    i = src.index(f'path === "{where}"')
    j = src.index("return json({", i)
    check(f"{where} reply carries channel", "channel: channelOf(env)" in src[j:j + 400], True)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
